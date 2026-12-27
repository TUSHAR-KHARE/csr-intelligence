import test from 'node:test';
import assert from 'node:assert/strict';
import {AnalysisSession} from '../src/web/static/session.mjs';
import {EXPORT_ERROR} from '../src/web/static/export_request.mjs';
const boot={tab:'synthetic-tab',csrf:'synthetic-signature',upload_bytes:5*1024*1024};
const accepted=()=>({mode:'uploaded',source_metadata:{sha256:'SYNTHETIC-HASH',analysis_date:'2026-01-31'},
 active_filters:{status:['Pending'],billing_start:'2026-01-01',billing_end:null},
 kpis:{total_mt:{value:'1.25'}},charts:{distributor_analysis:{limit:5,data:[]},city_analysis:{limit:10,data:[]},transporter_performance:{limit:3,data:[]}},
 coverage:{selected_records:1},table:{rows:[{record_id:'SYN-1'}]},record_ids:['SYN-1'],reporting_period:{start:'2026-01-01',end:'2026-01-01'},billing_date_bounds:{start:'2026-01-01',end:'2026-01-20'},provisional:false,warnings:[],source_warnings:[]});
const json=(status,value)=>new Response(JSON.stringify(value),{status,headers:{'Content-Type':'application/json'}});
function report(format='pdf'){
 const spec={pdf:['%PDF-1.7\nsynthetic','application/pdf','CSR_Performance_Report_2026-12-27.pdf'],
 excel:[new Uint8Array([80,75,3,4,1]),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','CSR_Analysis_Report_2026-12-27.xlsx'],
 png:[new Uint8Array([137,80,78,71,13,10,26,10,1]),'image/png','CSR_Dashboard_2026-12-27.png']}[format];
 return new Response(spec[0],{headers:{'Content-Type':spec[1],'Content-Disposition':'attachment; filename='+spec[2]}});
}
function session(fetcher){const s=new AnalysisSession({...boot},fetcher);s.analysis=accepted();s.file=new File(['accepted immutable bytes'],'synthetic.csv');s.handle='old';s.handleContext=s.boot;s.analysisDate='2026-01-31';s.encoding='cp1252';return s;}

for(const format of ['pdf','excel','png'])test(`${format}: accepted selection, headers and attachment contract`,async()=>{
 let call;const s=session(async(url,options)=>{call={url,options};return report(format);});
 s.filters={status:['Delivered']};s.retryRequest={filters:{}};s.candidate={file:new File(['bad'],'bad.csv')};
 const result=await s.exportReport(format);assert.ok(result.isCurrent());assert.ok(result.filename.endsWith(format==='excel'?'.xlsx':'.'+format));
 assert.equal(call.url,'/api/export/'+format);assert.deepEqual(JSON.parse(call.options.body).filters,s.analysis.active_filters);
 assert.equal(call.options.credentials,'omit');assert.equal(s.exporting,false);
});

test('cache recovery uses accepted bytes/encoding/cutoff and leaves DTO/drafts untouched',async()=>{
 const calls=[];let exports=0;let s;
 s=session(async(url,options)=>{calls.push({url,options});if(url==='/api/clear')return new Response(null,{status:204});
  if(url==='/api/upload')return json(200,{handle:'rebuilt',analysis:structuredClone(s.analysis)});
  return ++exports===1?json(409,{error:'rebuild_required'}):report();});
 const analysis=s.analysis;s.candidate={file:new File(['wrong bytes'],'candidate.csv')};s.filters={status:['Delivered']};
 const result=await s.exportReport('pdf');assert.ok(result);assert.equal(s.analysis,analysis);assert.equal(s.handle,'rebuilt');
 const body=calls.find(c=>c.url==='/api/upload').options.body;
 assert.equal(await body.get('file').text(),'accepted immutable bytes');
 assert.deepEqual(JSON.parse(body.get('parameters')),{analysis_date:'2026-01-31',encoding:'cp1252',filters:analysis.active_filters,charts:{distributor_top:5,city_top:10,transporter_top:3}});
 assert.equal(exports,2);assert.deepEqual(s.filters,{status:['Delivered']});assert.equal(s.candidate.file.name,'candidate.csv');
});

test('security renewal rebuilds uploaded source under new authorized context',async()=>{
 let exports=0,s;const calls=[];
 s=session(async(url,options)=>{calls.push({url,options});
  if(url==='/api/bootstrap')return json(200,{...boot,tab:'renewed',csrf:'new-signature'});
  if(url==='/api/upload')return json(200,{handle:'new-handle',analysis:structuredClone(s.analysis)});
  if(url==='/api/clear')return new Response(null,{status:204});
  return ++exports===1?json(403,{error:'security_context_reset'}):report();});
 await s.exportReport('pdf');assert.equal(s.boot.tab,'renewed');assert.equal(s.handle,'new-handle');
 assert.equal(calls.find(c=>c.url==='/api/upload').options.headers['X-Tab-Key'],'renewed');
 assert.equal(calls.filter(c=>c.url==='/api/bootstrap').length,1);
});

test('cache recovery may renew once when its upload sees a restarted signer',async()=>{
 let upload=0,exports=0,s;
 s=session(async(url)=>{
  if(url==='/api/bootstrap')return json(200,{...boot,tab:'renewed'});
  if(url==='/api/upload')return ++upload===1?json(403,{error:'security_context_reset'}):json(200,{handle:'rebuilt',analysis:structuredClone(s.analysis)});
  if(url==='/api/clear')return new Response(null,{status:204});
  return ++exports===1?json(409,{error:'rebuild_required'}):report();});
 assert.ok(await s.exportReport('pdf'));assert.equal(upload,2);assert.equal(exports,2);
});

test('synthetic security renewal never attempts an uploaded-file rebuild',async()=>{
 let exports=0;const urls=[];const s=session(async(url)=>{urls.push(url);if(url==='/api/bootstrap')return json(200,{...boot,tab:'renewed'});return ++exports===1?json(403,{error:'security_context_reset'}):report();});
 s.file=null;s.handle=null;s.analysis.mode='synthetic';assert.ok(await s.exportReport('pdf'));assert.ok(!urls.includes('/api/upload'));
});

test('a second expired cache stops after one rebuild and one retry',async()=>{
 let uploads=0,exports=0,s;s=session(async(url)=>{
  if(url==='/api/upload'){uploads++;return json(200,{handle:'rebuilt',analysis:structuredClone(s.analysis)});}
  if(url==='/api/clear')return new Response(null,{status:204});exports++;return json(409,{error:'rebuild_required'});});
 const view=s.analysis;await assert.rejects(s.exportReport('pdf'),{message:EXPORT_ERROR});assert.equal(uploads,1);assert.equal(exports,2);assert.equal(s.analysis,view);assert.equal(s.exporting,false);
});

for(const mismatch of ['hash','cutoff','metrics','filters'])test(`recovery rejects changed ${mismatch} and releases new handle`,async()=>{
 const calls=[];let s;s=session(async(url,options)=>{calls.push({url,options});
  if(url==='/api/upload'){const a=structuredClone(s.analysis);if(mismatch==='hash')a.source_metadata.sha256='different';if(mismatch==='cutoff')a.source_metadata.analysis_date='2030-01-01';if(mismatch==='metrics')a.kpis.total_mt.value='99';if(mismatch==='filters')a.active_filters={};return json(200,{handle:'rejected',analysis:a});}
  if(url==='/api/clear')return new Response(null,{status:204});return json(409,{error:'rebuild_required'});});
 const view=s.analysis;await assert.rejects(s.exportReport('pdf'),{message:EXPORT_ERROR});assert.equal(s.analysis,view);assert.equal(s.handle,'old');assert.ok(calls.some(c=>c.url==='/api/clear'&&JSON.parse(c.options.body).handle==='rejected'));
});

test('duplicate export attempts and processing/welcome states send no extra requests',async()=>{
 let finish,calls=0;const s=session(()=>{calls++;return new Promise(resolve=>finish=resolve);});
 const pending=s.exportReport('pdf');assert.equal(await s.exportReport('excel'),null);assert.equal(calls,1);finish(report());await pending;
 s.processing=true;assert.equal(await s.exportReport('png'),null);s.processing=false;s.analysis=null;assert.equal(await s.exportReport('pdf'),null);assert.equal(calls,1);
});

for(const action of ['reset','filter','replacement'])test(`concurrent ${action} discards stale report without changing the new view`,async()=>{
 let finish;const s=session(async(url)=>{if(url.startsWith('/api/export/'))return new Promise(resolve=>finish=resolve);if(url==='/api/clear')return new Response(null,{status:204});return json(200,{handle:'new-source',analysis:accepted()});});
 const pending=s.exportReport('pdf');
 if(action==='reset')s.reset();else if(action==='filter')await s.analyze({status:['Delivered']});else await s.upload(new File(['new bytes'],'new.csv'));
 const view=s.analysis;finish(report());assert.equal(await pending,null);assert.equal(s.analysis,view);assert.equal(s.exporting,false);
});

test('reset during cache recovery discards and cleans the late rebuilt handle',async()=>{
 let finish;const cleared=[];const s=session(async(url,options)=>{
  if(url==='/api/upload')return new Promise(resolve=>finish=resolve);
  if(url==='/api/clear'){cleared.push(JSON.parse(options.body).handle);return new Response(null,{status:204});}
  return json(409,{error:'rebuild_required'});});
 const view=structuredClone(s.analysis),pending=s.exportReport('pdf');await new Promise(setImmediate);s.reset();
 finish(json(200,{handle:'orphan',analysis:view}));assert.equal(await pending,null);assert.equal(s.analysis,null);assert.ok(cleared.includes('orphan'));
});

for(const defect of ['mime','filename','magic','network'])test(`bad ${defect} fails generically and preserves accepted state`,async()=>{
 const s=session(async()=>{if(defect==='network')throw Error('private details');const response=report();
  if(defect==='mime')response.headers.set('Content-Type','text/html');if(defect==='filename')response.headers.set('Content-Disposition','attachment; filename=../wrong.pdf');
  return defect==='magic'?new Response('invalid',{headers:response.headers}):response;});
 const view=s.analysis;await assert.rejects(s.exportReport('pdf'),{message:EXPORT_ERROR});assert.equal(s.analysis,view);assert.equal(s.exporting,false);
});
