/* Two-window, shared-cell research comparison. No credentials are stored. */
"use strict";
(() => {
  const $=id=>document.getElementById(id), token=$("token");
  const baseline=$("compare-baseline"), followup=$("compare-followup");
  const fmt=n=>n==null?"—":Number(n).toLocaleString(undefined,{maximumFractionDigits:2});
  const signed=n=>n==null?"—":(n>0?"+":"")+fmt(n);
  const LIMIT=500;
  let request=0,discoveryRequest=0,pending=false,discovering=false,jobOffset=null;
  let data=null,active=null,globe=null,globeFailed=false,selection=null;
  const status=(id,message,error=false)=>{$(id).textContent=message;$(id).classList.toggle("error",error)};
  function sync(){
    $("compare-run").disabled=pending;$("compare-demo").disabled=pending;
    $("compare-prev").disabled=pending||!data||data.analysis.offset===0;
    $("compare-next").disabled=pending||!data||data.analysis.next_offset===null;
    $("compare-discover").disabled=discovering;
    $("compare-discover-more").disabled=discovering;
    $("compare-discover-more").hidden=jobOffset===null;
  }
  function invalidate(){
    request++;pending=false;data=null;active=null;selection=null;
    $("compare-result").hidden=true;$("compare-rows").replaceChildren();
    if(globe&&!globeFailed){globe.setData([],"delta_records",true,0);globe.select(null);globe.draw()}
    status("compare-status","Select two imported windows, or try the fictional demo.");sync();
  }
  baseline.addEventListener("input",invalidate);followup.addEventListener("input",invalidate);
  token.addEventListener("input",()=>{
    discoveryRequest++;discovering=false;jobOffset=null;$("compare-choices").replaceChildren();
    status("compare-discover-status","Load job choices using the current operator token.");
    invalidate();
  });
  function readToken(statusId){
    const value=token.value.trim();
    if(!value){status(statusId,"Enter your operator token above.",true);token.focus();return null}
    return value;
  }
  async function read(url,bearer,body){
    const headers={Authorization:"Bearer "+bearer};let method="GET";
    if(body){headers["Content-Type"]="application/json";method="POST"}
    const res=await fetch(url,{method,headers,body:body?JSON.stringify(body):undefined,
      cache:"no-store",redirect:"error"});
    const payload=await res.json();
    if(!res.ok)throw Error(typeof payload.detail==="string"?payload.detail:"Request rejected (HTTP "+res.status+").");
    return payload;
  }
  async function discover(offset=0){
    if(discovering)return;
    const bearer=readToken("compare-discover-status");if(!bearer)return;
    if(offset===0){$("compare-choices").replaceChildren();jobOffset=null}
    const id=++discoveryRequest;discovering=true;sync();
    status("compare-discover-status","Reading local imported job choices…");
    try{
      const result=await read("/v1/research/workspace?limit=100&offset="+offset,bearer);
      if(id!==discoveryRequest)return;
      for(const job of result.jobs){
        const q=job.query??{},option=document.createElement("option");
        option.value=job.id;option.label=[q.country,q.start_date,q.end_date,fmt(job.imported)+" records"].filter(Boolean).join(" · ");
        $("compare-choices").append(option);
      }
      jobOffset=result.next_offset;
      const n=$("compare-choices").children.length;
      status("compare-discover-status",fmt(n)+" of "+fmt(result.total_imported_jobs)+" imported job choices loaded. "+
         (result.total_imported_jobs<2?"Two compatible imports are needed; try the synthetic demo.":"Start typing a job ID or date to select."));
    }catch(err){if(id===discoveryRequest)status("compare-discover-status",err.message||"Job discovery failed.",true)}
    finally{if(id===discoveryRequest){discovering=false;sync()}}
  }
  function select(f,center=false){
    selection=f;
    const p=f?.properties;
    $("compare-selected").textContent=f?
      "Cell "+f.id.replace(":","°, ")+"° · records "+fmt(p.baseline_records)+" → "+fmt(p.followup_records)+
      " ("+signed(p.delta_records)+") · reported names "+fmt(p.baseline_names)+" → "+fmt(p.followup_names)+
      " · dominant dataset share "+fmt(p.baseline_dataset_share*100)+"% → "+fmt(p.followup_dataset_share*100)+"%":
      "Select a cell on the globe or in the table to inspect it.";
    for(const row of $("compare-rows").children)row.classList.toggle("selected",row.dataset.cell===f?.id);
    if(globe&&!globeFailed){globe.select(f);if(f&&center)globe.centerCell(f);globe.draw()}
  }
  function failGlobe(){
    globeFailed=true;$("compare-globe-area").hidden=true;
    status("compare-globe-status","WebGL comparison unavailable. The comparison table and all metrics remain available.");
  }
  function draw(focus=false){
    if(!data||!data.features.length)return;
    const metric=$("compare-metric").value,max=data.analysis.max_abs_delta[metric];
    $("compare-legend-negative").textContent=max===0?"0":signed(-max);
    $("compare-legend-positive").textContent=max===0?"0":signed(max);
    if(globeFailed)return;
    try{
      if(!globe)globe=new GaiaGlobe.Renderer($("compare-globe"),f=>select(f),
        message=>{if(!globeFailed)status("compare-globe-status",message)},failGlobe);
      globe.setData(data.features,metric,true,max);globe.select(selection);
      if(focus)globe.reset(true);else globe.draw();
    }catch(err){failGlobe()}
  }
  function present(body){
    data=body;selection=null;
    const a=body.analysis,isDemo=body.mode==="synthetic_demo";
    $("compare-mode").textContent=isDemo?"SYNTHETIC DEMO · Fictional observations only":"LOCAL GBIF COMPARISON · Shared retained cells only";
    $("compare-mode").classList.toggle("synthetic",isDemo);
    const scope=(value,id)=>{
      const q=value.query??{};
      $("compare-"+id+"-window").textContent=[q.country,q.start_date+" → "+q.end_date,a.window_days+" days"].filter(Boolean).join(" · ");
      $("compare-"+id+"-doi").textContent=isDemo?"Fictional data · no DOI":(value.doi?"GBIF DOI "+value.doi:"GBIF DOI unavailable")+" · Job "+value.id;
    };
    scope(body.baseline,"a");scope(body.followup,"b");
    $("compare-cells").textContent=fmt(a.shared_cells);
    $("compare-a-records").textContent=fmt(a.shared_cells?a.baseline_shared_records:null);
    $("compare-b-records").textContent=fmt(a.shared_cells?a.followup_shared_records:null);
    $("compare-delta").textContent=signed(a.delta_shared_records);
    $("compare-result").hidden=false;
    $("compare-visual").hidden=!body.features.length;
    const rows=$("compare-rows");rows.replaceChildren();
    for(const f of body.features){
      const p=f.properties,tr=rows.insertRow();tr.dataset.cell=f.id;
      const button=document.createElement("button");button.type="button";button.textContent=f.id.replace(":","°, ")+"°";button.addEventListener("click",()=>select(f,true));
      tr.insertCell().append(button);
      for(const value of [fmt(p.baseline_records),fmt(p.followup_records),signed(p.delta_records),signed(p.delta_names),signed(p.delta_dataset_share_pp)])tr.insertCell().textContent=value;
    }
    $("compare-page").textContent=body.features.length?
      "Cells "+fmt(a.offset+1)+"–"+fmt(a.offset+body.features.length)+" of "+fmt(a.shared_cells)+" · ranked by absolute record difference":"No shared retained cells";
    if(body.features.length){
      $("compare-globe-area").hidden=globeFailed;draw(true);select(null);
    }
    status("compare-status",a.shared_cells?
      fmt(a.cells_with_more_records)+" shared cells have more records, "+fmt(a.cells_with_fewer_records)+" fewer, "+fmt(a.cells_with_same_records)+" unchanged.":
      "No cells met retention thresholds in both jobs. No change estimate can be made.");
  }
  async function run(mode,offset=0){
    if(pending)return;
    const bearer=readToken("compare-status");if(!bearer)return;
    const first=baseline.value.trim(), second=followup.value.trim();
    if(mode==="local"&&(!first||!second||first===second)){
      status("compare-status","Choose two different imported job IDs.",true);return;
    }
    if(!offset){data=null;selection=null;$("compare-result").hidden=true}
    const id=++request;pending=true;sync();
    status("compare-status",mode==="demo"?"Loading fictional comparison…":"Comparing shared retained cells locally…");
    try{
      const body=mode==="demo"?await read("/v1/research/compare/demo",bearer):
        await read("/v1/research/compare",bearer,{baseline_job_id:first,followup_job_id:second,limit:LIMIT,offset});
      if(id!==request)return;
      active=mode;present(body);
    }catch(err){if(id===request)status("compare-status",err.message||"Comparison failed.",true)}
    finally{if(id===request){pending=false;sync()}}
  }
  $("compare-form").addEventListener("submit",e=>{e.preventDefault();run("local")});
  $("compare-demo").addEventListener("click",()=>run("demo"));
  $("compare-discover").addEventListener("click",()=>discover());
  $("compare-discover-more").addEventListener("click",()=>{if(jobOffset!==null)discover(jobOffset)});
  $("compare-prev").addEventListener("click",()=>{if(data&&active==="local")run(active,Math.max(0,data.analysis.offset-LIMIT))});
  $("compare-next").addEventListener("click",()=>{if(data&&active==="local"&&data.analysis.next_offset!==null)run(active,data.analysis.next_offset)});
  $("compare-metric").addEventListener("change",()=>draw());
  $("compare-zoom-in").addEventListener("click",()=>globe?.zoomBy(1.25));
  $("compare-zoom-out").addEventListener("click",()=>globe?.zoomBy(.8));
  $("compare-focus").addEventListener("click",()=>globe?.reset(true));
  new ResizeObserver(()=>{if(data&&globe&&!globeFailed)globe.draw()}).observe($("compare-globe"));
  sync();
})();
