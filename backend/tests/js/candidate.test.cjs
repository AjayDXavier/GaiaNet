const test=require("node:test"),assert=require("node:assert/strict");
const fs=require("node:fs"),vm=require("node:vm"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../../gaianet/static/candidate.js"),"utf8");
const tick=()=>new Promise(resolve=>setImmediate(resolve));
function setup(hash="#candidate=Ursus+arctos"){
  const elements=new Map(),calls=[],pending=[],historyCalls=[];
  class Element{
    constructor(){this.value="";this.hidden=false;this.disabled=false;this.children=[];this.listeners={};this.textContent="";this.classList={toggle(){}}}
    addEventListener(name,cb){this.listeners[name]=cb}
    fire(name){return this.listeners[name]?.({preventDefault(){}})}
    append(...items){this.children.push(...items)}
    replaceChildren(...items){this.children=items}
    insertRow(){const row=new Element();this.append(row);return row}
    insertCell(){const cell=new Element();this.append(cell);return cell}
    requestSubmit(){this.submitted=true}
    scrollIntoView(){this.scrolled=true}
    focus(){}
  }
  const $=id=>{if(!elements.has(id))elements.set(id,new Element());return elements.get(id)};
  const location={hash,pathname:"/research/atlas",search:""};
  vm.runInNewContext(source,{document:{getElementById:$,createElement:()=>new Element()},location,
    history:{replaceState:(...args)=>historyCalls.push(args)},URLSearchParams,
    fetch:(url,options)=>{calls.push({url,options});return new Promise(resolve=>pending.push(resolve))}});
  return {$,calls,pending,historyCalls,respond:(body,status=200)=>pending.shift()({ok:status===200,status,json:async()=>body})};
}
test("candidate fragment handoff requires explicit authorized requests",async()=>{
  const t=setup(),{$}=t;
  assert.equal($("candidate-name").value,"Ursus arctos");
  assert.equal($("candidate-handoff").hidden,false);
  assert.equal(t.historyCalls[0][2],"/research/atlas#candidate-panel");
  assert.equal(t.calls.length,0);
  $("candidate-form").fire("submit");
  assert.match($("candidate-local-status").textContent,/operator token/);
  assert.equal(t.calls.length,0);
  $("token").value="fixture";$("token").fire("input");
  $("candidate-form").fire("submit");
  assert.equal(t.calls[0].url,"/v1/research/species-candidate?limit=25&offset=0");
  assert.deepEqual(JSON.parse(t.calls[0].options.body),{scientific_name:"Ursus arctos"});
  assert.equal(t.calls[0].options.headers.Authorization,"Bearer fixture");
  t.respond({matches:[],total_matching_jobs:0,next_offset:null});await tick();
  assert.match($("candidate-local-status").textContent,/No imported job/);
  assert.equal($("candidate-local-result").hidden,true);
  $("candidate-iucn").fire("click");
  assert.equal(t.calls[1].url,"/v1/reference/iucn/live-lookup");
  t.respond({scientific_name:"Ursus arctos",match_status:"not_found",assessment:null,release:"2026-1"});await tick();
  assert.equal($("candidate-iucn-category").textContent,"No matched category");
});
test("matching import opens all-taxa job, preserves evidence name, and clears stale replies",async()=>{
  const t=setup(),{$}=t;
  $("token").value="fixture";$("token").fire("input");
  $("candidate-form").fire("submit");
  t.respond({matches:[{gbif:{id:"job-1",query:{country:"IN",start_date:"2025-01-01",end_date:"2025-01-02"},doi:"10.test/fixture"},species:{records:12,reconciliation_status:"candidate"}}],total_matching_jobs:1,next_offset:null});await tick();
  assert.equal($("candidate-local-result").hidden,false);
  const button=$("candidate-rows").children[0].children[3].children[0];
  button.fire("click");
  assert.equal($("job").value,"job-1");
  assert.equal($("evidence-species").value,"Ursus arctos");
  assert.equal($("controls").submitted,true);
  assert.equal($("west").value,-180);
  $("candidate-iucn").fire("click");
  $("candidate-name").value="Pavo cristatus";$("candidate-name").fire("input");
  t.respond({match_status:"matched",assessment:{category_code:"LC"}});await tick();
  assert.equal($("candidate-iucn-result").hidden,true);
  assert.equal($("candidate-local-result").hidden,true);
});
test("invalid handoff cannot trigger fetch or prefill",()=>{
  const t=setup("#candidate=Ursus+arctos+extra");
  assert.equal(t.$("candidate-name").value,"");
  assert.equal(t.calls.length,0);
});
