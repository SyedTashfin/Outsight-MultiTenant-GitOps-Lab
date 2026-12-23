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
function statusNode(status,label){return add(el("span",undefined,"status "+status),icon(status),el("span",label||(status==="pass"?"Pass":status==="fail"?"Block":"Unknown")));}
function disclosure(title,...children){return add(el("details"),el("summary",title),...children);}
function sourceLinks(p){
 return [link(source+"/blob/"+candidate+"/charts/demo-api/templates/analysistemplate.yaml","Candidate AnalysisTemplate source ↗"),link(source+"/blob/"+candidate+"/gitops/argocd/"+p.tenant+"-app.yaml","Tenant Argo CD application ↗"),link(source+"/blob/"+candidate+"/docs/RELEASE-GATE-EVIDENCE.md","Candidate evidence guide ↗"),link(source+"/blob/"+candidate+"/scripts/check_release_gates.py","Candidate test generator ↗"),link(source+"/blob/"+candidate+"/evidence/release-gates-fixtures-v1.yaml","Candidate promtool fixtures ↗"),link(source+"/blob/"+candidate+"/evidence/release-gates-v1.json","Candidate source report ↗"),link(source+"/blob/main/docs/RELEASE_REVIEW.md","Release review architecture ↗"),link(source+"/actions/runs/51456745483","Verified candidate CI run ↗")];
}
function renderDetail(s){
 const r=state.report,p=r.policies.find(p=>p.tenant===s.tenant),status=outcome(s),holder=el("section",undefined,"drilldown");
 holder.id="detail";holder.setAttribute("aria-label","Selected scenario evidence");
 const implication=status==="pass"?"Both tested metrics permit progression. This does not certify a real deployment.":status==="fail"?"Stop this candidate at the gate. At least one tested metric would reject progression; a real rollback would require a deployed controller.":"Assertion not verified. Do not rely on the expected outcome.";
 add(holder,add(el("div",undefined,"decision-line "+status),icon(status),el("span",outcomeLabel(s))),el("h3",s.title),el("p",explainScenario(s)+" "+implication,"explanation"));
 const grid=el("div",undefined,"metric-grid");
 for(const [text,cls] of [["Check","mh"],["Policy limit","mh"],["Expected ratio","mh"],["Assertion","mh assertion-col"]])add(grid,el("div",text,cls));
 for(const record of s.records){const m=p.metrics.find(m=>m.name===record.metric),missing=evidenceMissing(record);
  add(grid,add(el("div"),el("strong",metricName(m.name))),el("div",policyThreshold(m)),add(el("div"),el("strong",missing?"Unavailable":record.expectedValue.toLocaleString("en-US",{maximumFractionDigits:6})),el("span",missing?" (sentinel 2)":""),el("small",record.assertion==="pass"?"Assertion matched":"Assertion failed","mobile-assertion "+(record.assertion==="pass"?"pass":"fail"))),el("div",record.assertion==="pass"?"Matched":"Failed","assertion-col "+(record.assertion==="pass"?"pass":"fail")));
 }
 add(holder,grid,el("p","A normalized ratio ≤ 1 meets the test boundary. Missing evidence is represented by a fail-closed sentinel, not a measured live ratio. Values are recorded expectations verified by promtool.","detail-note"));
 const query=el("div");for(const record of s.records){const m=p.metrics.find(m=>m.name===record.metric);add(query,el("h3",metricName(m.name)),el("pre",m.query));}
 add(holder,disclosure("Resolved PromQL queries",query));
 const parse=r.predecessorParseCheck,compare=el("div");
 add(compare,el("p","Original PromQL did not parse; no prior deployed pass is established."),el("code",parse.error));
 const comparison=r.comparisons.find(c=>s.id===c.tenant+"/"+c.id);
 if(comparison){const old=add(el("div"),el("strong",comparison.oldExpectedDecision==="pass"?"Would pass":"Would block",comparison.oldExpectedDecision==="pass"?"pass":"fail"),el("p","Earlier expression with scalar type repaired only"),el("code",comparison.oldExpectedValue.toLocaleString("en-US",{maximumFractionDigits:6}))),newer=add(el("div"),el("strong",comparison.newExpectedDecision==="pass"?"Would pass":"Would block",comparison.newExpectedDecision==="pass"?"pass":"fail"),el("p","Revised expression"),el("code",comparison.newExpectedValue.toLocaleString("en-US",{maximumFractionDigits:6})));
  add(compare,add(el("div",undefined,"comparison"),old,newer),el("p",comparison.assertion==="pass"?"Matched by the recorded promtool assertions. This is a counterfactual comparison, not observed historical rollout behavior.":"Comparison assertion failed; do not rely on these outcomes.","detail-note"),disclosure("Counterfactual query",el("pre",comparison.oldQuery)));
 }
 add(compare,disclosure("Original rejected query",el("pre",parse.query)));
 add(holder,disclosure("Why the policy changed",compare));
 const proof=add(el("dl",undefined,"meta"),dd("Candidate revision",p.candidateRevision,true),dd("Current stable revision","Not part of this synthetic test"),dd("Base source commit",r.baseCommit,true),dd("Candidate source tree SHA-256",r.sourceTreeSha256,true),dd("Helm",r.helmVersion),dd("promtool",r.promtoolVersion),dd("Tenant overlay SHA-256",p.overlaySha256,true),dd("Rendered policy SHA-256",p.renderedPolicySha256,true),dd("Scenario fixture SHA-256",s.fixtureSha256,true),dd("Complete fixture file SHA-256",r.fixtureFileSha256,true),dd("Test name",s.testName,true));
 add(holder,disclosure("Reproduction evidence and source",proof,link("../evidence/release-gates-v1.json","Download conformance report ↗"),...sourceLinks(p)));
 return holder;
}
function checkCell(record,label){return add(el("td"),el("span",label,"mobile-label"),statusNode(record?outcome(record):"unknown"));}
function render(){
 const scenarios=groups(state.report).filter(s=>state.tenant==="all"||s.tenant===state.tenant);
 const list=$("scenario-list"),focused=document.activeElement?.dataset.scenario;
 const counts={pass:0,fail:0,unknown:0};for(const s of scenarios)counts[outcome(s)]++;
 $("scenario-count").textContent=scenarios.length+" cases · "+counts.pass+" would continue · "+counts.fail+" would block"+(counts.unknown?" · "+counts.unknown+" unverified":"");
 $("ledger-title").textContent=state.tenant==="all"?"All recorded cases":state.tenant+" · recorded cases";
 for(const b of $("tenant-filter").querySelectorAll("button"))b.setAttribute("aria-pressed",String(b.dataset.tenant===state.tenant));
 list.replaceChildren();
 for(const s of scenarios){
  const active=s.id===state.selected,row=el("tr",undefined,"scenario "+(active?"active":"")),b=el("button",s.title);b.type="button";b.dataset.scenario=s.id;b.setAttribute("aria-expanded",String(active));if(active)b.setAttribute("aria-controls","detail");
  b.addEventListener("click",()=>choose(s.id));const status=outcome(s);
  add(row,add(el("td"),b),add(el("td"),el("span",s.tenant,"tenant-code")),checkCell(s.records.find(r=>r.metric==="error-rate-5xx"),"Error gate"),checkCell(s.records.find(r=>r.metric==="latency-p95"),"Latency gate"),add(el("td"),el("span","Decision","mobile-label"),statusNode(status,status==="pass"?"Continue":status==="fail"?"Block":"Unverified")));
  list.append(row);
  if(active){const detail=el("tr",undefined,"row-detail"),cell=el("td");cell.colSpan=5;add(detail,add(cell,renderDetail(s)));list.append(detail);}
 }
 if(focused)list.querySelectorAll("button").forEach(b=>{if(b.dataset.scenario===focused)b.focus();});
}
function choose(id){state.selected=state.selected===id?null:id;render();}
function fail(message){
 $("scenario-list").replaceChildren();$("run-counts").textContent="Report unavailable";$("scenario-count").textContent="No verified evidence";
 $("ledger-error").replaceChildren(add(el("section",undefined,"error-box"),el("h2","Evidence unavailable"),el("p",message),el("p","No test result or rollout decision can be claimed without a validated report.")));
 $("report-link").classList.add("hide");
}
function renderLanding(r){
 const s=groups(r).find(g=>g.id==="tenant-b/no-data")||groups(r).find(g=>outcome(g)==="fail")||groups(r)[0],p=r.policies.find(p=>p.tenant===s.tenant);
 const title=add(el("div"),el("p","Recorded fixture · "+s.tenant,"label"),el("h3",s.title),el("p",explainScenario(s)));
 const rows=el("div",undefined,"mini-checks");
 for(const record of s.records){const m=p.metrics.find(m=>m.name===record.metric),status=outcome(record);add(rows,add(el("div"),el("span",metricName(m.name)),el("strong",status==="pass"?"Pass":status==="fail"?"Block":"Unverified",status),el("span",evidenceMissing(record)?"No valid sample":policyThreshold(m)+" threshold")));}
 const cta=link("demo/?tenant="+encodeURIComponent(s.tenant)+"&scenario="+encodeURIComponent(s.id),"Inspect evidence →");cta.className="secondary";
 $("landing-preview").replaceChildren(title,rows,cta);
}
async function load(){
 try{
  const response=await fetch($("landing-preview")?"./evidence/release-gates-v1.json":"../evidence/release-gates-v1.json",{credentials:"omit",cache:"no-cache"});
  if(!response.ok)throw Error("The static report could not be loaded.");
  state.report=validate(await response.json());
  if($("landing-preview")){renderLanding(state.report);return;}
  const scenarios=groups(state.report),counts={pass:0,fail:0,unknown:0};for(const s of scenarios)counts[outcome(s)]++;
  $("run-counts").replaceChildren(...[[scenarios.length,"Test cases"],[counts.pass,"Would continue"],[counts.fail,"Would block"],...(counts.unknown?[[counts.unknown,"Unverified"]]:[])].map(([n,label])=>add(el("div"),el("strong",n),el("span",label))));
  const filter=$("tenant-filter");
  const params=new URLSearchParams(location.search),requestedTenant=params.get("tenant"),requestedScenario=params.get("scenario");
  if(requestedTenant&&state.report.policies.some(p=>p.tenant===requestedTenant))state.tenant=requestedTenant;
  if(requestedScenario&&scenarios.some(s=>s.id===requestedScenario))state.selected=requestedScenario;
  for(const name of ["all",...state.report.policies.map(p=>p.tenant)]){const b=el("button",name==="all"?"All tenants":name);b.type="button";b.dataset.tenant=name;b.addEventListener("click",()=>{state.tenant=name;state.selected=null;render();});filter.append(b);}
  render();
  if(requestedScenario&&$("detail"))requestAnimationFrame(()=>$("detail").scrollIntoView({block:"start"}));
 }catch(error){if($("landing-preview")){$("landing-preview").replaceChildren(el("h3","Evidence unavailable"),el("p","No policy outcome can be claimed without a validated report."));return;}fail(error instanceof Error?error.message:"Could not validate evidence.");}
}
load();
