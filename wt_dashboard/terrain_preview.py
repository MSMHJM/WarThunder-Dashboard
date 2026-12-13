"""Render a self-created terrain or a standard triangular OBJ in an offline HTML page."""
import argparse
import json
import math
from pathlib import Path


def read_obj(path):
    vertices, faces = [], []
    with path.open(encoding='utf-8-sig') as stream:
        for line_number, line in enumerate(stream, 1):
            parts = line.partition('#')[0].split()
            if not parts:
                continue
            if parts[0] == 'v':
                if len(parts) < 4:
                    raise ValueError(f'第 {line_number} 行：顶点缺少坐标')
                vertex = [float(value) for value in parts[1:4]]
                if not all(math.isfinite(value) for value in vertex):
                    raise ValueError(f'第 {line_number} 行：无效坐标')
                vertices.append(vertex)
            elif parts[0] == 'f':
                if len(parts) != 4:
                    raise ValueError(f'第 {line_number} 行：请先将模型转换为三角面')
                face = []
                for part in parts[1:]:
                    index = int(part.split('/')[0])
                    if index == 0:
                        raise ValueError(f'第 {line_number} 行：OBJ 索引不能为零')
                    face.append(index - 1 if index > 0 else len(vertices) + index)
                faces.append(face)
    if not vertices or not faces:
        raise ValueError('模型需要顶点和三角面')
    if any(index < 0 or index >= len(vertices) for face in faces for index in face):
        raise ValueError('三角面索引超出顶点范围')
    return vertices, faces


def read_ply(path):
    """Read an ASCII PLY mesh whose faces are triangles."""
    with path.open(encoding='utf-8-sig') as stream:
        if stream.readline().strip() != 'ply' or stream.readline().strip() != 'format ascii 1.0':
            raise ValueError('仅支持 ASCII PLY 1.0')
        elements = []
        current = None
        while True:
            line = stream.readline()
            if not line:
                raise ValueError('PLY 文件头不完整')
            parts = line.split()
            if not parts or parts[0] in ('comment', 'obj_info'):
                continue
            if parts[0] == 'end_header':
                break
            if parts[0] == 'element' and len(parts) == 3:
                current = (parts[1], int(parts[2]), [])
                if current[1] < 0:
                    raise ValueError('无效元素数量')
                elements.append(current)
            elif parts[0] == 'property' and current is not None:
                current[2].append(parts[1:])
        vertices, faces = [], []
        for name, count, properties in elements:
            if name == 'vertex':
                keys = [prop[-1] for prop in properties]
                if any(len(prop) != 2 for prop in properties) or not all(k in keys for k in ('x','y','z')):
                    raise ValueError('PLY 缺少标准顶点坐标')
                indexes = [keys.index(k) for k in ('x','y','z')]
                for _ in range(count):
                    row = stream.readline().split()
                    if len(row) != len(keys):
                        raise ValueError('PLY 顶点数据不完整')
                    point = [float(row[i]) for i in indexes]
                    if not all(math.isfinite(v) for v in point):
                        raise ValueError('无效顶点坐标')
                    vertices.append(point)
            elif name == 'face':
                if len(properties) != 1 or properties[0][0] != 'list' or properties[0][-1] not in ('vertex_indices','vertex_index'):
                    raise ValueError('PLY 面属性格式不受支持')
                for _ in range(count):
                    row = stream.readline().split()
                    if len(row) != 4 or row[0] != '3':
                        raise ValueError('PLY 模型必须由三角面组成')
                    faces.append([int(v) for v in row[1:]])
            else:
                for _ in range(count):
                    if not stream.readline():
                        raise ValueError('PLY 数据不完整')
    if not vertices or not faces or any(i < 0 or i >= len(vertices) for face in faces for i in face):
        raise ValueError('PLY 网格缺少有效顶点或三角面')
    return vertices, faces


def read_mesh(path):
    suffix = path.suffix.lower()
    if suffix == '.obj':
        return read_obj(path)
    if suffix == '.ply':
        return read_ply(path)
    raise ValueError('请选择 OBJ 或 ASCII PLY 三角网格')


def write_obj(path, vertices, faces):
    with path.open('w', encoding='utf-8', newline='\n') as stream:
        stream.write('# Terrain preview mesh\n')
        for x, y, z in vertices:
            stream.write(f'v {x:.17g} {y:.17g} {z:.17g}\n')
        for a, b, c in faces:
            stream.write(f'f {a+1} {b+1} {c+1}\n')


def write_ply(path, vertices, faces):
    with path.open('w', encoding='utf-8', newline='\n') as stream:
        stream.write('ply\nformat ascii 1.0\n')
        stream.write(f'element vertex {len(vertices)}\nproperty double x\nproperty double y\nproperty double z\n')
        stream.write(f'element face {len(faces)}\nproperty list uchar int vertex_indices\nend_header\n')
        for x, y, z in vertices:
            stream.write(f'{x:.17g} {y:.17g} {z:.17g}\n')
        for a, b, c in faces:
            stream.write(f'3 {a} {b} {c}\n')


def sample_terrain(size=41):
    vertices = []
    faces = []
    for z in range(size):
        for x in range(size):
            px = (x / (size - 1) - 0.5) * 10
            pz = (z / (size - 1) - 0.5) * 10
            height = 1.7 * math.exp(-((px + 2)**2 + (pz - 1)**2) / 5)
            height += 1.2 * math.exp(-((px - 2)**2 + (pz + 2)**2) / 3)
            height += 0.12 * math.sin(px * 1.9) * math.cos(pz * 1.4)
            vertices.append([px, height, pz])
    for z in range(size - 1):
        for x in range(size - 1):
            a = z * size + x
            b, c, d = a + 1, a + size, a + size + 1
            faces.extend([[a, c, b], [b, c, d]])
    return vertices, faces


HTML = '''<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>三维地形预览</title>
<style>
*{box-sizing:border-box}body{margin:0;height:100dvh;background:#101a23;color:#e4eaf0;font:14px system-ui,sans-serif;display:grid;grid-template-rows:auto 1fr auto;overflow:hidden}
header{display:flex;justify-content:space-between;align-items:center;padding:12px 16px;gap:8px;background:#182630}h1{font-size:18px;margin:0}#meta{color:#9fb2be;font:12px monospace;text-align:right}canvas{display:block;width:100%;height:100%;touch-action:none;min-height:0}.stage{position:relative;min-height:0;overflow:hidden}.stage canvas{position:absolute;inset:0}#traffic{pointer-events:none}#flightStatus{color:#d7e8ef;font-size:12px}footer{display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:8px 16px;background:#182630;color:#b6c9d3}button{background:#233844;color:#e4eaf0;border:1px solid #516873;border-radius:4px;padding:6px 12px;cursor:pointer}label{white-space:nowrap}
</style>
<header><h1>三维地形预览</h1><span id="meta"></span></header><div class="stage"><canvas id="view"></canvas><canvas id="traffic"></canvas></div>
<footer><label>镜头 <select id="cameraMode"><option value="auto">飞机自适应</option><option value="follow">固定自机附近</option><option value="manual">手动视角</option></select></label><label id="followRangeLabel" hidden>跟随范围 <select id="followRange"><option value="500">500 m</option><option value="1200" selected>1.2 km</option><option value="2500">2.5 km</option><option value="5000">5 km</option><option value="10000">10 km</option><option value="15000">15 km</option><option value="20000">20 km</option><option value="30000">30 km</option><option value="40000">40 km</option></select></label><button id="reset">重置视角</button><label>显示方式 <select id="mode"><option value="surface">表面</option><option value="wire">表面与网格</option><option value="points">顶点点云</option></select></label><label><input type="checkbox" id="showMarkers" checked>地图标记</label><span>拖动旋转 · 滚轮缩放</span><span id="flightStatus">等待对局遥测</span></footer>
<script>
'use strict';
const model = __MODEL__;
const canvas = document.getElementById('view');
const ctx = canvas.getContext('2d');
const traffic = document.getElementById('traffic');
const overlay = traffic.getContext('2d');
let flight = null;
let overlayFrame = 0;
const min = [Infinity,Infinity,Infinity], max = [-Infinity,-Infinity,-Infinity];
for(const p of model.vertices)for(let i=0;i<3;i++){min[i]=Math.min(min[i],p[i]);max[i]=Math.max(max[i],p[i]);}
const center=min.map((v,i)=>(v+max[i])/2);
const span=Math.max(...max.map((v,i)=>v-min[i]))||1;
const vertices=model.vertices.map(p=>p.map((v,i)=>(v-center[i])/span));
const heightRange=(max[1]-min[1])||1;
const clamp=(v,lo,hi)=>Math.max(lo,Math.min(hi,v));
 const initialView=()=>({target:[0,0,0],yaw:-0.6,pitch:.75,zoom:1});
 let view=initialView(), desired=initialView(), drag=null;
 const requestedMode=new URLSearchParams(window.location.search).get('camera');
 let cameraMode=['auto','follow','manual'].includes(requestedMode)?requestedMode:'auto',orbitYaw=0,orbitPitch=0,zoomFactor=1;
 const followRangeControl=document.getElementById('followRange');
 const followRangeLabel=document.getElementById('followRangeLabel');
 let followRange=1200;
 const maxZoom=Math.max(40,span/(.84*100));
 document.getElementById('cameraMode').value=cameraMode;
 followRangeLabel.hidden=cameraMode!=='follow';
 let cameraFrame=0,lastDraw=0;
 const normal=p=>p.map((v,i)=>(v-center[i])/span);
 const angleDelta=(a,b)=>Math.atan2(Math.sin(b-a),Math.cos(b-a));
 function rotatePoint([x,y,z],yaw,pitch){
  const cy=Math.cos(yaw),sy=Math.sin(yaw),cp=Math.cos(pitch),sp=Math.sin(pitch);
  const rx=x*cy-z*sy,rz=x*sy+z*cy;
  return [rx,-y*cp+rz*sp,y*sp+rz*cp];
 }
 function calculateView(){
  if(cameraMode==='manual')return desired;
  const planes=flight?.valid&&Array.isArray(flight.planes)?flight.planes.filter(p=>[p.x,p.z].every(Number.isFinite)):[];
  const own=planes.find(p=>p.player);
  if(!planes.length||(cameraMode==='follow'&&!own))return initialView();
  const position=p=>normal([p.x,Number.isFinite(p.altitude)?p.altitude:min[1],p.z]);
  const yaw=(own&&Number.isFinite(own.heading)?own.heading*Math.PI/180+Math.PI:-.6)+orbitYaw;
  const pitch=clamp((cameraMode==='follow'?.65:.85)+orbitPitch,.12,1.45);
  if(cameraMode==='follow')return {target:position(own),yaw,pitch,zoom:clamp(span/(.84*followRange)*zoomFactor,span/(.84*160000),maxZoom)};
  const points=planes.map(position);
  const target=[0,1,2].map(i=>(Math.min(...points.map(p=>p[i]))+Math.max(...points.map(p=>p[i])))/2);
  const rotated=points.map(p=>rotatePoint(p.map((v,i)=>v-target[i]),yaw,pitch));
  const width=Math.max(1,canvas.clientWidth),height=Math.max(1,canvas.clientHeight),base=Math.min(width,height)*.84;
  const extentX=Math.max(...rotated.map(p=>Math.abs(p[0])),1e-6),extentY=Math.max(...rotated.map(p=>Math.abs(p[1])),1e-6);
  const fit=Math.min(width*.4/(base*extentX),height*.4/(base*extentY));
  return {target,yaw,pitch,zoom:clamp(Math.min(fit,Math.max(1,span/16000))*zoomFactor,.3,40)};
 }
 function requestCamera(){if(!cameraFrame)cameraFrame=requestAnimationFrame(animateCamera);}
 function updateCamera(){desired=calculateView();requestCamera();}
 function animateCamera(now){
  cameraFrame=0;
  if(lastDraw&&now-lastDraw<70){requestCamera();return;}
  const dt=lastDraw?Math.min(250,now-lastDraw):70,k=1-Math.exp(-dt/180);
  const next={target:view.target.map((v,i)=>v+(desired.target[i]-v)*k),yaw:view.yaw+angleDelta(view.yaw,desired.yaw)*k,pitch:view.pitch+(desired.pitch-view.pitch)*k,zoom:view.zoom+(desired.zoom-view.zoom)*k};
  const moving=Math.max(...next.target.map((v,i)=>Math.abs(v-desired.target[i])))>5e-5||Math.abs(angleDelta(next.yaw,desired.yaw))>.001||Math.abs(next.pitch-desired.pitch)>.001||Math.abs(next.zoom-desired.zoom)>.001;
  const changed=Math.max(...next.target.map((v,i)=>Math.abs(v-view.target[i])))>1e-7||Math.abs(angleDelta(view.yaw,next.yaw))>1e-6||Math.abs(next.pitch-view.pitch)>1e-6||Math.abs(next.zoom-view.zoom)>1e-6;
  if(changed||moving){view=moving?next:{...desired,target:[...desired.target]};lastDraw=now;render();}
  if(moving)requestCamera();else requestTraffic();
 }
const meta=document.getElementById('meta');
meta.textContent=`${model.name} · ${vertices.length} 顶点 · ${model.faces.length} 三角面`;
function camera(){
 const r=Math.min(devicePixelRatio||1,2), w=Math.max(1,Math.round(canvas.clientWidth*r)), h=Math.max(1,Math.round(canvas.clientHeight*r));
 const scale=Math.min(w,h)*.84*view.zoom;
 const project=point=>{
  const [x,y,z]=rotatePoint(point.map((v,i)=>v-view.target[i]),view.yaw,view.pitch);
  return [w/2+x*scale,h/2+y*scale,z];
 };
 return {r,w,h,scale,project};
}
// Index terrain triangles by their horizontal bounds for marker height queries.
const gridResolution=48;
const gridWidth=Math.max(1,max[0]-min[0]),gridDepth=Math.max(1,max[2]-min[2]);
const groundBuckets=Array.from({length:gridResolution*gridResolution},()=>[]);
const bucketX=x=>clamp(Math.floor((x-min[0])/gridWidth*gridResolution),0,gridResolution-1);
const bucketZ=z=>clamp(Math.floor((z-min[2])/gridDepth*gridResolution),0,gridResolution-1);
for(const face of model.faces){
 const points=face.map(i=>model.vertices[i]);
 const xs=points.map(p=>p[0]),zs=points.map(p=>p[2]);
 for(let iz=bucketZ(Math.min(...zs));iz<=bucketZ(Math.max(...zs));iz++){
  for(let ix=bucketX(Math.min(...xs));ix<=bucketX(Math.max(...xs));ix++)groundBuckets[iz*gridResolution+ix].push(points);
 }
}
function groundHeight(x,z){
 if(!Number.isFinite(x)||!Number.isFinite(z)||x<min[0]||x>max[0]||z<min[2]||z>max[2])return null;
 const ix=bucketX(x),iz=bucketZ(z);let result=null;
 for(const [a,b,c] of groundBuckets[iz*gridResolution+ix]){
  const denominator=(b[2]-c[2])*(a[0]-c[0])+(c[0]-b[0])*(a[2]-c[2]);
  if(Math.abs(denominator)<1e-9)continue;
  const u=((b[2]-c[2])*(x-c[0])+(c[0]-b[0])*(z-c[2]))/denominator;
  const v=((c[2]-a[2])*(x-c[0])+(a[0]-c[0])*(z-c[2]))/denominator;
  const t=1-u-v;
  if(u>=-1e-7&&v>=-1e-7&&t>=-1e-7){const height=u*a[1]+v*b[1]+t*c[1];result=result===null?height:Math.max(result,height);}
 }
 if(result!==null)return result;
 // Simplification can leave small gaps. Use the closest vertex in neighboring cells.
 let nearest=null,distance=Infinity;
 for(let dz=-1;dz<=1;dz++)for(let dx=-1;dx<=1;dx++){
  const bx=ix+dx,bz=iz+dz;if(bx<0||bx>=gridResolution||bz<0||bz>=gridResolution)continue;
  for(const triangle of groundBuckets[bz*gridResolution+bx])for(const p of triangle){
   const d=(p[0]-x)**2+(p[2]-z)**2;if(d<distance){distance=d;nearest=p[1];}
  }
 }
 return nearest;
}
function markerLabel(marker){
 const labels={airfield:'机场',bombing_point:'任务目标',defending_point:'防守点',capture_zone:'占领点',respawn_base_fighter:'战斗机出生点',respawn_base_bomber:'轰炸机出生点'};
 return labels[marker.type]||labels[marker.icon]||(marker.kind==='mission'?'任务点':'');
}
function renderGroundMarkers(markers,projectWorld,label,r,w,h){
 const projectSurface=(x,z)=>{const y=groundHeight(x,z);return y===null?null:projectWorld([x,y,z]);};
 const colorOf=marker=>typeof marker.color==='string'&&/^#[0-9a-f]{6}$/i.test(marker.color)?marker.color:'#f2eee2';
 const onScreen=p=>p&&p[0]>=-30*r&&p[0]<=w+30*r&&p[1]>=-30*r&&p[1]<=h+30*r;
 for(const marker of markers){
  if(marker.kind==='segment'){
   if(!marker.start||!marker.end)continue;
   const points=[];
   for(let i=0;i<=12;i++){
    const t=i/12,x=marker.start.x+(marker.end.x-marker.start.x)*t,z=marker.start.z+(marker.end.z-marker.start.z)*t;
    points.push(projectSurface(x,z));
   }
   if(!points.some(Boolean))continue;
   const trace=()=>{overlay.beginPath();let drawing=false;for(const p of points){if(!p){drawing=false;continue;}if(drawing)overlay.lineTo(p[0],p[1]);else{overlay.moveTo(p[0],p[1]);drawing=true;}}};
   trace();overlay.lineWidth=6*r;overlay.strokeStyle='#101719';overlay.stroke();
   overlay.lineWidth=3*r;overlay.strokeStyle=colorOf(marker);overlay.stroke();
   const p=points[6],name=markerLabel(marker);if(name&&onScreen(p))label(name,p[0],p[1],colorOf(marker));
   continue;
  }
  const p=projectSurface(marker.x,marker.z);if(!onScreen(p))continue;
  const size=(marker.kind==='mission'?6:3.5)*r,color=colorOf(marker);
  overlay.beginPath();
  if(marker.kind==='mission'){overlay.moveTo(p[0],p[1]-size);overlay.lineTo(p[0]+size,p[1]);overlay.lineTo(p[0],p[1]+size);overlay.lineTo(p[0]-size,p[1]);overlay.closePath();}
  else overlay.arc(p[0],p[1],size,0,Math.PI*2);
  overlay.fillStyle=color;overlay.fill();overlay.strokeStyle='#101719';overlay.lineWidth=1.3*r;overlay.stroke();
  if(marker.kind==='mission')label(markerLabel(marker),p[0],p[1],color);
 }
}
function renderTraffic(){
 overlayFrame=0;
 const {r,w,h,scale,project}=camera();
 if(traffic.width!==w||traffic.height!==h){traffic.width=w;traffic.height=h;}
 overlay.clearRect(0,0,w,h);
 const status=document.getElementById('flightStatus');
 if(!flight?.valid){status.textContent='等待当前地图的飞行数据';return;}
 const normal=p=>p.map((v,i)=>(v-center[i])/span);
 const projectWorld=p=>project(normal(p));
 const label=(text,x,y,color)=>{overlay.font=`${12*r}px system-ui`;overlay.fillStyle='#08121bdc';const width=overlay.measureText(text).width;overlay.fillRect(x+8*r,y-15*r,width+8*r,19*r);overlay.fillStyle=color;overlay.fillText(text,x+12*r,y-2*r);};
 const markers=Array.isArray(flight.markers)?flight.markers:[];
  if(document.getElementById('showMarkers').checked)renderGroundMarkers(markers,projectWorld,label,r,w,h);
  for(const plane of flight.planes||[]){
  if(![plane.x,plane.z].every(Number.isFinite))continue;
  const knownHeight=Number.isFinite(plane.altitude);
  const surface=groundHeight(plane.x,plane.z)??min[1];
   const altitude=knownHeight?plane.altitude:surface;
  const p=projectWorld([plane.x,altitude,plane.z]);
  const ground=projectWorld([plane.x,surface,plane.z]);
  const color=plane.player?'#ffe18b':plane.color||'#a4b8c8';
  if(knownHeight){overlay.strokeStyle=color+'88';overlay.lineWidth=r;overlay.setLineDash([4*r,4*r]);overlay.beginPath();overlay.moveTo(p[0],p[1]);overlay.lineTo(ground[0],ground[1]);overlay.stroke();overlay.setLineDash([]);}
  const heading=(Number.isFinite(plane.heading)?plane.heading:0)*Math.PI/180;
  const tilt=(Number.isFinite(plane.pitch)?plane.pitch:0)*Math.PI/180;
  const roll=(Number.isFinite(plane.roll)?plane.roll:0)*Math.PI/180;
  const markerSize=plane.player&&cameraMode==='follow'?32:15;
   const l=span*markerSize*r/scale;
  const forward=[Math.sin(heading)*Math.cos(tilt),Math.sin(tilt),Math.cos(heading)*Math.cos(tilt)];
  const right=[Math.cos(heading)*Math.cos(roll)+Math.sin(heading)*Math.sin(tilt)*Math.sin(roll),Math.cos(tilt)*Math.sin(roll),-Math.sin(heading)*Math.cos(roll)+Math.cos(heading)*Math.sin(tilt)*Math.sin(roll)];
  const point=(f,side)=>projectWorld([plane.x+l*(forward[0]*f+right[0]*side),altitude+l*(forward[1]*f+right[1]*side),plane.z+l*(forward[2]*f+right[2]*side)]);
  const shape=knownHeight?[point(1.1,0),point(-.6,-.8),point(-.25,0),point(-.6,.8)]:[point(.65,0),point(-.45,-.45),point(-.2,0),point(-.45,.45)];
  overlay.beginPath();overlay.moveTo(shape[0][0],shape[0][1]);for(const pt of shape.slice(1))overlay.lineTo(pt[0],pt[1]);overlay.closePath();overlay.fillStyle=color;overlay.fill();overlay.strokeStyle='#09131b';overlay.lineWidth=r;overlay.stroke();
  if(plane.player)label(`自机 ${knownHeight?Math.round(altitude)+' m':'高度未知'}`,p[0],p[1],color);
 }
 const own=(flight.planes||[]).find(p=>p.player);
 status.textContent=own?`自机高度 ${Number.isFinite(own.altitude)?Math.round(own.altitude)+' m':'—'} · 俯仰 ${Number.isFinite(own.pitch)?own.pitch.toFixed(1)+'°':'—'} · 横滚 ${Number.isFinite(own.roll)?own.roll.toFixed(1)+'°':'—'} · 其他飞机 ${(flight.planes||[]).length-1}（高度未知时贴图显示）`:'等待自机遥测';
}
function requestTraffic(){if(!overlayFrame)overlayFrame=requestAnimationFrame(renderTraffic);}
window.addEventListener('message',event=>{if(event.source!==window.parent||event.data?.type!=='dashboard-flight')return;flight=event.data;if(cameraMode!=='manual')updateCamera();requestTraffic();});
const faceColors=model.faces.map(face=>{
 const [a,b,c]=face.map(i=>vertices[i]);
 const u=b.map((v,i)=>v-a[i]),v=c.map((value,i)=>value-a[i]);
 const n=[u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]];
 const light=.46+.54*Math.abs((n[0]*.3+n[1]*.88+n[2]*.35)/(Math.hypot(...n)||1));
 const height=face.reduce((sum,i)=>sum+(model.vertices[i][1]-min[1])/heightRange,0)/3;
 return `rgb(${[62+height*88,118+height*39,83+height*40].map(x=>Math.round(x*light)).join(',')})`;
});
function render(){
 const r=Math.min(devicePixelRatio||1,2), w=Math.max(1,Math.round(canvas.clientWidth*r)),h=Math.max(1,Math.round(canvas.clientHeight*r));
 if(canvas.width!==w||canvas.height!==h){canvas.width=w;canvas.height=h;}
 const gradient=ctx.createLinearGradient(0,0,0,h);gradient.addColorStop(0,'#1e3545');gradient.addColorStop(1,'#101a23');ctx.fillStyle=gradient;ctx.fillRect(0,0,w,h);
 const projected=vertices.map(camera().project);
 requestTraffic();
 const mode=document.getElementById('mode').value;
 if(mode==='points'){
  ctx.fillStyle='#91e6bf';for(const p of projected){ctx.fillRect(p[0]-r,p[1]-r,2*r,2*r);}return;
 }
 const tris=[];
 for(let i=0;i<model.faces.length;i++){
  const pts=model.faces[i].map(index=>projected[index]);
  if(pts.every(p=>p[0]<0)||pts.every(p=>p[0]>w)||pts.every(p=>p[1]<0)||pts.every(p=>p[1]>h))continue;
  tris.push({i,pts,depth:(pts[0][2]+pts[1][2]+pts[2][2])/3});
 }
 tris.sort((a,b)=>b.depth-a.depth);
 for(const t of tris){
  ctx.beginPath();ctx.moveTo(t.pts[0][0],t.pts[0][1]);ctx.lineTo(t.pts[1][0],t.pts[1][1]);ctx.lineTo(t.pts[2][0],t.pts[2][1]);ctx.closePath();ctx.fillStyle=faceColors[t.i];ctx.fill();
  if(mode==='wire'){ctx.lineWidth=0.7*r;ctx.strokeStyle='#c7e4d55c';ctx.stroke();}
 }
}
canvas.addEventListener('pointerdown',e=>{canvas.setPointerCapture(e.pointerId);drag={x:e.clientX,y:e.clientY};});
 canvas.addEventListener('pointermove',e=>{
  if(!drag)return;
  const dx=-(e.clientX-drag.x)*.009,dy=(e.clientY-drag.y)*.009;drag={x:e.clientX,y:e.clientY};
  if(cameraMode==='manual')desired={...desired,yaw:desired.yaw+dx,pitch:clamp(desired.pitch+dy,.08,1.5)};
  else{orbitYaw+=dx;orbitPitch=clamp(orbitPitch+dy,-1.2,1.2);desired=calculateView();}
  requestCamera();
 });
 for(const event of ['pointerup','pointercancel'])canvas.addEventListener(event,()=>{drag=null;});
 canvas.addEventListener('wheel',e=>{
  e.preventDefault();const factor=Math.exp(-e.deltaY*.001);
  if(cameraMode==='manual')desired={...desired,zoom:clamp(desired.zoom*factor,.3,maxZoom)};
  else{zoomFactor=clamp(zoomFactor*factor,.25,8);desired=calculateView();}
  requestCamera();
 },{passive:false});
 document.getElementById('cameraMode').addEventListener('change',e=>{
  cameraMode=e.target.value;followRangeLabel.hidden=cameraMode!=='follow';orbitYaw=orbitPitch=0;zoomFactor=1;desired={...view,target:[...view.target]};updateCamera();
  if(window.parent!==window)window.parent.postMessage({type:'dashboard-camera-mode',mode:cameraMode},'*');
 });
 followRangeControl.addEventListener('change',()=>{followRange=Number(followRangeControl.value)||1200;zoomFactor=1;updateCamera();});
  document.getElementById('showMarkers').addEventListener('change',requestTraffic);
  document.getElementById('mode').addEventListener('change',render);
 document.getElementById('reset').addEventListener('click',()=>{orbitYaw=orbitPitch=0;zoomFactor=1;desired=initialView();updateCamera();});
 window.addEventListener('resize',()=>{render();updateCamera();});render();
 </script></html>'''


def main():
    parser = argparse.ArgumentParser(description='将自建地形或三角面 OBJ 转为独立网页')
    parser.add_argument('obj', nargs='?', type=Path, help='可选的自建 OBJ 或 ASCII PLY 模型')
    parser.add_argument('--export-obj', type=Path, help='导出完整三角网格为 OBJ')
    parser.add_argument('--export-ply', type=Path, help='导出完整三角网格为 ASCII PLY')
    parser.add_argument('-o', '--output', type=Path, default=Path('terrain_preview.html'))
    args = parser.parse_args()
    if args.obj:
        vertices, faces = read_mesh(args.obj)
        name = args.obj.name
    else:
        vertices, faces = sample_terrain()
        name = '自建测试地形'
    if len(faces) > 100000:
        parser.error('预览器支持至多 100000 个三角面')
    if args.export_obj:
        write_obj(args.export_obj, vertices, faces)
    if args.export_ply:
        write_ply(args.export_ply, vertices, faces)
    model = json.dumps({'name': name, 'vertices': vertices, 'faces': faces}, ensure_ascii=True, separators=(',', ':'), allow_nan=False).replace('<', '\\u003c')
    args.output.write_text(HTML.replace('__MODEL__', model), encoding='utf-8')
    print(f'{len(vertices)} vertices, {len(faces)} triangles -> {args.output.resolve()}')


if __name__ == '__main__':
    main()
