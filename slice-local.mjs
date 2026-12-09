// One isolated process per plate. Both devices use the same pinned engine.
import fs from 'node:fs';
import {pathToFileURL} from 'node:url';
import path from 'node:path';
const [dir,file,id,output]=process.argv.slice(2);
const url=name=>pathToFileURL(path.join(dir,name)).href;
try {
  const {runSlice}=await import(url('bambu-engine-core.mjs'));
  const {default:create}=await import(url('engine-st.mjs'));
  const wasmModule=await WebAssembly.compile(fs.readFileSync(path.join(dir,'engine-st.wasm')));
  const profiles=fs.readFileSync(path.join(dir,'profiles.tar'));
  const plate=Number(id);
  const onProgress=(percent,stage)=>console.log(Math.round(percent)+'% · '+stage);
  const {plates,result}=await runSlice(create,{wasmModule,profiles,input:fs.readFileSync(file),plate,onProgress});
  if(result.return_code!==0||plates.length!==1||plates[0].index!==plate)
    throw Error(result.error_string||'Слайсер не вернул выбранный стол');
  fs.writeFileSync(output,plates[0].gcode);
  fs.writeFileSync(output+'.json',JSON.stringify({index:plate,slice_info:plates[0].info.slice_info,notes:result.notes,presets:result.presets}));
} catch(e) {
  console.error(String(e),(e.log||[]).slice(-8).join('\n'));
  process.exitCode=1;
}
