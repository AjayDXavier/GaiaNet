export const fmt=(n,d=2)=>n==null?"—":Number(n).toLocaleString(undefined,{maximumFractionDigits:d});
export const pct=n=>n==null?"—":fmt(n*100,1)+"%";
export const signed=n=>n==null?"—":(n>0?"+":"")+fmt(n);
export const jobLabel=j=>j?[j.query?.country,j.query?.start_date&&j.query?.end_date?j.query.start_date+" – "+j.query.end_date:null,fmt(j.imported)+" records",j.id?.slice(0,8)].filter(Boolean).join(" · "):"No job";
export const jobPath=(id,path)=>"/v1/research/jobs/"+encodeURIComponent(id)+"/"+path;
export const cellEdges=f=>{const [west,south]=f.geometry.coordinates[0][0];return {west,south}};
export async function api(token,path,{method="GET",body,photo,text=false,signal}={}){
  if(!path.startsWith("/v1/")||path.includes("\\"))throw Error("Invalid local API path");
  const headers={Authorization:"Bearer "+token};
  let payload;
  if(photo){headers["Content-Type"]=photo.type;payload=photo}
  else if(body!==undefined){headers["Content-Type"]="application/json";payload=JSON.stringify(body)}
  const res=await fetch(path,{method,headers,body:payload,signal,cache:"no-store",redirect:"error",credentials:"omit"});
  if(!res.ok){
    const data=await res.json().catch(()=>null);
    throw Error(typeof data?.detail==="string"?data.detail:"Request failed (HTTP "+res.status+"). Check the inputs and local configuration.");
  }
  return text?res.text():res.json();
}
