"use strict";
const $ = id => document.getElementById(id);
const fmt = n => Number(n).toLocaleString(undefined, {maximumFractionDigits: 2});
const percent = n => (n * 100).toFixed(1) + "%";
const canvas = $("map"), ctx = canvas.getContext("2d");
const metrics = {
  records: n => fmt(n),
  observed_species_names: n => fmt(n),
  records_per_1000_km2: n => fmt(n),
  dominant_dataset_share: n => percent(n)
};
let features = [], analysis = null, selected = null, boxes = [], current = null, busy = false;
let mode = "globe", globe = null, globeFailure = "", evidenceRequest = 0, coverageRequest = 0, coveragePending = false;
let workspaceRequest=0, workspacePending=false, workspaceNext=null;
let climateRequest=0, climatePending=false, riskRequest=0, riskPending=false, reportRequest=0, reportPending=false, reportText="";
function switchView(next) {
  mode = next === "globe" && globe && !globeFailure ? "globe" : "grid";
  const isGlobe = mode === "globe";
  $("view-globe").setAttribute("aria-pressed",String(isGlobe));
  $("view-grid").setAttribute("aria-pressed",String(!isGlobe));
  $("view-globe").disabled = !!globeFailure;
  $("globe-wrap").hidden = !isGlobe; $("map").hidden = isGlobe;
  $("relief-control").hidden = !isGlobe;
  $("globe-status").hidden = !isGlobe && !globeFailure;
  $("map-panel").classList.toggle("globe-mode",isGlobe);
  $("map-subtitle").textContent = isGlobe ?
    "1° cells · WGS84 coordinates · Natural Earth coastlines" :
    "1° cells · WGS84 coordinates · no basemap";
  draw();
}
function globeUnavailable(message) {
  globeFailure = message;
  $("globe-status").textContent = message;
  switchView("grid");
}
function drawGlobe() {
  if(!globe || globeFailure)return;
  const metric = $("metric").value;
  globe.setData(features,metric,$("relief").checked);
  globe.select(selected); globe.draw();
  $("legend-low").textContent = features.length ? metrics[metric](0) : "Low";
  $("legend-high").textContent = features.length ? metrics[metric](globe.max) : "High";
}

const queryJob = new URLSearchParams(location.search).get("job");
if (queryJob && /^[a-zA-Z0-9-]{1,64}$/.test(queryJob)) $("job").value = queryJob;

function status(message, error = false) {
  $("status").textContent = message;
  $("status").classList.toggle("error", error);
}
function setBusy(value) {
  busy = value;
  $("load").disabled = value;
  $("more").disabled = value || !analysis || analysis.next_offset === null;
  $("load").textContent = value ? "Loading…" : "Load grid";
  if(value)$("evidence-load").disabled=true;else if(analysis&&!$("evidence-load").dataset.pending)$("evidence-load").disabled=false;
  syncCoverageControls(); syncClimateControls(); syncRiskControls(); syncReportControls(); syncWorkspaceControls();
}
function clear() {
  features = []; analysis = null; selected = null; current = null;
  ["total","retained","cellcount","shown","doi","scope"].forEach(id => $(id).textContent = "—");
  resetEvidence(); resetCoverage(); resetClimate(); resetRisk(); resetReport(); renderTable(); selectCell(null); draw();
}
function color(t) {
  const stops = [[217,233,201],[139,191,128],[60,148,107],[21,89,67]];
  const pos = Math.max(0, Math.min(1, t)) * (stops.length - 1);
  const a = stops[Math.floor(pos)], b = stops[Math.min(Math.floor(pos)+1, stops.length-1)];
  return "rgb(" + a.map((v,i) => Math.round(v + (b[i]-v)*(pos%1))).join(",") + ")";
}
function draw() {
  if(mode === "globe"){drawGlobe();return;}
  const w = canvas.clientWidth, h = canvas.clientHeight;
  if (!w || !h) return;
  const dpr = Math.min(devicePixelRatio || 1, 2);
  canvas.width = Math.round(w*dpr); canvas.height = Math.round(h*dpr);
  ctx.setTransform(dpr,0,0,dpr,0,0); ctx.clearRect(0,0,w,h); boxes = [];
  if (!features.length) {
    ctx.fillStyle="#5b7067";ctx.font="14px system-ui";ctx.textAlign="center";
    ctx.fillText(analysis ? "No retained cells in this extent." : "Load an imported job to view its grid.", w/2,h/2);
    $("legend-low").textContent="Low";$("legend-high").textContent="High";return;
  }
  const b = analysis.bounds, wrap = b.west>b.east;
  const unwrap = x => wrap && x < b.west ? x+360 : x;
  const coords = features.map(f=>({f,x:unwrap(f.geometry.coordinates[0][0][0]),y:f.geometry.coordinates[0][0][1]}));
  let xmin=Math.min(...coords.map(c=>c.x)), xmax=Math.max(...coords.map(c=>c.x))+1;
  let ymin=Math.min(...coords.map(c=>c.y)), ymax=Math.max(...coords.map(c=>c.y))+1;
  const scale = Math.min((w-70)/(xmax-xmin+2),(h-60)/(ymax-ymin+2));
  const left=(w-(xmax-xmin)*scale)/2, top=(h-(ymax-ymin)*scale)/2;
  const px=x=>left+(x-xmin)*scale, py=y=>top+(ymax-y)*scale;
  const step = Math.max(1, Math.ceil(Math.max(xmax-xmin,ymax-ymin)/9));
  ctx.strokeStyle="#d8e1da";ctx.fillStyle="#5b7067";ctx.font="11px system-ui";ctx.lineWidth=1;
  const labelLon=x=>((x+180)%360+360)%360-180;
  ctx.textAlign="center";ctx.textBaseline="top";
  for(let x=Math.ceil(xmin/step)*step;x<=xmax;x+=step){
    ctx.beginPath();ctx.moveTo(px(x),py(ymax));ctx.lineTo(px(x),py(ymin));ctx.stroke();
    ctx.fillText(labelLon(x)+"°",px(x),py(ymin)+7);
  }
  ctx.textAlign="right";ctx.textBaseline="middle";
  for(let y=Math.ceil(ymin/step)*step;y<=ymax;y+=step){
    ctx.beginPath();ctx.moveTo(px(xmin),py(y));ctx.lineTo(px(xmax),py(y));ctx.stroke();
    ctx.fillText(y+"°",px(xmin)-6,py(y));
  }
  const metric=$("metric").value;
  const vals=coords.map(c=>c.f.properties[metric]);
  // Fraction uses a fixed 0..1 scale; counts use sqrt color scaling for visibility.
  const max=metric==="dominant_dataset_share"?1:Math.max(...vals,1);
  for(const c of coords){
    const value=c.f.properties[metric], t=metric==="dominant_dataset_share"?value:Math.sqrt(value/max);
    const box={x:px(c.x),y:py(c.y+1),size:scale,f:c.f};boxes.push(box);
    ctx.fillStyle=color(t);ctx.fillRect(box.x+.5,box.y+.5,Math.max(0,scale-1),Math.max(0,scale-1));
    // Highlight after all cells are drawn.
  }
  if(selected){const hit=boxes.find(b=>b.f.id===selected.id);if(hit){ctx.strokeStyle="#143a2d";ctx.lineWidth=2;ctx.strokeRect(hit.x,hit.y,hit.size,hit.size)}}
  $("legend-low").textContent=metrics[metric](0);$("legend-high").textContent=metrics[metric](max);
}
function selectCell(f,centerGlobe=false){
  if(selected?.id!==f?.id)resetClimate();
  selected=f; syncClimateControls();
  $("cellid").textContent=f ? "West " + f.id.split(":")[0] + "°, south " + f.id.split(":")[1] + "°" : "Select a visible grid cell.";
  const p=f?.properties;
  const fields={"cell-records":p&&fmt(p.records),"cell-names":p&&fmt(p.observed_species_names),
    "cell-sources":p&&fmt(p.source_datasets),"cell-share":p&&percent(p.dominant_dataset_share),
    "cell-area":p&&fmt(p.cell_area_km2)+" km²","cell-density":p&&fmt(p.records_per_1000_km2)};
  Object.entries(fields).forEach(([id,val])=>$(id).textContent=val??"—");
  document.querySelectorAll("#rows tr[data-cell]").forEach(tr=>tr.classList.toggle("selected",tr.dataset.cell===f?.id));
  if(f&&centerGlobe&&mode==="globe"&&globe)globe.centerCell(f);
  draw();
}
function renderTable(){
  const tbody=$("rows"); tbody.replaceChildren();
  if(!features.length){const tr=tbody.insertRow(),td=tr.insertCell();td.colSpan=5;td.textContent=analysis?"No retained cells in this extent.":"No grid loaded.";return}
  const fragment=document.createDocumentFragment();
  for(const f of features){
    const p=f.properties,tr=document.createElement("tr");tr.dataset.cell=f.id;
    const td=tr.insertCell(),btn=document.createElement("button");btn.type="button";btn.textContent=f.id.replace(":", "°, ")+"°";btn.addEventListener("click",()=>selectCell(f,true));td.append(btn);
    [fmt(p.records),fmt(p.observed_species_names),fmt(p.source_datasets),percent(p.dominant_dataset_share)].forEach(v=>{tr.insertCell().textContent=v});
    fragment.append(tr);
  }
  tbody.append(fragment);
}
async function loadPage(offset){
  if(busy || !current)return;
  setBusy(true);status("Reading aggregate grid…");
  try {
    const params=new URLSearchParams({...current.bounds,offset:String(offset),limit:"1000"});
    const response=await fetch("/v1/research/jobs/"+encodeURIComponent(current.job)+"/grid?"+params,
      {headers:{Authorization:"Bearer "+current.token},cache:"no-store",redirect:"error"});
    if(!response.ok){const e=await response.json().catch(()=>({}));throw new Error(typeof e.detail==="string"?e.detail:"Request rejected (HTTP "+response.status+"). Check job, token and extent.")}
    const data=await response.json();
    analysis=data.analysis;features.push(...data.features);
    $("total").textContent=fmt(analysis.job_imported_records);$("retained").textContent=fmt(analysis.retained_records);
    $("cellcount").textContent=fmt(analysis.retained_cells);$("shown").textContent=fmt(features.length);
    const doi=data.gbif.doi, q=data.gbif.query;
    $("doi").textContent=doi?"GBIF DOI "+doi:"GBIF DOI unavailable";
    $("scope").textContent=[q.country,q.start_date+" — "+q.end_date].join(" · ");
    renderTable();selectCell(selected&&features.find(f=>f.id===selected.id)||null);
    status("Showing "+fmt(features.length)+" of "+fmt(analysis.retained_cells)+" retained cells.");
  }catch(error){status(error.message||"Grid request failed.",true)}
  finally{setBusy(false)}
}
function syncWorkspaceControls(){
  $("discover-jobs").disabled=busy||workspacePending;
  $("more-jobs").disabled=busy||workspacePending||workspaceNext==null;
  $("job-picker").disabled=busy||workspacePending||$("job-picker").options.length<2;
}
function resetWorkspace(){
  workspaceRequest++;workspacePending=false;workspaceNext=null;
  $("job-picker").replaceChildren(new Option("Find imported jobs",""));
  $("readiness").hidden=true;$("workspace-status").textContent="Discover jobs with the current operator token.";
  $("workspace-status").classList.remove("error");syncWorkspaceControls();
}
async function discoverJobs(offset=0){
  if(workspacePending||busy)return;
  const token=$("token").value.trim();
  if(!token){$("workspace-status").textContent="Enter your operator token first.";$("workspace-status").classList.add("error");return;}
  if(offset===0)resetWorkspace();
  const req=++workspaceRequest;workspacePending=true;syncWorkspaceControls();
  $("workspace-status").textContent="Reading imported jobs…";$("workspace-status").classList.remove("error");
  try{
    const res=await fetch("/v1/research/workspace?limit=50&offset="+offset,{headers:{Authorization:"Bearer "+token},cache:"no-store",redirect:"error"});
    const body=await res.json();
    if(req!==workspaceRequest||token!==$("token").value.trim())return;
    if(!res.ok)throw Error(typeof body.detail==="string"?body.detail:"Workspace request failed.");
    const picker=$("job-picker");
    body.jobs.forEach(j=>{
      const q=j.query;picker.append(new Option(q.country+" · "+q.start_date+" – "+q.end_date+" · "+fmt(j.imported)+" records · "+j.id.slice(0,8),j.id));
    });
    if(Array.from(picker.options).some(o=>o.value===$("job").value))picker.value=$("job").value;
    workspaceNext=body.next_offset;
    const c=body.capabilities;
    $("ready-weather").textContent=c.climate_live_enabled?"Enabled":"Disabled";
    $("ready-iucn").textContent=c.reference_live_enabled&&c.iucn_token_configured?"Configured":"Not configured";
    $("ready-iucn-local").textContent=fmt(c.iucn_local_snapshots);
    $("ready-pp-local").textContent=fmt(c.protected_planet_local_snapshots);
    $("readiness").hidden=false;
    $("workspace-status").textContent=body.total_imported_jobs?fmt(picker.options.length-1)+" of "+fmt(body.total_imported_jobs)+" imported jobs. Select a job, then Load grid. Source settings are configuration only, not verified access or permission.":"No imported jobs found. Complete GBIF ingestion first.";
  }catch(err){if(req===workspaceRequest){$("workspace-status").textContent=err.message||"Could not discover jobs.";$("workspace-status").classList.add("error")}}
  finally{if(req===workspaceRequest){workspacePending=false;syncWorkspaceControls()}}
}
$("discover-jobs").addEventListener("click",()=>discoverJobs());
$("more-jobs").addEventListener("click",()=>{if(workspaceNext!=null)discoverJobs(workspaceNext)});
$("job-picker").addEventListener("change",()=>{if($("job-picker").value)$("job").value=$("job-picker").value;});
$("token").addEventListener("input",resetWorkspace);
$("clear-session").addEventListener("click",()=>{ $("token").value=""; location.replace("/research/atlas"); });
$("controls").addEventListener("submit",e=>{
  e.preventDefault();if(busy)return;
  const job=$("job").value.trim(),token=$("token").value.trim();
  if(!job||!token){status("Enter the imported job ID and operator token.",true);return}
  const bounds=Object.fromEntries(["west","south","east","north"].map(n=>[n,$(n).value]));
  clear();current={job,token,bounds};loadPage(0);
});
$("more").addEventListener("click",()=>{if(analysis?.next_offset!=null)loadPage(analysis.next_offset)});
$("metric").addEventListener("change",draw);
canvas.addEventListener("click",e=>{const r=canvas.getBoundingClientRect(),x=e.clientX-r.left,y=e.clientY-r.top;const hit=boxes.find(b=>x>=b.x&&x<b.x+b.size&&y>=b.y&&y<b.y+b.size);if(hit)selectCell(hit.f)});
function evidenceStatus(message,error=false){
  $("evidence-status").textContent=message;$("evidence-status").classList.toggle("error",error);
}
function resetEvidence(){
  evidenceRequest++;$("evidence-load").disabled=true;delete $("evidence-load").dataset.pending;
  $("evidence-result").hidden=true;
  evidenceStatus("Load a grid first. This action makes a live IUCN request; results are not stored by GaiaNet.");
}
$("evidence-form").addEventListener("submit",async e=>{
  e.preventDefault();if(!current||!analysis||busy||$("evidence-load").dataset.pending)return;
  const name=$("evidence-species").value.trim();if(!name)return;
  const request=++evidenceRequest,job=current;
  $("evidence-load").dataset.pending="1";$("evidence-load").disabled=true;$("evidence-result").hidden=true;
  evidenceStatus("Requesting one live assessment…");
  try{
    const response=await fetch("/v1/research/jobs/"+encodeURIComponent(job.job)+"/iucn-evidence",{
      method:"POST",headers:{Authorization:"Bearer "+job.token,"Content-Type":"application/json"},
      body:JSON.stringify({scientific_name:name}),cache:"no-store",redirect:"error"});
    const payload=await response.json();
    if(request!==evidenceRequest||job!==current)return;
    if(!response.ok)throw Error(typeof payload.detail==="string"?payload.detail:"Assessment request rejected (HTTP "+response.status+").");
    const a=payload.iucn?.assessment;
    $("evidence-name").textContent=payload.species?.scientific_name??"—";
    $("evidence-category").textContent=a?.category_code??"No matched category";
    $("evidence-records").textContent=fmt(payload.species?.records??0);
    $("evidence-release").textContent=(a?.year_published??"—")+" / "+(payload.iucn?.release??"—");
    $("evidence-crosswalk").textContent=payload.crosswalk_status??"—";
    $("evidence-result").hidden=false;
    evidenceStatus("Source: "+(payload.iucn?.citation??"IUCN Red List")+". Returned on demand; no category inferred for a missing or ambiguous match.");
  }catch(err){if(request===evidenceRequest)evidenceStatus(err.message||"Assessment request failed.",true);}
  finally{if(request===evidenceRequest){delete $("evidence-load").dataset.pending;$("evidence-load").disabled=busy||!analysis;}}
});
function coverageStatus(message,error=false){
  $("coverage-status").textContent=message;$("coverage-status").classList.toggle("error",error);
}
function syncCoverageControls(){
  const allowed=!!current&&!!analysis&&!busy&&!coveragePending;
  $("coverage-refresh").disabled=!allowed;$("coverage-demo").disabled=!allowed;
  $("coverage-batch").disabled=!allowed||$("coverage-batch").options.length<2;
  $("coverage-run").disabled=!allowed||!$("coverage-batch").value;
}
function resetCoverage(){
  coverageRequest++;coveragePending=false;
  const select=$("coverage-batch");select.replaceChildren(new Option("No snapshot selected",""));
  $("coverage-result").hidden=true;syncCoverageControls();
  coverageStatus("Load an imported job first. Real screening requires a permitted local polygon snapshot.");
}
$("coverage-batch").addEventListener("change",syncCoverageControls);
$("coverage-refresh").addEventListener("click",async()=>{
  if(!current||!analysis||coveragePending||busy)return;
  const request=++coverageRequest,job=current;
  coveragePending=true;syncCoverageControls();coverageStatus("Checking authorized local snapshots…");$("coverage-result").hidden=true;
  try{
    const response=await fetch("/v1/reference/batches",{headers:{Authorization:"Bearer "+job.token},cache:"no-store",redirect:"error"});
    const payload=await response.json();if(request!==coverageRequest||job!==current)return;
    if(!response.ok)throw Error(typeof payload.detail==="string"?payload.detail:"Could not list local snapshots.");
    const snapshots=payload.filter(b=>b.provider==="protected-planet");
    const select=$("coverage-batch");select.replaceChildren(new Option("Choose a local snapshot",""));
    snapshots.forEach(b=>select.append(new Option(b.release+" · "+b.citation+" ("+b.id.slice(0,8)+")",b.id)));
    coverageStatus(snapshots.length?fmt(snapshots.length)+" local snapshot(s). Choose one whose permitted use and geographic scope you have verified.":"No imported Protected Planet snapshot yet. The separate synthetic demo is available.");
  }catch(err){if(request===coverageRequest)coverageStatus(err.message||"Snapshot check failed.",true);}
  finally{if(request===coverageRequest){coveragePending=false;syncCoverageControls();}}
});
async function runCoverage(demo){
  if(!current||!analysis||coveragePending||busy)return;
  const batch=$("coverage-batch").value;
  if(!demo&&!batch)return;
  const request=++coverageRequest,job=current;
  coveragePending=true;syncCoverageControls();$("coverage-result").hidden=true;
  coverageStatus(demo?"Running isolated synthetic demo…":"Screening the entire imported job against the selected local polygon snapshot…");
  try{
    const url=demo?"/v1/research/conservation/demo":"/v1/research/jobs/"+encodeURIComponent(job.job)+"/conservation-coverage";
    const options={headers:{Authorization:"Bearer "+job.token},cache:"no-store",redirect:"error"};
    if(!demo){options.method="POST";options.headers["Content-Type"]="application/json";options.body=JSON.stringify({batch_id:batch});}
    const response=await fetch(url,options),body=await response.json();
    if(request!==coverageRequest||job!==current)return;
    if(!response.ok)throw Error(typeof body.detail==="string"?body.detail:"Screening request failed (HTTP "+response.status+").");
    if(body.mode!==(demo?"synthetic_demo":"authorized_snapshot"))throw Error("Unexpected analysis mode.");
    const a=body.analysis;
    $("coverage-mode").textContent=demo?"SYNTHETIC DEMO — artificial records and polygons only. Not your GBIF job.":"Authorized snapshot analysis — "+body.country_iso3;
    $("coverage-mode").classList.toggle("demo",demo);
    const fields={"coverage-evaluated":a.evaluated_records,"coverage-matched":a.matched_any,"coverage-skipped":a.not_evaluated,
      "coverage-pa":a.pa_match_only,"coverage-oecm":a.oecm_match_only,"coverage-both":a.both_match,"coverage-unknown":a.no_match_in_usable_snapshot};
    Object.entries(fields).forEach(([id,n])=>$(id).textContent=fmt(n));
    $("coverage-share").textContent=a.matched_share_of_evaluated==null?"—":percent(a.matched_share_of_evaluated);
    $("coverage-source").textContent=demo?"Synthetic fixtures; no dataset or source API was accessed.":"Reference: "+body.reference.citation+" · release "+body.reference.release+" · GBIF DOI "+body.gbif.doi;
    $("coverage-quality").textContent=demo?"Both site types are represented in this artificial example.":Object.entries(body.geometry_quality).map(([t,q])=>
      t+": "+fmt(q.usable_polygons)+" usable polygons of "+fmt(q.parcels)+" parcels; "+fmt(q.excluded_status)+" excluded status, "+fmt(q.point_only)+" point-only, "+fmt(q.missing_geometry)+" missing boundary, "+fmt(q.invalid_topology)+" invalid topology, "+fmt(q.unsupported_extent)+" unsupported extent").join(" · ");
    $("coverage-result").hidden=false;
    coverageStatus(demo?"Synthetic screening finished; no real data matched.":"Screening finished. Results describe this snapshot only; nothing was stored.");
  }catch(err){if(request===coverageRequest)coverageStatus(err.message||"Screening failed.",true);}
  finally{if(request===coverageRequest){coveragePending=false;syncCoverageControls();}}
}
function syncClimateControls(){
  $("climate-run").disabled=!current||!analysis||!selected||busy||climatePending;
}
function resetClimate(){
  climateRequest++;climatePending=false;$("climate-result").hidden=true;
  $("climate-status").textContent="Select a retained cell. The live request sends only its center and job dates to NASA POWER.";
  $("climate-status").classList.remove("error");
}
$("climate-run").addEventListener("click",async()=>{
  if(!current||!analysis||!selected||busy||climatePending)return;
  const request=++climateRequest,job=current,cell=selected.id;
  const [west,south]=cell.split(":").map(Number);
  climatePending=true;syncClimateControls();$("climate-result").hidden=true;
  $("climate-status").textContent="Requesting daily weather from NASA POWER…";
  $("climate-status").classList.remove("error");
  try{
    const response=await fetch("/v1/research/jobs/"+encodeURIComponent(job.job)+"/climate-context",{
      method:"POST",headers:{Authorization:"Bearer "+job.token,"Content-Type":"application/json"},
      body:JSON.stringify({west,south}),cache:"no-store",redirect:"error"});
    const body=await response.json();
    if(request!==climateRequest||job!==current||cell!==selected?.id)return;
    if(!response.ok)throw Error(typeof body.detail==="string"?body.detail:"Climate request failed.");
    const a=body.summary, show=(v,u)=>v==null?"Unavailable":fmt(v)+u;
    $("climate-temp").textContent=show(a.T2M.mean_on_available_days," °C");
    $("climate-humidity").textContent=show(a.RH2M.mean_on_available_days,"%");
    $("climate-rain").textContent=show(a.PRECTOTCORR.total_mm_complete_period," mm");
    $("climate-source").textContent="NASA POWER · "+body.period.start+" – "+body.period.end+" (UTC) · center "+body.cell.center.join(", ")+" · retrieved "+body.source.retrieved_at;
    const rows=$("climate-rows");rows.replaceChildren();
    for(const r of body.series){const tr=rows.insertRow();[r.date,...["T2M","RH2M","PRECTOTCORR"].map(k=>r[k]==null?"Missing":fmt(r[k]))].forEach(v=>tr.insertCell().textContent=v)}
    $("climate-status").textContent=Object.entries(a).map(([k,v])=>k+": "+v.valid_days+" valid / "+(v.valid_days+v.missing_days)+" days").join(" · ");
    $("climate-result").hidden=false;
  }catch(err){if(request===climateRequest){$("climate-status").textContent=err.message||"Climate request failed.";$("climate-status").classList.add("error")}}
  finally{if(request===climateRequest){climatePending=false;syncClimateControls()}}
});
function syncRiskControls(){
  const allowed=!!current&&!!analysis&&!busy&&!riskPending;
  $("quality-run").disabled=!allowed;$("risk-refresh").disabled=!allowed;
  $("risk-batch").disabled=!allowed||$("risk-batch").options.length<2;
  $("risk-run").disabled=!allowed||!$("risk-batch").value;
}
function resetRisk(){
  riskRequest++;riskPending=false;
  $("risk-batch").replaceChildren(new Option("No snapshot selected",""));
  $("risk-result").hidden=true;$("quality-result").hidden=true;
  $("quality-status").textContent="Load a job to review its evidence readiness.";
  $("risk-status").textContent="Requires permitted local IUCN data. There are no bulk live lookups.";
  ["quality-status","risk-status"].forEach(id=>$(id).classList.remove("error"));
  syncRiskControls();
}
async function requestRisk(action){
  if(!current||!analysis||busy||riskPending)return;
  const req=++riskRequest,job=current,batch=$("risk-batch").value;
  if(action==="screen"&&!batch)return;
  const statusId=action==="quality"?"quality-status":"risk-status";
  riskPending=true;syncRiskControls();$(statusId).textContent="Reading local evidence…";$(statusId).classList.remove("error");
  if(action==="quality")$("quality-result").hidden=true;else $("risk-result").hidden=true;
  try{
    const root="/v1/research/jobs/"+encodeURIComponent(job.job);
    const url=action==="quality"?root+"/quality":action==="list"?"/v1/reference/batches":root+"/red-list-screen";
    const opt={headers:{Authorization:"Bearer "+job.token},cache:"no-store",redirect:"error"};
    if(action==="screen"){opt.method="POST";opt.headers["Content-Type"]="application/json";opt.body=JSON.stringify({batch_id:batch})}
    const res=await fetch(url,opt),data=await res.json();
    if(req!==riskRequest||job!==current)return;
    if(!res.ok)throw Error(typeof data.detail==="string"?data.detail:"Evidence request failed.");
    if(action==="quality"){
      $("quality-names").textContent=fmt(data.distinct_reported_names);
      $("quality-candidates").textContent=fmt(data.names_by_reconciliation.candidate);
      $("quality-unnamed").textContent=fmt(data.records_without_reported_name);
      $("quality-share").textContent=data.dominant_dataset_share==null?"—":percent(data.dominant_dataset_share);
      $("quality-detail").textContent=Object.entries(data.names_by_reconciliation).map(([state,n])=>state.replaceAll("_"," ")+": "+fmt(n)).join(" · ")+" · "+fmt(data.contributing_datasets)+" contributing datasets · "+fmt(data.records_without_reported_key)+" records without reported key";
      $("quality-result").hidden=false;$(statusId).textContent="Job-wide data quality. Reporting concentration is not measured sampling effort.";
    }else if(action==="list"){
      const list=data.filter(b=>b.provider==="iucn");
      $("risk-batch").replaceChildren(new Option("Choose an authorized snapshot",""));
      list.forEach(b=>$("risk-batch").append(new Option(b.release+" · "+b.citation+" ("+b.id.slice(0,8)+")",b.id)));
      $(statusId).textContent=list.length?fmt(list.length)+" local IUCN snapshot(s). Verify permission and scope before use.":"No local IUCN snapshot imported. Individual live lookup remains available above.";
    }else{
      const c=data.counts;
      $("risk-matched").textContent=fmt(c.matched_names);$("risk-threatened").textContent=fmt(c.threatened_candidate_names);
      $("risk-unknown").textContent=fmt(c.unmatched_names+c.ambiguous_names);$("risk-ineligible").textContent=fmt(c.ineligible_names);
      const rows=$("risk-rows");rows.replaceChildren();
      for(const k of ["EX","EW","CR","EN","VU","NT","LC","DD","NE"]){const tr=rows.insertRow();[k,fmt(data.names_by_global_category[k]),fmt(data.records_by_global_category[k])].forEach(v=>tr.insertCell().textContent=v)}
      $("risk-source").textContent="Reference: "+data.reference.citation+" · release "+data.reference.release+" · "+fmt(c.unmatched_names)+" unmatched, "+fmt(c.ambiguous_names)+" ambiguous names · "+fmt(c.records_without_reported_name)+" records without a name.";
      $("risk-result").hidden=false;$(statusId).textContent="Local snapshot screening, not a local threat estimate. No derived result stored.";
    }
  }catch(err){if(req===riskRequest){$(statusId).textContent=err.message||"Evidence request failed.";$(statusId).classList.add("error")}}
  finally{if(req===riskRequest){riskPending=false;syncRiskControls()}}
}
$("quality-run").addEventListener("click",()=>requestRisk("quality"));
$("risk-refresh").addEventListener("click",()=>requestRisk("list"));
$("risk-run").addEventListener("click",()=>requestRisk("screen"));
$("risk-batch").addEventListener("change",()=>{$("risk-result").hidden=true;syncRiskControls()});
function syncReportControls(){
  const allowed=!!current&&!!analysis&&!busy&&!reportPending;
  $("report-preview").disabled=!allowed;
  $("report-md").disabled=!allowed||!reportText;
  $("report-json").disabled=!allowed||!reportText;
}
function resetReport(){
  reportRequest++;reportPending=false;reportText="";$("report-result").hidden=true;$("report-text").textContent="";
  $("report-status").textContent="Load an imported job. Downloadable reports exclude external reference and weather results.";
  $("report-status").classList.remove("error");syncReportControls();
}
function downloadReportFile(data,type,name){
  const url=URL.createObjectURL(new Blob([data],{type}));
  const a=document.createElement("a");a.href=url;a.download=name;document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}
async function reportAction(format){
  if(!current||!analysis||busy||reportPending)return;
  const req=++reportRequest,job=current;reportPending=true;syncReportControls();
  $("report-status").textContent="Generating job-wide report…";$("report-status").classList.remove("error");
  try{
    const res=await fetch("/v1/research/jobs/"+encodeURIComponent(job.job)+"/report?format="+format,
      {headers:{Authorization:"Bearer "+job.token},cache:"no-store",redirect:"error"});
    if(req!==reportRequest||job!==current)return;
    if(!res.ok){const err=await res.json().catch(()=>({}));throw Error(typeof err.detail==="string"?err.detail:"Report request failed.")}
    const body=await res.text();
    if(req!==reportRequest||job!==current)return;
    if(format==="markdown"){reportText=body;$("report-text").textContent=body;$("report-result").hidden=false;}
    else{downloadReportFile(JSON.stringify(JSON.parse(body),null,2),"application/json","gaianet-research-report.json")}
    $("report-status").textContent="GBIF-only report · internal use · review citation and data-use conditions before sharing.";
  }catch(err){if(req===reportRequest){$("report-status").textContent=err.message||"Report request failed.";$("report-status").classList.add("error")}}
  finally{if(req===reportRequest){reportPending=false;syncReportControls()}}
}
$("report-preview").addEventListener("click",()=>reportAction("markdown"));
$("report-md").addEventListener("click",()=>{if(reportText&&!reportPending)downloadReportFile(reportText,"text/markdown;charset=utf-8","gaianet-research-report.md")});
$("report-json").addEventListener("click",()=>reportAction("json"));
$("coverage-run").addEventListener("click",()=>runCoverage(false));
$("coverage-demo").addEventListener("click",()=>runCoverage(true));
$("view-globe").addEventListener("click",()=>switchView("globe"));
$("view-grid").addEventListener("click",()=>switchView("grid"));
$("relief").addEventListener("change",draw);
$("zoom-in").addEventListener("click",()=>globe?.zoomBy(1.25));
$("zoom-out").addEventListener("click",()=>globe?.zoomBy(.8));
$("focus-data").addEventListener("click",()=>globe?.reset(true));
$("reset-globe").addEventListener("click",()=>globe?.reset(false));
const resize = new ResizeObserver(draw);
resize.observe(canvas);resize.observe($("globe"));
try {
  globe = new GaiaGlobe.Renderer($("globe"),f=>selectCell(f),
    message=>{if(!globeFailure)$("globe-status").textContent=message;},globeUnavailable);
  switchView("globe");
} catch(error) {
  globeUnavailable("WebGL unavailable. The 2D grid is still fully operational.");
}

