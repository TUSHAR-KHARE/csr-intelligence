// All inputs and screenshots in this test are independently invented synthetic data.
// Run the local Flask app first, then: node tests/browser_dashboard.mjs
import assert from 'node:assert/strict';
import {mkdir, mkdtemp, writeFile} from 'node:fs/promises';
import path from 'node:path';
import {tmpdir} from 'node:os';
import {isDeepStrictEqual} from 'node:util';
import {launchBrowser, eventually, pause} from './browser_cdp.mjs';
import {formatNumber} from '../src/web/static/format.mjs';
import {reviewRefinements} from './browser_refinements.mjs';

const checks=[];
function check(label, condition) {assert.ok(condition,label);checks.push(label);console.log(`PASS ${label}`);}
const browser=await launchBrowser();
try {
  const page=await browser.page();await page.navigate(true);
  async function reconciles(label) {
    const expected=await page.analysis();
    const visible=await page.evaluate("Object.fromEntries([...document.querySelectorAll('[data-kpi]')].map(n=>[n.dataset.kpi,n.querySelector('.kpi-value').textContent]))");
    assert.deepEqual(visible,Object.fromEntries(Object.entries(expected.kpis).map(([key,value])=>[key,formatNumber(value.value)])));
    assert.equal(await page.evaluate("document.querySelector('[data-kpi]').dataset.kpi"),'total_mt');
    const chartData=await page.evaluate("Object.fromEntries([...document.querySelectorAll('[data-chart]')].map(card=>[card.dataset.chart,[...card.querySelectorAll('.chart-data tr')].slice(1).map(row=>[...row.cells].map(cell=>cell.textContent))]))");
    for(const [key,chart] of Object.entries(expected.charts)) {
      const rows=chart.data.map(row=>[row.label??row.date.split('-').reverse().join('-'),
        ...(key==='transporter_performance'?[...chart.series.map(category=>row.counts[category]),row.unclassified_records,row.total_records]:[row.value])].map((v,index)=>index===0?String(v):formatNumber(v)));
      assert.deepEqual(chartData[key],rows,key);
    }
    check(label,true);return expected;
  }
  const demo=await reconciles('synthetic: all 12 KPI displays and seven exact chart datasets match server');
  check('seven filter groups and actual reporting period',await page.evaluate("document.querySelectorAll('[data-filter]').length===7 && document.querySelector('#reporting-period').textContent==='01-01-2026 to 20-01-2026'"));
  for(const [key,value] of [['db',demo.filter_options.db.options[0].value],['city',demo.filter_options.city.options[0].value],
    ['transporter',demo.filter_options.transporter.options[0].value],['vehicle',demo.filter_options.vehicle.options[0].value],['status','Delivered'],['timeliness','On Time']]) {
    await page.action(`{const options=document.querySelectorAll('[data-filter="${key}"] .option-list input'); for(const input of options) input.checked=JSON.parse(input.value)===${JSON.stringify(value)};document.querySelector('#apply-filters').click();}`);
    const selected=await page.analysis();check(`${key} filter applies server selection`,selected.active_filters[key].includes(value)&&selected.coverage.selected_records<72);
    await page.action("document.querySelector('#reset-filters').click()");
  }
  await page.action("document.querySelector('#billing_start').value='2026-01-03';document.querySelector('#billing_end').value='2026-01-03';document.querySelector('#apply-filters').click()");
  check('inclusive same-day billing filter', (await page.analysis()).table.rows.every(row=>row.billing_date.startsWith('2026-01-03')));
  await page.action("document.querySelector('#reset-filters').click()");
  await page.action("for(const key of ['city','status']){const options=[...document.querySelectorAll(`[data-filter=\"${key}\"] .option-list input`)];options.find(n=>JSON.parse(n.value)===(key==='city'?'SYNTHETIC City 02':'Delivered')).checked=true;}document.querySelector('#apply-filters').click()");
  check('combined filters use AND and preserve record selection',(await page.analysis()).table.rows.every(row=>row.city==='SYNTHETIC City 02'&&row.status==='Delivered'));
  await page.action("document.querySelector('#reset-filters').click()");
  check('reset restores all records',(await page.analysis()).coverage.selected_records===72);
  check('loading state announces busy and disables conflicting controls',await page.evaluate('window.__loadingObserved===true'));
  for(const key of ['distributor_analysis','city_analysis','transporter_performance']) {
    for(const limit of key==='transporter_performance'?['all','3']:['5','all','10']) {
      await page.action(`{const select=document.querySelector('[data-chart-limit="${key}"]');select.value='${limit}';select.dispatchEvent(new Event('change'));}`);
      const analysis=await page.analysis();check(`${key} ${limit} changes chart only`,analysis.charts[key].limit===(limit==='all'?null:Number(limit))&&isDeepStrictEqual(analysis.kpis,demo.kpis));
    }
  }
  await page.evaluate("document.querySelector('[data-filter=db] details').open=true;const search=document.querySelector('[data-filter=db] .option-search');search.value='Distributor 02';search.dispatchEvent(new Event('input'))");
  check('searchable distributor options',await page.evaluate("[...document.querySelectorAll('[data-filter=db] .option-row')].filter(n=>!n.hidden).length===1"));
  await page.evaluate("document.querySelector('[data-filter=db] details').open=false;document.querySelector('#table-search').value='SYN-VEH-002';document.querySelector('#table-search').dispatchEvent(new Event('input'))");
  check('table search changes table only',await page.evaluate("document.querySelectorAll('#table-body [data-record-id]').length===4 && document.querySelector('#selected-records').textContent==='72'"));
  await page.evaluate("document.querySelector('#table-search').value='no-such-synthetic-record';document.querySelector('#table-search').dispatchEvent(new Event('input'))");
  check('table no-match state',await page.evaluate("document.querySelector('#table-body').textContent.includes('No records match this table search')"));
  await page.evaluate("document.querySelector('#table-search').value='';document.querySelector('#table-search').dispatchEvent(new Event('input'));document.querySelector('#next-page').click()");
  check('table pagination',await page.evaluate("document.querySelector('#table-summary').textContent.startsWith('11')"));
  await page.evaluate("document.querySelector('#page-size').value='25';document.querySelector('#page-size').dispatchEvent(new Event('change'))");
  check('table page size',await page.evaluate("document.querySelectorAll('#table-body [data-record-id]').length===25"));
  await page.evaluate("document.querySelector('[data-chart=delivery_status] [tabindex]').focus()");
  check('keyboard chart details show exact value',await page.evaluate("!document.querySelector('#chart-tooltip').hidden && document.querySelector('#chart-tooltip').textContent.includes('MT')"));
  const mark=await page.evaluate("(()=>{const b=document.querySelector('[data-chart=daily_billing_trend] circle').getBoundingClientRect();return{x:b.x+b.width/2,y:b.y+b.height/2};})()");
  await page.call('Input.dispatchMouseEvent',{type:'mouseMoved',...mark});
  check('pointer hover details',await page.evaluate("!document.querySelector('#chart-tooltip').hidden && document.querySelector('#chart-tooltip').textContent.includes('MT')"));
  await page.click('[data-chart=city_analysis] .expand-button');await pause(250);
  check('fullscreen chart opens',await page.evaluate("!!document.fullscreenElement || !!document.querySelector('.chart-expanded')"));
  await page.evaluate("document.fullscreenElement?document.exitFullscreen():document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}))");
  await eventually(()=>page.evaluate("!document.fullscreenElement && !document.querySelector('.chart-expanded')"),'fullscreen exit');
  check('fullscreen chart exits',true);
  await page.action("for(const [key,value] of [['status','Pending'],['timeliness','On Time']]){[...document.querySelectorAll(`[data-filter=\"${key}\"] input[type=checkbox]`)].find(n=>JSON.parse(n.value)===value).checked=true;}document.querySelector('#apply-filters').click()");
  check('empty filtered dashboard',(await page.analysis()).coverage.selected_records===0&&await page.evaluate("!document.querySelector('#empty-banner').hidden && document.querySelectorAll('.chart-empty').length===7"));
  await reconciles('empty KPI values and exact chart data match server');
  await page.action("document.querySelector('#reset-filters').click()");

  const fixtureDir=await mkdtemp(path.join(tmpdir(),'csr-synthetic-fixtures-'));
  const fixture=path.join(fixtureDir,'browser-synthetic.csv');
  const headers='Billing Date,DB Delivery Date,LR No.,Qty in MT,Standard TAT,Ship to Party Name,Ship to Party,Ship to Party City,Forwarding Agent Name,Vehicle No';
  const csv=headers+'\n'+Array.from({length:24},(_,i)=>
    `01-01-2026,${i%3?'04-01-2026':''},SYN-LR-${i},1.25,3,SYNTHETIC Browser DB ${i%8},SYN-CODE-${i},SYNTHETIC City ${i%4},SYNTHETIC Carrier ${i%3},SYN-VEH-${i}\n`).join('');
  await writeFile(fixture,csv);
  async function choose(file) {
    const {root}=await page.call('DOM.getDocument');const {nodeId}=await page.call('DOM.querySelector',{nodeId:root.nodeId,selector:'#file'});
    await page.call('DOM.setFileInputFiles',{nodeId,files:[file]});
  }
  await choose(fixture);
  await page.action("document.querySelector('#upload').click()");
  check('single CSV upload renders uploaded source',(await page.analysis()).mode==='uploaded'&&await page.evaluate("document.querySelector('#source-badge').dataset.mode==='uploaded'"));
  await reconciles('uploaded: all KPI displays and seven exact chart datasets match server');
  await page.action("[...document.querySelectorAll('[data-filter=status] .option-list input')].find(n=>JSON.parse(n.value)==='Delivered').checked=true;document.querySelector('#apply-filters').click()");
  const prior=await page.analysis();
  const other=await browser.page();await other.navigate();
  check('fresh tab is isolated welcome while first remains uploaded',(await other.analysis())===null&&(await page.analysis()).mode==='uploaded');
  await other.call('Page.bringToFront');await pause(400);
  await page.call('Page.setWebLifecycleState',{state:'frozen'});await pause(250);await page.call('Page.setWebLifecycleState',{state:'active'});
  await page.call('Page.bringToFront');
  check('background and freeze/resume retain uploaded analysis',JSON.stringify((await page.analysis()).kpis)===JSON.stringify(prior.kpis));
  // Backend holds four disposable engines. Four independent synthetic uploads
  // reclaim this tab's cached handle, without introducing a user session deadline.
  await writeFile(fixture,'fixture changed after byte snapshot');
  const networkStart=browser.events.length;
  await other.evaluate(`(async()=>{const csv=${JSON.stringify(csv)};for(let i=0;i<4;i++){const b=await(await fetch('/api/bootstrap')).json();const f=new FormData();f.append('file',new File([csv],'cache-fixture.csv'));f.append('parameters',JSON.stringify({analysis_date:'2026-01-31'}));const r=await fetch('/api/upload',{method:'POST',headers:{'X-Tab-Key':b.tab,'X-CSRF-Token':b.csrf},body:f});if(!r.ok)throw new Error('Synthetic cache fixture failed');}})()`);
  await page.action("document.querySelector('#apply-filters').click()");
  const rebuilt=await page.analysis();
  check('automatic cache rebuild preserves snapshot, filters and analysis',JSON.stringify(rebuilt.kpis)===JSON.stringify(prior.kpis)&&JSON.stringify(rebuilt.active_filters)===JSON.stringify(prior.active_filters)&&JSON.stringify(rebuilt.record_ids)===JSON.stringify(prior.record_ids));
  check('cache miss and automatic upload observed in real browser',browser.events.slice(networkStart).some(e=>e.method==='Network.responseReceived'&&e.params.response.url.endsWith('/api/analyze')&&e.params.response.status===409)&&browser.events.slice(networkStart).some(e=>e.method==='Network.responseReceived'&&e.params.response.url.endsWith('/api/upload')&&e.params.response.status===200));
  await writeFile(fixture,csv);
  await page.call('Page.reload',{ignoreCache:true});await eventually(()=>page.evaluate("window.__analysisState?.mode==='welcome' && document.querySelector('#source-badge').hidden"),'fresh reload welcome');
  check('reload does not restore uploaded file or data',await page.evaluate("document.querySelector('#file').files.length===0"));

  const invalid=path.join(fixtureDir,'invalid-synthetic.txt');await writeFile(invalid,'synthetic invalid input');
  await choose(invalid);await page.action("document.querySelector('#upload').click()");
  check('invalid upload has safe error and welcome remains visible',await page.evaluate("!document.querySelector('#error-banner').hidden && !document.querySelector('#welcome').hidden"));
  await page.action("document.querySelector('#explore-demo').click()");check('explicit demo clears error and selected file',await page.evaluate("document.querySelector('#error-banner').hidden && document.querySelector('#file').files.length===0"));
  const xss=path.join(fixtureDir,'xss-synthetic.csv');
  await writeFile(xss,'Billing Date,DB Delivery Date,LR No.,Qty in MT,Standard TAT,Ship to Party Name,Ship to Party,Ship to Party City,Forwarding Agent Name,Vehicle No\n01-01-2026,01-01-2026,SYN-LR,0,0,<img src=x onerror=window.__xss=1>,SYN-CODE,SYN-CITY,SYN-CARRIER,SYN-VEH\n');
  await choose(xss);await page.action("document.querySelector('#upload').click()");
  check('untrusted labels rendered as text without script execution',await page.evaluate("!window.__xss && !document.querySelector('#table-body img') && document.querySelector('#table-body').textContent.includes('<img')"));
  const zero=await page.analysis();
  check('zero quantity does not remove valid record TAT and rate',zero.kpis.total_mt.display==='0.00'&&zero.kpis.average_actual_tat.display==='0.00'&&zero.kpis.outstanding_mt_percentage.display==='N/A'&&zero.kpis.on_time_delivery_rate.display==='100.00');
  await reconciles('zero and N/A values remain faithful to the engine');
  await page.click('#demo');await page.click('#confirm-reset');await other.close();await page.action("document.querySelector('#explore-demo').click()");
  check('no persistent browser report storage',await page.evaluate("localStorage.length===0 && sessionStorage.length===0 && document.cookie===''"));
  await reviewRefinements({page,browser,check,choose,fixtureDir,csv,reconciles});
  await mkdir('docs/evidence',{recursive:true});
  for(const [label,width,height] of [['desktop',1366,768],['tablet',820,1100],['mobile',390,844]]) {
    await page.call('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:width<600});await pause(350);
    await page.evaluate('document.activeElement?.blur();window.scrollTo(0,0)');await pause(150);
    check(`${label} layout has no document overflow`,await page.evaluate('document.documentElement.scrollWidth<=window.innerWidth'));
    check(`${label} screenshot is synthetic only`,(await page.analysis()).mode==='synthetic'&&await page.evaluate("document.querySelector('#file-name').textContent==='synthetic-demo.csv'"));
    await page.screenshot(`docs/evidence/phase3c-synthetic-${label}.png`);
  }
  const exceptions=browser.events.filter(e=>e.method==='Runtime.exceptionThrown');
  const consoleErrors=browser.events.filter(e=>e.method==='Runtime.consoleAPICalled'&&e.params.type==='error');
  const logErrors=browser.events.filter(e=>e.method==='Log.entryAdded'&&e.params.entry.level==='error'&&!/status of (400|409|422)/.test(e.params.entry.text));
  const applicationOrigin=new URL(process.env.CSR_PREVIEW_URL??'http://127.0.0.1:5000/').origin;
  const externalRequests=browser.events.filter(e=>e.method==='Network.requestWillBeSent'&&/^https?:/.test(e.params.request.url)&&new URL(e.params.request.url).origin!==applicationOrigin);
  if(externalRequests.length) console.log('Unexpected request URLs:',externalRequests.map(e=>e.params.request.url));
  check('dashboard makes no requests to external services',!externalRequests.length);
  if(exceptions.length||consoleErrors.length||logErrors.length) console.log(JSON.stringify({exceptions,consoleErrors,logErrors},null,2));
  check('no unexpected browser JavaScript, CSP or resource errors',!exceptions.length&&!consoleErrors.length&&!logErrors.length);
  const resultFile=process.env.CSR_BROWSER_RESULTS??path.join(fixtureDir,'phase3c-browser-results.json');
  await writeFile(resultFile,JSON.stringify({browser:'Installed Chrome (headless, fresh isolated profile)',checks:checks.map(name=>({name,passed:true})),screenshots:'Synthetic only'},null,2));
  console.log(`Synthetic browser evidence: ${resultFile}`);
  console.log(`${checks.length} real-browser checks passed.`);
} finally {await browser.close();}
