// Keep real page-sized scroll targets. Only nearby pages retain decoded PDF images and text.
export class PageStream {
 constructor(viewport, book, fetchPage, paint, onCurrent, onError) {
  Object.assign(this,{viewport,book,fetchPage,paint,onCurrent,onError});
  this.generation=0;this.sheets=[];this.active=0;this.busy=0;this.tasks=new Map();this.cache=new Map();
  this.visible=new Set();this.failed=new Set();this.frame=0;
  viewport.addEventListener("scroll",()=>this.schedule(),{passive:true});
  new ResizeObserver(()=>this.schedule()).observe(viewport);
 }
 clear(){
  this.generation++;this.sheets=[];this.active=0;this.cache.clear();this.visible.clear();
  this.failed.clear();this.tasks.clear();this.book.replaceChildren();this.book.hidden=true;
 }
 mount(first){
  this.clear();
  const fragment=document.createDocumentFragment();
  for(let n=1;n<=first.pages;n++){
   const sheet=document.createElement("section");
   const [w,h]=first.sizes?.[n-1]??[first.width,first.height];
   sheet.className="sheet";sheet.dataset.page=n;sheet.setAttribute("aria-label","第 "+n+" 页");
   sheet.style.aspectRatio=w+" / "+h;
   this.sheets.push(sheet);fragment.append(sheet);
  }
  this.book.append(fragment);this.book.hidden=false;
  this.cache.set(first.page,first);this.paint(this.sheets[first.page-1],first);this.jump(first.page);
 }
 jump(page){
  const sheet=this.sheets[page-1];if(!sheet)return;
  this.viewport.scrollTop+=sheet.getBoundingClientRect().top-this.viewport.getBoundingClientRect().top-8;
  this.failed.delete(page);this.sync();
 }
 schedule(){if(!this.frame)this.frame=requestAnimationFrame(()=>{this.frame=0;this.sync()})}
 at(y){
  let lo=0,hi=this.sheets.length-1;
  while(lo<hi){const mid=(lo+hi)>>1;if(this.sheets[mid].getBoundingClientRect().bottom<y)lo=mid+1;else hi=mid}
  return lo+1;
 }
 sync(){
  if(!this.sheets.length)return;
  const vp=this.viewport.getBoundingClientRect();
  if(!vp.width||!vp.height)return;
  const current=this.at(vp.top+Math.min(vp.height*.27,140));
  const start=Math.max(1,this.at(vp.top)-1),end=Math.min(this.sheets.length,this.at(vp.bottom)+1);
  const changed=this.active!==current;this.active=current;
  this.visible=new Set(Array.from({length:end-start+1},(_,i)=>start+i));
  for(const page of this.cache.keys()){
   if(this.visible.has(page))continue;
   const node=this.sheets[page-1];const range=window.getSelection();
   if(range&&!range.isCollapsed&&(node.contains(range.anchorNode)||node.contains(range.focusNode)))continue;
   this.cache.delete(page);node.replaceChildren();
  }
  if(changed)this.onCurrent(current,this.cache.get(current));
  this.fill();
 }
 fill(){
  const order=[...this.visible].sort((a,b)=>Math.abs(a-this.active)-Math.abs(b-this.active));
  for(const page of order){
   if(this.busy>=2)break;
   if(!this.cache.has(page)&&!this.tasks.has(page)&&!this.failed.has(page))this.load(page);
  }
 }
 async load(page){
  const gen=this.generation;this.tasks.set(page,gen);this.busy++;
  try{
   const data=await this.fetchPage(page);
   if(gen!==this.generation||!this.visible.has(page))return;
   this.cache.set(page,data);
   const sheet=this.sheets[page-1];sheet.style.aspectRatio=data.width+" / "+data.height;
   this.paint(sheet,data);
   if(page===this.active)this.onCurrent(page,data);
  }catch(e){
   if(gen===this.generation){this.failed.add(page);this.onError(e)}
  }finally{
   if(this.tasks.get(page)===gen)this.tasks.delete(page);
   this.busy--;this.fill();
  }
 }
 repaint(){for(const [n,d] of this.cache)this.paint(this.sheets[n-1],d)}
 update(page,data){if(!this.cache.has(page))return;Object.assign(this.cache.get(page),data);this.paint(this.sheets[page-1],this.cache.get(page))}
}
