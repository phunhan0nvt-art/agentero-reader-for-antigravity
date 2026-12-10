import esbuild from "esbuild";
import fs from "node:fs";
const bundle=await esbuild.build({entryPoints:["reader.js"],bundle:true,write:false,format:"esm",target:"chrome120",legalComments:"inline",minify:true});
const js=bundle.outputFiles[0].text.replaceAll(/<\/script/gi,"<\\/script");
fs.writeFileSync("../reader.html",fs.readFileSync("reader.template.html","utf8").replace("/*BUNDLE*/",()=>js));
