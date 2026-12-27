// Synthetic-only real-layout regression. --baseline records the pre-correction defect.
import assert from 'node:assert/strict';
import {writeFile,mkdtemp,mkdir} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {launchBrowser,eventually} from './browser_cdp.mjs';
const baseline=process.argv.includes('--baseline'), browser=await launchBrowser(),checks=[],measurements=[];
const directory=await mkdtemp(path.join(tmpdir(),'csr-chart-sizing-'));
function check(name,value){assert.ok(value,name);checks.push({name,passed:true});console.log('PASS '+name);}
const metrics=`[...document.querySelectorAll('.chart-card')].map(card=>{const b=card.querySelector('.chart-body'),s=b.querySelector('svg'),c=window.__analysisState.analysis.charts[card.dataset.chart];return {key:card.dataset.chart,width:b.clientWidth,viewWidth:s?.viewBox.baseVal.width,viewHeight:s?.viewBox.baseVal.height,emptyValid:!!b.querySelector('.chart-empty')&&(!c.data.length||c.available===false),scrollHeight:b.scrollHeight,height:b.clientHeight};})`;
function sized(rows){return rows.length===7&&rows.every(r=>r.width>0&&(r.emptyValid||r.viewWidth>0&&(['delivery_status','delivery_performance'].includes(r.key)||Math.abs(r.viewWidth-Math.max(280,r.width-4))<1)));}
async function capture(page,name){
 // Full-page capture can resize Chrome's layout and accidentally repair the
 // baseline defect. Capture only the unchanged viewport around TAT/trend.
 await page.evaluate("window.scrollTo({top:document.querySelector('[data-chart=tat_comparison]').getBoundingClientRect().top+scrollY-100,behavior:'instant'})");
 const shot=await page.call('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});
 await writeFile('docs/evidence/'+name,Buffer.from(shot.data,'base64'));
}
async function choose(page,file){const {root}=await page.call('DOM.getDocument');const {nodeId}=await page.call('DOM.querySelector',{nodeId:root.nodeId,selector:'#file'});await page.call('DOM.setFileInputFiles',{nodeId,files:[file]});}
try{
 await mkdir('docs/evidence',{recursive:true});
 for(const mobile of [false,true]){
  const page=await browser.page(mobile?390:1440,mobile?844:1050);
  await page.call('Page.addScriptToEvaluateOnNewDocument',{source:`window.__chartReads=[];const native=Object.getOwnPropertyDescriptor(Element.prototype,'clientWidth');Object.defineProperty(Element.prototype,'clientWidth',{...native,get(){const value=native.get.call(this);if(this.classList?.contains('chart-body'))window.__chartReads.push({value,hidden:!!this.closest('[hidden]')});return value;}});`});
  await page.navigate();
  if(await page.evaluate("document.documentElement.dataset.theme==='dark'"))await page.click('#theme-toggle');
  const fixture=await page.evaluate("fetch('/downloads/sample.csv').then(r=>r.text())");const file=path.join(directory,'synthetic.csv');await writeFile(file,fixture);
  const xlsx=await page.evaluate("fetch('/downloads/sample.xlsx').then(r=>r.arrayBuffer()).then(b=>Array.from(new Uint8Array(b)))");const replacement=path.join(directory,'synthetic.xlsx');await writeFile(replacement,Buffer.from(xlsx));
  await choose(page,file);await page.action("document.querySelector('#upload').click()");
  const initial=await page.evaluate(metrics),accepted=await page.analysis();measurements.push({mobile,initial});
  const hiddenReads=await page.evaluate('window.__chartReads.filter(r=>r.hidden||r.value===0)');
  if(baseline){
   check(`${mobile?'mobile':'desktop'} baseline reproduces hidden-width render`,!sized(initial)&&hiddenReads.length>0);
   await capture(page,`chart-sizing-before-${mobile?'mobile':'desktop'}.png`);
   check('baseline screenshot did not trigger a repairing redraw',!sized(await page.evaluate(metrics)));
  }else{
   check(`${mobile?'mobile':'desktop'} all seven initial plots correctly sized`,sized(initial)&&hiddenReads.length===0);
   check('no unnecessary initial chart-body scrollbars',initial.every(r=>r.scrollHeight<=r.height+1));
   await capture(page,`chart-sizing-after-${mobile?'mobile':'desktop'}-light.png`);
  }
  await page.click('[data-chart=tat_comparison] .expand-button');
  await eventually(()=>page.evaluate("!!document.fullscreenElement||!!document.querySelector('.chart-expanded')"),'fullscreen entered');
  await page.evaluate("document.fullscreenElement?document.exitFullscreen():document.querySelector('.chart-expanded .expand-button').click()");
  await eventually(()=>page.evaluate("!document.fullscreenElement&&!document.querySelector('.chart-expanded')"),'fullscreen exited');
  await eventually(async()=>sized(await page.evaluate(metrics)),'plots after fullscreen');
  const after=await page.evaluate(metrics);measurements.at(-1).afterFullscreen=after;
  check(`${mobile?'mobile':'desktop'} post-fullscreen dimensions use visible containers`,sized(after));
  if(baseline){await page.close();continue;}
  check(`${mobile?'mobile':'desktop'} initial equals post-fullscreen SVG geometry`,JSON.stringify(initial)===JSON.stringify(after));
  check('fullscreen leaves analytical values unchanged',JSON.stringify(await page.analysis())===JSON.stringify(accepted));
  for(const key of initial.map(r=>r.key).filter(key=>key!=='tat_comparison')){
   await page.click(`[data-chart=${key}] .expand-button`);
   await eventually(()=>page.evaluate("!!document.fullscreenElement||!!document.querySelector('.chart-expanded')"),'chart fullscreen entered');
   await page.evaluate("document.fullscreenElement?document.exitFullscreen():document.querySelector('.chart-expanded .expand-button').click()");
   await eventually(async()=>await page.evaluate("!document.fullscreenElement&&!document.querySelector('.chart-expanded')")&&JSON.stringify(await page.evaluate(metrics))===JSON.stringify(initial),'all normal chart geometry restored');
   check(`fullscreen exit preserves all plot dimensions: ${key}`,JSON.stringify(await page.evaluate(metrics))===JSON.stringify(initial));
  }
  await page.click('#theme-toggle');check('dark theme preserves dimensions',sized(await page.evaluate(metrics)));
  await capture(page,`chart-sizing-after-${mobile?'mobile':'desktop'}-dark.png`);
  // A replacement must be sized correctly at its first completed state too.
  await choose(page,replacement);await page.action("document.querySelector('#upload').click()");check('XLSX replacement first render sized',sized(await page.evaluate(metrics)));
  await page.evaluate("{const n=[...document.querySelectorAll('[data-filter=status] input[type=checkbox]')].find(n=>JSON.parse(n.value)==='Pending');n.checked=true;n.dispatchEvent(new Event('change',{bubbles:true}));}");
  await page.action("document.querySelector('#apply-filters').click()");check('applied-filter render sized',sized(await page.evaluate(metrics)));
  await page.action("document.querySelector('#reset-filters').click()");check('reset-filter render sized',sized(await page.evaluate(metrics)));
  check('reset restores original metrics and charts',JSON.stringify((await page.analysis()).kpis)===JSON.stringify(accepted.kpis)&&JSON.stringify((await page.analysis()).charts)===JSON.stringify(accepted.charts));
  for(const [width,height] of mobile?[[844,390],[390,844]]:[[1100,900],[1440,1050]]){
   await page.call('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile});await eventually(async()=>sized(await page.evaluate(metrics)),'resize/orientation redraw');
   check('resize/orientation keeps all plot widths correct',sized(await page.evaluate(metrics)));
  }
  // Fresh demo activation exercises the same previously hidden analytical parent.
  await page.navigate(true);check('demo first render sized',sized(await page.evaluate(metrics)));
  // Preserve deliberate category scrolling rather than hiding overflow with CSS.
  await page.action("{const n=document.querySelector('[data-chart-limit=distributor_analysis]');n.value='all';n.dispatchEvent(new Event('change'));}");
  check('large category chart retains intended scrolling',await page.evaluate("(()=>{const n=document.querySelector('[data-chart=distributor_analysis] .chart-body');return getComputedStyle(n).overflowY==='auto'&&n.scrollHeight>n.clientHeight;})()"));
  await page.close();
 }
 check('no browser runtime exceptions',!browser.events.some(e=>e.method==='Runtime.exceptionThrown'));
 await writeFile(`data/processed/chart-sizing-${baseline?'before':'after'}.json`,JSON.stringify({checks,measurements},null,2));
 console.log(checks.length+' chart sizing checks passed.');
}finally{await browser.close();}
