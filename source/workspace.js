const $ = id => document.getElementById(id);

export function mountWorkspace(call, openPaper, openNote) {
 const catalogStatus=$("catalogStatus");
 let libTicket=0;
 const bind=(id,event,fn,status)=>$(id).addEventListener(event,e=>{
  if(event==="submit")e.preventDefault();
  Promise.resolve().then(()=>fn(e)).catch(err=>{status.textContent=err.message;});
 });
 async function tab(view){
  document.body.dataset.view=view;
  $("catalogPanel").hidden=view!=="catalog";
  $("tabCatalog").setAttribute("aria-pressed",view==="catalog");
  $("tabPdf").setAttribute("aria-pressed",view==="pdf");
  if(view==="catalog")await catalog();
  else window.dispatchEvent(new Event("resize"));
 }
 bind("tabCatalog","click",()=>tab("catalog"),catalogStatus);
 bind("tabPdf","click",()=>tab("pdf"),catalogStatus);
 function button(label,fn,where){
  const b=document.createElement("button");b.textContent=label;b.type="button";
  b.onclick=async event=>{b.disabled=true;try{await fn(b,event)}catch(e){catalogStatus.textContent=e.message}finally{b.disabled=false}};
  where.append(b);return b;
 }
 async function catalog(){
  const token=++libTicket;const {papers}=await call("catalog_search",{query:$("catalogQuery").value.trim()});
  if(token!==libTicket)return;
  const rows=$("catalogRows");rows.replaceChildren();
  for(const p of papers.filter(p=>!$("unreadOnly").checked||!p.is_read)){
   const row=document.createElement("article");row.className="catalog-entry";
   const title=document.createElement("strong");title.textContent=p.title;row.append(title);
   const meta=document.createElement("small");meta.textContent=[p.year,(p.authors||[]).join("、"),(p.tags||[]).join(" · ")].filter(Boolean).join("　");row.append(meta);
   const actions=document.createElement("div");actions.className="row";row.append(actions);
   const manage=async(action,tag)=>{await call("manage_paper",{ref:p.id,action,...(tag?{tag}:{})});catalogStatus.textContent="已更新 · "+p.title;await catalog()};
   button("读 PDF",async()=>{await tab("pdf");await openPaper(p.id)},actions);
   const noteStatus=document.createElement("span");
   noteStatus.setAttribute("role","status");
   button("论文笔记",async(button,event)=>{
    if(!event.isTrusted)return;
    try{noteStatus.textContent=await openNote(p.id)}catch(error){noteStatus.textContent=error.message}
   },actions);
   button(p.is_read?"已读":"未读",()=>manage(p.is_read?"unread":"read"),actions);
   const more=document.createElement("details"),summary=document.createElement("summary");summary.textContent="管理";more.append(summary);row.append(more);
   const tools=document.createElement("div");tools.className="row";more.append(tools);
   const tagName=document.createElement("input");tagName.placeholder="标签名";tools.append(tagName);
   button("添加标签",()=>manage("add_tag",tagName.value.trim()),tools);
   button("移除标签",()=>manage("remove_tag",tagName.value.trim()),tools);
   button("补下载",()=>manage("download"),tools);
   button("移到回收站",b=>{if(b.textContent==="确认移入回收站")return manage("recycle");b.textContent="确认移入回收站"},tools);
   actions.append(noteStatus);
   rows.append(row);
  }
  if(!rows.children.length)rows.textContent="没有匹配的论文";
 }
 async function importPaper(identifier){
  catalogStatus.textContent="正在导入…";await call("import_paper",{identifier});catalogStatus.textContent="已导入 · "+identifier;await catalog();
 }
 bind("catalogFilter","submit",catalog,catalogStatus);bind("unreadOnly","change",catalog,catalogStatus);
 bind("catalogImport","submit",()=>importPaper($("identifier").value.trim()),catalogStatus);
 bind("catalogDiscover","submit",async()=>{
  catalogStatus.textContent="正在查询 arXiv…";
  const {results}=await call("discover_papers",{query:$("keyword").value.trim()});
  const hits=Array.isArray(results)?results:results.items||results.papers||results.candidates||results.results||[];
  const area=$("discovered");area.replaceChildren();
  for(const hit of hits){const id=hit.identifier||hit.arxiv_id||hit.arxivId||hit.id||hit.url;const row=document.createElement("p");row.textContent=(hit.title||id)+" ";if(id)button("导入",()=>importPaper(id),row);area.append(row)}
  catalogStatus.textContent="发现 "+hits.length+" 篇论文";
 },catalogStatus);
 return {openCatalog:()=>tab("catalog"),openPdf:async(ref,page)=>{await tab("pdf");await openPaper(ref,page)}};
}
