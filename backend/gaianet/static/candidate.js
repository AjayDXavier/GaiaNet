/* Explicit image-candidate handoff. No location/credential/photo in the handoff. */
"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const name = $("candidate-name"), token = $("token");
  const fmt = n => Number(n).toLocaleString();
  const canonical = value => {
    const words = value.trim().split(/\s+/);
    if (words.length !== 2 || !words.every(w => /^[A-Za-z][A-Za-z-]{0,79}$/.test(w))) return null;
    const result=words[0][0].toUpperCase()+words[0].slice(1).toLowerCase()+" "+words[1].toLowerCase();
    return result.length<=160 ? result : null;
  };
  const handoff = new URLSearchParams(location.hash.slice(1)).get("candidate");
  if (handoff !== null) {
    const candidate = canonical(handoff);
    if (candidate) {
      name.value = candidate;
      $("candidate-handoff").hidden = false;
    }
    // Remove candidate text from the current URL after consuming it.
    history.replaceState(null, "", location.pathname+location.search+"#candidate-panel");
  }
  let localRequest=0, iucnRequest=0, nextOffset=null, visibleJobs=0;
  let localPending=false, iucnPending=false;
  const setStatus = (id, message, error=false) => {
    $(id).textContent=message;$(id).classList.toggle("error",error);
  };
  function sync(){
    $("candidate-search").disabled=localPending;
    $("candidate-iucn").disabled=iucnPending;
    $("candidate-more").disabled=localPending;
    $("candidate-more").hidden=nextOffset===null;
  }
  function reset(){
    localRequest++;iucnRequest++;nextOffset=null;visibleJobs=0;
    localPending=false;iucnPending=false;
    $("candidate-rows").replaceChildren();
    $("candidate-local-result").hidden=true;
    $("candidate-iucn-result").hidden=true;
    setStatus("candidate-local-status","Search local imported jobs by exact reported name. No new download is requested.");
    setStatus("candidate-iucn-status","Optional live lookup of the global assessment. No imported job is required.");
    sync();
  }
  name.addEventListener("input",()=>{$("candidate-handoff").hidden=true;reset()});
  token.addEventListener("input",reset);
  function requestInputs(statusId){
    const scientific_name=canonical(name.value), bearer=token.value.trim();
    if(!scientific_name){setStatus(statusId,"Enter a canonical scientific binomial, without author or subspecies.",true);return null}
    if(!bearer){setStatus(statusId,"Enter the local operator token above.",true);token.focus();return null}
    return {scientific_name,bearer};
  }
  async function post(url, inputs){
    const response=await fetch(url,{method:"POST",headers:{
      Authorization:"Bearer "+inputs.bearer,"Content-Type":"application/json"},
      body:JSON.stringify({scientific_name:inputs.scientific_name}),cache:"no-store",redirect:"error"});
    const payload=await response.json();
    if(!response.ok)throw Error(typeof payload.detail==="string"?payload.detail:"Request rejected (HTTP "+response.status+").");
    return payload;
  }
  function appendMatch(match, scientificName){
    const job=match.gbif, species=match.species;
    const tr=$("candidate-rows").insertRow(), scope=tr.insertCell();
    const title=document.createElement("strong"), cite=document.createElement("div");
    const q=job.query??{};
    title.textContent=[q.country, q.start_date&&q.end_date?q.start_date+" – "+q.end_date:null].filter(Boolean).join(" · ") || "Imported job";
    cite.className="subtle";cite.textContent=job.doi ? "DOI "+job.doi : "Job "+job.id;
    scope.append(title,cite);
    tr.insertCell().textContent=fmt(species.records);
    tr.insertCell().textContent=species.reconciliation_status.replaceAll("_"," ");
    const button=document.createElement("button");button.type="button";
    button.className="secondary-button";button.textContent="Open job atlas";
    button.addEventListener("click",()=>{
      if($("load").disabled){setStatus("candidate-local-status","Wait for the active grid request to finish.",true);return}
      $("job").value=job.id;
      // The job layer remains all-taxa; reset the old extent to show the whole job.
      for(const [id,val] of Object.entries({west:-180,south:-90,east:180,north:90}))$(id).value=val;
      $("evidence-species").value=scientificName;
      $("controls").requestSubmit();
      $("map-panel").scrollIntoView({block:"start"});
    });
    tr.insertCell().append(button);
  }
  async function search(offset=0){
    if(localPending)return;
    const inputs=requestInputs("candidate-local-status");if(!inputs)return;
    if(offset===0){
      $("candidate-rows").replaceChildren();$("candidate-local-result").hidden=true;
      visibleJobs=0;nextOffset=null;
    }
    const req=++localRequest;localPending=true;sync();
    setStatus("candidate-local-status","Searching imported jobs locally…");
    try{
      const body=await post("/v1/research/species-candidate?limit=25&offset="+offset,inputs);
      if(req!==localRequest)return;
      for(const match of body.matches)appendMatch(match,inputs.scientific_name);
      visibleJobs+=body.matches.length;nextOffset=body.next_offset;
      $("candidate-local-result").hidden=visibleJobs===0;
      setStatus("candidate-local-status",body.total_matching_jobs?
        fmt(visibleJobs)+" of "+fmt(body.total_matching_jobs)+" matching imports. Open a job to view its all-taxa grid.":
        "No imported job contains this exact reported name. This is not evidence of absence; the global assessment can still be requested.");
    }catch(err){if(req===localRequest)setStatus("candidate-local-status",err.message||"Local search failed.",true)}
    finally{if(req===localRequest){localPending=false;sync()}}
  }
  async function lookup(){
    if(iucnPending)return;
    const inputs=requestInputs("candidate-iucn-status");if(!inputs)return;
    const req=++iucnRequest;iucnPending=true;sync();
    $("candidate-iucn-result").hidden=true;
    setStatus("candidate-iucn-status","Requesting one live global assessment…");
    try{
      const data=await post("/v1/reference/iucn/live-lookup",inputs);
      if(req!==iucnRequest)return;
      const assessment=data.match_status==="matched"?data.assessment:null;
      $("candidate-iucn-name").textContent=data.scientific_name??inputs.scientific_name;
      $("candidate-iucn-category").textContent=assessment?.category_code??"No matched category";
      $("candidate-iucn-release").textContent=(assessment?.year_published??"—")+" / "+(data.release??"—");
      $("candidate-iucn-match").textContent=data.match_status??"Not reported";
      $("candidate-iucn-source").textContent=[data.citation,data.retrieved_at?"Retrieved "+data.retrieved_at:null].filter(Boolean).join(" · ");
      $("candidate-iucn-result").hidden=false;
      setStatus("candidate-iucn-status","Global assessment only. No category inferred for missing or ambiguous matches; no reference data stored.");
    }catch(err){if(req===iucnRequest)setStatus("candidate-iucn-status",err.message||"Lookup failed.",true)}
    finally{if(req===iucnRequest){iucnPending=false;sync()}}
  }
  $("candidate-form").addEventListener("submit",e=>{e.preventDefault();search()});
  $("candidate-more").addEventListener("click",()=>{if(nextOffset!==null)search(nextOffset)});
  $("candidate-iucn").addEventListener("click",lookup);
  sync();
})();
