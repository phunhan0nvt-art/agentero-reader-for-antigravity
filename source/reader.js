import {mountNotePreview} from "./note-preview.js";
import {App} from "@modelcontextprotocol/ext-apps";
import {PageStream} from "./continuous.js";
import {mountWorkspace} from "./workspace.js";
import {renderTranslation,translationSource,translationText} from "./translation.js";
const local=location.protocol==="http:"&&location.hostname==="127.0.0.1"&&window.parent===window;
const codexPanel=document.body.dataset.host==="codex-panel";
const app = local?{async connect(){},async callServerTool(req){
 const r=await fetch("./call",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(req)});
 if(!r.ok)throw new Error("阅读器连接已关闭，请在 Codex 中重新打开");return r.json();
}}:new App({name:"Agentero 文献阅读器",version:"1.4.0"},{},{autoResize:false});
const $=id=>document.getElementById(id);
const s={ref:"",page:1,data:null,epoch:0,job:0,running:false,mode:false,selection:"",hits:[],load:0};
const context=document.createElement("canvas").getContext("2d");
const option=(label,value)=>new Option(label,value);
function status(text,error=false){$("status").textContent=text;$("status").classList.toggle("error",error)}
function guard(fn){return (...args)=>Promise.resolve().then(()=>fn(...args)).catch(e=>status(e.message,true))}
async function call(name,args={}){
 const result=await app.callServerTool({name,arguments:args},{timeout:240000});
 if(result.isError){
  const message=result.content?.[0]?.text||"操作失败";
  if(message==="未知操作"&&["catalog_search","note_list","note_read"].includes(name))
   throw new Error("当前聊天的阅读服务版本较旧。请在新聊天中打开 Agentero 阅读器，载入文献和笔记。");
  throw new Error(message);
 }
 return result.structuredContent??JSON.parse(result.content[0].text);
}
async function callAgent(name,args,active=()=>true){
 let data=await call(name,{...args,defer:true});
 while(data.ticket&&active()){
  await new Promise(resolve=>setTimeout(resolve,750));
  if(active())data=await call("translation_poll",{ticket:data.ticket});
 }
 return data;
}
function position(el,[x,y,r,b],data){
 Object.assign(el.style,{left:100*x/data.width+"%",top:100*y/data.height+"%",width:100*(r-x)/data.width+"%",height:100*(b-y)/data.height+"%"});
}
function paint(sheet,d){
 let scan=sheet.querySelector("img");
 if(!scan){scan=document.createElement("img");scan.alt="PDF 原版页面 · 第 "+d.page+" 页";scan.draggable=false;scan.src="data:image/jpeg;base64,"+d.image;sheet.append(scan)}
 let layers=sheet.querySelector(".layers");
 if(!layers){layers=document.createElement("div");layers.className="layers";sheet.append(layers)}else layers.replaceChildren();
 function layer(tag,cls,box){const el=document.createElement(tag);el.className=cls;position(el,box,d);layers.append(el);return el}
 for(const l of d.lines){
  const el=layer("span","line",l.box);el.textContent=l.text+" ";
  const h=Math.max(1,l.box[3]-l.box[1]);context.font=h+"px Arial";const w=context.measureText(l.text).width||1;
  Object.assign(el.style,{fontFamily:"Arial,sans-serif",fontSize:100*h/d.width+"cqw",width:"auto",transform:"scaleX("+((l.box[2]-l.box[0])/w)+")"});
 }
 if(s.mode&&d.reflow!==false)d.parallelOnly=renderTranslation(layer,d);
 for(const l of d.links){const el=layer("button","jump",l.box);el.title=l.uri||"跳到第 "+l.page+" 页";el.onclick=guard(()=>l.uri?(local?window.open(l.uri,"_blank","noopener,noreferrer"):app.openLink({url:l.uri})):go(l.page))}
 for(const mark of d.marks){for(const box of mark.rects){const el=layer("i","box",box);el.style.backgroundColor=mark.color;el.style.opacity=".42"}}
 for(const h of s.hits.filter(h=>h.page===d.page)){for(const box of h.rects)layer("i","box found",box)}
}
function toolbar(){
 const d=s.data;if(!d)return;
 $("viewmode").textContent=s.mode?"原文":"译文";$("viewmode").setAttribute("aria-pressed",s.mode);
 const cached=d.blocks.filter(b=>b.zh).length;
 $("compare").hidden=!s.mode;
 $("compare").disabled=d.page!==s.page||d.reflow===false;
 $("compare").textContent=d.reflow===false?"载入译文…":d.blocks.length?"对照 "+cached+"/"+d.blocks.length:"无文字层";
 $("compare").title="本页已缓存 "+cached+" / "+d.blocks.length+" 段。"+(d.parallelOnly?.length?d.parallelOnly.length+" 段版面空间不足，点击查看完整译文。":"点击查看逐段原文和译文。");
 if($("parallel").open)showParallel();
 syncZoom();
 $("goto").value=s.page;$("goto").max=d.pages;$("total").textContent="/ "+d.pages;
 $("prev").disabled=s.page<=1;$("next").disabled=s.page>=d.pages;
 $("marks").replaceChildren();for(const m of d.marks){
  const el=document.createElement("div");el.className="mark";el.textContent=[m.quote,m.comment].filter(Boolean).join("　·　");$("marks").append(el);
 }if(!d.marks.length)$("marks").textContent="本页暂无批注";
}
let comparedBlocks=null;
function showParallel(){
 const data=stream.cache.get(s.page);
 if(!data||comparedBlocks===data.blocks&&$("parallel").open)return;
 const samePage=$("parallel").open&&$("parallel").dataset.page===String(data.page);
 comparedBlocks=data.blocks;$("parallel").dataset.page=data.page;
 $("parallelTitle").textContent="第 "+data.page+" 页 · 段落对照";
 const wholeParagraphs=new Map((data.paragraphs||[]).filter(p=>p.zh).map(p=>[p.start,p]));
 const rows=[];
 for(let index=0;index<data.blocks.length;){
  const paragraph=wholeParagraphs.get(index),block=paragraph||data.blocks[index];
  index=paragraph?paragraph.end:index+1;
  const row=document.createElement("article"),source=document.createElement("p"),target=document.createElement("p");
  source.className="original";source.textContent=block.text;
  target.textContent=translationText(block)||"尚未缓存译文";row.append(source,target);rows.push(row);
 }
 if(rows.length)$("parallelText").replaceChildren(...rows);
 else $("parallelText").textContent="此页未提取到可翻译文字。图片中的文字需要先做 OCR。";
 if(data.parallelOnly?.length){
  const hint=document.createElement("p");hint.className="parallel-hint";
  hint.textContent="有 "+data.parallelOnly.length+" 段在原页空间不足，可在这里读完整译文。";
  $("parallelText").prepend(hint);
 }
 if(!$("parallel").open)$("parallel").showModal();
 if(!samePage)$("parallel").scrollTop=0;
}
function draw(){stream.repaint();toolbar()}
function onCurrent(page,data){
 s.page=page;$("goto").value=page;
 if(!data){$("compare").disabled=true;return}
 s.data=data;toolbar();
}
async function fetchStreamPage(page){
 const ref=s.ref,originalOnly=!s.mode;
 const data=await call("read_page",{ref,page,originalOnly});
 if(originalOnly&&ref===s.ref&&s.mode)Object.assign(data,await call("cached_page",{ref,page}));
 return data;
}
const stream=new PageStream($("viewport"),$("paper"),fetchStreamPage,paint,onCurrent,e=>status(e.message,true));
function unselect(){closeAskDraft();s.selection="";$("actionbox").hidden=true;$("draft").hidden=true;$("note").value="";$("answer").textContent=""}
function cancelJob(){s.job++;s.running=false;$("onePage").disabled=false;$("whole").textContent="全文翻译";$("progress").textContent=""}
function go(page){unselect();stream.jump(page)}
function pdfPanel(id){
 for(const [panel,button] of [["outlinePanel","more"],["tools","readerTools"]]){
  $(panel).hidden=panel!==id;
  $(button).setAttribute("aria-expanded",String(panel===id));
 }
}
function renderOutline(entries,total){
 const list=$("outline");list.replaceChildren();
 for(const [depth,title,page] of entries){
  if(page<1||page>total)continue;
  const item=document.createElement("li"),link=document.createElement("button"),num=document.createElement("small");
  link.style.setProperty("--indent",Math.min(5,Math.max(0,depth-1))*14+"px");
  num.textContent=page;num.setAttribute("aria-label","第 "+page+" 页");link.append(document.createTextNode(title),num);
  link.onclick=guard(async()=>{
   const epoch=s.epoch;
   pdfPanel(null);$("more").focus();go(page);
   const data=stream.cache.get(page)??await call("read_page",{ref:s.ref,page});
   if(epoch!==s.epoch||s.page!==page)return;
   const normalizeHeading=text=>text.replace(/^\s*\d+(?:\.\d+)*[.)]?\s+/,"").replace(/\s/g,"").toLowerCase();
   const line=data.lines.find(l=>normalizeHeading(l.text)===normalizeHeading(title));
   const sheet=stream.sheets[page-1],vp=$("viewport");
   if(line&&sheet)vp.scrollTop+=sheet.getBoundingClientRect().top-vp.getBoundingClientRect().top+line.box[1]*sheet.offsetHeight/data.height-48;
  });
  item.append(link);list.append(item);
 }
 if(!list.children.length){const empty=document.createElement("li");empty.className="empty";empty.textContent="这份 PDF 没有内嵌目录";list.append(empty)}
}
async function openPaper(ref,page=1){
 cancelJob();const token=++s.epoch;stream.clear();s.ref=ref;s.mode=false;s.hits=[];s.data=null;unselect();
 $("parallel").close();$("compare").hidden=true;
 $("paper").hidden=true;$("hits").hidden=true;$("papers").value=ref;$("outline").replaceChildren();
 if(!ref){status("当前文献库没有论文。");return}
 status("正在打开论文…");const first=await call("read_page",{ref,page,originalOnly:true});
 if(token!==s.epoch)return;s.page=page;s.data=first;renderOutline(first.outline,first.pages);stream.mount(first);toolbar();status("");
}
async function loadLibrary(initial={}){
 const token=++s.load;const rows=initial.papers??(await call("library")).papers;
 if(token!==s.load)return;
 s.catalog=rows;const select=$("papers");select.replaceChildren(...rows.map(r=>option(r.title||r.id,r.id)));
 const ref=initial.ref||rows.find(r=>r.id===s.ref)?.id||rows[0]?.id||"";
 await openPaper(ref,initial.page||1);if(initial.notice)status(initial.notice);
}
async function translateRun(all){
 if(!s.data)return;await document.fonts.ready;cancelJob();const token=s.job,ref=s.ref,first=s.page,total=s.data.pages;
 s.running=true;$("onePage").disabled=true;$("whole").textContent="暂停翻译";s.mode=true;status("");draw();
 let skipped=0,current=first;
 try{
  let model=null;
  if(!local&&!codexPanel){
   $("progress").textContent="正在读取反重力当前所选模型…";
   model=await call("current_translation_model");
   if(token!==s.job)return;
  }
  const order=[first];
  if(all)for(let n=1;n<=total;n++){if(n!==first)order.push(n)}
  for(const p of order){
   current=p;
   if(token!==s.job)return;
   let done=false;
   while(!done&&token===s.job){
    $("progress").textContent=(all?"全文翻译":"本页翻译")+(model?" · "+model.label:"")+" · 第 "+p+" / "+total+" 页";
    const d=await callAgent("translate_page",{ref,page:p,...(model?{model:model.id}:{})},()=>token===s.job);if(token!==s.job)return;
    done=d.complete;
    if(done&&!d.blocks.length)skipped++;
    stream.update(p,{blocks:d.blocks,paragraphs:d.paragraphs,obstacles:d.obstacles,reflow:d.reflow,complete:done});if(s.data?.page===p)toolbar();
   }
  }
  if(token===s.job)$("progress").textContent=skipped===order.length?"未提取到可翻译文字，图片文字需要 OCR":(all?"全文可提取的译文已缓存":"本页译文已缓存")+(skipped?" · "+skipped+" 页无可翻译文字":"");
 }catch(e){if(token===s.job){$("progress").textContent="第 "+current+" 页翻译中断，已完成的段落已缓存。再次点击翻译即可继续。";throw e}}
 finally{if(token===s.job){s.running=false;$("onePage").disabled=false;$("whole").textContent="全文翻译"}}
}
async function toggleMode(){
 if(!s.data)return;await document.fonts.ready;s.mode=!s.mode;unselect();status("");draw();
 if(s.mode){
  const epoch=s.epoch;
  await Promise.all([...stream.cache].map(async([page,data])=>{
   const before=data.blocks;
   const fresh=await call("cached_page",{ref:s.ref,page});
   if(!s.mode||s.epoch!==epoch||stream.cache.get(page)?.blocks!==before)return;
   stream.update(page,{blocks:fresh.blocks,paragraphs:fresh.paragraphs,obstacles:fresh.obstacles,reflow:fresh.reflow,complete:fresh.complete});
   if(s.page===page)toolbar();
  }));
 }
}
async function search(){
 const ref=s.ref,query=$("find").value.trim();if(!ref)return;
 const result=await call("find_text",{ref,query});if(ref!==s.ref||query!==$("find").value.trim())return;
 s.hits=result.hits;const list=$("hits");list.replaceChildren(...s.hits.map(h=>option("第 "+h.page+" 页 · "+h.rects.length+" 处",h.page)));
 list.hidden=!s.hits.length;draw();if(s.hits.length){status("");goToHit(s.hits[0])}else status(query?"没有匹配文字":"");
}
function goToHit(hit){
 if(!hit)return;
 go(hit.page);
 const sheet=stream.sheets[hit.page-1],rect=hit.rects[0],size=s.data?.sizes?.[hit.page-1];
 if(sheet&&rect&&size)$("viewport").scrollTop+=sheet.getBoundingClientRect().top-$("viewport").getBoundingClientRect().top+
  rect[1]*sheet.offsetHeight/size[1]-70;
}
function capture(){
 const range=window.getSelection();if(!range?.rangeCount||range.isCollapsed)return;
 const selectionRange=range.getRangeAt(0);
 const start=selectionRange.startContainer.parentElement?.closest(".sheet"),end=selectionRange.endContainer.parentElement?.closest(".sheet");
 if(!start||!end)return;
 const raw=range.toString().replace(/\s+/g," ").trim();if(!raw)return;
 const translated=selectionRange.startContainer.parentElement?.closest(".zh");
 const endTranslation=selectionRange.endContainer.parentElement?.closest(".zh");
 const oneTranslation=translated&&translated===endTranslation;
 s.selection=oneTranslation?selectionRange.cloneContents().textContent.trim():raw;
 if(!s.selection)return;
 s.sourceSelection=oneTranslation?translationSource(translated):s.selection;
 s.selectionPage=Number(start.dataset.page);s.selectionEnd=Number(end.dataset.page);
 const spansPages=s.selectionPage!==s.selectionEnd;
 const mixedRegions=(translated||endTranslation)&&!oneTranslation;
 $("highlight").disabled=$("comment").disabled=Boolean(spansPages||mixedRegions);
 $("highlight").textContent=oneTranslation?"高亮原文段落":"高亮";
 $("comment").textContent=oneTranslation?"批注原文段落":"批注";
 $("highlight").title=$("comment").title=spansPages?"请选取同一页的文字以保存精确批注":mixedRegions?"请在同一个译文段落内选择要标注的文字":"";
 closeAskDraft();$("quote").textContent=s.selection;$("answer").textContent="";$("draft").hidden=true;$("actionbox").hidden=false;
 const rect=selectionRange.getBoundingClientRect(), menu=$("actionbox");
 menu.style.left=Math.max(5,Math.min(innerWidth-menu.offsetWidth-5,rect.left))+"px";
 menu.style.top=Math.max(4,Math.min(innerHeight-menu.offsetHeight-5,rect.top-menu.offsetHeight-6))+"px";
}
function payload(){return {ref:s.ref,page:s.selectionPage,text:s.selection}}
async function mark(comment){
 if(!s.selection)return;const {ref,page}=payload();const r=await call("save_mark",{ref,page,text:s.sourceSelection,comment});
 if(r.saved&&s.ref===ref){unselect();const fresh=await call("read_page",{ref,page});if(s.ref===ref){stream.update(page,{marks:fresh.marks});toolbar();status(comment?"批注已写入文献库":"高亮已写入文献库")}}
}
function bind(id,fn,event="click"){$(id).addEventListener(event,guard(fn))}
bind("papers",()=>openPaper($("papers").value),"change");bind("refresh",()=>loadLibrary());
bind("prev",()=>go(s.page-1));bind("next",()=>go(s.page+1));bind("goto",()=>{const n=Number($("goto").value);if(Number.isInteger(n)&&n>=1&&n<=s.data?.pages)return go(n);$("goto").value=s.page},"change");
function syncZoom(){
 const sheet=stream.sheets[s.page-1];if(!sheet||!s.data||s.data.page!==s.page)return;
 const percent=Math.round(100*sheet.getBoundingClientRect().width/s.data.width);
 if(percent){$("zoom").value=percent;$("zoomValue").textContent=percent+"%"}
}
function resizePaper(scale){
 const viewport=$("viewport"),sheet=stream.sheets[s.page-1];
 if(!sheet||!s.data)return;
 const offset=(viewport.getBoundingClientRect().top-sheet.getBoundingClientRect().top)/sheet.offsetHeight;
 for(const [i,node] of stream.sheets.entries()){
  const width=s.data.sizes?.[i]?.[0]||s.data.width;
  node.style.width=scale?width*scale+"px":"";
 }
 viewport.scrollTop+=sheet.getBoundingClientRect().top-viewport.getBoundingClientRect().top+offset*sheet.offsetHeight;
 syncZoom();stream.schedule();
}
bind("zoom",()=>resizePaper(Number($("zoom").value)/100),"input");
bind("fit",()=>resizePaper(null));new ResizeObserver(syncZoom).observe($("viewport"));
bind("viewmode",toggleMode);bind("whole",()=>s.running?cancelJob():translateRun(true));
bind("compare",showParallel);bind("closeParallel",()=>$("parallel").close());
bind("onePage",()=>s.running?cancelJob():translateRun(false));
bind("more",()=>pdfPanel($("outlinePanel").hidden?"outlinePanel":null));
bind("readerTools",()=>pdfPanel($("tools").hidden?"tools":null));
document.addEventListener("keydown",e=>{
 if(document.body.dataset.view!=="pdf")return;
 if(e.key==="Escape"&&!e.isComposing){pdfPanel(null);unselect()}
 if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="f"){e.preventDefault();pdfPanel("tools");$("find").focus();$("find").select()}
});
bind("hits",()=>goToHit(s.hits[$("hits").selectedIndex]),"change");bind("search",search);bind("find",e=>{if(e.key==="Enter")return search()},"keydown");
bind("showmarks",()=>{$("marks").hidden=!$("marks").hidden});bind("dismiss",unselect);bind("comment",()=>{closeAskDraft();$("draft").hidden=false;$("note").focus()});
bind("highlight",()=>mark(""));bind("save",()=>{const note=$("note").value.trim();if(note)return mark(note)});
bind("translate",async()=>{const snap=payload();$("answer").textContent="正在翻译…";const {zh}=await callAgent("translate_selection",{ref:snap.ref,text:snap.text},()=>s.ref===snap.ref&&s.selection===snap.text);if(s.selection===snap.text&&s.ref===snap.ref)$("answer").textContent=zh});
if(local)$("ask").textContent="交给 Codex";
let askDraftSnapshot=null,askDraftSending=false;
function refreshAskDraftButton(){
 $("askSend").disabled=askDraftSending||!$("askQuestion").value.trim();
}
function closeAskDraft(){
 askDraftSnapshot=null;$("askDraft").hidden=true;$("askQuestion").value="";
 $("ask").setAttribute("aria-expanded","false");refreshAskDraftButton();
}
function openAskDraft(){
 if(!s.selection||codexPanel)return;
 if(!askDraftSnapshot){
  askDraftSnapshot={title:$("papers").selectedOptions[0]?.text||"论文",ref:s.ref,page:s.selectionPage===s.selectionEnd?s.selectionPage:s.selectionPage+"–"+s.selectionEnd,text:s.selection};
  $("askExcerpt").textContent=askDraftSnapshot.text;
  $("draft").hidden=true;$("askDraft").hidden=false;$("ask").setAttribute("aria-expanded","true");
 }
 const box=$("actionbox");
 box.style.top=Math.max(4,Math.min(box.getBoundingClientRect().top,innerHeight-box.offsetHeight-5))+"px";
 refreshAskDraftButton();$("askQuestion").focus({preventScroll:true});
}
bind("askQuestion",refreshAskDraftButton,"input");
bind("askCancel",()=>{closeAskDraft();$("ask").focus({preventScroll:true})});
bind("askQuestion",e=>{
 if(!e.isComposing&&e.key==="Escape"){e.preventDefault();e.stopPropagation();closeAskDraft();$("ask").focus({preventScroll:true})}
},"keydown");
bind("askSend",async()=>{
 const snap=askDraftSnapshot,question=$("askQuestion").value.trim();
 if(!snap||!question||askDraftSending)return;
 askDraftSending=true;refreshAskDraftButton();status("正在发送问题…");
 try{
  const reply=await app.sendMessage({role:"user",content:[{type:"text",text:"我的问题："+question+"\n\n参考选文：《"+snap.title+"》（"+snap.ref+"）第 "+snap.page+" 页\n"+snap.text}]});
  if(reply?.isError)throw new Error("反重力未接收问题，可以重试");
  if(snap===askDraftSnapshot)closeAskDraft();
  status("问题已发给反重力");
 }finally{askDraftSending=false;refreshAskDraftButton()}
});
bind("ask",async()=>{if(local){const selected=payload();if(s.selectionPage!==s.selectionEnd)selected.text="【第 "+s.selectionPage+"–"+s.selectionEnd+" 页】\n"+selected.text;const r=await call("handoff",selected);status("在 Codex 聊天中说：解释阅读器选文 "+r.session);return}
 if(!codexPanel){openAskDraft();return}
 const title=$("papers").selectedOptions[0]?.text;const pageLabel=s.selectionPage===s.selectionEnd?s.selectionPage:s.selectionPage+"–"+s.selectionEnd;const reply=await app.sendMessage({role:"user",content:[{type:"text",text:"请解释《"+title+"》（"+s.ref+"）第 "+pageLabel+" 页的这段选文：\n"+s.selection}]});if(reply?.isError)throw new Error("当前聊天未接收选文");status("选文已发给当前聊天")});
$("paper").addEventListener("pointerup",()=>setTimeout(capture,0));$("paper").addEventListener("keyup",capture);
new ResizeObserver(()=>document.documentElement.style.setProperty("--bar",$("bar").offsetHeight+"px")).observe($("bar"));
async function openNativeNote(uri){
 const ack={"~standard":{version:1,vendor:"agentero",validate:value=>({value})}};
 try{
  await app.request({method:"com.google.antigravity/toggle-aux-pane",params:{tabType:"fileView",uri}},ack);
 }catch(e){
  if(e?.code===-32601)throw new Error("当前反重力版本不支持在侧栏打开文件。");
  throw e;
 }
}
const openPaperNote=mountNotePreview(call,(ref,page)=>workspace.openPdf(ref,page),
 !local&&!codexPanel&&typeof app.request==="function"?openNativeNote:null,
 !local&&typeof app.openLink==="function"?url=>app.openLink({url}):null);
const workspace=mountWorkspace(call,(ref,page=1)=>ref===s.ref&&s.data?go(page):loadLibrary({ref,page}),openPaperNote);
for(const id of ["whole","onePage","translate"])$(id).title="使用本机 "+(local||codexPanel?"Codex":"反重力")+" Agent 翻译并缓存";
const paperNoteBtn=document.createElement("button");paperNoteBtn.id="paperNoteButton";paperNoteBtn.textContent="论文笔记";paperNoteBtn.onclick=guard(async event=>{if(event.isTrusted&&s.ref)status(await openPaperNote(s.ref))});$("viewmode").before(paperNoteBtn);
const copy=document.createElement("button");copy.textContent="复制";copy.onclick=guard(async()=>{try{await navigator.clipboard.writeText(s.selection);status("已复制选文")}catch{status("请选中原文后按 Ctrl+C 复制")}});$("translate").before(copy);
app.ontoolresult=guard(async r=>{if(r.structuredContent?.papers)await loadLibrary(r.structuredContent)});
try{
 await app.connect();
 const q=new URLSearchParams(location.search);
 if(codexPanel || (local&&["catalog","notes"].includes(q.get("view")))){
  await workspace.openCatalog();
  $("tabPdf").addEventListener("click",guard(async()=>{if(!s.load)await loadLibrary()}));
 }else{
  if(!s.load)await loadLibrary(local?{ref:q.get("ref"),page:Number(q.get("page"))||1}:{});
 }
 if(local&&q.get("view")==="translation"&&!s.mode)await toggleMode();
}catch(e){status(e.message,true)}
