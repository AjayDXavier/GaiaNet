/* Locally rendered scientific WebGL globe. Coarse grid cells only. */
(function(root) {
  "use strict";
  const DEG = Math.PI / 180;
  const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
  const wrap = lon => ((lon + 180) % 360 + 360) % 360 - 180;
  const dot = (a,b) => a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
  function unit(lon,lat,r=1) {
    const l=lon*DEG, p=lat*DEG, c=Math.cos(p);
    return [r*c*Math.sin(l),r*Math.sin(p),r*c*Math.cos(l)];
  }
  function basis(lon,lat) {
    const l=lon*DEG,p=lat*DEG;
    return {right:[Math.cos(l),0,-Math.sin(l)],
      up:[-Math.sin(p)*Math.sin(l),Math.cos(p),-Math.sin(p)*Math.cos(l)],
      front:unit(lon,lat)};
  }
  function project(v,b,r,cx,cy) {
    return [cx+r*dot(v,b.right),cy-r*dot(v,b.up),dot(v,b.front)];
  }
  function featureCorners(f,r=1) {
    // The API releases only four integer cell edges, never an occurrence point.
    const ring=f.geometry.coordinates[0];
    return ring.slice(0,4).map(([lon,lat])=>unit(lon,lat,r));
  }
  function cellCenter(f) {
    const [west,south]=f.geometry.coordinates[0][0];
    return unit(west+.5,south+.5);
  }
  function dataView(features) {
    if (!features.length) return {lon:20,lat:15,fit:1};
    let sum=[0,0,0];
    for(const f of features) {const v=cellCenter(f);sum=sum.map((n,i)=>n+v[i]);}
    const norm=Math.hypot(...sum);
    if(norm/features.length<.05) return {lon:20,lat:15,fit:1};
    const center=sum.map(n=>n/norm);
    let angle=0;
    for(const f of features)for(const p of featureCorners(f))angle=Math.max(angle,Math.acos(clamp(dot(center,p),-1,1)));
    return {lon:wrap(Math.atan2(center[0],center[2])/DEG),
      lat:Math.asin(clamp(center[1],-1,1))/DEG,
      fit:angle>=Math.PI/2?1:clamp(.78/Math.sin(angle+4*DEG),1,6)};
  }
  const stops=[[.36,.73,.68],[.52,.82,.55],[.91,.86,.39],[1,.62,.24]];
  const signedMetrics=new Set(["delta_records","delta_names","delta_dataset_share_pp"]);
  function metricLevel(value,max,metric) {
    const magnitude=signedMetrics.has(metric)?Math.abs(Number(value)):Number(value);
    const t=clamp(magnitude/(max||1),0,1);
    return metric==="dominant_dataset_share"?t:Math.sqrt(t);
  }
  function heatColor(t) {
    const pos=clamp(t,0,1)*(stops.length-1), i=Math.floor(pos), a=stops[i],b=stops[Math.min(i+1,stops.length-1)];
    return a.map((n,j)=>n+(b[j]-n)*(pos-i));
  }
  function signedColor(value,level) {
    // Blue and amber encode direction, not good/bad; zero is neutral.
    const neutral=[.85,.87,.86], target=value<0?[.26,.53,.91]:[1,.53,.22];
    return neutral.map((n,i)=>n+(target[i]-n)*clamp(level,0,1));
  }
  function cellMesh(f,metric,max,relief) {
    const level=metricLevel(f.properties[metric],max,metric);
    const base=1.003, top=1.010+(relief ? .13*level : 0);
    const bottom=featureCorners(f,base), cap=featureCorners(f,top);
    const c=signedMetrics.has(metric)?signedColor(f.properties[metric],level):heatColor(level), faces=[];
    const push=(a,b,c,col)=>faces.push({verts:[a,b,c],color:col});
    push(cap[0],cap[1],cap[2],c);push(cap[0],cap[2],cap[3],c);
    for(let i=0;i<4;i++){
      const j=(i+1)%4, shade=i%2===0 ? .65 : .81, side=c.map(n=>n*shade);
      push(bottom[i],bottom[j],cap[j],side);push(bottom[i],cap[j],cap[i],side);
    }
    return {feature:f,cap,faces};
  }
  function triangleDepth(x,y,a,b,c) {
    const den=(b[1]-c[1])*(a[0]-c[0])+(c[0]-b[0])*(a[1]-c[1]);
    if(Math.abs(den)<1e-9)return null;
    const u=((b[1]-c[1])*(x-c[0])+(c[0]-b[0])*(y-c[1]))/den;
    const v=((c[1]-a[1])*(x-c[0])+(a[0]-c[0])*(y-c[1]))/den;
    const w=1-u-v;
    return u>=-1e-8&&v>=-1e-8&&w>=-1e-8?u*a[2]+v*b[2]+w*c[2]:null;
  }
  function pickCell(meshes,x,y,b,r,cx,cy) {
    const distance=((x-cx)**2+(y-cy)**2)/(r*r);
    // The opaque sphere blocks all fragments behind its visible surface.
    let closest=distance<1?Math.sqrt(1-distance)-.002:-Infinity, hit=null;
    for(const mesh of meshes) {
      for(const face of mesh.faces){
        const ps=face.verts.map(v=>project(v,b,r,cx,cy));
        const depth=triangleDepth(x,y,...ps);
        if(depth!==null&&depth>closest){closest=depth;hit=mesh.feature;}
      }
    }
    return hit;
  }
  function sphereMesh() {
    const vertices=[],indices=[],latSteps=72,lonSteps=144;
    for(let i=0;i<=latSteps;i++){
      const lat=90-i*180/latSteps;
      for(let j=0;j<=lonSteps;j++){
        const lon=-180+j*360/lonSteps;
        vertices.push(...unit(lon,lat),j/lonSteps,i/latSteps);
      }
    }
    for(let i=0;i<latSteps;i++)for(let j=0;j<lonSteps;j++){
      const a=i*(lonSteps+1)+j,b=a+lonSteps+1;
      indices.push(a,b,a+1,a+1,b,b+1);
    }
    return {vertices:new Float32Array(vertices),indices:new Uint16Array(indices)};
  }
  function program(gl,vertex,fragment) {
    const shader=(type,src)=>{
      const s=gl.createShader(type);gl.shaderSource(s,src);gl.compileShader(s);
      if(!gl.getShaderParameter(s,gl.COMPILE_STATUS)){gl.deleteShader(s);throw Error("Globe shader compilation failed.")}
      return s;
    };
    const vs=shader(gl.VERTEX_SHADER,vertex), fs=shader(gl.FRAGMENT_SHADER,fragment), p=gl.createProgram();
    gl.attachShader(p,vs);gl.attachShader(p,fs);gl.linkProgram(p);gl.deleteShader(vs);gl.deleteShader(fs);
    if(!gl.getProgramParameter(p,gl.LINK_STATUS)){gl.deleteProgram(p);throw Error("Globe shader linking failed.")}
    return p;
  }
  const projection = "uniform vec3 uRight,uUp,uFront;uniform vec2 uScale;vec4 place(vec3 p){return vec4(dot(p,uRight)*uScale.x,dot(p,uUp)*uScale.y,-.5*dot(p,uFront),1.);}";
  const earthVertex = "attribute vec3 aPosition;attribute vec2 aUV;varying vec2 vUV;varying vec3 vNormal;"+projection+
    "void main(){vUV=aUV;vNormal=vec3(dot(aPosition,uRight),dot(aPosition,uUp),dot(aPosition,uFront));gl_Position=place(aPosition);}";
  const earthFragment = "precision mediump float;uniform sampler2D uMap;varying vec2 vUV;varying vec3 vNormal;"+
    "void main(){vec3 n=normalize(vNormal);vec3 base=texture2D(uMap,vUV).rgb;float light=.60+.40*max(0.,dot(n,normalize(vec3(-.45,.65,1.))));float rim=pow(1.-clamp(n.z,0.,1.),3.);gl_FragColor=vec4(base*light+vec3(.035,.09,.10)*rim,1.);}";
  const cellVertex = "attribute vec3 aPosition,aColor;varying vec3 vColor;"+projection+
    "void main(){vColor=aColor;gl_Position=place(aPosition);}";
  const cellFragment = "precision mediump float;varying vec3 vColor;void main(){gl_FragColor=vec4(vColor,1.);}";
  function textureCanvas(data) {
    const c=document.createElement("canvas");c.width=2048;c.height=1024;
    const ctx=c.getContext("2d"), w=c.width,h=c.height;
    const xy=([lon,lat])=>[(lon+180)*w/360,(90-lat)*h/180];
    ctx.fillStyle="#1b414e";ctx.fillRect(0,0,w,h);
    ctx.fillStyle="#57796e";ctx.strokeStyle="#749487";ctx.lineWidth=.75;
    for(const polygon of data.polygons){
      ctx.beginPath();
      for(const ring of polygon){
        ring.forEach((p,i)=>{const [x,y]=xy(p);if(i)ctx.lineTo(x,y);else ctx.moveTo(x,y);});ctx.closePath();
      }
      ctx.fill("evenodd");ctx.stroke();
    }
    ctx.strokeStyle="rgba(163,203,196,.19)";ctx.lineWidth=1;
    for(let lon=-180;lon<180;lon+=30){const [x]=xy([lon,0]);ctx.beginPath();ctx.moveTo(x,0);ctx.lineTo(x,h);ctx.stroke();}
    for(let lat=-60;lat<=60;lat+=30){const [,y]=xy([0,lat]);ctx.beginPath();ctx.moveTo(0,y);ctx.lineTo(w,y);ctx.stroke();}
    return c;
  }
  class Renderer {
    constructor(canvas,onSelect,onStatus,onFailure) {
      this.canvas=canvas;this.onSelect=onSelect;this.onStatus=onStatus;this.onFailure=onFailure;
      const gl=canvas.getContext("webgl",{alpha:false,antialias:true,depth:true});
      if(!gl)throw Error("WebGL is unavailable in this browser.");
      this.gl=gl;this.lon=20;this.lat=15;this.zoom=1;this.meshes=[];this.features=null;this.count=0;
      this.metric="records";this.relief=true;this.max=1;this.selected=null;this.lost=false;
      this.earth=program(gl,earthVertex,earthFragment);this.cells=program(gl,cellVertex,cellFragment);
      const s=sphereMesh();
      this.earthBuffer=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,this.earthBuffer);
      gl.bufferData(gl.ARRAY_BUFFER,s.vertices,gl.STATIC_DRAW);
      this.indices=gl.createBuffer();gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,this.indices);
      gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,s.indices,gl.STATIC_DRAW);this.indexCount=s.indices.length;
      this.cellBuffer=gl.createBuffer();this.lineBuffer=gl.createBuffer();this.cellCount=0;
      this.texture=gl.createTexture();gl.activeTexture(gl.TEXTURE0);gl.bindTexture(gl.TEXTURE_2D,this.texture);
      gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,1,1,0,gl.RGBA,gl.UNSIGNED_BYTE,new Uint8Array([27,65,78,255]));
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);
      gl.enable(gl.DEPTH_TEST);gl.depthFunc(gl.LEQUAL);
      canvas.addEventListener("webglcontextlost",e=>{e.preventDefault();this.lost=true;onFailure("Globe rendering context lost. Reload the page to restore it; the flat grid remains available.");});
      this.bindInput();this.loadLand();
    }
    async loadLand(){
      this.onStatus("Loading local basemap…");
      try{
        const response=await fetch("/research/assets/land110.json",{cache:"force-cache",redirect:"error"});
        if(!response.ok)throw Error("Basemap file unavailable");
        const land=await response.json();if(!Array.isArray(land.polygons))throw Error("Invalid basemap");
        if(this.lost)return;
        const gl=this.gl;gl.activeTexture(gl.TEXTURE0);gl.bindTexture(gl.TEXTURE_2D,this.texture);
        gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,textureCanvas(land));
        this.onStatus("Drag to rotate · wheel or buttons to zoom · click a cell");this.draw();
      }catch(e){this.onStatus("Local coastline basemap unavailable. Grid data and globe controls still work.");this.draw();}
    }
    setData(features,metric,relief,fixedMax=null){
      if(this.lost)return;
      if(this.features===features&&this.count===features.length&&this.metric===metric&&this.relief===relief&&this.fixedMax===fixedMax)return;
      const newJob=this.features!==features, hadCells=this.count>0;
      this.features=features;this.count=features.length;this.metric=metric;this.relief=relief;this.fixedMax=fixedMax;
      this.max=metric==="dominant_dataset_share"?1:
        Number.isFinite(fixedMax)&&fixedMax>=0?fixedMax:
        features.reduce((m,f)=>Math.max(m,signedMetrics.has(metric)?Math.abs(Number(f.properties[metric])||0):Number(f.properties[metric])||0),1);
      this.meshes=features.map(f=>cellMesh(f,metric,this.max,relief));
      const verts=new Float32Array(this.meshes.length*10*3*6);
      let i=0;for(const m of this.meshes)for(const face of m.faces)for(const pos of face.verts){
        for(const v of pos)verts[i++]=v;for(const v of face.color)verts[i++]=v;
      }
      const gl=this.gl;gl.bindBuffer(gl.ARRAY_BUFFER,this.cellBuffer);gl.bufferData(gl.ARRAY_BUFFER,verts,gl.STATIC_DRAW);
      this.cellCount=verts.length/6;
      if(features.length&&(newJob||!hadCells))this.reset(false);
      if(!features.length)this.selected=null;
    }
    dispose(){
      if(this.lost)return;
      this.lost=true;
      const gl=this.gl;
      for(const buffer of [this.earthBuffer,this.indices,this.cellBuffer,this.lineBuffer])gl.deleteBuffer(buffer);
      gl.deleteTexture(this.texture);gl.deleteProgram(this.earth);gl.deleteProgram(this.cells);
    }
    select(f){this.selected=f?f.id:null;}
    reset(fit=false){
      const view=dataView(this.features||[]);this.lon=view.lon;this.lat=clamp(view.lat,-89,89);this.zoom=fit?view.fit:1;this.draw();
    }
    centerCell(f){
      const [west,south]=f.geometry.coordinates[0][0];this.lon=wrap(west+.5);this.lat=clamp(south+.5,-89,89);this.draw();
    }
    zoomBy(factor){this.zoom=clamp(this.zoom*factor,.75,7);this.draw();}
    rotate(dx,dy){const r=this.radius();if(!r)return;
      this.lon=wrap(this.lon-dx/r/DEG);this.lat=clamp(this.lat+dy/r/DEG,-89,89);this.draw();}
    radius(){return Math.min(this.canvas.clientWidth,this.canvas.clientHeight)*.43*this.zoom;}
    bindInput(){
      const c=this.canvas;let drag=null;
      c.addEventListener("pointerdown",e=>{if(e.button!==0)return;drag={id:e.pointerId,x:e.clientX,y:e.clientY,dist:0};c.setPointerCapture(e.pointerId);c.classList.add("dragging");});
      c.addEventListener("pointermove",e=>{
        if(!drag||drag.id!==e.pointerId)return;
        const dx=e.clientX-drag.x,dy=e.clientY-drag.y;drag.x=e.clientX;drag.y=e.clientY;drag.dist+=Math.hypot(dx,dy);
        if(drag.dist>3)this.rotate(dx,dy);
      });
      const end=(e,click)=>{
        if(!drag||drag.id!==e.pointerId)return;const d=drag;drag=null;c.classList.remove("dragging");
        if(click&&d.dist<=5){
          const rect=c.getBoundingClientRect(),hit=pickCell(this.meshes,e.clientX-rect.left,e.clientY-rect.top,
            basis(this.lon,this.lat),this.radius(),c.clientWidth/2,c.clientHeight/2);
          if(hit)this.onSelect(hit);
        }
      };
      c.addEventListener("pointerup",e=>end(e,true));c.addEventListener("pointercancel",e=>end(e,false));
      c.addEventListener("lostpointercapture",e=>end(e,false));
      c.addEventListener("wheel",e=>{e.preventDefault();this.zoomBy(Math.exp(clamp(-e.deltaY,-600,600)*.0015));},{passive:false});
      c.addEventListener("keydown",e=>{
        if(e.key==="ArrowLeft")this.rotate(35,0);else if(e.key==="ArrowRight")this.rotate(-35,0);
        else if(e.key==="ArrowUp")this.rotate(0,35);else if(e.key==="ArrowDown")this.rotate(0,-35);
        else if(e.key==="+"||e.key==="=")this.zoomBy(1.25);else if(e.key==="-")this.zoomBy(.8);
        else if(e.key==="Home")this.reset(true);else return;e.preventDefault();
      });
    }
    uniforms(p,b,scaleX,scaleY){
      const gl=this.gl;
      gl.uniform3fv(gl.getUniformLocation(p,"uRight"),b.right);gl.uniform3fv(gl.getUniformLocation(p,"uUp"),b.up);
      gl.uniform3fv(gl.getUniformLocation(p,"uFront"),b.front);gl.uniform2f(gl.getUniformLocation(p,"uScale"),scaleX,scaleY);
    }
    attribute(p,name,size,stride,offset){
      const gl=this.gl, a=gl.getAttribLocation(p,name);
      if(a>=0){gl.enableVertexAttribArray(a);gl.vertexAttribPointer(a,size,gl.FLOAT,false,stride,offset);}
      return a;
    }
    draw(){
      if(this.lost)return;const c=this.canvas,w=c.clientWidth,h=c.clientHeight;if(!w||!h)return;
      const gl=this.gl,dpr=Math.min(devicePixelRatio||1,2);
      const dw=Math.round(w*dpr),dh=Math.round(h*dpr);
      if(c.width!==dw||c.height!==dh){c.width=dw;c.height=dh;}
      gl.viewport(0,0,dw,dh);gl.clearColor(.045,.092,.117,1);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
      const b=basis(this.lon,this.lat),r=this.radius(),sx=2*r/w,sy=2*r/h;
      gl.useProgram(this.earth);this.uniforms(this.earth,b,sx,sy);
      gl.activeTexture(gl.TEXTURE0);gl.bindTexture(gl.TEXTURE_2D,this.texture);gl.uniform1i(gl.getUniformLocation(this.earth,"uMap"),0);
      gl.bindBuffer(gl.ARRAY_BUFFER,this.earthBuffer);const ea=this.attribute(this.earth,"aPosition",3,20,0),eu=this.attribute(this.earth,"aUV",2,20,12);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,this.indices);gl.drawElements(gl.TRIANGLES,this.indexCount,gl.UNSIGNED_SHORT,0);
      if(ea>=0)gl.disableVertexAttribArray(ea);if(eu>=0)gl.disableVertexAttribArray(eu);
      if(this.cellCount){
        gl.useProgram(this.cells);this.uniforms(this.cells,b,sx,sy);gl.bindBuffer(gl.ARRAY_BUFFER,this.cellBuffer);
        const ca=this.attribute(this.cells,"aPosition",3,24,0),cc=this.attribute(this.cells,"aColor",3,24,12);
        gl.drawArrays(gl.TRIANGLES,0,this.cellCount);
        const m=this.meshes.find(x=>x.feature.id===this.selected);
        if(m){
          const line=new Float32Array(m.cap.flatMap(v=>[...v.map(n=>n*1.002),1,1,1]));
          gl.bindBuffer(gl.ARRAY_BUFFER,this.lineBuffer);gl.bufferData(gl.ARRAY_BUFFER,line,gl.DYNAMIC_DRAW);
          this.attribute(this.cells,"aPosition",3,24,0);this.attribute(this.cells,"aColor",3,24,12);gl.drawArrays(gl.LINE_LOOP,0,4);
        }
        if(ca>=0)gl.disableVertexAttribArray(ca);if(cc>=0)gl.disableVertexAttribArray(cc);
      }
    }
  }
  const api={unit,basis,project,dataView,cellMesh,triangleDepth,pickCell,sphereMesh,metricLevel,heatColor,signedColor,Renderer};
  if(typeof module!=="undefined"&&module.exports)module.exports=api;else root.GaiaGlobe=api;
})(typeof window!=="undefined"?window:globalThis);
