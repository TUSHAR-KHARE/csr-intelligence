// Synthetic-only focused interaction and contrast checks.
import assert from 'node:assert/strict';
import {mkdtemp,writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {launchBrowser,eventually} from './browser_cdp.mjs';
const browser=await launchBrowser(),checks=[];
const check=(name,value)=>{assert.ok(value,name);checks.push({name,passed:true});console.log('PASS '+name);};
try{
 const page=await browser.page(390,844);await page.navigate(true);
 for(const theme of ['light','dark']){
  await page.evaluate(`document.documentElement.dataset.theme==='${theme}'||document.querySelector('#theme-toggle').click()`);
  const contrast=await page.evaluate(String.raw`(()=>{
   const rgb=s=>s.match(/[\d.]+/g).slice(0,3).map(Number);
   const lum=c=>c.map(v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;}).reduce((s,v,i)=>s+v*[.2126,.7152,.0722][i],0);
   return ['#apply-filters','#download-toggle','.kpi-label','.kpi-note','.table-hint'].map(selector=>{
    const n=document.querySelector(selector);let p=n,bg;
    while(p){const color=getComputedStyle(p).backgroundColor;if(!color.endsWith(', 0)')&&color!=='transparent'){bg=color;break;}p=p.parentElement;}
    const a=lum(rgb(getComputedStyle(n).color)),b=lum(rgb(bg));return {selector,ratio:(Math.max(a,b)+.05)/(Math.min(a,b)+.05)};
   });})()`);
  check(theme+' primary/control/body text contrast >=4.5',contrast.every(x=>x.ratio>=4.5));
  await page.evaluate("document.querySelector('#download-toggle').focus()");
  check(theme+' focus indication visible',await page.evaluate("getComputedStyle(document.querySelector('#download-toggle')).outlineStyle!=='none'"));
 }
 const before=await page.analysis();await page.evaluate("{const n=document.querySelector('#table-search');n.value='No synthetic match';n.dispatchEvent(new Event('input',{bubbles:true}));}");
 check('table search preserves analytical selection',JSON.stringify(await page.analysis())===JSON.stringify(before));
 check('records retain intentional inner horizontal scroll',await page.evaluate("document.querySelector('.table-scroll').scrollWidth>document.querySelector('.table-scroll').clientWidth&&document.documentElement.scrollWidth<=innerWidth"));
 const folder=await mkdtemp(path.join(tmpdir(),'csr-usability-')),file=path.join(folder,'SYNTHETIC '+('long name '.repeat(7))+'.csv');
 await writeFile(file,await page.evaluate("fetch('/downloads/sample.csv').then(r=>r.text())"));
 const {root}=await page.call('DOM.getDocument');const {nodeId}=await page.call('DOM.querySelector',{nodeId:root.nodeId,selector:'#file'});await page.call('DOM.setFileInputFiles',{nodeId,files:[file]});await page.action("document.querySelector('#upload').click()");
 check('long filename has full accessible title without page overflow',await page.evaluate("document.querySelector('#file-name').title.includes('SYNTHETIC')&&document.documentElement.scrollWidth<=innerWidth"));
 const uploaded=await page.analysis();check('upload accepted before reset test',uploaded.mode==='uploaded');await page.pointer('#demo');check('reset confirmation defaults to Cancel',await page.evaluate("document.querySelector('#reset-dialog').open&&document.activeElement.id==='cancel-reset'"));
 await page.pointer('#cancel-reset');check('cancel preserves uploaded analysis',JSON.stringify(await page.analysis())===JSON.stringify(uploaded));
 await page.pointer('#demo');await page.pointer('#confirm-reset');check('confirm returns to welcome with no restoration',await page.evaluate("window.__analysisState.mode==='welcome'&&document.querySelector('#analysis-content').hidden"));
 await page.pointer('#explore-demo');await eventually(()=>page.evaluate("window.__analysisState.mode==='synthetic'"),'demo');
 await page.evaluate("window.scrollTo({top:document.body.scrollHeight,behavior:'instant'})");
 check('About and branding available',await page.evaluate("!!document.querySelector('#about-project')&&document.querySelector('link[rel=icon]').href.endsWith('CSR-Intelligence-favicon.ico')"));
 check('no runtime exceptions',!browser.events.some(e=>e.method==='Runtime.exceptionThrown'));
 await writeFile('data/processed/phase3e-usability.json',JSON.stringify({checks},null,2));
 console.log(checks.length+' focused usability checks passed.');
}finally{await browser.close();}
