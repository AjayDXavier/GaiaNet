import test from "node:test";
import assert from "node:assert/strict";
import {api,cellEdges,jobPath,signed} from "../src/api.mjs";
test("only relative research paths and bearer header; no browser persistence",async()=>{
 const old=globalThis.fetch;let call;
 globalThis.fetch=async (url,options)=>{call={url,options};return {ok:true,json:async()=>({ok:true})}};
 try{
  await api("fixture","/v1/research/workspace");
  assert.equal(call.url,"/v1/research/workspace");
  assert.equal(call.options.headers.Authorization,"Bearer fixture");
  assert.equal(call.options.cache,"no-store");
  assert.equal(call.options.redirect,"error");
  assert.equal(call.options.credentials,"omit");
  await assert.rejects(api("fixture","https://example.com"),/Invalid local API path/);
  assert.equal(jobPath("one/two","grid"),"/v1/research/jobs/one%2Ftwo/grid");
 }finally{globalThis.fetch=old}
});
test("photo body is explicit and no arbitrary filename or API key passed",async()=>{
 const old=globalThis.fetch;let call;
 globalThis.fetch=async (url,options)=>{call={url,options};return {ok:true,json:async()=>({})}};
 try{
  const photo=new Blob(["fixture"],{type:"image/png"});
  await api("fixture","/v1/research/photo/identify",{method:"POST",photo});
  assert.equal(call.options.body,photo);
  assert.equal(call.options.headers["Content-Type"],"image/png");
  assert.equal(call.options.method,"POST");
 }finally{globalThis.fetch=old}
});
test("cell selection uses only coarse polygon edges and difference is signed",()=>{
 assert.deepEqual(cellEdges({geometry:{coordinates:[[[78,17],[79,17],[79,18],[78,18],[78,17]]]}}),{west:78,south:17});
 assert.equal(signed(-5),"-5");assert.equal(signed(5),"+5");assert.equal(signed(null),"—");
});
