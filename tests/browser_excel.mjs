// Endpoint contract verification; the Phase 3D.5 menu is checked separately.
import assert from 'node:assert/strict';
import {writeFile} from 'node:fs/promises';
import {launchBrowser} from './browser_cdp.mjs';
const browser=await launchBrowser(), checks=[];
function check(name,value){assert.ok(value,name);checks.push({name,passed:true});console.log('PASS '+name);}
try {
 const page=await browser.page();await page.navigate(true);
 const accepted=await page.analysis();
 await page.evaluate("{const n=[...document.querySelectorAll('[data-filter=status] input[type=checkbox]')].find(n=>JSON.parse(n.value)==='Pending');n.checked=true;n.dispatchEvent(new Event('change',{bubbles:true}));}");
 const result=await page.evaluate(`(async()=>{
  const {AnalysisSession}=await import('/static/session.mjs');
  const boot=JSON.parse(document.querySelector('#bootstrap').textContent);
  const session=new AnalysisSession(boot);session.analysis=window.__analysisState.analysis;
  const selection=session.exportSelection();
  const response=await fetch('/api/export/excel',{method:'POST',headers:{...session.headers(),'Content-Type':'application/json'},body:JSON.stringify(selection)});
  const data=new Uint8Array(await response.arrayBuffer());
  const other=await(await fetch('/api/bootstrap')).json();
  const denied=await fetch('/api/export/excel',{method:'POST',headers:{'X-Tab-Key':other.tab,'X-CSRF-Token':other.csrf,'Content-Type':'application/json'},body:JSON.stringify({...selection,mode:'uploaded',handle:'unavailable-synthetic-test-handle'})});
  return {status:response.status,filename:response.headers.get('Content-Disposition'),type:response.headers.get('Content-Type'),cache:response.headers.get('Cache-Control'),signature:[...data.slice(0,2)],size:data.length,filters:selection.filters,denied:denied.status};
 })()`);
 check('guarded Excel request succeeds in real browser',result.status===200&&result.signature.join(',')==='80,75'&&result.size>1000);
 check('correct attachment headers and no-store',result.type==='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'&&/CSR_Analysis_Report_\d{4}-\d{2}-\d{2}.xlsx/.test(result.filename)&&result.cache==='no-store');
 check('pending controls excluded from export selection',JSON.stringify(result.filters)===JSON.stringify(accepted.active_filters));
 check('accepted dashboard and pending indicator remain unchanged',JSON.stringify(await page.analysis())===JSON.stringify(accepted)&&await page.evaluate("!document.querySelector('#pending-filters').hidden"));
 check('unavailable uploaded reference rejected',result.denied===409);
 check('one compact three-format menu and no persistent report state',await page.evaluate("document.querySelectorAll('#download-toggle').length===1&&document.querySelectorAll('#download-options [data-export]').length===3&&sessionStorage.length===0&&document.cookie===''&&Object.keys(localStorage).every(k=>k==='csr-theme')"));
 check('no browser runtime errors',!browser.events.some(e=>e.method==='Runtime.exceptionThrown'));
 await writeFile('data/processed/phase3d2-browser-results.json',JSON.stringify({checks},null,2));
 console.log(checks.length+' Excel browser checks passed.');
} finally {await browser.close();}
