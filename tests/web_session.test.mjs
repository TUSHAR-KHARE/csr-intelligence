import test from 'node:test';
import assert from 'node:assert/strict';
import {AnalysisSession} from '../src/web/static/session.mjs';
import {bindLifecycle} from '../src/web/static/lifecycle.mjs';
const boot = () => ({tab:'new-tab', csrf:'signed', analysis_date:'2026-01-31', demo:{mode:'synthetic'}});
const file = () => new File(['synthetic bytes'], 'demo.csv');
const reply = (status, data) => ({ok:status<400, status, json:async()=>data});
const uploaded = () => reply(200, {handle:'handle', analysis:{mode:'uploaded', value:12}});

test('fresh visits never restore previous input; explicit clear erases it', async () => {
  const s = new AnalysisSession(boot(), async () => uploaded());
  await s.upload(file()); assert.equal(s.analysis.mode,'uploaded');
  const fresh = new AnalysisSession(boot(), async () => uploaded());
  assert.equal(fresh.file,null); assert.equal(fresh.analysis,null);
  s.reset(); assert.equal(s.file,null); assert.equal(s.handle,null); assert.equal(s.analysis,null);
});
test('no activity has no impact, independent of elapsed wall time', async () => {
  const states=[]; const s = new AnalysisSession(boot(), async () => uploaded(), state=>states.push(state));
  const f=file(); await s.upload(f); const retained=s.file;
  const old=Date.now; Date.now=()=>old()+1000000000000;
  try { assert.equal(s.file,retained); assert.notEqual(s.file,f); assert.equal(s.analysis.mode,'uploaded'); assert.equal(states.at(-1).mode,'uploaded'); }
  finally { Date.now=old; }
});
test('reclaimed backend cache rebuilds from retained File and identical filters', async () => {
  const calls=[];
  const s = new AnalysisSession(boot(), async(url, options)=> {
    calls.push([url,options]);
    if(url==='/api/analyze') return reply(409,{error:'rebuild_required'});
    return uploaded();
  });
  const f=file(); await s.upload(f); const retained=s.file; await s.analyze({status:['Delivered']},{city_top:5});
  assert.equal(s.file,retained); assert.equal(s.analysis.mode,'uploaded');
  const body=calls.at(-1)[1].body;
  assert.equal(calls.at(-1)[0],'/api/upload');
  assert.equal(await body.get('file').text(),'synthetic bytes');
  assert.deepEqual(JSON.parse(body.get('parameters')).filters,{status:['Delivered']});
  assert.deepEqual(JSON.parse(body.get('parameters')).charts,{city_top:5});
});
test('tab close ignores late upload and releases its orphan handle', async () => {
  let finish; const calls=[];
  const s=new AnalysisSession(boot(), (url)=> {
    calls.push(url); if(url==='/api/upload') return new Promise(resolve=>finish=resolve);
    return Promise.resolve(reply(204,{}));
  });
  const pending=s.upload(file()); await new Promise(setImmediate); s.dispose(); finish(uploaded()); await pending;
  assert.equal(s.file,null); assert.equal(s.analysis,null); assert.equal(s.handle,null);
  assert.ok(calls.includes('/api/clear'));
});
test('stale filter responses cannot resurrect an analysis after clear', async () => {
  let finish;
  const s=new AnalysisSession(boot(), async(url)=> {
    if(url==='/api/analyze') return new Promise(resolve=>finish=resolve);
    return uploaded();
  });
  await s.upload(file()); const pending=s.analyze(); s.reset(); finish(uploaded()); await pending;
  assert.equal(s.analysis,null); assert.equal(s.file,null);
});
test('server restart refreshes security context and rebuilds without losing input', async () => {
  let uploads=0;
  const s=new AnalysisSession(boot(), async(url)=> {
    if(url==='/api/upload') { uploads++; return uploads===1 ? reply(403,{error:'security_context_reset'}) : uploaded(); }
    if(url==='/api/bootstrap') return reply(200,{...boot(),tab:'replacement-tab'});
    return uploaded();
  });
  const f=file(); await s.upload(f);
  assert.equal(await s.file.text(),await f.text()); assert.notEqual(s.file,f);
  assert.equal(s.boot.tab,'replacement-tab'); assert.equal(s.analysis.mode,'uploaded');
});
test('technical failure retains current input/view for retry and shows no expiry UI', async () => {
  const states=[]; let fail=false;
  const s=new AnalysisSession(boot(), async()=> { if(fail) throw new Error('network'); return uploaded(); }, e=>states.push(e));
  const f=file(); await s.upload(f); const retained=s.file; fail=true; await s.analyze();
  assert.equal(s.file,retained); assert.equal(s.analysis.mode,'uploaded'); assert.equal(states.at(-1).mode,'error');
  assert.ok(!/expir|timeout|inactiv/i.test(states.at(-1).message));
});
test('demo filtering uses synthetic endpoint and stores no uploaded input', async () => {
  let url;
  const s=new AnalysisSession(boot(),async(u)=> {url=u; return reply(200,{analysis:{mode:'synthetic'}});});
  await s.exploreDemo();await s.analyze({status:['Pending']}); assert.equal(url,'/api/demo'); assert.equal(s.file,null);
});
test('synthetic view renews security context without attempting a file upload', async () => {
  let requests=0; const urls=[];
  const s=new AnalysisSession(boot(),async(url)=> {
    urls.push(url);
    if(url==='/api/bootstrap') return reply(200,boot());
    requests++;
    return requests===1 ? reply(403,{error:'security_context_reset'}) : reply(200,{analysis:{mode:'synthetic'}});
  });
  await s.exploreDemo(); assert.equal(s.file,null); assert.ok(!urls.includes('/api/upload'));
  assert.equal(s.analysis.mode,'synthetic');
});
test('bootstrap clears restored file controls and back-forward/page-leave state', async () => {
  const events=new Map(), states=[];
  const input={value:'restored'};
  const session=new AnalysisSession(boot(),async()=>reply(204,{}),state=>states.push(state));
  bindLifecycle(session,input,{addEventListener:(name,fn)=>events.set(name,fn)});
  assert.equal(input.value,'');
  input.value='restored again'; events.get('pageshow')({persisted:true});
  assert.equal(input.value,''); assert.equal(states.at(-1).mode,'welcome');
  events.get('pagehide')(); assert.equal(states.at(-1).mode,'welcome');
  assert.ok(!events.has('visibilitychange'));
});
test('closing during file snapshot cannot start an upload later', async () => {
  let finish; let requests=0;
  const s=new AnalysisSession(boot(),async()=>{requests++;return uploaded();});
  const pending=s.upload({name:'demo.csv',type:'text/csv',size:10,
    arrayBuffer:()=>new Promise(resolve=>finish=resolve)});
  s.dispose(); finish(new Uint8Array([1,2]).buffer); await pending;
  assert.equal(requests,0);assert.equal(s.file,null);assert.equal(s.analysis,null);
});

test('automatic cutoff is pinned from first successful upload for subsequent rebuilds',async()=>{
  const parameters=[];
  const s=new AnalysisSession(boot(),async(url,options)=>{
    if(url==='/api/analyze') return reply(409,{error:'rebuild_required'});
    parameters.push(JSON.parse(options.body.get('parameters')));
    return reply(200,{handle:'handle',analysis:{mode:'uploaded',source_metadata:{analysis_date:'2026-12-26'}}});
  });
  await s.upload(file());await s.analyze();
  assert.equal(parameters[0].analysis_date,null);
  assert.equal(parameters[1].analysis_date,'2026-12-26');
});

test('encoding fallback retains bytes for an explicit same-tab retry',async()=>{
  let first=true;const states=[];
  const s=new AnalysisSession(boot(),async()=>{
    if(first){first=false;return reply(422,{error:'csv_encoding_required'});}
    return uploaded();
  },state=>states.push(state));
  await s.upload(file());assert.equal(states.at(-1).encodingRequired,true);
  const original=s.candidate.file;await s.retry('cp1252');
  assert.equal(s.file,original);assert.equal(s.analysis.mode,'uploaded');
});

test('welcome makes no sample request until explicit exploration',async()=>{
  const calls=[];const s=new AnalysisSession(boot(),async(url)=>{calls.push(url);return reply(200,{analysis:{mode:'synthetic'}});});
  assert.equal(s.analysis,null);assert.deepEqual(calls,[]);
  await s.analyze({status:['Pending']});assert.deepEqual(calls,[]);
  await s.exploreDemo();assert.deepEqual(calls,['/api/demo']);assert.equal(s.analysis.mode,'synthetic');
  s.reset();assert.equal(s.analysis,null);
});

test('failed replacement retains accepted bytes, cutoff, handle, filters and analysis',async()=>{
  let failure=false;
  const s=new AnalysisSession(boot(),async()=>failure?reply(400,{error:'invalid_file'}):
    reply(200,{handle:'accepted',analysis:{mode:'uploaded',source_metadata:{analysis_date:'2026-01-31'}}}));
  await s.upload(file());await s.analyze({status:['Pending']});
  const active=s.analysis,bytes=s.file;failure=true;
  await s.upload(new File(['invalid replacement'],'replacement.csv'));
  assert.equal(s.analysis,active);assert.equal(s.file,bytes);assert.equal(s.handle,'accepted');
  assert.equal(s.analysisDate,'2026-01-31');assert.deepEqual(s.filters,{status:['Pending']});
  assert.equal(await s.candidate.file.text(),'invalid replacement');
});

test('successful replacement clears prior filters and releases prior handle only after acceptance',async()=>{
  const cleared=[];let uploads=0;
  const s=new AnalysisSession(boot(),async(url,options)=>{
    if(url==='/api/clear'){cleared.push(JSON.parse(options.body).handle);return reply(204,{});}
    return reply(200,{handle:`accepted-${++uploads}`,analysis:{mode:'uploaded'}});
  });
  await s.upload(file());s.filters={billing_start:'2026-01-02'};
  await s.upload(new File(['new synthetic bytes'],'new.csv'));
  assert.equal(s.file.name,'new.csv');assert.deepEqual(s.filters,{});assert.deepEqual(s.charts,{});
  assert.ok(cleared.includes('accepted-1'));assert.equal(s.candidate,null);
});

test('reset during replacement cannot restore either uploaded report',async()=>{
  let finish;let first=true;
  const s=new AnalysisSession(boot(),async(url)=>{
    if(url==='/api/clear')return reply(204,{});
    if(first){first=false;return uploaded();}
    return new Promise(resolve=>finish=resolve);
  });
  await s.upload(file());const pending=s.upload(file());await new Promise(setImmediate);
  s.reset();finish(uploaded());await pending;
  assert.equal(s.analysis,null);assert.equal(s.file,null);assert.equal(s.candidate,null);
});

test('export selection uses accepted values, never pending/retry/candidate filters',async()=>{
  const accepted={mode:'uploaded',source_metadata:{sha256:'synthetic-hash',analysis_date:'2026-01-31'},
    active_filters:{status:['Pending']},charts:{distributor_analysis:{limit:5},city_analysis:{limit:10},transporter_performance:{limit:3}}};
  const s=new AnalysisSession(boot(),async()=>reply(200,{handle:'accepted',analysis:accepted}));
  assert.equal(s.exportSelection(),null);
  await s.upload(file());
  s.filters={status:['Delivered']};s.retryRequest={filters:{status:['Delayed']}};
  s.candidate={file:new File(['candidate'],'candidate.csv')};
  const selected=s.exportSelection();
  assert.deepEqual(selected.filters,{status:['Pending']});assert.equal(selected.handle,'accepted');
  assert.equal(selected.analysis_date,'2026-01-31');assert.equal(selected.charts.distributor_top,5);
  selected.filters.status.push('Delivered');assert.deepEqual(accepted.active_filters.status,['Pending']);
  s.reset();assert.equal(s.exportSelection(),null);
});
