const test=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const g=require("../../gaianet/static/globe.js");
const approx=(a,b,e=1e-8)=>assert.ok(Math.abs(a-b)<e,`${a} != ${b}`);
function cell(west,south,records=25){
  return {id:west+":"+south,geometry:{type:"Polygon",coordinates:[[[west,south],[west+1,south],[west+1,south+1],[west,south+1],[west,south]]]},
    properties:{records,observed_species_names:3,records_per_1000_km2:1,dominant_dataset_share:.5}};
}
test("spherical coordinates and orthographic camera",()=>{
  const v=g.unit(78,18),b=g.basis(78,18);
  approx(Math.hypot(...v),1);
  approx(g.project(v,b,200,300,250)[0],300);
  approx(g.project(v,b,200,300,250)[1],250);
  approx(g.project(v,b,200,300,250)[2],1);
  assert.ok(g.project(g.unit(90,0),g.basis(0,0),100,0,0)[0]>99);
  assert.ok(g.project(g.unit(0,90),g.basis(0,0),100,0,0)[1]<-99);
});
test("globe focus handles India and antimeridian without averaging longitudes incorrectly",()=>{
  const india=g.dataView([cell(77,28),cell(78,17),cell(88,22),cell(72,19)]);
  assert.ok(india.lon>72&&india.lon<88&&india.lat>17&&india.lat<28);
  assert.ok(india.fit>1);
  const seam=g.dataView([cell(179,3),cell(-180,3)]);
  assert.ok(Math.abs(seam.lon)>179);
  const broad=g.dataView([cell(0,0),cell(-180,-1)]);
  assert.equal(broad.fit,1);
});
test("sphere indices are in range and UVs cover the map",()=>{
  const s=g.sphereMesh(), count=s.vertices.length/5;
  assert.equal(count,73*145);
  assert.equal(s.indices.length,72*144*6);
  assert.ok(s.indices.every(i=>i<count));
  for(let i=0;i<s.vertices.length;i+=5){
    approx(Math.hypot(s.vertices[i],s.vertices[i+1],s.vertices[i+2]),1,1e-6);
    assert.ok(s.vertices[i+3]>=0&&s.vertices[i+3]<=1&&s.vertices[i+4]>=0&&s.vertices[i+4]<=1);
  }
});
test("relief meshes use grid cell corners and metric-scaled heights only",()=>{
  const f=cell(78,17,25),flat=g.cellMesh(f,"records",100,false),raised=g.cellMesh(f,"records",100,true);
  assert.equal(flat.faces.length,10);
  assert.equal(raised.faces.length,10);
  for(const v of flat.cap)approx(Math.hypot(...v),1.010);
  for(const v of raised.cap)approx(Math.hypot(...v),1.075);
  approx(g.metricLevel(.5,1,"dominant_dataset_share"),.5);
  approx(g.metricLevel(25,100,"records"),.5);
  assert.ok(g.heatColor(1).every(v=>v>=0&&v<=1));
});
test("screen-space picking selects the nearest visible cell, never a hidden backside cell",()=>{
  const f=cell(78,17),back=cell(-102,-18), meshes=[g.cellMesh(f,"records",25,true),g.cellMesh(back,"records",25,true)];
  const b=g.basis(78.5,17.5), x=200,y=200,r=180;
  assert.equal(g.pickCell(meshes,x,y,b,r,x,y).id,f.id);
  assert.equal(g.pickCell([meshes[1]],x,y,b,r,x,y),null);
  assert.equal(g.pickCell(meshes,10,10,b,r,x,y),null);
  assert.equal(g.pickCell(meshes,x,y,g.basis(-101.5,-17.5),r,x,y).id,back.id);
});
test("local basemap is pinned Natural Earth land geometry without occurrence data",()=>{
  const data=JSON.parse(fs.readFileSync(path.join(__dirname,"../../gaianet/static/land110.json"),"utf8"));
  assert.equal(data.source_commit,"ca96624a56bd078437bca8184e78163e5039ad19");
  assert.equal(data.source_blob,"04811d72fff2701ec67587e30ad8942675b511e3");
  assert.equal(data.polygons.length,127);
  for(const polygon of data.polygons)for(const ring of polygon){
    assert.ok(ring.length>=4);assert.deepEqual(ring[0],ring.at(-1));
    for(const [lon,lat] of ring)assert.ok(Number.isFinite(lon)&&Number.isFinite(lat)&&lon>=-180&&lon<=180&&lat>=-90&&lat<=90);
  }
});

test("comparison relief uses magnitude while color encodes signed direction",()=>{
  const neg=cell(78,17),pos=cell(78,17),zero=cell(78,17);
  neg.properties.delta_records=-20;pos.properties.delta_records=20;zero.properties.delta_records=0;
  const a=g.cellMesh(neg,"delta_records",40,true),b=g.cellMesh(pos,"delta_records",40,true),z=g.cellMesh(zero,"delta_records",40,true);
  approx(Math.hypot(...a.cap[0]),Math.hypot(...b.cap[0]));
  assert.ok(Math.hypot(...a.cap[0])>Math.hypot(...z.cap[0]));
  assert.ok(a.faces[0].color[2]>a.faces[0].color[0]);
  assert.ok(b.faces[0].color[0]>b.faces[0].color[2]);
  assert.deepEqual(z.faces[0].color,g.signedColor(0,0));
  approx(g.metricLevel(-.5,.5,"delta_dataset_share_pp"),1);
});
