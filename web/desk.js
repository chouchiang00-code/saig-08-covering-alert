"use strict";
const $=id=>document.getElementById(id);
const esc=value=>String(value??"").replace(/[&<>"']/g,ch=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
const glyph={
  scan:"M3 9V5a2 2 0 0 1 2-2h4m6 0h4a2 2 0 0 1 2 2v4M3 15v4a2 2 0 0 0 2 2h4m6 0h4a2 2 0 0 0 2-2v-4M3 12h18M8 8h8M8 16h8",
  history:"M4 4v6h6M4 10a8.5 8.5 0 1 1 .3 5M12 7v5l4 2",report:"M5 3h10l4 4v14H5zM15 3v5h4M9 17v-3m3 3v-6m3 6v-4",
  chev:"m6 9 6 6 6-6",left:"m15 6-6 6 6 6",right:"m9 6 6 6-6 6",minus:"M5 12h14",plus:"M5 12h14M12 5v14",x:"M6 6l12 12M6 18 18 6",
  eye:"M2 12c5-9 15-9 20 0-5 9-15 9-20 0ZM15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0",
  image:"M3 4h18v16H3zM3 17l6-6 4 4 3-3 5 5M17 8a1.6 1.6 0 1 1-3.2 0A1.6 1.6 0 1 1 17 8",
  grid:"M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",folder:"M3 6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v10H3ZM3 10h18",
  play:"M7 4v16l13-8z",cycle:"M4 4v6h6M4 10a8.5 8.5 0 0 1 15-3M20 20v-6h-6m6 0a8.5 8.5 0 0 1-15 3",
  undo:"M4 5v6h6M4 11l4-4a7 7 0 1 1 3 12",time:"M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M12 7v5l4 2",
  focus:"M3 9V3h6m6 0h6v6M3 15v6h6m6 0h6v-6M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0",zoom:"M9 4H4v5M15 4h5v5M4 15v5h5m6 0h5v-5",
  layers:"m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5",signal:"M2 13h4l3-8 5 14 3-9 2 3h3",
  code:"m8 6-6 6 6 6m8-12 6 6-6 6M14 4l-4 16",export:"M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
  review:"m4 12 5 5L20 6M4 18v3h16v-3",tray:"M3 13 6 5h12l3 8v6H3zM3 13h5l2 3h4l2-3h5",lock:"M5 10h14v11H5zM8 10V7a4 4 0 1 1 8 0v3m-4 4v3",
  parcel:"m12 2 9 5v10l-9 5-9-5V7zM3 7l9 5 9-5m-9 5v10M8 4.5l9 5v4"
};
function ico(key){return '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linejoin="round" stroke-linecap="round"><path d="'+glyph[key]+'"/></svg>'}
document.querySelectorAll("i[data-icon]").forEach(el=>el.innerHTML=ico(el.dataset.icon));
const icon=key=>'<i data-icon="'+key+'">'+ico(key)+'</i>';
const fmt=n=>Number(n).toLocaleString("zh-CN",{maximumFractionDigits:1});
const timeLabel=t=>t?t.slice(0,19).replace("T"," "):"未提供";
const kv=items=>'<dl class="key-values">'+items.map(([k,v])=>'<dt>'+esc(k)+'</dt><dd>'+esc(v)+'</dd>').join("")+'</dl>';
const pre=data=>'<pre>'+esc(JSON.stringify(data,null,2))+'</pre>';
const tabular=(headers,rows)=>'<div class="table-wrap"><table><thead><tr>'+headers.map(x=>'<th>'+esc(x)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(x=>'<td>'+esc(x)+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
let state=null, input=null, run=null, simulation=null, frameIdx=0, busy=false, displayBoxes=true, eventId=null, edited=false, toastTimer, clockTimer, apiPending=false, changingGate=false;
const defaultMessage="默认关闭提示。手动启用后，仅在设定时段内生成待复核记录。";
function notice(value){$("notice-msg").textContent=value; $("notice").hidden=!value;if(value)window.scrollTo({top:0,behavior:"smooth"})}
function toast(message){clearTimeout(toastTimer);$("toast").textContent=message;$("toast").hidden=false;toastTimer=setTimeout(()=>$("toast").hidden=true,3200)}
function show(title,html,size=""){
 const d=$("dialog");$("dialog-title").textContent=title;$("dialog-body").innerHTML=html;d.className=size;
 if(!d.open)d.showModal();d.scrollTop=0;
}
function closeDialog(){$("dialog").close()}
$("close-dialog").onclick=closeDialog;
$("dismiss").onclick=()=>notice("");
async function api(path,body=null,method=body===null?"GET":"POST"){
 const opts={method,headers:{"X-Desk-08":"local"},cache:"no-store"};
 if(body!==null){if(body instanceof FormData)opts.body=body;else{opts.headers["Content-Type"]="application/json";opts.body=JSON.stringify(body)}}
 const res=await fetch("/api/"+path,opts);
 const val=await res.json().catch(()=>({error:"服务响应异常，请检查本机服务"}));
 if(!res.ok)throw Error(val.error||val.detail||"操作失败，请重试");
 return val
}
const guarded=fn=>async(...args)=>{try{return await fn(...args)}catch(e){if($("dialog").open)closeDialog();notice(e.message||String(e))}};
function requestId(){return crypto.randomUUID().replaceAll("-","")}
function getDwell(){const n=Number($("threshold").value);if(!Number.isFinite(n)||n<1||n>180)throw Error("请输入 1 至 180 秒的停留阈值");return n}
function selectTab(name){
 document.querySelectorAll(".page").forEach(el=>el.hidden=el.id!==name);
 document.querySelectorAll("nav button").forEach(el=>el.classList.toggle("selected",el.dataset.tab===name));
 if(name==="history")guarded(refreshHistory)()
}
document.querySelectorAll("nav button").forEach(el=>el.onclick=()=>selectTab(el.dataset.tab));
$("to-history").onclick=()=>selectTab("history");
function displayGate(g,initial=false){
 $("power").setAttribute("aria-checked",g.enabled);
 $("power").setAttribute("aria-label",g.enabled?"关闭提示":"手动开启提示");
 document.querySelector(".shift").classList.toggle("active",g.active);
 $("gate-state").textContent=g.status;
 const count=new Date(g.remaining*1000).toISOString().slice(11,19);
 $("gate-caption").textContent=g.active?"剩余 "+count+" · 到期关闭":g.enabled?"距开始 "+count:"只分析图片，不生成提示";
 if(initial||(!edited&&!["start","end"].includes(document.activeElement?.id))){$("start").value=g.start;$("end").value=g.end}
 $("apply").hidden=!(edited&&g.enabled);
 $("clock").textContent=g.now.slice(11,19);
 $("date").textContent=g.now.slice(0,10)+" · 北京";
 if(g.audit_error)notice(g.audit_error)
}
function editShift(){edited=true;$("apply").hidden=!state?.gate.enabled}
$("start").oninput=$("end").oninput=editShift;
$("quick").onclick=()=>{
 if(!state)return;
 const t=Date.parse(state.gate.now)+8*3600000;
 $("start").value=new Date(t-5000).toISOString().slice(11,19);
 $("end").value=new Date(t+1800000).toISOString().slice(11,19);
 editShift();toast(state.gate.enabled?"请点击应用新时段":"时间已填好，请手动开启提示")
};
async function changeGate(enabled){
 if(changingGate)return;
 changingGate=true;$("power").disabled=$("apply").disabled=true;
 try{
  notice("");
  const g=await api("schedule",{enabled,start:$("start").value,end:$("end").value});
  edited=false;state.gate=g;displayGate(g,true);
  toast(g.active?"提示已开启，本轮开始计时":g.enabled?"已设置。时段外不会生成提示":"已关闭，正在分析的批次不再生成提示")
 }finally{changingGate=false;$("power").disabled=$("apply").disabled=false}
}
$("power").onclick=guarded(()=>changeGate(!state?.gate.enabled));
$("apply").onclick=guarded(()=>changeGate(true));
$("minus").onclick=()=>$("threshold").value=Math.max(1,Number($("threshold").value)-1);
$("plus").onclick=()=>$("threshold").value=Math.min(180,Number($("threshold").value)+1);
$("gate-log").onclick=guarded(async()=>{
 const rows=await api("gate-log");
 show("值班记录与时段规则",'<div class="callout"><p>北京时间，含开始时刻，不含结束时刻。支持跨午夜，每次手动开启仅有效一班。到期、重新设置或重启都会清空计时。</p><p>单图以本次服务时段为准。真实图组要求采集时刻落在本次手动启用后，且不晚于当前时刻。合成图组按 CSV 相对秒数回放，不能延长服务时段。</p></div>'+tabular(["时间","操作","时段","操作端"],rows.map(r=>[timeLabel(r.at),r.action,r.start+" 至 "+r.end,r.operator])))
});
async function poll(){
 if(apiPending)return;
 apiPending=true;
 try{
  const s=await api("state");
  if(changingGate)return;
  $("power").disabled=false;
  displayGate(s.gate,!state);
  state=s;
  $("status-dot").className="dot "+(s.vision.loaded?"ready":s.vision.error?"error":"");
  $("model-state").textContent=s.vision.loaded?"模型就绪 · CPU":s.vision.error?"模型未加载":"加载本地模型";
  $("sim-banner").hidden=!s.simulation;
  if(s.vision.error&&$("notice").hidden)notice(s.vision.error);
  if(s.progress&&busy){
   $("busy-title").textContent=s.progress.stage;
   $("busy-count").textContent=s.progress.done+" / "+s.progress.total;
   $("busy-track").max=s.progress.total;$("busy-track").value=s.progress.done
  }
 }catch(e){$("power").disabled=true;$("model-state").textContent="本机服务未连接";$("status-dot").className="dot error";$("gate-state").textContent="状态未知";$("gate-caption").textContent="无法连接服务，请检查启动窗口";
 }finally{apiPending=false;clockTimer=setTimeout(poll,busy?400:1000)}
}

function freeInput(){if(input?.url?.startsWith("blob:"))URL.revokeObjectURL(input.url);input=null}
function setCurrent(next){
 freeInput();input=next;run=null;simulation=null;eventId=null;frameIdx=0;notice("");render();selectTab("bench")
}
$("change").onclick=()=>{$("pick-image").value="";$("pick-image").click()};
$("group").onclick=()=>{
 show("导入有序图组",'<div class="callout"><p>选择同一目录的图片和 UTF-8 时间索引 CSV。每个图组保持同一场景、点位和时间来源，序号与时间严格递增。图片间隔超过 3 秒会重新计时。</p></div><p>支持 JPG、PNG、静态 WebP，每批至多 80 张。请勿导入视频、监控图片或其截帧。<br>索引需填写 7 列，时间必须带时区。</p><pre>sequence_id,frame_id,relative_path,captured_at,site_id,site_name,time_source\nG01,1,001.png,2026-12-19T10:00:00+08:00,D08,模拟点位,simulated</pre><p>AI 合成时基填写 simulated。真实拍摄填写 captured，关闭期间的图片不补发提示。</p><div class="footer-actions"><button class="action" id="csv-template">下载示例 CSV</button><button class="action" id="multi">选图片与 CSV</button><button class="action accent" id="directory">选择目录</button></div>');
 $("directory").onclick=()=>{$("pick-group").value="";$("pick-group").click()};
 $("multi").onclick=()=>{$("pick-list").value="";$("pick-list").click()};
 $("csv-template").onclick=()=>{const content="\uFEFFsequence_id,frame_id,relative_path,captured_at,site_id,site_name,time_source\r\n"+Array.from({length:9},(_,i)=>"G01,"+(i+1)+",frame-0"+(i+1)+".png,2026-12-19T10:00:0"+i+"+08:00,D08,模拟点位,simulated").join("\r\n");const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([content],{type:"text/csv"}));a.download="图片时间索引.csv";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)}
};
let pendingFiles=null;
function confirmFiles(files,index){
 const paths=files.map(f=>f.webkitRelativePath?f.webkitRelativePath.split("/").slice(1).join("/"):f.name);
 show("确认素材来源",'<div class="callout"><p>'+esc(files.length===1?files[0].name:files.length+" 张图片 · "+index.name)+'</p><p>仅处理明确授权的非监控静态图。不接受监控截帧。图片与复核结果只存本机，可在历史记录清理图像副本。</p></div><div class="file-types"><label for="source-kind">素材来源</label><select id="source-kind"><option value="">选择已确认的来源</option><option value="ai">已标明的 AI 合成图</option><option value="public">许可明确的公开非监控图</option><option value="consented">本人同意的自摄图</option></select></div>'+(index?"":'<div class="inline"><label>点位编号<input id="site-id" value="S08" maxlength="64"></label><label>点位名称<input id="site-name" value="本机测试点" maxlength="64"></label></div>')+'<div class="footer-actions"><button class="action" id="cancel-input">取消</button><button class="action accent" disabled id="confirm-source">确认导入</button></div>');
 $("source-kind").onchange=()=>$("confirm-source").disabled=!$("source-kind").value;
 $("cancel-input").onclick=closeDialog;
 $("confirm-source").onclick=()=>{const next={source:$("source-kind").value,files,paths,index,site:$("site-id")?.value,name:$("site-name")?.value,url:URL.createObjectURL(files[0]),count:files.length,label:files.length===1?files[0].name:files.length+" 张 · 以 CSV 顺序为准"};closeDialog();setCurrent(next)}
}
function importFiles(list){
 if(!list.length)return;
 const all=Array.from(list), csv=all.filter(f=>/\.csv$/i.test(f.name));
 const files=all.filter(f=>/\.(jpe?g|png|webp)$/i.test(f.name));
 if(!files.length||files.length>80||csv.length>1)throw Error("每批请选择 1 至 80 张图片，最多包含 1 份 CSV");
 if(all.some(f=>/\.(avi|mov|mp4|m4v|wmv|mkv|gif|webm|mpeg|mpg|flv)$/i.test(f.name)))throw Error("不接受视频或动画文件，请使用合规静态图片");
 if(files.some(f=>f.size>14*1024*1024)||files.reduce((sum,f)=>sum+f.size,0)>128*1024*1024)throw Error("单张不超过 14 MB，单批不超过 128 MB");
 if(files.length>1&&!csv.length){
  pendingFiles=files;show("补充时间索引",'<p>已选择 '+files.length+' 张图片。请补充 CSV，以采集时间和点位建立组内顺序。</p><div class="footer-actions"><button id="choose-index" class="action accent">选择 CSV</button></div>');
  $("choose-index").onclick=()=>{$("pick-csv").value="";$("pick-csv").click()};return
 }
 confirmFiles(files,csv[0])
}
["pick-image","pick-group","pick-list"].forEach(k=>$(k).onchange=guarded(e=>importFiles(e.target.files)));
$("pick-csv").onchange=guarded(e=>{if(pendingFiles&&e.target.files[0])confirmFiles(pendingFiles,e.target.files[0]);pendingFiles=null});
$("viewer-area").ondragover=e=>e.preventDefault();
$("viewer-area").ondrop=guarded(e=>{e.preventDefault();if(!busy)importFiles(e.dataTransfer.files)});
function lockUI(value){
 busy=value;$("busy").hidden=!value;
 for(const k of ["change","group","reset","minus","plus","threshold"])$(k).disabled=value;
 $("analyze").disabled=value||!input||!!run;$("force").disabled=value||(!input&&!run)||!!run?.cleared;
 $("recalc").disabled=value||!run;
 if(value){$("busy-title").textContent="正在校验";$("busy-count").textContent="";$("busy-track").removeAttribute("value")}
}
function useRun(data,idx=null,eid=null){
 run=data;eventId=eid||run.events[0]?.id||null;simulation=null;
 frameIdx=idx??run.events[0]?.idx??(run.frames.length-1);
 $("threshold").value=run.parameters.dwell;selectTab("bench");render()
}
async function analyze(force){
 if(busy||(!input&&!run))return;
 const dwell=getDwell(),request_id=requestId();
 notice("");lockUI(true);
 try{
  const t=performance.now();let value;
  if(run){
   value=await api("runs/"+run.id+"/repeat",{request_id,dwell})
  }else{
   const form=new FormData();
   form.append("dwell",String(dwell));form.append("force",String(!!force));form.append("request_id",request_id);
   {
    form.append("source_kind",input.source);form.append("paths",JSON.stringify(input.paths));
    input.files.forEach(f=>form.append("files",f,f.name));
    if(input.index)form.append("index",input.index,input.index.name);
    if(input.site)form.append("site_id",input.site);
    if(input.name)form.append("site_name",input.name)
   }
   value=await api("analyze",form)
  }
  value.local_roundtrip_ms=performance.now()-t;
  useRun(value);await refreshHistory();toast("已保存 "+value.count+" 张图片的分析结果，新增 "+value.events.length+" 条提示")
 }finally{lockUI(false);renderTimeline()}
}
$("analyze").onclick=guarded(()=>analyze(false));
$("force").onclick=guarded(()=>analyze(true));
$("reset").onclick=()=>{setCurrent(null);$("threshold").value=5;toast("已复位本轮，原图、历史和当前时段均保留")};
$("recalc").onclick=guarded(async()=>{
 if(!run)return;
 simulation=await api("runs/"+run.id+"/recalculate",{dwell:getDwell()});
 frameIdx=simulation.hypothetical[0]?.at??(run.frames.length-1);
 render();toast("规则复算完成。保留原始提示及复核记录，不新增事件")
});

const frame=()=>run?.frames[frameIdx];
const result=()=>simulation?.results[frameIdx]||frame()?.result;
const params=()=>simulation?.parameters||run?.parameters;
function moveTo(idx){
 if(!run||idx<0||idx>=run.count)return;frameIdx=idx;
 const matching=run.events.find(e=>e.idx===idx);if(matching&&!run.events.find(e=>e.id===eventId&&e.idx===idx))eventId=matching.id;
 render()
}
$("back").onclick=()=>moveTo(frameIdx-1);
$("forward").onclick=()=>moveTo(frameIdx+1);
document.addEventListener("keydown",e=>{
 if($("dialog").open||$("bench").hidden||/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)||busy)return;
 if(e.key==="ArrowLeft")moveTo(frameIdx-1);if(e.key==="ArrowRight")moveTo(frameIdx+1)
});
$("overlay-btn").onclick=()=>{
 displayBoxes=!displayBoxes;$("overlay-btn").setAttribute("aria-pressed",String(displayBoxes));$("overlay-btn").querySelector("span").textContent=displayBoxes?"显示依据":"依据已隐藏";draw()
};
function draw(){
 const photo=$("photo"),cv=$("overlay"),f=frame(),r=result();
 const width=cv.clientWidth,height=cv.clientHeight;
 if(!width||!height)return;
 const dpr=Math.min(2,window.devicePixelRatio||1);cv.width=width*dpr;cv.height=height*dpr;
 if(!displayBoxes||!f||!f.image||!photo.naturalWidth||!r)return;
 const c=cv.getContext("2d");c.scale(dpr,dpr);
 const [w,h]=f.raw.size,s=Math.min(width/w,height/h),ox=(width-w*s)/2,oy=(height-h*s)/2;
 const colors={person:"#53ebce",head:"#ffcd78",parcel:"#79b9ff"};
 function box(rect,label,color,dash=false,side=0){
  if(!rect)return;let [a,b,x,y]=rect,px=ox+a*s,py=oy+b*s,bw=(x-a)*s,bh=(y-b)*s;
  c.save();c.strokeStyle=color;c.lineWidth=1.7;c.setLineDash(dash?[5,4]:[]);c.strokeRect(px,py,bw,bh);c.setLineDash([]);
  if(label){
   c.font="600 12px 'Microsoft YaHei UI',sans-serif";
   const tw=c.measureText(label).width+14,th=22;
   const left=!side&&py<th+2&&px>=tw+8;
   const lx=Math.max(2,Math.min(width-tw-2,left?px-tw-6:side?px+bw+6:px)),ly=Math.max(2,Math.min(height-th-1,(side||left)?py:py>=th+2?py-th:py+bh-th-4));
   c.fillStyle=color;c.beginPath();c.roundRect(lx,ly,tw,th,4);c.fill();
   c.fillStyle="#0b1b25";c.fillText(label,lx+7,ly+15)
  }
  c.restore()
 }
 const indices=[...new Set([...r.covers.map(o=>o.person),...r.parcels.map(o=>o.person)])];
 for(const idx of indices){
  const p=f.raw.persons[idx];if(!p)continue;
  box(p.box,"人体 "+p.score.toFixed(2),colors.person)
 }
 for(const o of r.covers){
  if(o.box)box(o.box,o.direct?"局部遮挡证据":"局部分析区",colors.head,true,1)
 }
 for(const x of r.parcels){
  box(x.box,"包裹候选 "+x.detector.toFixed(2),colors.parcel);
  for(const [px,py] of x.contact_points||[]){
   c.strokeStyle="#101e2b";c.lineWidth=2;c.fillStyle="#ffcc76";c.beginPath();c.arc(ox+px*s,oy+py*s,4.5,0,Math.PI*2);c.fill();c.stroke()
  }
 }
}
$("photo").onload=draw;
$("photo").onerror=()=>{if(!$("image-plane").hidden)notice("预览失败，请核对图片格式或历史证据是否已清理")};
new ResizeObserver(draw).observe($("viewer-area"));
$("zoom-btn").onclick=$("photo").onclick=()=>{
 if(!$("photo").getAttribute("src"))return;
 show(run?"原始画面 · 已去除隐私元数据":"放大查看 · 当前画面",'<img alt="放大画面" class="zoom-image" src="'+esc($("photo").getAttribute("src"))+'">',"picture")
};
function renderTimeline(){
 const film=$("film");
 $("back").disabled=!run||frameIdx===0||busy;$("forward").disabled=!run||frameIdx===run.count-1||busy;
 $("pos").textContent=run?(frameIdx+1)+" / "+run.count:"— / —";
 if(!run){
  $("timeline-caption").textContent=input?"导入 "+input.count+" 张":"等待导入";
  film.innerHTML='<span class="subtle">'+(input?"开始分析后，可点击缩略图逐张核对证据。":"单图可以识别携带关系。全脸遮挡需多张同点位图片证明持续停留。")+'</span>';return
 }
 const f=frame();
 $("timeline-caption").textContent=(f.time_source==="simulated"?"模拟时间 · ":f.time_source==="captured"?"采集时间 · ":"单张图片 · ")+(f.captured_at?f.captured_at.slice(11,19):"无连续时基");
 const old=film.scrollLeft;
 film.innerHTML=run.frames.map((v,i)=>{
  const r=simulation?.results[i]||v.result,n=r.fired.length>0;
  const caption=n?"触发":v.time_source==="single"?"单图":"+"+fmt(v.offset)+"s";
  return '<button type="button" aria-label="第 '+(i+1)+' 张，'+esc(r.status)+'" title="'+esc(v.relative_path+' · '+r.message)+'" data-pos="'+i+'" class="frame-thumb '+(n?"alert ":"")+(i===frameIdx?"selected":"")+'">'+(v.image?'<img src="'+esc(v.image)+'" loading="lazy" alt="">':'')+'<span>'+String(v.frame_id).padStart(2,"0")+' · '+caption+'</span></button>'
 }).join("");
 film.scrollLeft=old;
 const sel=film.querySelector(".selected");
 if(sel){const a=sel.getBoundingClientRect(),b=film.getBoundingClientRect();if(a.right>b.right-10||a.left<b.left+10)film.scrollLeft+=a.left-b.left-20}
}
$("film").onclick=e=>{const item=e.target.closest("[data-pos]");if(item&&!busy)moveTo(Number(item.dataset.pos))};
function ruleCard(kind,title,score,reason,extra="",focus=false){
 return '<div class="evidence-item '+(focus?"focus":"")+'"><div class="inline">'+icon(kind)+'<strong>'+esc(title)+'</strong><span class="score">'+esc(score)+'</span></div><p>'+esc(reason)+'</p>'+extra+'</div>'
}
function renderSummary(){
 const f=frame(),r=result(),info=$("summary"),mode=$("run-mode");
 mode.className="pill";
 if(!f){
  mode.textContent=input?"待分析":"待导入";
  info.innerHTML='<h2>'+(input?"已选择 "+input.count+" 张图片":"尚未分析")+'</h2><p>'+(input?"点击开始分析。每轮都会重新计算图像证据。":defaultMessage)+'</p>';
  $("reasons").innerHTML=ruleCard("focus","全脸遮挡持续停留","—","局部覆盖物证据与同点位连续观察同时满足，才进入复核。")+ruleCard("parcel","超大件包裹携带","—","分别核对相对人体尺度、箱体位置和手部接触。");
  $("analysis-meta").innerHTML='<div class="inline"><span>时段外不新增提示</span><span>默认阈值 5 秒</span></div>';return
 }
 const fired=r.fired.length>0;
 const flagged=r.covers.some(v=>v.direct);
 const inhibited=!r.allowed;
 const reviewed=fired&&!simulation&&run.events.filter(e=>e.idx===frameIdx).every(e=>e.reviews.length>0);
 const status=inhibited?"本帧已抑制":reviewed?"本帧已复核":fired?(simulation?"符合规则":"有待复核提示"):r.unknown?"证据不足":flagged?"持续观察":"本帧未提示";
 mode.textContent=simulation?"规则复算":run.forced?"强制重推":"本机推理";
 mode.className="pill "+(simulation?"warm":"cool");
 info.innerHTML='<h2 class="'+(fired?"attention":inhibited||r.unknown?"":"clear")+'">'+status+'</h2><p>'+esc(reviewed?'已保存复核结论和原始提示依据':r.message)+'</p>';
 const cover=r.covers.find(o=>o.state==="达到条件")||[...r.covers].sort((a,b)=>Number(b.direct)-Number(a.direct)||b.held_s-a.held_s)[0];
 const pkg=r.parcels[0],dwell=params().dwell;
 let more="",coverScore="—",cReason="未检出可分析的局部区域";
 if(cover){
  coverScore=cover.direct&&r.allowed?fmt(cover.held_s)+" / "+fmt(dwell)+" 秒":cover.direct?"覆盖候选":"未触发";
  cReason=cover.reason;
  if(cover.direct&&r.allowed)more='<div class="meter"><i style="width:'+Math.min(100,cover.held_s*100/dwell)+'%"></i></div>';
  more+='<div class="metric"><span>局部余弦 '+cover.cosine.toFixed(3)+'</span><span>对照差 '+(cover.margin>0?"+":"")+cover.margin.toFixed(3)+'</span></div>'
 }
 const pScore=pkg?pkg.size_basis==="躯干与双侧承托"?"肩宽比 "+pkg.width_vs_shoulders.toFixed(2):pkg.size_basis==="面积与双侧接触"?"面积比 "+pkg.area_ratio.toFixed(2):"长边比 "+pkg.edge_ratio.toFixed(2):"—";
 const pReason=pkg?pkg.reason:f.raw.grounding?"物体检测未发现可靠包裹框":r.unknown?"人体或图像证据不足":"未发现足够的携带候选证据";
 const pMore=pkg?'<div class="metric"><span>检测分 '+pkg.detector.toFixed(3)+'</span><span>'+pkg.wrist_count+' 个腕点接触 · '+esc(pkg.motion)+'</span></div>':"";
 $("reasons").innerHTML=ruleCard("focus","全脸遮挡持续停留",coverScore,cReason,more,r.fired.includes("cover"))+ruleCard("parcel","超大件包裹携带",pScore,pReason,pMore,r.fired.includes("parcel"));
 $("analysis-meta").innerHTML='<div class="inline"><span>本帧推理 <em>'+fmt(f.raw.total_ms)+' ms</em></span><span>全批分析 <em>'+fmt(run.duration_ms/1000)+' s</em></span></div>'+(simulation?'<button id="show-original" class="text">仅复算，不新增事件 · 返回原记录</button>':'');
 if(simulation)$("show-original").onclick=()=>{simulation=null;$("threshold").value=run.parameters.dwell;render()}
}
function render(){
 const f=frame(),url=f?.image||(!run&&input?.url);
 $("empty").hidden=!!(input||run);$("image-plane").hidden=!url;$("cleared").hidden=!run?.cleared;
 $("source-pill").textContent=f?(run.source_kind==="ai"?"AI 合成":run.source_kind==="public"?"公开授权":"自摄授权"):input?.source==="ai"?"AI 合成":"本机离线";
 $("view-meta").textContent=f?f.site_name+" / "+f.site_id+" · "+f.raw.size.join(" × "):input?.label||"";
 $("file-label").textContent=f?f.relative_path+" · "+(f.time_source==="simulated"?"模拟时基":f.time_source==="single"?"无时基":timeLabel(f.captured_at)):input?.label||"仅供导师席私下复验";
 $("zoom-btn").disabled=!url;$("overlay-btn").disabled=!f||!url;
 if(url){if($("photo").getAttribute("src")!==url)$("photo").src=url;else draw()}else $("photo").removeAttribute("src");
 $("details").disabled=$("export").disabled=!run;
 lockUI(busy);renderSummary();renderTimeline();renderReview();requestAnimationFrame(draw)
}

function renderReview(){
 const node=$("review-pane"),evt=run?.events.find(e=>e.id===eventId);
 $("review-count").textContent=(run?.events.length||0)+" 条提示";
 if(!evt||simulation){
  node.innerHTML='<div class="placeholder">'+(simulation?"复算为只读预览，不写入复核队列。":run?"本轮没有提示记录。":"提示生成后，可在此复核并保留备注。")+'</div>';
  return
 }
 const last=evt.reviews[0];
 const choices=["需关注","误报","无法判断"];
 let picked=last?.status||"";
 node.innerHTML=(run.events.length>1?'<select id="pick-event" aria-label="选择事件">'+run.events.map(e=>'<option value="'+esc(e.id)+'" '+(e.id===evt.id?"selected":"")+'>'+(e.idx+1)+' · '+esc(e.title)+'</option>').join("")+'</select>':'')+
  '<div class="inline"><button class="text mono" id="ev-focus" title="回到提示画面">'+esc(evt.id)+'</button><span class="pill '+(last?"cool":"warm")+'">'+esc(evt.status)+'</span></div>'+
  '<small>'+esc(evt.title)+' · 第 '+(evt.idx+1)+' 张 · '+esc(evt.site_name)+'</small>'+
  '<form id="review-form"><div class="review-choices">'+choices.map(c=>'<button type="button" data-choice="'+c+'" class="action '+(picked===c?"selected":"")+'">'+c+'</button>').join("")+'</div>'+
  '<div><input id="review-note" type="text" maxlength="300" aria-label="复核备注" placeholder="可选备注，请勿记录身份信息" value="'+esc(last?.note||"")+'"><button class="action compact" id="save-review" type="submit" '+(picked?"":"disabled")+'>保存复核</button></div></form>'+
  (last?'<small>已保存 · '+esc(timeLabel(last.created))+' <button id="review-log" class="text">查看 '+evt.reviews.length+' 次记录</button></small>':"");
 if($("pick-event"))$("pick-event").onchange=e=>{eventId=e.target.value;moveTo(run.events.find(x=>x.id===eventId).idx)};
 $("ev-focus").onclick=()=>moveTo(evt.idx);
 node.querySelectorAll("[data-choice]").forEach(el=>el.onclick=()=>{picked=el.dataset.choice;node.querySelectorAll("[data-choice]").forEach(x=>x.classList.toggle("selected",x===el));$("save-review").disabled=false});
 $("review-form").onsubmit=guarded(async e=>{
  e.preventDefault();if(!picked)return;
  $("save-review").disabled=true;
  try{
   const saved=await api("events/"+evt.id+"/review",{status:picked,note:$("review-note").value});
   if(saved.id===run?.id){run=saved;renderSummary();renderReview()}
   toast("复核已写入本机 SQLite");await refreshHistory()
  }finally{if($("save-review"))$("save-review").disabled=false}
 });
 if(last)$("review-log").onclick=()=>show("复核记录 · "+evt.id,tabular(["时间","人工结论","备注"],evt.reviews.map(r=>[timeLabel(r.created),r.status,r.note||"—"])))
}
function modelsTable(vision,timings={}){
 return tabular(["模型及版本","输入尺寸","本帧耗时"],vision.models.map(m=>{
  const k=Object.keys(timings).find(key=>m.name.startsWith(key));
  return [m.name+" · "+m.version,m.input,k?fmt(timings[k])+" ms":"本帧未调用"]
 }))
}
function modelChecks(vision){
 return '<details><summary>权重文件与 SHA-256 校验值</summary>'+kv(vision.models.map(m=>[m.file,m.sha256]).concat(Object.entries(vision.auxiliary)))+'</details>'+
 '<details><summary>提示词、标签映射与候选阈值</summary>'+kv([["物体查询",vision.ground_prompt],...Object.entries(vision.labels)])+pre(vision.ground_thresholds)+pre(vision.text_prompts)+'</details>'
}
$("models").onclick=()=>{
 if(!state)return;
 const v=state.vision;
 show("本机模型与运行状态",'<div class="callout"><p>'+esc(v.error||[v.loaded?"权重已校验并加载":"正在加载权重",v.device,v.runtime,"加载 "+fmt(v.load_ms)+" ms"].join(" · "))+'</p></div>'+tabular(["本地权重","版本","输入"],v.models.map(m=>[m.name,m.version,m.input]))+modelChecks(v)+
 '<p>所有图片与模型均在本机处理。缺失权重时，请将按 README 获取的对应模型文件放入 weights 文件夹，再点击重新检查。</p><div class="footer-actions"><button id="reload-model" class="action accent">重新检查模型</button></div>',"wide");
 $("reload-model").onclick=guarded(async()=>{$("reload-model").disabled=true;await api("reload",{});closeDialog();notice("");toast("本地模型已就绪")})
};
$("details").onclick=()=>{
 const f=frame();if(!f)return;
 const r=result(),v=run.models,t=f.raw.timings_ms, gate=run.gate.admission;
 const details=[
  ["请求编号",run.request_id],["批次编号",run.id],["执行方式",simulation?"规则复算，不运行模型":run.forced?"强制重新推理":"新输入，实际推理"],
  ["来源与时间",f.time_source==="simulated"?"合成时基 "+timeLabel(f.captured_at)+" · UTC+08:00":f.time_source==="single"?"独立单图，不推定采集时刻":f.captured_at],
  ["组 / 点位 / 序号",f.sequence_id+" / "+f.site_id+" / "+f.frame_id],["手动开关",gate.status+" · "+gate.start+" 至 "+gate.end+" · "+gate.timezone],
  ["时段校验",simulation&&!r.allowed?"原时段已变更或结束，复算不产生提示":f.allowed?"已通过":f.blocked],["执行设备",v.device+" · "+v.runtime+" · "+v.threads+" 线程"],
  ["本帧耗时","预处理 "+fmt(f.input_ms)+" ms · 模型及坐标还原 "+fmt(f.raw.total_ms)+" ms"],
  ["整组规则",fmt(run.gate.rule_ms)+" ms"],["状态变化",r.barrier||"同组连续观察"],["提示依据",r.message]
 ];
 const candidate=(f.raw.parcels||[]).concat(f.raw.hands||[],f.raw.ground_people||[],f.raw.bags||[]);
 show("本次推理 · 第 "+(frameIdx+1)+" 张",kv(details)+modelsTable(v,t)+
 '<h3>模型原始候选与坐标</h3><p>坐标按原图左上角起算，格式为左、上、右、下。黄色虚线表示局部分类裁剪区。余弦相似度和检测分都不是事件发生概率。</p>'+
 tabular(["来源","候选","得分","原图像素框"],f.raw.persons.map(p=>[p.source,"person",p.score,p.box.join(", ")]).concat(candidate.map(c=>[c.source,c.phrase,c.score,c.box.join(", ")])))+
 '<p>'+(f.raw.grounding?"本帧开放词汇查询 “"+esc(v.ground_prompt)+"”":"未达到包裹候选阈值，本帧未调用开放词汇检测。")+'</p>'+
 '<details open><summary>生效阈值与规则调用</summary>'+kv([["停留时间","严格超过 "+params().dwell+" 秒，至少 "+params().min_points+" 张"],["最大间隔",params().max_gap+" 秒"],["遮挡条件","余弦 ≥ "+params().cover_cosine+"，对照差 ≥ "+params().cover_margin],["包裹条件","检测分 ≥ "+params().parcel_detector+"，长边/身高 ≥ "+params().parcel_edge+"，面积/身高² ≥ "+params().parcel_area],...(params().compact_area?[["双侧承托补充尺度","在其他条件不变时，面积/身高² ≥ "+params().compact_area+" 且两腕或两手在箱体中心两侧，间距 ≥ 箱宽的 "+fmt(params().support_span*100)+"%"]]:[]),...(params().torso_multiple?[["躯干参照","双腕和手掌两侧位置吻合，肩髋可信，宽 ≥ "+params().shoulder_multiple+" 倍肩宽、高 ≥ "+params().torso_multiple+" 倍躯干长且面积比达标"],["接触排除","仅触碰箱顶上部 "+fmt(params().top_zone*100)+"% 时，不作为承托证据"]]:[]),["模型",v.source],["规则","app/rules.py · evaluate → cover_observation / parcel_pair"],["持久化","app/store.py · Store.commit_run"]])+'</details>'+
 '<details><summary>本帧原始候选明细</summary>'+pre(f.raw)+'</details><details><summary>关联、排除与规则结果</summary>'+pre(r)+'</details>'+modelChecks(v),'wide')
};
$("export").onclick=()=>{
 if(!run)return;
 show("导出本机记录",'<div class="callout"><p>仅导出原始分析、证据引用与复核结果，不含图片、图像向量或复算预览。文件留在本机，勿上传或外发。</p></div>'+kv([["批次",run.id],["图片",run.count],["提示",run.event_count]])+'<div class="footer-actions"><a class="action" download href="/api/runs/'+run.id+'/export/csv">逐图 CSV</a><a class="action accent" download href="/api/runs/'+run.id+'/export/json">完整 JSON</a></div>')
};
async function openHistory(id,idx,eid){
 if(busy)return;
 const previous=await api("runs/"+id);freeInput();useRun(previous,idx,eid);window.scrollTo({top:0,behavior:"smooth"});toast("已读取历史，不会重新推理")
}
async function refreshHistory(){
 const query=new URLSearchParams({status:$("filter-status").value,kind:$("filter-kind").value,q:$("search").value});
 const data=await api("history?"+query);
 $("history-count").textContent="最近 "+data.rows.length+" 批";
 $("nav-count").hidden=!data.pending.length;
 $("pending-count").textContent=$("nav-count").textContent=data.pending.length<20?data.pending.length:"20+";
 $("pending-items").innerHTML=data.pending.map(e=>'<button data-bid="'+esc(e.batch_id)+'" data-eid="'+esc(e.id)+'" data-idx="'+e.idx+'" class="item-row"><span class="pill warm">'+esc(e.title)+'</span><span class="mono">'+esc(e.id)+'</span><span>'+esc(e.site_name)+'</span><div class="spacer"></div><span class="mono">'+esc(timeLabel(e.created))+'</span>'+icon("right")+'</button>').join("")||'<div class="placeholder">当前没有待复核提示</div>';
 $("history-rows").innerHTML=data.rows.map(r=>'<tr><td>'+esc(timeLabel(r.created))+'<br><span class="subtle mono">'+esc(r.id)+'</span></td><td>'+esc(r.site_name)+'</td><td>'+r.count+'</td><td>'+esc(r.summary)+'</td><td>'+r.event_count+'</td><td>'+r.pending+'</td><td>'+(r.cleared?"已清理":"本机保留")+'</td><td><button class="text" data-bid="'+r.id+'">查看</button>'+(!r.cleared?'<button class="text minor" data-clear="'+r.id+'">清理图像</button>':"")+'</td></tr>').join("")||'<tr><td colspan="8">没有匹配记录</td></tr>'
}
document.addEventListener("click",guarded(async e=>{
 const el=e.target.closest("[data-bid]");
 if(el){await openHistory(el.dataset.bid,el.dataset.idx===undefined?null:Number(el.dataset.idx),el.dataset.eid);return}
 const clear=e.target.closest("[data-clear]");if(!clear)return;
 const id=clear.dataset.clear;
 show("清理本机图像副本",'<p>仅移除批次 '+esc(id)+' 在本题数据库中保存的图像。源图片、分析记录和人工复核结论保留。清理后无法在本批继续查看原图或强制重推。</p><div class="footer-actions"><button class="action" id="no-clear">取消</button><button class="action danger" id="yes-clear">确认清理本批图像</button></div>');
 $("no-clear").onclick=closeDialog;
 $("yes-clear").onclick=guarded(async()=>{
  const value=await api("runs/"+id+"/images",null,"DELETE");closeDialog();
  if(run?.id===id){freeInput();run=await api("runs/"+id);render()}
  toast("已清理 "+value.cleared+" 张图像副本");await refreshHistory()
 })
}));
$("refresh").onclick=guarded(refreshHistory);
$("filter-status").onchange=$("filter-kind").onchange=guarded(refreshHistory);
let searchTimer;
$("search").oninput=()=>{clearTimeout(searchTimer);searchTimer=setTimeout(guarded(refreshHistory),220)};
render();poll();guarded(refreshHistory)();
