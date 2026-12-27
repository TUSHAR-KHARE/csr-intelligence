// Endpoint integration contract; the Phase 3D.5 menu is checked separately.
import assert from 'node:assert/strict';
import {writeFile,mkdtemp} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import path from 'node:path';
import {spawnSync} from 'node:child_process';
import {launchBrowser,eventually} from './browser_cdp.mjs';
const browser=await launchBrowser(),checks=[],folder=await mkdtemp(path.join(tmpdir(),'csr-png-'));
function check(name,value){assert.ok(value,name);checks.push({name,passed:true});console.log('PASS '+name);}
try{
 const page=await browser.page();await page.navigate(true);const accepted=await page.analysis();
 await page.evaluate("{const n=[...document.querySelectorAll('[data-filter=status] input[type=checkbox]')].find(n=>JSON.parse(n.value)==='Pending');n.checked=true;n.dispatchEvent(new Event('change',{bubbles:true}));}");
 async function exportPNG(handle=null){
  return page.evaluate(`(async()=>{
   const {AnalysisSession}=await import('/static/session.mjs');const boot=JSON.parse(document.querySelector('#bootstrap').textContent);
   const session=new AnalysisSession(boot);session.analysis=window.__analysisState.analysis;session.handle=${JSON.stringify(handle)};
   const selection=session.exportSelection();
   const response=await fetch('/api/export/png',{method:'POST',headers:{...session.headers(),'Content-Type':'application/json'},body:JSON.stringify(selection)});
   const data=new Uint8Array(await response.arrayBuffer());let binary='';for(const n of data)binary+=String.fromCharCode(n);
   return {status:response.status,type:response.headers.get('Content-Type'),filename:response.headers.get('Content-Disposition'),cache:response.headers.get('Cache-Control'),filters:selection.filters,bytes:btoa(binary)};
  })()`);
 }
 if(await page.evaluate("document.documentElement.dataset.theme==='dark'"))await page.click('#theme-toggle');
 const light=await exportPNG();check('guarded PNG response succeeds',light.status===200&&Buffer.from(light.bytes,'base64').subarray(0,8).equals(Buffer.from([137,80,78,71,13,10,26,10])));
 check('PNG MIME, exact filename pattern and no-store',light.type==='image/png'&&/CSR_Dashboard_\d{4}-\d{2}-\d{2}\.png/.test(light.filename)&&light.cache==='no-store');
 check('unapplied filter draft excluded',JSON.stringify(light.filters)===JSON.stringify(accepted.active_filters));
 await page.click('#theme-toggle');const dark=await exportPNG();
 check('website is dark and PNG response still succeeds',await page.evaluate("document.documentElement.dataset.theme==='dark'")&&dark.status===200);
 const lightPath=path.join(folder,'light.png'),darkPath=path.join(folder,'dark.png');await writeFile(lightPath,Buffer.from(light.bytes,'base64'));await writeFile(darkPath,Buffer.from(dark.bytes,'base64'));
 const verify=spawnSync('.venv/Scripts/python.exe',['-c',"from PIL import Image,ImageChops; import sys; a=Image.open(sys.argv[1]); b=Image.open(sys.argv[2]); assert a.size==b.size and a.width==3200; assert a.getpixel((0,0))==b.getpixel((0,0))==(243,247,244); assert ImageChops.difference(a.crop((0,900,a.width,a.height)),b.crop((0,900,b.width,b.height))).getbbox() is None; print('light output, same dimensions and matching analytical pixels')",lightPath,darkPath],{encoding:'utf8',windowsHide:true});
 check('both themes export the same light analytical pixels',verify.status===0);
 check('exports preserve accepted analysis and pending state',JSON.stringify(await page.analysis())===JSON.stringify(accepted)&&await page.evaluate("!document.querySelector('#pending-filters').hidden"));
 const csv=await page.evaluate("fetch('/downloads/sample.csv').then(r=>r.text())");const fixture=path.join(folder,'synthetic.csv');await writeFile(fixture,csv);
 const start=browser.events.length;const {root}=await page.call('DOM.getDocument');const {nodeId}=await page.call('DOM.querySelector',{nodeId:root.nodeId,selector:'#file'});await page.call('DOM.setFileInputFiles',{nodeId,files:[fixture]});await page.action("document.querySelector('#upload').click()");
 const uploadEvent=browser.events.slice(start).find(e=>e.method==='Network.responseReceived'&&e.params.response.url.endsWith('/api/upload'));
 const body=await page.call('Network.getResponseBody',{requestId:uploadEvent.params.requestId});const payload=JSON.parse(body.body);
 const uploaded=await page.analysis();const report=await exportPNG(payload.handle);
 check('uploaded source exports successfully without replacement',uploaded.mode==='uploaded'&&report.status===200&&JSON.stringify(await page.analysis())===JSON.stringify(uploaded));
 const denied=await page.evaluate(`(async()=>{const other=await(await fetch('/api/bootstrap')).json();const response=await fetch('/api/export/png',{method:'POST',headers:{'X-Tab-Key':other.tab,'X-CSRF-Token':other.csrf,'Content-Type':'application/json'},body:JSON.stringify({mode:'uploaded',handle:${JSON.stringify(payload.handle)},source_sha256:${JSON.stringify(uploaded.source_metadata.sha256)},analysis_date:${JSON.stringify(uploaded.source_metadata.analysis_date)},filters:{},charts:{}})});return {status:response.status,error:(await response.json()).error};})()`);
 check('real cross-tab uploaded handle is rejected',denied.status===409&&denied.error==='rebuild_required');
 check('one compact menu without report persistence or runtime errors',await page.evaluate("document.querySelectorAll('#download-toggle').length===1&&document.querySelectorAll('#download-options [data-export]').length===3&&sessionStorage.length===0&&document.cookie===''&&Object.keys(localStorage).every(k=>k==='csr-theme')")&&!browser.events.some(e=>e.method==='Runtime.exceptionThrown'));
 await writeFile('data/processed/phase3d4-browser-results.json',JSON.stringify({checks,syntheticImageDirectory:folder},null,2));console.log(checks.length+' PNG browser checks passed.');
}finally{await browser.close();}
