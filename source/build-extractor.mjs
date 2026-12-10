import esbuild from "esbuild";

import path from "node:path";
import fs from "node:fs";
const packages=path.resolve("node_modules");
const output="..";
await esbuild.build({entryPoints:["extract-page.ts"],outfile:output+"/extract-page.cjs",define:{"import.meta.url":"moduleUrl"},banner:{js:"const moduleUrl=require('node:url').pathToFileURL(__filename).href;"},platform:"node",format:"cjs",target:"node22",bundle:true,nodePaths:[packages],minify:true,legalComments:"eof",external:["sharp","canvas"]});
fs.copyFileSync(path.join(packages,"@embedpdf/pdfium/dist/pdfium.wasm"),path.join(output,"pdfium.wasm"));

const notices=path.join(output,"licenses");
fs.mkdirSync(notices,{recursive:true});
for(const [source,dest] of [
 ["@embedpdf/engines/LICENSE","embedpdf-engines.txt"],["@embedpdf/models/LICENSE","embedpdf-models.txt"],
 ["@embedpdf/pdfium/LICENSE","embedpdf-pdfium.txt"],["@embedpdf/pdfium/LICENSE.pdfium","pdfium.txt"],["pngjs/LICENSE","pngjs.txt"]
])fs.copyFileSync(path.join(packages,source),path.join(notices,dest));
