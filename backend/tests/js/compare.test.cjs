const test=require("node:test"),assert=require("node:assert/strict"),vm=require("node:vm"),fs=require("node:fs"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../../gaianet/static/compare.js"),"utf8");
const tick=()=>new Promise(resolve=>setImmediate(resolve));
function setup(fail=false){
  const nodes=new Map(),calls=[],pend=[],globeCalls=[];
  class E{
    constructor(){this.value="";this.label="";this.hidden=false;this.disabled=false;this.children=[];this.listeners={};this.dataset={};this.textContent="";this.classList={toggle(){}}}
    addEventListener(k,cb){this.listeners[k]=cb}
    fire(k){return this.listeners[k]?.({preventDefault(){}})}
    replaceChildren(...items){this.children=items}
    append(...items){this.children.push(...items)}
    insertRow(){const e=new E();this.append(e);return e}
    insertCell(){const e=new E();this.append(e);return e}
    focus(){}
  }
  class Renderer{
    constructor(){if(fail)throw Error("no webgl")}
    setData(...args){globeCalls.push(args)}
    select(){} reset(){} draw(){} centerCell(){} zoomBy(){}
  }
  const $=id=>{if(!nodes.has(id))nodes.set(id,new E());return nodes.get(id)};
  $("compare-metric").value="delta_records";
  vm.runInNewContext(source,{document:{getElementById:$,createElement:()=>new E()},
    GaiaGlobe:{Renderer},ResizeObserver:class{observe(){}},
    fetch:(url,options)=>{calls.push({url,options});return new Promise(resolve=>pend.push(resolve))}});
  return {$,calls,globeCalls,respond:(body,status=200)=>pend.shift()({ok:status===200,status,json:async()=>body})};
}
function fixture(offset=0,next=null,mode="local_import_comparison"){
  const p={baseline_records:12,followup_records:18,delta_records:6,baseline_names:3,followup_names:4,delta_names:1,
    baseline_dataset_share:.75,followup_dataset_share:.8,delta_dataset_share_pp:5};
  return{mode,baseline:{id:"a",doi:"test/a",query:{country:"IN",start_date:"2025-01-01",end_date:"2025-01-02"}},
    followup:{id:"b",doi:"test/b",query:{country:"IN",start_date:"2025-01-03",end_date:"2025-01-04"}},
    analysis:{window_days:2,shared_cells:501,baseline_shared_records:6000,followup_shared_records:7000,delta_shared_records:1000,
      cells_with_more_records:1,cells_with_fewer_records:0,cells_with_same_records:500,
      max_abs_delta:{delta_records:80,delta_names:4,delta_dataset_share_pp:20},offset,next_offset:next},
    features:[{id:"78:17",properties:p}]};
}
test("comparison requires explicit authorization, sends only job IDs and paging, uses global scale",async()=>{
  const t=setup(),{$}=t;
  assert.equal(t.calls.length,0);
  $("compare-demo").fire("click");assert.match($("compare-status").textContent,/operator token/);
  $("token").value="fixture";$("token").fire("input");
  $("compare-baseline").value="a";$("compare-followup").value="b";
  $("compare-form").fire("submit");
  assert.equal(t.calls[0].url,"/v1/research/compare");
  assert.deepEqual(JSON.parse(t.calls[0].options.body),{baseline_job_id:"a",followup_job_id:"b",limit:500,offset:0});
  assert.equal(t.calls[0].options.headers.Authorization,"Bearer fixture");
  t.respond(fixture(0,500));await tick();
  assert.equal($("compare-result").hidden,false);
  assert.equal($("compare-delta").textContent,"+1,000");
  assert.equal(t.globeCalls.at(-1)[3],80);
  $("compare-next").fire("click");assert.equal(JSON.parse(t.calls[1].options.body).offset,500);
  t.respond(fixture(500));await tick();
  assert.equal($("compare-next").disabled,true);
  assert.equal(t.globeCalls.at(-1)[3],80);
});
test("synthetic demo is clearly labeled, works without WebGL, cleared on token change",async()=>{
  const t=setup(true),{$}=t;
  $("token").value="fixture";$("token").fire("input");$("compare-demo").fire("click");
  assert.equal(t.calls[0].url,"/v1/research/compare/demo");
  assert.equal(t.calls[0].options.method,"GET");
  t.respond(fixture(0,null,"synthetic_demo"));await tick();
  assert.match($("compare-mode").textContent,/SYNTHETIC DEMO/);
  assert.equal($("compare-globe-area").hidden,true);
  assert.equal($("compare-rows").children.length,1);
  $("compare-demo").fire("click");
  $("token").value="different";$("token").fire("input");
  t.respond(fixture(0,null,"synthetic_demo"));await tick();
  assert.equal($("compare-result").hidden,true);
  assert.equal($("compare-rows").children.length,0);
});
