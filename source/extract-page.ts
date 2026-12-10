import fs from "node:fs";
import path from "node:path";
import {PNG} from "pngjs";
import {init} from "@embedpdf/pdfium";
import {PdfiumNative} from "@embedpdf/engines/pdfium";
import {extractReflowDocument} from "./reflow/extract";
import {parseLayoutRegions,regionsFromRuns} from "./reflow/regions";

function formulaImage(formula,raster,page){
 const sx=raster.width/page.width,sy=raster.height/page.height,b=formula.box;
 const left=Math.max(0,Math.min(raster.width-1,Math.floor(b.x*sx)));
 const top=Math.max(0,Math.min(raster.height-1,Math.floor(b.y*sy)));
 const width=Math.max(1,Math.min(raster.width-left,Math.ceil(b.w*sx)));
 const height=Math.max(1,Math.min(raster.height-top,Math.ceil(b.h*sy)));
 const image=new PNG({width,height});
 for(let y=0;y<height;y++){
  const start=((top+y)*raster.width+left)*4;
  image.data.set(raster.data.subarray(start,start+width*4),y*width*4);
 }
 return PNG.sync.write(image).toString("base64");
}

async function main(){
 const [file,layoutFile,number]=process.argv.slice(2);
 const wasmBinary=fs.readFileSync(path.join(__dirname,"pdfium.wasm"));
 const engine=new PdfiumNative(await init({wasmBinary}));
 const doc=await engine.openDocumentBuffer({id:"paper",content:new Uint8Array(fs.readFileSync(file)).buffer}).toPromise();
 const page=doc.pages[Number(number)-1];
 const metrics=process.argv.includes("--span-metrics")?JSON.parse(fs.readFileSync(0,"utf8")):{spans:[],regions:[]};
 const {runs}=await engine.getPageTextRuns(doc,page).toPromise();
 // Some embedded fonts use a nominal 1 pt size and a separate transform.
 // Match their painted bounds to MuPDF's page-space spans before grouping lines.
 for(const run of runs){
  const {x,y}=run.rect.origin,{width,height}=run.rect.size;
  if(!(run.fontSize>0 && height>3*run.fontSize))continue;
  let best=0;
  for(const [left,top,right,bottom,size] of metrics.spans){
   const overlap=Math.max(0,Math.min(x+width,right)-Math.max(x,left))*Math.max(0,Math.min(y+height,bottom)-Math.max(y,top));
   if(overlap>best && size>height*.45 && size<height*1.6){
    best=overlap;run.pageFontSize=size;
   }
  }
 }
 let regions=[];
 if(layoutFile!=="-")regions=parseLayoutRegions(JSON.parse(fs.readFileSync(layoutFile,"utf8").replace(/^\uFEFF/,""))).filter(r=>r.pageIndex===page.index);
 const semantic=regions.length>0;
 if(!semantic){
  if(metrics.regions.length && runs.some(r=>r.pageFontSize)){
   regions=metrics.regions.map(([x,y,right,bottom],i)=>{
    const rect={x,y,w:right-x,h:bottom-y};
    return {id:"block:"+i,pageIndex:page.index,kind:"text",label:"text",score:1,readingOrder:i,rect,
     bbox:{x:x/page.size.width,y:y/page.size.height,w:rect.w/page.size.width,h:rect.h/page.size.height}};
   });
  }else{
   regions=regionsFromRuns(runs,page.index,page.size.width,page.size.height);
  }
 }
 const items=regions.filter(r=>["text","abstract","header","figure_title"].includes(r.kind)&&r.score>=.5);
 if(!items.length)items.push({id:"seed",pageIndex:page.index,kind:"text",bbox:{x:0,y:0,w:0,h:0}});
 const {pages:[source]}=await extractReflowDocument(engine,{...doc,pages:[page]},items,regions,undefined,runs);
 const raster=source.paragraphs.some(p=>p.formulas.length)?
  await engine.renderPageRaw(doc,page,{scaleFactor:2,withAnnotations:false}).toPromise():null;
 const blocks=source.paragraphs.map(p=>{
  const {box,layoutBox}=p;
  const coords=b=>[b.x,b.y,b.x+b.w,b.y+b.h];
  return {text:p.source,protectedText:p.protectedText,box:coords(box),layoutBox:layoutBox&&coords(layoutBox),style:p.style,
   indent:p.firstLineIndent,styles:p.styles,formulas:p.formulas.map(f=>({...f,image:formulaImage(f,raster,source)})),fixedBox:!semantic||!!p.fixedBox};
 });
 await engine.closeDocument(doc).toPromise();
 await engine.destroy().toPromise();
 process.stdout.write(JSON.stringify({width:source.width,height:source.height,blocks,obstacles:source.obstacles}));
}
main().catch(e=>{console.error(e?.stack??String(e));process.exitCode=1});


