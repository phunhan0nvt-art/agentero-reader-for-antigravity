import MarkdownIt from "markdown-it";
import texmath from "markdown-it-texmath";
import katex from "katex";

function writeMarkup(article, markup){
  const tpl=document.createElement("template");tpl.innerHTML=markup;
  const tags=new Set("p span div br hr h1 h2 h3 h4 h5 h6 strong em s del blockquote pre code table thead tbody tr th td ol ul li section eq eqn label sup sub math semantics annotation mrow mi mo mn mtext mfrac msub msup msubsup mover munder munderover msqrt mroot mtable mtr mtd mspace mstyle mphantom mpadded menclose mmultiscripts mprescripts none".split(" "));
  const attrs=new Set("display mathvariant mathsize mathcolor mathbackground displaystyle scriptlevel stretchy fence separator accent accentunder form lspace rspace minsize maxsize symmetric largeop movablelimits notation columnalign rowalign columnspacing rowspacing columnlines rowlines linethickness width height depth voffset encoding start colspan rowspan".split(" "));
  for(const el of tpl.content.querySelectorAll("*")){
    if(!tags.has(el.localName)){el.replaceWith(document.createTextNode(el.textContent||""));continue}
    for(const a of [...el.attributes]){
      const k=a.name,v=a.value;
      if((k==="data-note-link" && el.localName==="span" && /^\d{1,3}$/.test(v)) || (k==="data-note-figure" && el.localName==="span" && /^\d{1,2}$/.test(v))|| (k==="class" && /^(katex(-mathml|-display|-error)?|language-[\w-]+)$/.test(v)) || attrs.has(k))continue;
      el.removeAttribute(k);
    }
  }
  article.replaceChildren(tpl.content);
}

export function mountNotePreview(call, openPdf, openNative, openExternal){
  const dialog=document.getElementById("paperNotePreview");
  const heading=dialog.querySelector("h2"), article=dialog.querySelector("article");
  const back=dialog.querySelector("button"), msg=dialog.querySelector("[role=status]");
  const original=document.getElementById("openOriginalNote");
  const resume=document.getElementById("resumePaperNote");
  let revision=0, linkSeq=0, current=null, previous=[], suspended=false;
  let returnFocus=null;
  const setReturn=visible=>{
    resume.hidden=!visible;
    const normal=document.getElementById("paperNoteButton");
    if(normal)normal.hidden=visible;
  };
  original.onclick=async e=>{
    if(!e.isTrusted||!current?.response.noteUri)return;
    original.disabled=true;
    try{await openNative(current.response.noteUri)}
    catch(error){msg.textContent=error.message}
    finally{original.disabled=false}
  };

  function closePreview(){
    ++revision;++linkSeq;suspended=false;returnFocus=null;article.replaceChildren();msg.textContent="";
    if(dialog.open)dialog.close();
  }
  function goBack(){
    if(previous.length){void show(previous.pop());return}
    current=null;closePreview();
  }
  back.onclick=goBack;
  dialog.oncancel=e=>{e.preventDefault();goBack()};
  function restoreNote(){
    setReturn(false);
    if(!current||!suspended)return;
    suspended=false;
    if(!dialog.open)dialog.showModal();
    dialog.scrollTop=current.scroll||0;
    if(returnFocus?.isConnected)returnFocus.focus({preventScroll:true});
  }
  resume.onclick=restoreNote;
  function remember(){if(current)current.scroll=dialog.scrollTop;}
  async function navigate(target){
    if(!current)return;
    const request=++linkSeq, view=revision;
    try{
      const response=await call("open_note_link",{source:current.response.source,target});
      if(request!==linkSeq||view!==revision||!dialog.open)return;
      if(response.kind==="markdown"){
        remember();if(previous.length>=40)previous.shift();previous.push(current);
        void show({response,scroll:0,fragment:response.fragment});
      }else if(response.kind==="pdf"){
        remember();
        returnFocus=document.activeElement;
        suspended=true;setReturn(true);dialog.close();
        try{await openPdf(response.ref,response.page)}
        catch(e){if(request===linkSeq&&view===revision&&current){restoreNote();msg.textContent=e.message}}
      }
    }catch(e){if(request===linkSeq&&view===revision&&dialog.open)msg.textContent=e.message}
  }
  function anchor(fragment){
    if(!fragment)return false;
    const slug=s=>(s||"").normalize("NFKC").toLowerCase().trim().replace(/[^\p{L}\p{N}\s_-]/gu,"").replace(/\s+/g,"-");
    const requested=slug(fragment);
    if(!requested)return false;
    const headers=[...article.querySelectorAll("h1,h2,h3,h4,h5,h6")];
    const seen=new Map();
    for(const h of headers){
      const key=slug(h.textContent), n=seen.get(key)||0;
      seen.set(key,n+1);
      if(requested===(n?key+"-"+n:key)){h.scrollIntoView({block:"start"});return true}
    }
    return false;
  }
  async function show(model, revisionOverride){
    const id=revisionOverride??++revision;
    if(!dialog.open)dialog.showModal();
    const active=()=>id===revision && (dialog.open||suspended);
    const response=model.response,ref=model.ref;
    current=model;
    original.hidden=!openNative||!response.noteUri;
    article.replaceChildren();heading.textContent=response.title||"论文笔记";
    back.textContent=previous.length?"← 上一份笔记":"← 返回";
    back.setAttribute("aria-label",previous.length?"返回上一份笔记":"返回阅读器");
    if(!response.exists){msg.textContent=response.exists===false?"这篇论文还没有 NOTES.md。":"请重新打开阅读器，以加载新版笔记预览。";return}
    msg.textContent=(response.source?.split("/").pop()||"NOTES.md")+" · 只读";
    const md=new MarkdownIt({html:false,linkify:false,typographer:false,maxNesting:30}).use(texmath,{engine:katex,delimiters:["dollars","brackets"],katexOptions:{output:"mathml",throwOnError:false,trust:false,maxSize:20,maxExpand:500}});
    const assets=[], links=[];
    const relative=url=>url&&url.length<=2048&&!/^(?:[a-z][a-z0-9+.-]*:|[/\\])/i.test(url);
    md.renderer.rules.link_open=(tokens,i)=>{
      const dest=tokens[i].attrGet("href")||"", path=dest.split("#",1)[0];
      let name=path;
      try{name=decodeURIComponent(path)}catch{}
      const kind=dest.startsWith("#")&&dest.length>1?"anchor":openExternal&&/^https?:\/\//i.test(dest)?"external":
        response.source&&relative(dest)&&(/\.md$/i.test(name)||/\.pdf$/i.test(name)&&(!dest.includes("#")||/#page=[1-9]\d{0,8}$/i.test(dest)))?"local":null;
      if(!kind||links.length>=1000)return "<span>";
      const index=links.push({dest,kind})-1;
      return '<span data-note-link="'+index+'"></span><span>';
    };
    md.renderer.rules.link_close=()=>"</span>";
    md.renderer.rules.image=(tokens,i)=>{
      const t=tokens[i],url=t.attrGet("src")||"",alt=t.content||"论文插图";
      if(assets.length>=32 || !relative(url) || url.length>1024)
        return "<span>["+md.utils.escapeHtml(alt)+"：非本地图片或超出限制]</span>";
      const j=assets.push({url,alt})-1;
      return '<span data-note-figure="'+j+'"></span>';
    };
    try{writeMarkup(article,md.render(response.markdown))}catch(e){article.textContent=response.markdown;msg.textContent="排版失败，已显示只读原文。";return}
    for(const marker of article.querySelectorAll("span[data-note-link]")){
      const rendered=marker.nextElementSibling, target=links[Number(marker.dataset.noteLink)];
      if(!rendered||!target){marker.remove();continue}
      const button=document.createElement("button");button.type="button";button.className="note-internal-link";
      button.replaceChildren(...rendered.childNodes);
      button.onclick=async e=>{
        if(!e.isTrusted)return;
        if(target.kind==="local"){await navigate(target.dest);return}
        try{
          if(target.kind==="anchor"){
            if(!anchor(decodeURIComponent(target.dest.slice(1))))msg.textContent="找不到这个标题。";
          }else{
            const url=new URL(target.dest);
            if(!["https:","http:"].includes(url.protocol)||url.username||url.password)
              throw new Error("链接地址无效。");
            await openExternal(url.href);
          }
        }catch(error){msg.textContent=error.message}
      };
      rendered.replaceWith(button);marker.remove();
    }
    if(!model.fragment)dialog.scrollTop=model.scroll||0;
    let total=0;
    const cache=new Map();
    for(const slot of article.querySelectorAll("[data-note-figure]")){
      const {url,alt}=assets[Number(slot.dataset.noteFigure)];
      if(!active())break;
      try{
        if(!cache.has(url)){
          if(total>=16*1024*1024)throw new Error("本篇插图已到预览上限");
          const a=await call("paper_note_image",{...(response.source?{source:response.source}:{ref}),asset:url});
          if(!active())break;
          if(!/^image\/(?:png|jpeg|webp)$/.test(a.mime)||typeof a.data!=="string"||!Number.isInteger(a.size)||a.size<1||a.size>3*1024*1024||a.data.length!==4*Math.ceil(a.size/3)||(total+a.size)>16*1024*1024)throw new Error("图片超出预览限制");
          total+=a.size;cache.set(url,{url:"data:"+a.mime+";base64,"+a.data,width:a.width,height:a.height});
        }
        const img=document.createElement("img");img.alt=alt;img.decoding="async";img.onerror=()=>{slot.textContent="["+alt+"：图片无法解码]"};const asset=cache.get(url);
        if(Number.isInteger(asset.width)&&Number.isInteger(asset.height)&&asset.width>0&&asset.height>0){
          img.width=asset.width;img.height=asset.height;
        }
        img.src=asset.url;slot.replaceChildren(img);
      }catch(e){if(active())slot.textContent="["+alt+"："+e.message+"]"}
    }
    if(active()&&dialog.open&&model.fragment){anchor(model.fragment);model.fragment="";}
    else if(active()&&dialog.open&&model.scroll)dialog.scrollTop=model.scroll;
  }
  return async function openPaperNote(ref){
    const id=++revision;++linkSeq;
    suspended=false;setReturn(false);original.hidden=true;returnFocus=null;previous=[];current=null;
    article.replaceChildren();heading.textContent="论文笔记";msg.textContent="正在读取 NOTES.md…";
    back.textContent="← 返回";back.setAttribute("aria-label","返回阅读器");
    if(!dialog.open)dialog.showModal();
    dialog.scrollTop=0;
    const response=await call("open_paper_note",{ref}).catch(e=>{if(dialog.open&&id===revision)msg.textContent=e.message;return null});
    if(dialog.open&&id===revision&&response){
      if(response.opened){closePreview();return "已交给默认应用打开"}
      await show({response,ref,scroll:0},id);
    }
    return "";
  };
}
