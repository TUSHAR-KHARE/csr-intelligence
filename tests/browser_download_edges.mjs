// Supplemental actual-menu race and keyboard cases, without repeating the matrix.
import assert from 'node:assert/strict';
import {mkdtemp,mkdir,readFile,writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {launchBrowser,eventually,pause} from './browser_cdp.mjs';
const browser=await launchBrowser(),checks=[],artifacts=[];
const directory=await mkdtemp(path.join(tmpdir(),'csr-menu-edges-'));
const check=(name,value)=>{assert.ok(value,name);checks.push({name,passed:true});console.log('PASS '+name);};
try{
 const page=await browser.page(390,844);
 await page.call('Page.addScriptToEvaluateOnNewDocument',{source:`
  window.__requests=[];const native=fetch.bind(window);
  window.fetch=async(url,options)=>{
   if(String(url).startsWith('/api/export/')){
    window.__requests.push(JSON.parse(options.body));const r=await native(url,options);
    if(window.__hold){window.__hold=false;window.__held=true;await new Promise(resolve=>window.__release=resolve);window.__held=false;}
    return r;
   }return native(url,options);
  };`});
 await page.navigate(true);
 if(await page.evaluate("document.documentElement.dataset.theme!=='dark'"))await page.pointer('#theme-toggle');
 async function key(key){await page.call('Input.dispatchKeyEvent',{type:'rawKeyDown',key,code:key,windowsVirtualKeyCode:key==='Enter'?13:undefined});if(key==='Enter')await page.call('Input.dispatchKeyEvent',{type:'char',key,code:key,text:'\r',unmodifiedText:'\r',windowsVirtualKeyCode:13});await page.call('Input.dispatchKeyEvent',{type:'keyUp',key,code:key,windowsVirtualKeyCode:key==='Enter'?13:undefined});}
 let n=0;
 async function finish(format,label,start,analysis){
  await eventually(()=>browser.events.slice(start).some(e=>e.method==='Browser.downloadProgress'&&e.params.state==='completed'),label,60000);
  await eventually(()=>page.evaluate("!document.querySelector('#download-toggle').disabled"),'export controls');
  const event=browser.events.slice(start).find(e=>e.method==='Browser.downloadWillBegin');
  artifacts.push({label,format,file:path.join(directory,String(n),event.params.suggestedFilename),analysis,request:await page.evaluate('window.__requests.at(-1)')});
  check(label,JSON.stringify(await page.analysis())===JSON.stringify(analysis));
 }
 async function start(format,keyboard=false){
  const folder=path.join(directory,String(++n));await mkdir(folder);await browser.send('Browser.setDownloadBehavior',{behavior:'allow',downloadPath:folder,eventsEnabled:true});
  const index=browser.events.length;await page.evaluate("document.querySelector('#download-toggle').focus()");
  if(keyboard){await key('Enter');await key('Home');if(format==='png')await key('End');await key('Enter');}
  else{await page.pointer('#download-toggle');await page.pointer('[data-export="'+format+'"]');}return index;
 }
 for(const format of ['pdf','png']){const analysis=await page.analysis();const startAt=await start(format,true);await finish(format,'mobile dark '+format+' keyboard activation',startAt,analysis);}
 await page.pointer('#download-toggle');await key('Tab');check('Tab dismisses without trapping focus',await page.evaluate("document.querySelector('#download-options').hidden&&document.activeElement.id!=='download-options'"));
 const analysis=await page.analysis();await page.evaluate('window.__hold=true');let startAt=await start('excel');await eventually(()=>page.evaluate('window.__held'),'held pending-draft report');
 await page.evaluate("{const n=[...document.querySelectorAll('[data-filter=status] input[type=checkbox]')].find(n=>JSON.parse(n.value)==='Pending');n.checked=true;n.dispatchEvent(new Event('change',{bubbles:true}));}");
 await page.evaluate('window.__release()');await finish('excel','pending-only edit preserves captured accepted selection',startAt,analysis);
 check('pending filter does not enter report',await page.evaluate("!document.querySelector('#pending-filters').hidden&&JSON.stringify(window.__requests.at(-1).filters)===JSON.stringify(window.__analysisState.analysis.active_filters)"));
 // Fresh visit during generation must discard the old document's attachment.
 await page.evaluate('window.__hold=true');startAt=await start('excel');await eventually(()=>page.evaluate('window.__held'),'held navigation report');
 await page.navigate();await pause(150);
 check('fresh visit cancels generation and restores welcome without report',!browser.events.slice(startAt).some(e=>e.method==='Browser.downloadWillBegin')&&await page.evaluate("document.querySelector('#download-control').hidden&&window.__analysisState.analysis===null"));
 const csv=await page.evaluate("fetch('/downloads/sample.csv').then(r=>r.text())");
 const good=path.join(directory,'CSR_Sample_Report.csv'),bad=path.join(directory,'invalid-synthetic.csv');
 await writeFile(good,csv);await writeFile(bad,'Not a CSR report\nSynthetic only\n');
 async function upload(file){const {root}=await page.call('DOM.getDocument');const {nodeId}=await page.call('DOM.querySelector',{nodeId:root.nodeId,selector:'#file'});await page.call('DOM.setFileInputFiles',{nodeId,files:[file]});await page.action("document.querySelector('#upload').click()");}
 await upload(good);const uploaded=await page.analysis();
 startAt=await start('pdf');await finish('pdf','direct welcome CSV upload then PDF menu',startAt,uploaded);
 await upload(bad);check('failed replacement retains accepted source and generic error',JSON.stringify(await page.analysis())===JSON.stringify(uploaded)&&await page.evaluate("window.__analysisState.message==='Unable to process this request. Check the file or try again.'"));
 startAt=await start('png');await finish('png','PNG after failed replacement exports accepted source',startAt,uploaded);
 await page.navigate();
 await page.pointer('#explore-demo');await eventually(()=>page.evaluate("window.__analysisState?.mode==='synthetic'"),'demo after fresh visit');
 const metrics=await page.evaluate("[...document.querySelectorAll('.chart-card')].map(n=>({width:n.querySelector('.chart-body').clientWidth,view:n.querySelector('svg')?.viewBox.baseVal.width,key:n.dataset.chart}))");
 check('all seven demo charts initially use visible container dimensions',metrics.length===7&&metrics.every(r=>r.width>0&&r.view>0&&(['delivery_status','delivery_performance'].includes(r.key)||Math.abs(r.view-Math.max(280,r.width-4))<1)));
 check('supplemental audit has no runtime exceptions',!browser.events.some(e=>e.method==='Runtime.exceptionThrown'));
 await writeFile('data/processed/phase3d5-browser-edge-results.json',JSON.stringify({checks,artifacts,directory},null,2));
 console.log(checks.length+' supplemental browser checks passed.');
}catch(error){
 await writeFile('data/processed/phase3d5-browser-edge-failure.json',JSON.stringify({message:error.message,events:browser.events},null,2));throw error;
}finally{await browser.close();}
