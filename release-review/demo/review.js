"use strict";
const $ = id => document.getElementById(id);
const source = "https://github.com/SyedTashfin/Outsight-MultiTenant-GitOps-Lab";
const candidate = "fd39327a005d5bae7a9281791ca17848d8df70d3";
const state = {report:null, tenant:"all", selected:null};
function el(tag, text, cls) { const result=document.createElement(tag); if (text!==undefined) result.textContent=String(text); if(cls)result.className=cls; return result; }
function add(parent,...children){parent.append(...children);return parent;}
function link(url,label){const a=el("a",label); a.href=url;return a;}
function dd(term,value,mono=false){const d=el("div");const v=el("dd");v.append(el(mono?"code":"span",value));return add(d,el("dt",term),v);}
function isText(v){return typeof v==="string"&&v.trim().length>0;}
function sha(v){return isText(v)&&/^[a-f0-9]{64}$/i.test(v);}
function decision(v){return v==="pass"||v==="fail";}
function validate(r){
 if(!r||r.schemaVersion!==1||r.scope!=="local-promtool-synthetic"||!isText(r.baseCommit)||!sha(r.sourceTreeSha256)||!isText(r.helmVersion)||!isText(r.promtoolVersion)||!Array.isArray(r.policies)||!r.policies.length||!Array.isArray(r.scenarios)||!r.scenarios.length) throw Error("Report is missing the required provenance or scenario fields.");
 const seen=new Set(), tenantSet=new Set();
 if(!sha(r.fixtureFileSha256)||r.predecessorParseCheck?.assertion!=="expected-parse-error"||!isText(r.predecessorParseCheck.error)||!isText(r.predecessorParseCheck.query)||!Array.isArray(r.comparisons))throw Error("Comparison provenance is missing.");
 for(const p of r.policies){
  if(!p||!isText(p.tenant)||tenantSet.has(p.tenant)||!isText(p.namespace)||!isText(p.release)||!sha(p.overlaySha256)||!sha(p.renderedPolicySha256)||!isText(p.candidateRevision)||!Array.isArray(p.metrics)||!p.metrics.length) throw Error("Invalid tenant policy provenance.");
  tenantSet.add(p.tenant); const metrics=new Set();
  for(const m of p.metrics){if(!m||!isText(m.name)||metrics.has(m.name)||!isText(m.query)||m.threshold===null||!(typeof m.threshold==="number"&&Number.isFinite(m.threshold)&&m.threshold>0 || isText(m.threshold))||m.maxNormalized!==1)throw Error("Invalid policy metric.");metrics.add(m.name);}
 }
 for(const s of r.scenarios){
  if(!s||!isText(s.id)||seen.has(s.tenant+"/"+s.id+"/"+s.metric)||!isText(s.title)||!isText(s.description)||!isText(s.tenant)||!isText(s.metric)||!r.policies.some(p=>p.tenant===s.tenant&&p.metrics.some(m=>m.name===s.metric))||!Number.isFinite(s.expectedValue)||s.expectedValue<0||!isText(s.unit)||!decision(s.expectedDecision)||!decision(s.assertion)||!sha(s.fixtureSha256)||!isText(s.testName))throw Error("Invalid test scenario.");
  if((s.expectedValue<=1)!==(s.expectedDecision==="pass"))throw Error("Scenario expectation contradicts normalized gate threshold.");
  seen.add(s.tenant+"/"+s.id+"/"+s.metric);
 }
 for(const c of r.comparisons){if(c.oldQueryScope!=="counterfactual: scalar type repaired only"||!isText(c.oldQuery)||!isText(c.newQuery)||!Number.isFinite(c.oldExpectedValue)||!Number.isFinite(c.newExpectedValue)||!decision(c.oldExpectedDecision)||!decision(c.newExpectedDecision)||!decision(c.assertion)||!sha(c.fixtureSha256)||!r.policies.some(p=>p.tenant===c.tenant&&p.metrics.some(m=>m.name===c.metric)))throw Error("Invalid predecessor comparison.");}
 for(const group of groups(r)){const policy=r.policies.find(p=>p.tenant===group.tenant);if(group.records.length!==policy.metrics.length||group.records.some(x=>x.fixtureSha256!==group.fixtureSha256||x.testName!==group.testName))throw Error("Incomplete or inconsistent scenario metric evidence.");}
 return r;
}
function icon(status){return el("span",status==="pass"?"✓":status==="fail"?"×":"?",`dot ${status}`);}
function outcome(s){if(s.records)return s.records.some(r=>r.assertion!=="pass")?"unknown":s.records.some(r=>r.expectedDecision==="fail")?"fail":"pass";return s.assertion!=="pass"?"unknown":s.expectedDecision;}
function groups(report){const map=new Map();for(const r of report.scenarios){const id=r.tenant+"/"+r.id;if(!map.has(id))map.set(id,{...r,id,records:[]});map.get(id).records.push(r);}return [...map.values()];}
function outcomeLabel(s){return outcome(s)==="pass"?"Gate permits progression":outcome(s)==="fail"?"Gate blocks progression":"Assertion not verified";}
function scenarioSubtitle(s){return s.tenant+" · "+(outcome(s)==="pass"?"Would pass":outcome(s)==="fail"?"Would block":"Unverified");}
const scenarioExplanations = {
 "healthy":"The candidate has enough fresh application traffic, and both recorded checks meet the tenant policy.",
 "5xx-breach":"The new version returns too many server errors for this tenant. Healthy latency alone cannot authorize release.",
 "latency-breach":"The candidate is too slow under this tenant's latency policy, even though its error check passes.",
 "low-rate-breach":"A small request rate must not dilute the fraction of failures. The gate uses the actual candidate rate.",
 "low-sample":"There are too few candidate requests to judge the release safely.",
 "no-data":"No candidate telemetry was supplied. Missing evidence is not evidence of healthy operation.",
 "zero-traffic":"Counters are fresh, but no application workload was recorded. Fresh zeroes are not proof of health.",
 "probe-only":"Only health and metrics probes were recorded. They cannot substitute for application requests.",
 "stable-only":"The old revision received traffic; that does not prove the new revision is safe.",
 "cross-tenant":"Another tenant's traffic is present, but it cannot authorize this candidate.",
 "cross-namespace":"These samples belong to a different namespace. The candidate gate must ignore them.",
 "cross-release":"The samples belong to a different Helm release, not to the app being checked.",
 "stale":"The series are too old relative to the test evaluation time to support a release decision.",
 "mixed-stale":"A stale error series cannot disappear from the denominator and make the candidate look healthy.",
 "missing-histogram":"Fresh request counters exist, but the latency histogram is absent. The latency gate blocks.",
 "nan-quantile":"The histogram does not produce a valid latency quantile. The latency gate blocks rather than assuming it is safe.",
 "error-boundary":"The error ratio exactly meets the configured policy boundary, so this assertion is accepted.",
 "stable-errors":"Errors on the old revision are deliberately excluded when evaluating a healthy candidate."
};
function explainScenario(s){const id=s.id.split("/").at(-1);return scenarioExplanations[id]||s.description;}
const invalidEvidenceIds=new Set(["low-sample","no-data","zero-traffic","probe-only","stable-only","cross-tenant","cross-namespace","cross-release","stale","mixed-stale","missing-histogram","nan-quantile"]);
function evidenceMissing(s){return s.expectedValue===2&&invalidEvidenceIds.has(s.id.split("/").at(-1));}
function metricName(m){return m==="latency-p95"?"95th-percentile latency":m==="error-rate-5xx"?"HTTP 5xx error rate":m;}
function policyThreshold(m){
 if(typeof m.threshold!=="number")return m.threshold;
 return m.name==="error-rate-5xx"?(m.threshold*100).toLocaleString("en-US",{maximumFractionDigits:4})+"% errors":m.name==="latency-p95"?m.threshold+" ms":String(m.threshold);
}
function panel(heading,...children){const p=el("article",undefined,"panel");if(heading)add(p,add(el("div",undefined,"panel-heading"),el("h2",heading)));return add(p,...children);}
function sourceLinks(s,p,m){
 const section=el("div",undefined,"source-block"), details=el("details");
 const title=el("summary","Resolved PromQL query");
 add(details,title,el("p","This is the actual query exported for the selected tenant policy and metric."),el("pre",m.query));
 add(section,details,link(source+"/blob/"+candidate+"/charts/demo-api/templates/analysistemplate.yaml","Candidate AnalysisTemplate source ↗"),link(source+"/blob/"+candidate+"/gitops/argocd/"+p.tenant+"-app.yaml","Tenant Argo CD application ↗"));
 return section;
}
function renderDetail(s){
 const r=state.report,p=r.policies.find(p=>p.tenant===s.tenant),status=outcome(s);
 const heading=el("div",undefined,"panel-body");
 add(heading,add(el("div",undefined,"statusline "+status),icon(status),el("span",outcomeLabel(s))),el("h2",s.title,"detail-title"),el("p",explainScenario(s)));
 const implication = status==="pass"?"Both tested metric gates would permit progression under the tested policy. This does not certify a real deployment.":status==="fail"?"At least one tested metric gate would reject progression under the tested policy. A real rollback would require a deployed controller.":"The expected decision is unverified. Do not treat this assertion as evidence that the gate works.";
 const out=add(el("div",undefined,"outcome"),icon(status),add(el("div"),el("strong",status==="pass"?"Both tested metrics permit progression":status==="fail"?"Stop this candidate at the gate":"Review test failure"),el("p",implication)));
 const rev=add(el("dl",undefined,"revision"),dd("Candidate revision",p.candidateRevision,true),dd("Current stable revision","Not part of this synthetic test"));
 const compact=el("div",undefined,"compact-gates");
 for(const record of s.records){const metric=p.metrics.find(m=>m.name===record.metric),st=outcome(record);add(compact,add(el("div",undefined,"compact-gate"),add(el("div"),el("strong",metricName(metric.name)),el("span",policyThreshold(metric),"caption")),add(el("span",undefined,"compact-status "+st),icon(st),el("span",st==="pass"?"Pass":st==="fail"?"Block":"Unknown"))));}
 const summary=panel(null,heading,compact,out,rev);
 const gates=s.records.map(s=>{
 const m=p.metrics.find(m=>m.name===s.metric),top=el("div",undefined,"panel-body");
 const missing=evidenceMissing(s);
 const val=add(el("div",undefined,"gate-value"),add(el("div"),el("strong",missing?"Unavailable":s.expectedValue.toLocaleString("en-US",{maximumFractionDigits:6})),el("p",missing?"Fail-closed sentinel = 2":"Expected normalized value")),add(el("div"),el("strong","≤ 1"),el("p","Gate pass boundary")));
 const rail=el("div",undefined,"gate-rail");rail.setAttribute("aria-label","Expected ratio visualized relative to the pass boundary; display capped at two.");
 rail.setAttribute("role","img");
 const bar=el("div",undefined,"bar "+(s.expectedDecision==="fail"?"fail":""));bar.style.width=Math.max(0,Math.min(100,s.expectedValue/2*100))+"%";add(rail,bar,el("div",undefined,"threshold"));
 const legend=add(el("div",undefined,"scale"),el("span","0"),el("span","1 · boundary"),el("span","2+"));
 const fields=add(el("div",undefined,"gate-details"),add(el("div"),el("strong",policyThreshold(m)),el("p",metricName(m.name)+" policy threshold")),add(el("div"),el("strong",s.assertion==="pass"?"Assertion passed":"Assertion failed",s.assertion==="pass"?"pass":"fail"),el("p","promtool test assertion")));
 add(top,val,...(missing?[]:[rail,legend]),fields,add(el("p",missing?"This fixture expects the sentinel 2 because evidence is insufficient or invalid. It is not a measured error or latency ratio.":"Expected ratio is a test assertion, not a measured live signal. A value of 2 may be a fail-closed sentinel or a genuine ratio; see scenario description and query.","caption")));
 return panel(metricName(m.name),top,sourceLinks(s,p,m));
 });
 const stepData=[["1. Resolve policy",p.tenant+" · "+p.namespace],["2. Evaluate fixture","Synthetic candidate telemetry"],["3. Assert outcome",s.records.every(x=>x.assertion==="pass")?"promtool matched both expectations":"Expected result not verified"]];
 const steps=el("div",undefined,"steps");for(const [title,sub] of stepData)add(steps,add(el("div",undefined,"step"),el("strong",title),el("p",sub)));
 const lineage=panel("How this result was tested",steps);
 const provenance=add(el("dl",undefined,"kv"),dd("Base source commit",r.baseCommit,true),dd("Candidate source tree SHA-256",r.sourceTreeSha256,true),dd("Helm",r.helmVersion),dd("promtool",r.promtoolVersion),dd("Tenant overlay SHA-256",p.overlaySha256,true),dd("Rendered policy SHA-256",p.renderedPolicySha256,true),dd("Scenario fixture SHA-256",s.fixtureSha256,true),dd("Complete fixture file SHA-256",r.fixtureFileSha256,true),dd("Test name",s.testName,true));
 const proof=panel("Reproduction evidence",add(el("div",undefined,"panel-body"),provenance),add(el("div",undefined,"source-block"),link("../evidence/release-gates-v1.json","Download conformance report ↗"),link(source+"/blob/"+candidate+"/README.md","Engineering repository README (candidate) ↗"),link(source+"/blob/"+candidate+"/docs/RELEASE-GATE-EVIDENCE.md","Candidate evidence guide ↗"),link(source+"/blob/"+candidate+"/scripts/check_release_gates.py","Candidate test generator ↗"),link(source+"/blob/"+candidate+"/evidence/release-gates-fixtures-v1.yaml","Candidate promtool fixtures ↗"),link(source+"/blob/"+candidate+"/evidence/release-gates-v1.json","Candidate source report ↗"),link(source+"/blob/main/docs/RELEASE_REVIEW.md","Release review architecture ↗"),link(source+"/actions/runs/51456745483","Verified candidate CI run ↗")));
 const parse=r.predecessorParseCheck;
 const compareBody=el("div",undefined,"panel-body");
 add(compareBody,el("h3","Original query was rejected by promtool"),el("p","Original PromQL did not parse; no prior deployed pass is established."),el("code",parse.error));
 const comparison=r.comparisons.find(c=>s.id===c.tenant+"/"+c.id);
 if(comparison){const old=add(el("div"),el("strong",comparison.oldExpectedDecision==="pass"?"Would pass":"Would block",comparison.oldExpectedDecision==="pass"?"pass":"fail"),el("p","Earlier expression with scalar type repaired only"),el("code",comparison.oldExpectedValue.toLocaleString("en-US",{maximumFractionDigits:6}))),newer=add(el("div"),el("strong",comparison.newExpectedDecision==="pass"?"Would pass":"Would block",comparison.newExpectedDecision==="pass"?"pass":"fail"),el("p","Revised expression"),el("code",comparison.newExpectedValue.toLocaleString("en-US",{maximumFractionDigits:6})));
  add(compareBody,add(el("div",undefined,"gate-details"),old,newer),el("p",comparison.assertion==="pass"?"Matched by the recorded promtool assertions. This is a counterfactual comparison, not observed historical rollout behavior.":"Comparison assertion failed; do not rely on these outcomes.","caption"));
  const oldQuery=el("details");add(oldQuery,el("summary","Counterfactual query"),el("pre",comparison.oldQuery));add(compareBody,oldQuery);
 }
 const rejected=el("details");add(rejected,el("summary","Original rejected query"),el("pre",parse.query));add(compareBody,rejected);
 const comparisonPanel=panel("Why the policy changed",compareBody);
 $("detail").replaceChildren(summary,...gates,comparisonPanel,lineage,proof);
}
function render(){
 const scenarios=groups(state.report).filter(s=>state.tenant==="all"||s.tenant===state.tenant);
 if(!scenarios.length){$("detail").replaceChildren(panel(null,add(el("div",undefined,"empty"),el("h2","No matching scenarios"),el("p","Try another tenant."))));$("scenario-list").replaceChildren();$("scenario-select").replaceChildren();return;}
 if(!scenarios.some(s=>s.id===state.selected))state.selected=scenarios[0].id;
 const list=$("scenario-list"),focused=document.activeElement?.dataset.scenario,opts=[];
 list.replaceChildren();
 for(const s of scenarios){const b=el("button");b.type="button";b.dataset.scenario=s.id;b.setAttribute("aria-pressed",String(s.id===state.selected));add(b,icon(outcome(s)),add(el("span"),el("span",s.title,"scenario-label"),el("span",scenarioSubtitle(s),"caption")));b.addEventListener("click",()=>choose(s.id));list.append(b);const o=el("option",s.title+" — "+s.tenant);o.value=s.id;opts.push(o);}
 const mobile=$("scenario-select");mobile.replaceChildren(...opts);mobile.value=state.selected;
 renderDetail(scenarios.find(s=>s.id===state.selected));
 if(focused)list.querySelectorAll("button").forEach(b=>{if(b.dataset.scenario===focused)b.focus();});
}
function choose(id){state.selected=id;render();}
function fail(message){
 const box=add(el("div",undefined,"empty error-box"),el("h2","Evidence unavailable"),el("p",message),el("p","No test result or rollout decision can be claimed without a validated report."));
 $("detail").replaceChildren(panel(null,box));$("report-link").classList.add("hide");
}
function renderLanding(r){
 const s=groups(r).find(g=>g.id==="tenant-b/no-data")||groups(r).find(g=>outcome(g)==="fail")||groups(r)[0];
 const p=r.policies.find(p=>p.tenant===s.tenant),status=outcome(s),preview=$("landing-preview");
 const head=add(el("div",undefined,"preview-head"),el("span","Recorded policy scenario","caption"),el("span",s.tenant,"preview-tenant"));
 const title=add(el("div",undefined,"preview-title"),el("h2",s.title),add(el("div",undefined,"statusline "+status),icon(status),el("span",outcomeLabel(s))),el("p",explainScenario(s)));
 const rows=el("div",undefined,"preview-rows");
 for(const record of s.records){const m=p.metrics.find(m=>m.name===record.metric);const metricStatus=outcome(record);add(rows,add(el("div",undefined,"preview-row"),add(el("div"),el("strong",metricName(m.name)),el("span",policyThreshold(m)+" policy threshold","caption")),add(el("div",undefined,"preview-number"),el("strong",evidenceMissing(record)?"Missing":record.expectedValue.toLocaleString("en-US",{maximumFractionDigits:6})),el("span",evidenceMissing(record)?"No valid sample":"Expected ratio","caption")),add(el("span",undefined,"preview-status "+metricStatus),icon(metricStatus),el("span",metricStatus==="pass"?"Pass":metricStatus==="fail"?"Block":"Unknown"))));}
 preview.replaceChildren(head,title,rows,add(el("div",undefined,"preview-foot"),el("span","Synthetic fixture · promtool assertions","caption"),link("demo/?tenant="+encodeURIComponent(s.tenant)+"&scenario="+encodeURIComponent(s.id),"Inspect evidence →")));
}
async function load(){
 try{
  const response=await fetch($("landing-preview")?"./evidence/release-gates-v1.json":"../evidence/release-gates-v1.json",{credentials:"omit",cache:"no-cache"});
  if(!response.ok)throw Error("The static report could not be loaded.");
  state.report=validate(await response.json());
  if($("landing-preview")){renderLanding(state.report);return;}
  const filter=$("tenant-filter");
  for(const p of state.report.policies){const option=el("option",p.tenant);option.value=p.tenant;filter.append(option);}
  filter.disabled=false;$("scenario-select").disabled=false;
  const params=new URLSearchParams(location.search),requestedTenant=params.get("tenant"),requestedScenario=params.get("scenario");
  if(requestedTenant&&state.report.policies.some(p=>p.tenant===requestedTenant)){state.tenant=requestedTenant;filter.value=requestedTenant;}
  if(requestedScenario)state.selected=requestedScenario;
  filter.addEventListener("change",()=>{state.tenant=filter.value;state.selected=null;render();});
  $("scenario-select").addEventListener("change",e=>choose(e.target.value));
  render();
 }catch(error){if($("landing-preview")){$("landing-preview").replaceChildren(el("h2","Evidence unavailable"),el("p","No policy outcome can be claimed without a validated report."));return;}fail(error instanceof Error?error.message:"Could not validate evidence.");}
}
load();
