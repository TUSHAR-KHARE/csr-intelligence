// Approved Phase 3E.2 fixes: measured contrast and native-pointer popup bounds.
import assert from 'node:assert/strict';
import {writeFile} from 'node:fs/promises';
import {launchBrowser,eventually} from './browser_cdp.mjs';
const name=process.argv[2]??'chrome',browser=await launchBrowser(),checks=[],measurements=[];
const check=(test,value)=>{assert.ok(value,test);checks.push({test,passed:true});};
try{
 const page=await browser.page();await page.navigate(true);const accepted=await page.analysis();
 for(const [width,height] of [[360,667],[390,844],[844,390],[768,1024],[1440,900]])for(const theme of ['light','dark']){
  await page.call('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:width<600||height<600});
  await page.evaluate(`document.documentElement.dataset.theme==='${theme}'||document.querySelector('#theme-toggle').click()`);
  const contrast=await page.evaluate(String.raw`(()=>{
   const rgb=s=>s.match(/[\d.]+/g).slice(0,3).map(Number);
   const lum=c=>c.reduce((s,v,i)=>{v/=255;return s+(v<=.04045?v/12.92:((v+.055)/1.055)**2.4)*[.2126,.7152,.0722][i];},0);
   return ['#analysis-table th','.status-pending','.status-in-transit','.status-delayed','.status-unclassified','.excluded-quantity','.date-range span'].map(selector=>{
    const n=document.querySelector(selector);let p=n,bg;
    while(p){const c=getComputedStyle(p).backgroundColor;if(c!=='transparent'&&!c.endsWith(', 0)')){bg=c;break;}p=p.parentElement;}
    const a=lum(rgb(getComputedStyle(n).color)),b=lum(rgb(bg));return {selector,color:getComputedStyle(n).color,background:bg,ratio:(Math.max(a,b)+.05)/(Math.min(a,b)+.05)};
   });})()`);
  measurements.push({width,height,theme,contrast});
  // The date separator's dark styling is intentionally preserved, not redesigned.
  check(`${width} ${theme} table contrast`,contrast.slice(0,6).every(x=>x.ratio>=4.5));
  if(theme==='light')check(`${width} separator contrast`,contrast.at(-1).ratio>=4.5);
  for(const dimension of ['db','city','transporter','vehicle','status','timeliness']){
   await page.pointer(`[data-filter=${dimension}] summary`);
   const bounds=await page.evaluate(`(()=>{const m=document.querySelector('[data-filter=${dimension}] .filter-menu'),r=m.getBoundingClientRect(),d=m.querySelector('.dropdown-buttons').getBoundingClientRect(),s=m.querySelector('.option-search').getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,bottom:r.bottom,doneBottom:d.bottom,searchTop:s.top,header:document.querySelector('.page-header').getBoundingClientRect().bottom};})()`);
   measurements.push({width,height,theme,dimension,bounds});
   check(`${width}x${height} ${theme} ${dimension} menu/actions fit`,bounds.left>=0&&bounds.right<=width&&bounds.top>=bounds.header&&bounds.bottom<=height&&bounds.doneBottom<=height&&bounds.searchTop>=bounds.header);
   const donePoint=await page.evaluate(`(()=>{const r=document.querySelector('[data-filter=${dimension}] .dropdown-buttons button:last-child').getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2};})()`);
   for(const type of ['mouseMoved','mousePressed','mouseReleased'])await page.call('Input.dispatchMouseEvent',{type,button:type==='mouseMoved'?'none':'left',clickCount:type==='mouseMoved'?0:1,...donePoint});
   check(`${dimension} Done restores focus`,await page.evaluate(`document.activeElement===document.querySelector('[data-filter=${dimension}] summary')`));
  }
  check(`${width} ${theme} optional typography/brand unchanged`,await page.evaluate("getComputedStyle(document.querySelector('.page-footer strong')).fontSize==='11px'&&getComputedStyle(document.querySelector('.page-footer strong')).color==='rgb(107, 130, 115)'&&getComputedStyle(document.querySelector('.date-bounds-hint')).fontSize==='9px'"));
  check(`${width} ${theme} no page overflow`,await page.evaluate('document.documentElement.scrollWidth<=innerWidth'));
 }
 // Reflow an already open menu across orientation; actions remain within viewport.
 await page.call('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});await page.pointer('[data-filter=db] summary');
 await page.call('Emulation.setDeviceMetricsOverride',{width:844,height:390,deviceScaleFactor:1,mobile:true});
 await eventually(()=>page.evaluate("(()=>{const r=document.querySelector('[data-filter=db] .dropdown-buttons').getBoundingClientRect();return r.bottom<=innerHeight;})()"),'open menu orientation');
 check('open-menu orientation bounds',true);await page.call('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape'});
 // Low-positioned native click (no helper centering): upward placement.
 await page.evaluate("{const n=document.querySelector('[data-filter=db] summary');window.scrollTo({top:n.getBoundingClientRect().top+scrollY-innerHeight+65,behavior:'instant'});}");
 const point=await page.evaluate("(()=>{const r=document.querySelector('[data-filter=db] summary').getBoundingClientRect();return {x:r.left+r.width/2,y:r.top+r.height/2};})()");
 const scroll=await page.evaluate('scrollY');
 for(const type of ['mousePressed','mouseReleased'])await page.call('Input.dispatchMouseEvent',{type,button:'left',clickCount:1,...point});
 check('low anchor opens upward without document scroll',await page.evaluate("document.querySelector('[data-filter=db] .filter-menu').classList.contains('opens-above')")&&Math.abs(await page.evaluate('scrollY')-scroll)<1);
 await page.call('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape'});
 check('analytical values unchanged by popup interactions',JSON.stringify(await page.analysis())===JSON.stringify(accepted));
 // Search, intentional option scrolling, pending/apply/reset remain functional.
 await page.call('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
 await page.pointer('[data-filter=db] summary');
 check('last option reachable through internal scrolling',await page.evaluate("(()=>{const list=document.querySelector('[data-filter=db] .option-list');list.scrollTop=list.scrollHeight;const a=list.getBoundingClientRect(),r=list.lastElementChild.getBoundingClientRect();return r.bottom<=a.bottom+1;})()"));
 await page.evaluate("{const n=document.querySelector('[data-filter=db] .option-search');n.value='No matching synthetic name';n.dispatchEvent(new Event('input',{bubbles:true}));}");
 check('search keeps actions reachable',await page.evaluate("(()=>{const r=document.querySelector('[data-filter=db] .dropdown-buttons').getBoundingClientRect();return r.bottom<=innerHeight;})()"));
 await page.evaluate("{const n=document.querySelector('[data-filter=db] .option-search');n.value='';n.dispatchEvent(new Event('input',{bubbles:true}));const c=document.querySelector('[data-filter=db] .option-list input');c.checked=true;c.dispatchEvent(new Event('change',{bubbles:true}));}");
 check('selection remains pending',JSON.stringify(await page.analysis())===JSON.stringify(accepted)&&await page.evaluate("!document.querySelector('#pending-filters').hidden"));
 await page.call('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape'});
 await page.action("document.querySelector('#apply-filters').click()");
 check('apply changes accepted selected population',(await page.analysis()).coverage.selected_records<72);
 await page.action("document.querySelector('#reset-filters').click()");
 check('reset restores canonical KPIs/charts',JSON.stringify((await page.analysis()).kpis)===JSON.stringify(accepted.kpis)&&JSON.stringify((await page.analysis()).charts)===JSON.stringify(accepted.charts));
 // Keyboard focus colour, using native Tab/Shift+Tab to activate focus-visible.
 await page.call('Emulation.setDeviceMetricsOverride',{width:1440,height:900,deviceScaleFactor:1,mobile:false});
 await page.evaluate("if(document.documentElement.dataset.theme!=='light')document.querySelector('#theme-toggle').click();document.querySelector('#table-search').scrollIntoView({block:'center',behavior:'instant'});document.querySelector('#table-search').focus()");
 for(const modifiers of [0,8]){await page.call('Input.dispatchKeyEvent',{type:'keyDown',key:'Tab',modifiers});await page.call('Input.dispatchKeyEvent',{type:'keyUp',key:'Tab',modifiers});}
 check('native keyboard focus corrected',await page.evaluate("document.activeElement.id==='table-search'&&getComputedStyle(document.activeElement).outlineColor==='rgb(36, 134, 100)'&&getComputedStyle(document.activeElement).outlineStyle==='solid'"));
 async function shot(file){const r=await page.call('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});await writeFile('docs/evidence/'+file,Buffer.from(r.data,'base64'));}
 if(name==='chrome'){
  await shot('phase3e2-focus-after.png');
  await page.evaluate("document.querySelector('#analysis-table').scrollIntoView({block:'start',behavior:'instant'});document.activeElement.blur()");await shot('phase3e2-table-after.png');
  await page.evaluate("document.querySelector('#filters').scrollIntoView({block:'start',behavior:'instant'})");await shot('phase3e2-billing-after.png');
  await page.call('Emulation.setDeviceMetricsOverride',{width:360,height:667,deviceScaleFactor:1,mobile:true});await page.pointer('[data-filter=db] summary');await shot('phase3e2-filter-after.png');
 }
 check('no browser exceptions',!browser.events.some(e=>e.method==='Runtime.exceptionThrown'));
 await writeFile(`data/processed/phase3e2-${name}.json`,JSON.stringify({checks,measurements},null,2));console.log(name+': '+checks.length+' focused checks passed.');
}catch(error){await writeFile(`data/processed/phase3e2-${name}-failure.json`,JSON.stringify({message:error.message,checks,measurements},null,2));throw error;}
finally{await browser.close();}
