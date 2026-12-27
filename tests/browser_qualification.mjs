// Synthetic-only Phase 3E real-pointer responsive qualification.
import assert from 'node:assert/strict';
import {writeFile} from 'node:fs/promises';
import {launchBrowser,eventually} from './browser_cdp.mjs';
const browser=await launchBrowser(),checks=[],observations=[];
const check=(name,value)=>{assert.ok(value,name);checks.push({name,passed:true});console.log('PASS '+name);};
try{
 const page=await browser.page();await page.navigate();
 for(const width of [360,390,768,1024,1280,1440,1920])for(const theme of ['light','dark']){
  await page.call('Emulation.setDeviceMetricsOverride',{width,height:900,deviceScaleFactor:1,mobile:width<600});
  await page.evaluate(`document.documentElement.dataset.theme==='${theme}'||document.querySelector('#theme-toggle').click()`);
  check(width+' '+theme+' welcome no horizontal overflow',await page.evaluate('document.documentElement.scrollWidth<=innerWidth'));
 }
 await page.action("document.querySelector('#explore-demo').click()");const accepted=await page.analysis();
 for(const width of [360,390,768,1024,1280,1440,1920])for(const theme of ['light','dark']){
  await page.call('Emulation.setDeviceMetricsOverride',{width,height:900,deviceScaleFactor:1,mobile:width<600});
  await page.evaluate(`document.documentElement.dataset.theme==='${theme}'||document.querySelector('#theme-toggle').click()`);
  await eventually(()=>page.evaluate("[...document.querySelectorAll('.chart-body svg')].every(n=>n.viewBox.baseVal.width>0)"),'chart geometry');
  check(width+' '+theme+' complete analytical layout',await page.evaluate("document.documentElement.scrollWidth<=innerWidth&&document.querySelectorAll('.kpi-card').length===12&&document.querySelectorAll('.chart-card').length===7&&document.querySelectorAll('#filters .filter-group').length===7"));
  for(const filter of ['db','city','transporter','vehicle','status','timeliness']){
   await page.pointer(`[data-filter=${filter}] summary`);
   const bounds=await page.evaluate(`(()=>{const n=document.querySelector('[data-filter=${filter}] .filter-menu'),r=n.getBoundingClientRect();return {left:r.left,right:r.right,width:r.width};})()`);
   observations.push({width,theme,filter,...bounds});
   check(width+' '+theme+' '+filter+' dropdown fits',bounds.left>=0&&bounds.right<=width);
   await page.pointer(`[data-filter=${filter}] .dropdown-buttons button:last-child`);
  }
  await page.pointer('#download-toggle');check(width+' '+theme+' download fits',await page.evaluate("(()=>{const r=document.querySelector('#download-options').getBoundingClientRect();return r.left>=0&&r.right<=innerWidth;})()"));
  if([360,1440].includes(width)){
   const shot=await page.call('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});await writeFile(`docs/evidence/phase3e-${width}-${theme}.png`,Buffer.from(shot.data,'base64'));
  }
  await page.call('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape'});
  check(width+' '+theme+' Escape dismisses download',await page.evaluate("document.querySelector('#download-options').hidden"));
  if(width<600){await page.pointer('#mobile-menu-toggle');check(width+' '+theme+' mobile navigation opens',await page.evaluate("!document.querySelector('#mobile-menu').hidden"));await page.call('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape'});}
 }
 await page.pointer('[data-chart=tat_comparison] .expand-button');await eventually(()=>page.evaluate("!!document.fullscreenElement||!!document.querySelector('.chart-expanded')"),'fullscreen');
 await page.evaluate("document.fullscreenElement?document.exitFullscreen():document.querySelector('.chart-expanded .expand-button').click()");
 check('fullscreen exit retains accepted analysis',JSON.stringify(await page.analysis())===JSON.stringify(accepted));
 await page.evaluate("document.querySelector('#quality').open=true");
 check('approved methodology wording without worksheet note on demo',await page.evaluate("document.querySelector('#quality-details').textContent.includes('Delivery performance is based on the Standard TAT provided in the CSR report.')&&!document.querySelector('#quality-details').textContent.includes('Reference worksheets')"));
 check('accessible names for primary controls',await page.evaluate("['#download-toggle','#theme-toggle','#mobile-menu-toggle','#back-to-top'].every(s=>document.querySelector(s).getAttribute('aria-label'))"));
 check('no runtime exceptions',!browser.events.some(e=>e.method==='Runtime.exceptionThrown'));
 await writeFile('data/processed/phase3e-browser.json',JSON.stringify({checks,observations},null,2));
 console.log(checks.length+' qualification checks passed.');
}catch(error){await writeFile('data/processed/phase3e-browser-failure.json',JSON.stringify({message:error.message,checks,observations},null,2));throw error;}
finally{await browser.close();}
