// Actual menu downloads: canonical synthetic records only; artifacts stay in OS temp.
import assert from 'node:assert/strict';
import {mkdtemp,mkdir,readFile,writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {launchBrowser,eventually,pause} from './browser_cdp.mjs';
const browser=await launchBrowser(),checks=[],artifacts=[];
const directory=await mkdtemp(path.join(tmpdir(),'csr-menu-'));
const check=(name,value)=>{assert.ok(value,name);checks.push({name,passed:true});console.log('PASS '+name);};
let sequence=0;
try{
 const page=await browser.page(1440,1000);
 await page.call('Page.addScriptToEvaluateOnNewDocument',{source:`
  window.__exports=[];window.__urls=new Set();window.__held=false;
  const create=URL.createObjectURL.bind(URL),revoke=URL.revokeObjectURL.bind(URL);
  URL.createObjectURL=b=>{const u=create(b);window.__urls.add(u);return u;};
  URL.revokeObjectURL=u=>{window.__urls.delete(u);revoke(u);};
  const original=fetch.bind(window);
  window.fetch=async(url,options)=>{
   if(String(url).startsWith('/api/export/')){
    window.__exports.push({url,selection:JSON.parse(options.body)});
    if(window.__failExport){window.__failExport=false;return new Response(JSON.stringify({error:'export_busy'}),{status:503});}
    const response=await original(url,options);
    if(window.__holdExport){window.__holdExport=false;window.__held=true;await new Promise(resolve=>window.__release=resolve);window.__held=false;}
    return response;
   }
   if(url==='/api/upload'&&window.__failRecovery){window.__failRecovery=false;return new Response('{}',{status:500});}
   return original(url,options);
  };`});
 await page.navigate();
 check('welcome hides analytical Download and preserves two sample choices',await page.evaluate("document.querySelector('#download-control').hidden&&document.querySelector('#sample-csv')&&!!document.querySelector('#sample-xlsx')"));
 const samplePaths={};
 for(const format of ['csv','xlsx']){
  const result=await page.evaluate(`fetch('/downloads/sample.${format}').then(async r=>({status:r.status,type:r.headers.get('Content-Type'),name:r.headers.get('Content-Disposition'),bytes:Array.from(new Uint8Array(await r.arrayBuffer()))}))`);
  check(format+' sample download without analysis has correct attachment',result.status===200&&result.name.includes('CSR_Sample_Report.'+format));
  samplePaths[format]=path.join(directory,'CSR_Sample_Report.'+format);await writeFile(samplePaths[format],Buffer.from(result.bytes));
 }
 await page.action("document.querySelector('#explore-demo').click()");
 const canonical=await page.analysis();
 async function key(key){await page.call('Input.dispatchKeyEvent',{type:'keyDown',key});await page.call('Input.dispatchKeyEvent',{type:'keyUp',key});}
 await page.evaluate("document.querySelector('#download-toggle').focus()");await key('ArrowDown');
 check('keyboard opens at first format',await page.evaluate("document.activeElement.dataset.export==='pdf'&&document.querySelector('#download-toggle').getAttribute('aria-expanded')==='true'"));
 await key('End');check('End reaches PNG',await page.evaluate("document.activeElement.dataset.export==='png'"));
 await key('Home');await key('ArrowUp');check('arrow navigation wraps',await page.evaluate("document.activeElement.dataset.export==='png'"));
 await key('Escape');check('Escape closes and restores toggle focus',await page.evaluate("document.querySelector('#download-options').hidden&&document.activeElement.id==='download-toggle'"));
 await page.pointer('#download-toggle');await page.pointer('#source-badge');check('outside click dismisses menu',await page.evaluate("document.querySelector('#download-options').hidden"));
 async function download(format,label){
  const folder=path.join(directory,String(++sequence));await mkdir(folder);
  await browser.send('Browser.setDownloadBehavior',{behavior:'allow',downloadPath:folder,eventsEnabled:true});
  const accepted=await page.analysis(),start=browser.events.length;
  await page.pointer('#download-toggle');await page.pointer('[data-export="'+format+'"]');
  await eventually(()=>browser.events.slice(start).some(e=>e.method==='Browser.downloadProgress'&&e.params.state==='completed'),label+' '+format+' download',60000);
  await eventually(()=>page.evaluate("document.querySelector('#download-control').getAttribute('aria-busy')==='false'&&window.__urls.size===0"),'controls and URLs restored');
  const event=browser.events.slice(start).find(e=>e.method==='Browser.downloadWillBegin');
  const file=path.join(folder,event.params.suggestedFilename);const bytes=await readFile(file);
  const request=await page.evaluate('window.__exports.at(-1)');
  check(label+' '+format+' menu attachment, selection and preserved view',bytes.length>0&&JSON.stringify(await page.analysis())===JSON.stringify(accepted)&&JSON.stringify(request.selection.filters)===JSON.stringify(accepted.active_filters)&&request.selection.source_sha256===accepted.source_metadata.sha256&&request.selection.analysis_date===accepted.source_metadata.analysis_date);
  artifacts.push({label,format,file,analysis:accepted,request:request.selection});
 }
 async function all(label){for(const format of ['pdf','excel','png'])await download(format,label);}
 async function choose(format){const {root}=await page.call('DOM.getDocument');const {nodeId}=await page.call('DOM.querySelector',{nodeId:root.nodeId,selector:'#file'});await page.call('DOM.setFileInputFiles',{nodeId,files:[samplePaths[format]]});await page.action("document.querySelector('#upload').click()");}
 async function reset(){await page.action("document.querySelector('#reset-filters').click()");}
 async function select(filter,value){await page.evaluate(`{const n=[...document.querySelectorAll('[data-filter=${filter}] input[type=checkbox]')].find(n=>JSON.parse(n.value)===${JSON.stringify(value)});if(!n)throw Error('Missing synthetic option');n.checked=true;n.dispatchEvent(new Event('change',{bubbles:true}));}`);}
 await all('Explore demo');
 await choose('csv');check('fresh CSV upload retains canonical analytical metrics',JSON.stringify((await page.analysis()).kpis)===JSON.stringify(canonical.kpis));await all('fresh upload');
 await choose('xlsx');check('replacement XLSX retains canonical chart populations',JSON.stringify((await page.analysis()).charts)===JSON.stringify(canonical.charts));await all('replacement');
 await select('status','Pending');await page.action("document.querySelector('#apply-filters').click()");await select('status','Delivered');await all('applied Pending with pending Delivered');
 check('export leaves unapplied selection visible',await page.evaluate("!document.querySelector('#pending-filters').hidden"));
 for(const [field,value,label] of [['billing_start','2026-01-05','start only'],['billing_end','2026-01-10','end only']]){
  await reset();await page.evaluate(`{const n=document.getElementById('${field}');n.value='${value}';n.dispatchEvent(new Event('change',{bubbles:true}));}`);await page.action("document.querySelector('#apply-filters').click()");await all(label);
 }
 await reset();await select('status','Pending');await select('timeliness','Delayed');await page.action("document.querySelector('#apply-filters').click()");
 check('empty selection is explicitly accepted',(await page.analysis()).record_ids.length===0);await all('empty results');await reset();await all('reset filters');
 // Evict only this tab's capability using the authorized clear route, then menu recovery.
 async function evict(){await page.evaluate(`(async()=>{const x=window.__exports.at(-1).selection;const boot=JSON.parse(document.querySelector('#bootstrap').textContent);const r=await fetch('/api/clear',{method:'POST',headers:{'X-Tab-Key':boot.tab,'X-CSRF-Token':boot.csrf,'Content-Type':'application/json'},body:JSON.stringify({handle:x.handle})});if(!r.ok)throw Error('clear failed');})()`);}
 for(const format of ['pdf','excel','png']){await evict();await download(format,'authorized cache recovery');}
 // Check ownership with a genuinely independent tab capability.
 check('cross-session export is rejected',await page.evaluate(`(async()=>{const boot=await(await fetch('/api/bootstrap')).json();const r=await fetch('/api/export/excel',{method:'POST',headers:{'X-Tab-Key':boot.tab,'X-CSRF-Token':boot.csrf,'Content-Type':'application/json'},body:JSON.stringify(window.__exports.at(-1).selection)});return r.status===409&&(await r.json()).error==='rebuild_required';})()`));
 const accepted=await page.analysis();
 await page.evaluate('window.__failExport=true');await page.pointer('#download-toggle');await page.pointer('[data-export="excel"]');
 await eventually(()=>page.evaluate("document.querySelector('#download-status').classList.contains('download-error')&&!document.querySelector('#download-toggle').disabled"),'failure controls restored');
 check('export failure uses generic message and retains active view',await page.evaluate("document.querySelector('#download-status').textContent==='Unable to process this request. Check the file or try again.'")&&JSON.stringify(await page.analysis())===JSON.stringify(accepted));
 await evict();await page.evaluate('window.__failRecovery=true');await page.pointer('#download-toggle');await page.pointer('[data-export="pdf"]');
 await eventually(()=>page.evaluate("!document.querySelector('#download-toggle').disabled&&document.querySelector('#download-status').classList.contains('download-error')"),'recovery failure');
 check('failed recovery retains accepted dashboard',JSON.stringify(await page.analysis())===JSON.stringify(accepted));await download('excel','explicit retry after recovery failure');
 // Hold a real generated attachment to inspect progress, duplicate prevention and races.
 async function hold(){await page.evaluate('window.__holdExport=true');await page.pointer('#download-toggle');await page.pointer('[data-export="excel"]');await eventually(()=>page.evaluate('window.__held'),'held export');}
 await hold();const count=await page.evaluate('window.__exports.length');await page.pointer('#download-toggle');
 check('busy state blocks duplicate generation and closes options',await page.evaluate("document.querySelector('#download-toggle').disabled&&document.querySelector('#download-toggle').textContent.includes('Generating')&&document.querySelector('#download-options').hidden&&window.__exports.length==="+count));
 let start=browser.events.length;await page.action("document.querySelector('#reset-filters').click()");await page.evaluate('window.__release()');
 await eventually(()=>page.evaluate("document.querySelector('#download-control').getAttribute('aria-busy')==='false'"),'stale report discarded');await pause(150);
 check('concurrent filter application discards previous report',!browser.events.slice(start).some(e=>e.method==='Browser.downloadWillBegin'));
 await hold();start=browser.events.length;await choose('csv');await page.evaluate('window.__release()');await eventually(()=>page.evaluate("document.querySelector('#download-control').getAttribute('aria-busy')==='false'"),'replacement report discarded');await pause(150);
 check('concurrent replacement discards previous report',!browser.events.slice(start).some(e=>e.method==='Browser.downloadWillBegin'));
 await download('excel','repeated explicit download');await download('excel','second explicit download');
 for(const width of [1440,390])for(const theme of ['light','dark']){
  await page.call('Emulation.setDeviceMetricsOverride',{width,height:width===390?844:1000,deviceScaleFactor:1,mobile:width===390});
  await page.evaluate(`document.documentElement.dataset.theme==='${theme}'||document.querySelector('#theme-toggle').click()`);
  await page.evaluate("document.querySelector('#download-toggle').scrollIntoView({block:'center',behavior:'instant'})");await page.pointer('#download-toggle');
  check(width+' '+theme+' menu fits viewport and has three accessible formats',await page.evaluate("document.documentElement.scrollWidth<=innerWidth&&document.querySelectorAll('#download-options [role=menuitem]').length===3&&(()=>{const r=document.querySelector('#download-options').getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&r.width>0;})()"));
  const image=await page.call('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});await writeFile(`docs/evidence/phase3d5-download-${width===390?'mobile':'desktop'}-${theme}.png`,Buffer.from(image.data,'base64'));
  await key('Escape');await download('excel',width+' '+theme);
 }
 check('download resources and private browser storage are empty',await page.evaluate("window.__urls.size===0&&!document.querySelector('a[download][href^=blob]')&&sessionStorage.length===0&&document.cookie===''&&Object.keys(localStorage).every(k=>k==='csr-theme')"));
 check('no JavaScript runtime exceptions',!browser.events.some(e=>e.method==='Runtime.exceptionThrown'));
 await writeFile('data/processed/phase3d5-browser-results.json',JSON.stringify({checks,artifacts,directory,samplePaths},null,2));
 console.log(checks.length+' menu browser checks passed; '+artifacts.length+' real attachments.');
}finally{await browser.close();}
