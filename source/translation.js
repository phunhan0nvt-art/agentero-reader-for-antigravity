import { layoutReflowDocument } from "./reflow/layout.ts";

// Match the font painted by the DSH overlay, including the Windows fallback.
const family = '"Noto Serif CJK SC", "Songti SC", "SimSun", serif';
const canvas = document.createElement("canvas").getContext("2d");
const metrics = new Map();
function measure(key, size, text) {
 const css = (key.toLowerCase().includes("italic") ? "italic " : "") +
             (key.toLowerCase().includes("bold") ? "700 " : "400 ") + size + "px " + family;
 const id = css + "\n" + text;
 if (!metrics.has(id)) {
  if (metrics.size > 32768) metrics.clear();
  canvas.font = css;
  metrics.set(id, canvas.measureText(text));
 }
 return metrics.get(id);
}
const fonts = Object.fromEntries(["regular","bold","italic","boldItalic","cjk","cjkBold"].map(key => [key,{
 encodeText: text => text,
 widthOfTextAtSize: (text,size) => measure(key,size,text).width,
 heightAtSize(size, options) {
  const m = measure(key,size,"Mg国");
  return Math.max(.8*size,m.actualBoundingBoxAscent) +
         (options?.descender === false ? 0 : Math.max(.2*size,m.actualBoundingBoxDescent));
 }
}]));

const layouts = new WeakMap();
const translationSources = new WeakMap();
export function translationSource(area) { return translationSources.get(area) ?? ""; }
function pageLayout(page) {
 if(layouts.has(page.blocks))return layouts.get(page.blocks);
 const paragraphs = page.blocks.map((block,index) => {
  const [x,y,right,bottom] = block.box;
  const region = block.layoutBox;
  const layoutBox = region && {x:region[0],y:region[1],w:region[2]-region[0],h:region[3]-region[1]};
  // Already open sessions may still be served by a process predating font metadata.
  const line = !block.style && page.lines?.find(l => l.box[1] >= y-.1 && l.box[1] < bottom && l.box[0] >= x-.1 && l.box[0] < right);
  const style = block.style ?? {size: line ? (line.box[3]-line.box[1])*.83 : 10,
                               bold:false,italic:false,color:{r:0,g:0,b:0}};
  return {id:String(index),pageIndex:page.page-1,box:{x,y,w:right-x,h:bottom-y},style,
          layoutBox,firstLineIndent:block.indent||0,formulas:block.formulas||[],styles:block.styles||{},fixedBox:block.fixedBox??true};
 });
 const translations = new Map(paragraphs.filter(p => {
  const block = page.blocks[p.id];
  return block.zh && block.zh !== block.text;
 }).map(p => [p.id,page.blocks[p.id].zh]));
 if (!translations.size) return [];
 const source = {index:page.page-1,width:page.width,height:page.height,paragraphs,obstacles:page.obstacles||[]};
 const [layout] = layoutReflowDocument({version:1,pages:[source]},translations,fonts);
 layouts.set(page.blocks,layout.paragraphs);
 return layout.paragraphs;
}
export function renderTranslation(layer, page) {
 const parallelOnly = [];
 for (const region of pageLayout(page)) {
  // Keep the PDF legible. Long translations are available at reading size
  // in the page's parallel text view without covering equations or neighbors.
  if (!region.fits || region.scale < .7) {
   parallelOnly.push(Number(region.id));
   continue;
  }
  const block = page.blocks[region.id], box = region.sourceBox;
  const area = layer("span","zh",block.box);
  translationSources.set(area, block.text);
  const lineEnds = new Map();
  if(block.centered) for(const unit of region.units) lineEnds.set(unit.y,unit.x+unit.width);
  for (const unit of region.units) {
   const glyph = document.createElement("span");
   const {r,g,b} = unit.color;
   Object.assign(glyph.style,{
    left:100*(unit.x-box.x+(block.centered?(region.box.x+region.box.w-lineEnds.get(unit.y))/2:0))/box.w+"%",
    top:100*(unit.y-box.y-(unit.formula?unit.height:.8*unit.fontSize))/box.h+"%",
    fontFamily:family,fontSize:100*unit.fontSize/page.width+"cqw",
    fontWeight:unit.font.toLowerCase().includes("bold")?"700":"400",
    fontStyle:unit.font.toLowerCase().includes("italic")?"italic":"normal",color:`rgb(${r},${g},${b})`
   });
   if(unit.formula){
    glyph.className="formula";glyph.setAttribute("role","img");glyph.setAttribute("aria-label",unit.text);
    Object.assign(glyph.style,{width:100*unit.width/box.w+"%",height:100*unit.height/box.h+"%",
     backgroundImage:"url(data:image/png;base64,"+unit.formula.image+")",backgroundRepeat:"no-repeat",backgroundSize:"100% 100%",
     fontSize:"0",color:"transparent"});
   }
   glyph.textContent = unit.text;
   area.append(glyph);
  }
 }
 return parallelOnly;
}

export function translationText(block){
 return block.zh?.replace(/⟪F(\d+)⟫/gu,(_,id)=>block.formulas?.find(f=>f.id===id)?.text||"").replace(/⟪\/?S\d+⟫/gu,"");
}
