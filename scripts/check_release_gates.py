#!/usr/bin/env python3
"""Compile both Helm overlays and exercise their exact PromQL with local promtool."""
import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
BASE = '43e8fd4f97781d99ab2b60071c08b2e45980a4dd'
REVISION = 'synthetic-candidate'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def command(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True, stderr=subprocess.STDOUT)


def render(tenant, chart=None):
    chart = chart or ROOT / 'charts/demo-api'
    data = command('helm', 'template', f'demo-api-{tenant}', str(chart), '-n', tenant,
                   '-f', str(chart / 'values-common.yaml'),
                   '-f', str(chart / f'tenants/{tenant}-values.yaml'))
    docs = {doc['kind']: doc for doc in yaml.safe_load_all(data) if doc and 'kind' in doc}
    return docs


def get_policy(tenant):
    docs = render(tenant)
    policy = docs['AnalysisTemplate']['spec']
    steps = docs['Rollout']['spec']['strategy']['canary']['steps']
    assert {arg['name'] for arg in policy['args']} == {
        'tenant', 'namespace', 'release', 'candidateRevision', 'maxErrorRate', 'maxP95LatencyMs'}
    for step in (s for s in steps if 'analysis' in s):
        args = {a['name']: a for a in step['analysis']['args']}
        assert args['candidateRevision']['valueFrom']['podTemplateHashValue'] == 'Latest'
        assert args['namespace']['value'] == tenant
        assert args['release']['value'] == f'demo-api-{tenant}'
    values = {a['name']: a['value'] for a in args.values() if 'value' in a}
    values['candidateRevision'] = REVISION
    endpoint = docs['ServiceMonitor']['spec']['endpoints'][0]
    assert endpoint['honorLabels'] is False
    assert {r['targetLabel']: r['sourceLabels'][0] for r in endpoint['relabelings']} == {
        'rollout_revision': '__meta_kubernetes_pod_label_rollouts_pod_template_hash',
        'rollout_release': '__meta_kubernetes_pod_label_app_kubernetes_io_instance',
        'namespace': '__meta_kubernetes_namespace'}
    assert docs['ServiceMonitor']['spec']['namespaceSelector']['matchNames'] == [tenant]
    assert 'tenant' in docs['ServiceMonitor']['spec']['targetLabels']
    assert docs['Service']['metadata']['labels']['tenant'] == tenant
    assert docs['Service']['spec']['selector'] == docs['Rollout']['spec']['selector']['matchLabels']
    metrics = []
    for m in policy['metrics']:
        query = m['provider']['prometheus']['query']
        for k, v in values.items():
            query = query.replace('{{args.' + k + '}}', v)
        assert '{{args.' not in query
        assert m['failureLimit'] == 0
        assert 'len(result) == 1' in m['successCondition']
        assert m['initialDelay'] == '60s'
        metrics.append({'name': m['name'], 'query': query,
                        'threshold': float(values['maxErrorRate' if m['name'] == 'error-rate-5xx'
                                            else 'maxP95LatencyMs']), 'maxNormalized': 1})
    chart = ROOT / 'charts/demo-api'
    return {'tenant': tenant, 'namespace': tenant, 'release': values['release'],
            'overlaySha256': digest((chart / f'tenants/{tenant}-values.yaml').read_bytes()),
            'renderedPolicySha256': digest(yaml.safe_dump(policy, sort_keys=True).encode()),
            'candidateRevision': REVISION, 'metrics': metrics}


def labels(tenant, revision=REVISION, namespace=None, release=None, path='/', **extra):
    return dict(tenant=tenant, namespace=namespace or tenant,
                rollout_release=release or f'demo-api-{tenant}', rollout_revision=revision,
                path=path, pod=f'pod-{revision}', **extra)


def series(name, values, fields):
    tags = ','.join(f'{k}="{v}"' for k, v in sorted(fields.items()))
    return {'series': f'{name}{{{tags}}}', 'values': values}


def traffic(tenant, ok=10, err=0, latency='fast', stale=False, **scope):
    fields = labels(tenant, **scope)
    def samples(n):
        return f'0+{n}x4 _ _ _ _' if stale else f'0+{n}x8'
    result = []
    if ok is not None:
        result.append(series('http_requests_total', samples(ok), dict(fields, status='200')))
    if err:
        result.append(series('http_requests_total', samples(err), dict(fields, status='500')))
    total = (ok or 0) + err
    if latency != 'missing':
        buckets = ({'0.1': total, '1': total, '+Inf': total} if latency == 'fast' else
                   {'0.1': 0, '2': total, '+Inf': total} if latency == 'slow' else
                   {'+Inf': total})
        for bucket, n in buckets.items():
            result.append(series('http_request_duration_seconds_bucket', samples(n),
                                 dict(fields, le=bucket)))
    return result


def scenarios(policy):
    t = policy['tenant']
    e, latency_limit = [m['threshold'] for m in policy['metrics']]
    healthy = traffic(t)
    fast = 95 / latency_limit
    slow = 1905 / latency_limit
    return [
        ('healthy', 'Healthy candidate', healthy, [0, fast]),
        ('5xx-breach', 'Candidate exceeds error SLO', traffic(t, ok=9, err=1), [.1/e, fast]),
        ('latency-breach', 'Candidate exceeds latency SLO', traffic(t, latency='slow'), [0, slow]),
        ('low-rate-breach', 'Low requests/second must not dilute 5xx',
         traffic(t, ok=4, err=1), [.2/e, fast]),
        ('low-sample', 'Insufficient workload cannot promote', traffic(t, ok=1), [2, 2]),
        ('no-data', 'No evidence', [], [2, 2]),
        ('zero-traffic', 'Fresh counters without workload', traffic(t, ok=0), [2, 2]),
        ('probe-only', 'Health/metrics traffic excluded', traffic(t, path='/health') +
         traffic(t, path='/metrics'), [2, 2]),
        ('stable-only', 'Stable revision cannot authorize candidate',
         traffic(t, revision='synthetic-stable'), [2, 2]),
        ('cross-tenant', 'Other tenant traffic excluded',
         traffic('other', namespace=t, release=f'demo-api-{t}'), [2, 2]),
        ('cross-namespace', 'Namespace isolation', traffic(t, namespace='other'), [2, 2]),
        ('cross-release', 'Release identity isolation', traffic(t, release='other'), [2, 2]),
        ('stale', 'Old samples in range cannot authorize candidate',
         traffic(t, stale=True), [2, 2]),
        ('mixed-stale', 'Stale 5xx cannot disappear from healthy denominator', healthy +
         [series('http_requests_total', '0+1x4 _ _ _ _', dict(labels(t), status='500'))], [2, 2]),
        ('missing-histogram', 'Missing histogram fails latency gate', traffic(t, latency='missing'),
         [0, 2]),
        ('nan-quantile', 'Invalid single-bucket quantile cannot promote', traffic(t, latency='nan'),
         [0, 2]),
        ('error-boundary', 'Exactly the configured error SLO is accepted',
         traffic(t, ok=int(round(1/e))-1, err=1), [1, fast]),
        ('stable-errors', 'Stable errors do not contaminate healthy candidate', healthy +
         traffic(t, ok=0, err=10, revision='synthetic-stable'), [0, fast]),
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=None)
    args = parser.parse_args()
    promtool = os.environ.get('PROMTOOL', 'promtool')
    policies = [get_policy(t) for t in ('tenant-a', 'tenant-b')]
    source_paths = sorted((ROOT / 'charts/demo-api').rglob('*.yaml')) + [
        ROOT / 'charts/demo-api/templates/_helpers.tpl', Path(__file__)]
    source_hash = hashlib.sha256()
    for p in source_paths:
        source_hash.update(str(p.relative_to(ROOT)).encode() + b'\0' + p.read_bytes() + b'\0')
    report = {'schemaVersion': 1, 'baseCommit': BASE, 'sourceTreeSha256': source_hash.hexdigest(),
              'scope': 'local-promtool-synthetic',
              'helmVersion': command('helm', 'version', '--short').strip(),
              'promtoolVersion': command(promtool, '--version').splitlines()[0],
              'policies': policies,
              'scenarios': []}
    test_groups = []
    for policy in policies:
        for sid, title, inputs, values in scenarios(policy):
            assertions = []
            fixture_sha = digest(yaml.safe_dump(inputs, sort_keys=True).encode())
            for metric, expected in zip(policy['metrics'], values):
                assertions.append({'expr': metric['query'], 'eval_time': '2m',
                                   'exp_samples': [{'labels': '{}', 'value': expected}]})
                assertions.append({'expr': f"({metric['query']}) <= bool 1",
                                   'eval_time': '2m',
                                   'exp_samples': [{'labels': '{}', 'value': int(expected <= 1)}]})
                report['scenarios'].append({'id': sid, 'title': title, 'tenant': policy['tenant'],
                    'metric': metric['name'], 'expectedValue': expected,
                    'unit': 'normalized ratio (2 represents unavailable evidence or ratio 2)',
                    'expectedDecision': 'pass' if expected <= 1 else 'fail',
                    'assertion': 'pending', 'fixtureSha256': fixture_sha,
                    'testName': f"{policy['tenant']}:{sid}", 'description': title})
            test_groups.append({'name': f"{policy['tenant']}:{sid}", 'interval': '15s',
                                'input_series': inputs, 'promql_expr_test': assertions})
    with tempfile.TemporaryDirectory() as tmp:
        # Render the exact committed predecessor instead of retyping its query.
        archive = subprocess.check_output(['git', 'archive', BASE, 'charts/demo-api'], cwd=ROOT)
        subprocess.run(['tar', '-xf', '-', '-C', tmp], input=archive, check=True)
        old = render('tenant-b', Path(tmp) / 'charts/demo-api')['AnalysisTemplate']['spec']
        old_args = {'tenant': 'tenant-b', 'namespace': 'tenant-b', 'maxErrorRate': '0.02',
                    'maxP95LatencyMs': '1200'}
        old_query = old['metrics'][0]['provider']['prometheus']['query']
        for k, v in old_args.items():
            old_query = old_query.replace('{{args.' + k + '}}', v)
        # The actual predecessor is invalid PromQL: clamp_min requires an instant vector.
        # Prove this separately, then test only a labeled counterfactual scalar repair.
        invalid_fixture = Path(tmp) / 'invalid-predecessor.yml'
        invalid_fixture.write_text(yaml.safe_dump({'tests': [{'name': 'base-parse-error',
            'interval': '15s', 'input_series': [], 'promql_expr_test': [
                {'expr': old_query, 'eval_time': '2m',
                 'exp_samples': [{'labels': '{}', 'value': 0}]}]}]}))
        try:
            command(promtool, 'test', 'rules', str(invalid_fixture))
        except subprocess.CalledProcessError as exc:
            if 'expected type instant vector in call to function' not in exc.output:
                raise
        else:
            raise AssertionError('Expected actual predecessor query to fail parsing')
        invalid_fixture_bytes = invalid_fixture.read_bytes()
        report['predecessorParseCheck'] = {'query': old_query,
            'fixtureFileSha256': digest(invalid_fixture_bytes),
            'assertion': 'expected-parse-error', 'error':
            'expected type instant vector in call to function clamp_min, got scalar'}
        old_query = old_query.replace('clamp_min(0.02, 0.000001)', '0.02')
        new_query = policies[1]['metrics'][0]['query']
        fields = labels('tenant-b')
        slow_traffic = [series('http_requests_total', '0 2 3 5 6 8 9 10 11',
                               dict(fields, status='200')),
                        series('http_requests_total', '0 0 0 0 0 1 1 1 1',
                               dict(fields, status='500'))]
        comparisons = []
        for sid, items, old_expected, new_expected in [
                ('no-data', [], 0, 2), ('low-rate-dilution', slow_traffic, 1/120/.02,
                    (1/120)/(9/105+1/120)/.02)]:
            comparison = {'id': sid, 'tenant': 'tenant-b', 'metric': 'error-rate-5xx',
                          'fixtureSha256': digest(yaml.safe_dump(items, sort_keys=True).encode()),
                          'oldQuery': old_query,
                          'oldQueryScope': 'counterfactual: scalar type repaired only',
                          'newQuery': new_query,
                          'oldExpectedValue': old_expected, 'newExpectedValue': new_expected,
                          'oldExpectedDecision': 'pass', 'newExpectedDecision': 'fail',
                          'assertion': 'pending'}
            comparisons.append(comparison)
            expressions = []
            for query, expected, decision in [(old_query, old_expected, 1),
                                              (new_query, new_expected, 0)]:
                expressions.extend([
                    {'expr': query, 'eval_time': '2m',
                     'exp_samples': [{'labels': '{}', 'value': expected}]},
                    {'expr': f'({query}) <= bool 1', 'eval_time': '2m',
                     'exp_samples': [{'labels': '{}', 'value': decision}]},
                ])
            test_groups.append({'name': f'tenant-b:old-vs-new:{sid}', 'interval': '15s',
                                'input_series': items, 'promql_expr_test': expressions})
        report['comparisons'] = comparisons
        fixture = Path(tmp) / 'release-gate-tests.yml'
        fixture.write_text(yaml.safe_dump(
            {'evaluation_interval': '15s', 'fuzzy_compare': True, 'tests': test_groups},
            sort_keys=False))
        fixture_bytes = fixture.read_bytes()
        report['fixtureFileSha256'] = digest(fixture_bytes)
        # Do not publish a report on failed assertions.
        try:
            print(command(promtool, 'test', 'rules', str(fixture)))
        except subprocess.CalledProcessError as exc:
            print(exc.output)
            raise SystemExit(exc.returncode) from exc
    for item in report['scenarios']:
        item['assertion'] = 'pass'
    for comparison in report['comparisons']:
        comparison['assertion'] = 'pass'
    count = len(report['scenarios'])*2 + len(report['comparisons'])*4
    print(f'Verified {count} exact PromQL assertions across two overlays and the base comparison.')
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n')
        args.out.with_name('release-gates-fixtures-v1.yaml').write_bytes(fixture_bytes)
        args.out.with_name('release-gates-predecessor-invalid-v1.yaml').write_bytes(
            invalid_fixture_bytes)


if __name__ == '__main__':
    main()
