// Native browser downloads and uploads use only the canonical synthetic sample.
import assert from 'node:assert/strict';
import {mkdtemp, readFile, writeFile, mkdir} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {isDeepStrictEqual} from 'node:util';
import {launchBrowser, eventually, pause} from './browser_cdp.mjs';

const browser=await launchBrowser(),checks=[];
const directory=await mkdtemp(path.join(tmpdir(),'csr-sample-downloads-'));
function check(name,value) {assert.ok(value,name);checks.push(name);console.log(`PASS ${name}`);}
async function pressEnter(page) {
  await page.call('Input.dispatchKeyEvent',{type:'rawKeyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
  await page.call('Input.dispatchKeyEvent',{type:'char',key:'Enter',code:'Enter',text:'\r',unmodifiedText:'\r',windowsVirtualKeyCode:13});
  await page.call('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
}
try {
  await browser.send('Browser.setDownloadBehavior',{behavior:'allow',downloadPath:directory,eventsEnabled:true});
  const page=await browser.page(1366,768);
  await page.call('Page.addScriptToEvaluateOnNewDocument',{source:"window.__pageLeaves=0;window.addEventListener('pagehide',()=>window.__pageLeaves++);"});
  await page.navigate();
  check('welcome has accessible CSV/XLSX download choices',await page.evaluate("document.querySelector('.sample-download summary').textContent==='Download sample report' && document.querySelector('#sample-csv').textContent==='CSV (.csv)' && document.querySelector('#sample-xlsx').textContent==='Excel (.xlsx)'"));
  await page.evaluate("document.querySelector('.sample-download summary').focus()");await pressEnter(page);
  check('keyboard opens the compact download control',await page.evaluate("document.querySelector('.sample-download').open"));
  await page.call('Input.dispatchKeyEvent',{type:'rawKeyDown',key:'Tab',code:'Tab',windowsVirtualKeyCode:9});
  await page.call('Input.dispatchKeyEvent',{type:'keyUp',key:'Tab',code:'Tab',windowsVirtualKeyCode:9});
  check('Tab reaches the first download choice',await page.evaluate("document.activeElement.id==='sample-csv'"));
  const paths={};
  for(const format of ['csv','xlsx']) {
    const start=browser.events.length;
    await page.evaluate(`document.querySelector('#sample-${format}').focus()`);await pressEnter(page);
    let download;
    await eventually(()=>{
      download=browser.events.slice(start).find(e=>e.method==='Browser.downloadWillBegin');
      return download && browser.events.slice(start).some(e=>e.method==='Browser.downloadProgress'&&e.params.guid===download.params.guid&&e.params.state==='completed');
    },`${format} native download completed`);
    const expected=`CSR_Sample_Report.${format}`;paths[format]=path.join(directory,expected);
    check(`${format} native download has exact suggested filename`,download.params.suggestedFilename===expected);
    check(`${format} downloaded bytes are nonempty`,(await readFile(paths[format])).length>100);
    check(`${format} download keeps welcome inactive without navigation`,await page.evaluate("window.__pageLeaves===0 && window.__analysisState.mode==='welcome' && document.querySelector('#source-badge').hidden && document.querySelector('#analysis-content').hidden"));
  }
  const csv=await readFile(paths.csv,'utf8');
  check('CSV contains canonical synthetic identities only',csv.includes('SYNTHETIC Distributor')&&csv.includes('SYN-CODE-')&&csv.includes('SYN-VEH-'));
  const headers=await page.evaluate("(async()=>{const result=[];for(const format of ['csv','xlsx']){const r=await fetch('/downloads/sample.'+format);await r.arrayBuffer();result.push({format,status:r.status,type:r.headers.get('Content-Type'),disposition:r.headers.get('Content-Disposition'),cache:r.headers.get('Cache-Control')});}return result;})()");
  check('HTTP content types, filenames and no-store are correct',headers.every(h=>h.status===200&&h.disposition.includes(`CSR_Sample_Report.${h.format}`)&&h.cache==='no-store')&&headers[0].type==='text/csv; charset=utf-8'&&headers[1].type==='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');
  await mkdir('docs/evidence',{recursive:true});
  await page.evaluate('document.activeElement?.blur();window.scrollTo(0,0)');
  const shot=async filename=>{const image=await page.call('Page.captureScreenshot',{format:'png',captureBeyondViewport:false});await writeFile(filename,Buffer.from(image.data,'base64'));};
  await shot('docs/evidence/phase3d1-welcome-desktop-light.png');
  await page.click('#theme-toggle');await pause(120);
  check('download control uses dark theme',await page.evaluate("document.documentElement.dataset.theme==='dark' && getComputedStyle(document.querySelector('#sample-csv')).backgroundColor==='rgb(25, 45, 36)'"));
  await shot('docs/evidence/phase3d1-welcome-desktop-dark.png');
  await page.call('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});await pause(160);
  check('mobile download options do not overflow',await page.evaluate("document.documentElement.scrollWidth<=innerWidth && [...document.querySelectorAll('.sample-download-options a')].every(a=>{const r=a.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth;})"));
  await shot('docs/evidence/phase3d1-welcome-mobile.png');
  await page.click('#theme-toggle');await pause(120);
  check('mobile light theme keeps both download choices visible',await page.evaluate("document.documentElement.dataset.theme==='light' && [...document.querySelectorAll('.sample-download-options a')].every(a=>{const r=a.getBoundingClientRect();return r.width>0&&r.left>=0&&r.right<=innerWidth;})"));
  await shot('docs/evidence/phase3d1-welcome-mobile-light.png');
  await page.click('#theme-toggle');
  await page.call('Emulation.setDeviceMetricsOverride',{width:820,height:1100,deviceScaleFactor:1,mobile:false});await pause(100);
  check('tablet control remains within viewport',await page.evaluate('document.documentElement.scrollWidth<=innerWidth'));
  await page.call('Emulation.setDeviceMetricsOverride',{width:1366,height:768,deviceScaleFactor:1,mobile:false});
  await page.click('#theme-toggle');
  await page.action("document.querySelector('#explore-demo').click()");
  const canonical=await page.analysis();
  check('explicit demo still yields twelve KPIs and seven charts',Object.keys(canonical.kpis).length===12&&Object.keys(canonical.charts).length===7&&canonical.coverage.selected_records===72);
  await page.evaluate("{const option=[...document.querySelectorAll('[data-filter=status] input[type=checkbox]')].find(n=>JSON.parse(n.value)==='Pending');option.checked=true;option.dispatchEvent(new Event('change',{bubbles:true}));}");
  await page.evaluate("(async()=>{for(const format of ['csv','xlsx']){const r=await fetch('/downloads/sample.'+format);if(!r.ok)throw new Error('Sample download failed');await r.arrayBuffer();}})()");
  check('sample downloads leave accepted demo and unapplied selections unchanged',isDeepStrictEqual(await page.analysis(),canonical)&&await page.evaluate("!document.querySelector('#pending-filters').hidden && !!document.querySelector('[data-filter=status] input:checked')"));
  async function choose(file) {
    const {root}=await page.call('DOM.getDocument');const {nodeId}=await page.call('DOM.querySelector',{nodeId:root.nodeId,selector:'#file'});
    await page.call('DOM.setFileInputFiles',{nodeId,files:[file]});
  }
  for(const format of ['csv','xlsx']) {
    await choose(paths[format]);await page.action("document.querySelector('#upload').click()");
    const uploaded=await page.analysis();
    check(`${format} browser re-upload succeeds with all 72 records`,uploaded.mode==='uploaded'&&uploaded.coverage.selected_records===72&&uploaded.source_metadata.source_filename===`CSR_Sample_Report.${format}`);
    check(`${format} re-upload reconciles all KPI/chart datasets`,isDeepStrictEqual(uploaded.kpis,canonical.kpis)&&isDeepStrictEqual(uploaded.charts,canonical.charts)&&isDeepStrictEqual(uploaded.coverage,canonical.coverage));
    await page.evaluate("(async()=>{for(const format of ['csv','xlsx'])await(await fetch('/downloads/sample.'+format)).arrayBuffer();})()");
    check(`${format} active upload is not replaced by sample downloads`,isDeepStrictEqual(await page.analysis(),uploaded));
  }
  check('one compact export menu without dataset persistence',await page.evaluate("document.querySelectorAll('#download-toggle').length===1&&document.querySelectorAll('#download-options [data-export]').length===3 && sessionStorage.length===0 && document.cookie==='' && Object.keys(localStorage).every(k=>k==='csr-theme')"));
  const errors=browser.events.filter(e=>e.method==='Runtime.exceptionThrown'||(e.method==='Log.entryAdded'&&e.params.entry.level==='error'));
  if(errors.length) console.log(JSON.stringify(errors));check('no unexpected browser console/CSP/resource errors',errors.length===0);
  const result=path.join(directory,'phase3d1-browser-results.json');
  await writeFile(result,JSON.stringify({checks:checks.map(name=>({name,passed:true})),screenshots:'Welcome with independently generated sample downloads only'},null,2));
  console.log(`${checks.length} sample-download browser checks passed.\n${result}`);
} finally {await browser.close();}
