/**
 * Auditoria anatômica quadro a quadro (Bia, Bira e demais apresentadores).
 * Abre o index.html gerado, percorre a timeline real a 30 fps e mede, em cada
 * quadro, se algum braço/dedo passa atrás do pescoço, atravessa a cabeça ou o
 * tronco, sai do limite articular ou dá um tranco (velocidade angular).
 *
 * Uso: node video/validate-anatomy.mjs <pasta-com-index.html> [--estrito]
 * Grava anatomy-check.json na pasta. Com --estrito (ou
 * PREVISAO_ANATOMIA_ESTRITA=1) sai com código 1 se houver qualquer problema.
 */
import {createRequire} from 'node:module';
import {execFileSync} from 'node:child_process';
import {resolve,dirname} from 'node:path';
import {pathToFileURL,fileURLToPath} from 'node:url';
import {writeFileSync} from 'node:fs';
const require=createRequire(import.meta.url);
const puppeteer=require('puppeteer-core');
const video=dirname(fileURLToPath(import.meta.url)),work=resolve(process.argv[2]||'.');
const estrito=process.argv.includes('--estrito')||process.env.PREVISAO_ANATOMIA_ESTRITA==='1';
const VEL_MAX=Number(process.env.PREVISAO_ANATOMIA_VEL_MAX||30); // graus por quadro
let chrome=process.env.HYPERFRAMES_BROWSER_PATH;
if(!chrome){
 const cli=resolve(video,'node_modules/hyperframes/bin/hyperframes.mjs');
 chrome=execFileSync('node',[cli,'browser','path'],{encoding:'utf8'}).trim().split('\n').at(-1);
}
const browser=await puppeteer.launch({executablePath:chrome,headless:true,args:['--no-sandbox','--allow-file-access-from-files']});
let result;
try{
 const page=await browser.newPage();
 await page.evaluateOnNewDocument(()=>{window.__timelines={};});
 await page.setViewport({width:1080,height:1920});
 await page.goto(pathToFileURL(resolve(work,'index.html')).href,{waitUntil:'load'});
 result=await page.evaluate((velMax)=>{
  if(!window.RigAnatomico)return {erros:[{problema:'protecao_anatomica_ausente'}]};
  const tls=Object.values(window.__timelines||{});
  if(!tls.length)return {erros:[{problema:'timeline_ausente'}]};
  const r=window.RigAnatomico.auditar(tls[0],30);
  for(const [id,b] of Object.entries(r.bracos))
   if(b.maxVelGrausQuadro>velMax)r.erros.push({braco:id,problema:'movimento_brusco',grausPorQuadro:b.maxVelGrausQuadro});
  if(!Object.keys(r.bracos).length)r.erros.push({problema:'nenhum_braco_encontrado'});
  return r;
 },VEL_MAX);
}finally{await browser.close();}
writeFileSync(resolve(work,'anatomy-check.json'),JSON.stringify(result,null,2));
const n=(result.erros||[]).length;
console.log(`[anatomia] ${n?'FALHOU':'ok'} — ${result.quadros||0} quadros, ${Object.keys(result.bracos||{}).length} braço(s), ${n} problema(s), ${result.correcoes||0} ajuste(s) da proteção`);
if(n){console.log(JSON.stringify(result.erros.slice(0,10)));if(estrito)process.exitCode=1;}
