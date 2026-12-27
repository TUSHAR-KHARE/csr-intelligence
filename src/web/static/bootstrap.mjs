import {AnalysisSession} from './session.mjs';
import {bindLifecycle} from './lifecycle.mjs';
import {Dashboard} from './dashboard.mjs';
import {bindInterface} from './interface.mjs';
import {bindDownloads} from './download.mjs';

const initial=JSON.parse(document.getElementById('bootstrap').textContent);
const input=document.getElementById('file'),status=document.getElementById('state');
const fileName=document.getElementById('file-name'),fileState=document.getElementById('file-selection-state');
let session,downloads;
const dashboard=new Dashboard({
  apply:(filters,charts)=>session.analyze(filters,charts),
  reset:()=>session.analyze({},dashboard.chartOptions()),
  top:charts=>session.analyze(session.filters,charts),
  retry:()=>session.retry(document.getElementById('encoding').value||null),
});

function showFilename() {
  const selected=input.files[0],active=session.analysis;
  fileName.textContent=selected?.name??active?.source_metadata.source_filename??'No file selected';
  fileName.title=fileName.textContent;
  fileState.textContent=selected?'Selected · Not analyzed':active?.mode==='uploaded'?'Active report':active?'Sample dataset':'';
  document.getElementById('upload-strip').hidden=!active&&!selected;
}
function showState(state) {
  const active=state.analysis,busy=state.mode==='processing';
  // Chart geometry reads clientWidth synchronously. Reveal the analytical
  // layout before rendering so the first plot uses its actual container size.
  document.getElementById('welcome').hidden=Boolean(active);
  document.getElementById('analysis-content').hidden=!active;
  if(state.replaced) {input.value='';dashboard.analysis=null;}
  if(active) {
    if(!busy) dashboard.render(active);
  } else {
    dashboard.analysis=null;dashboard.pending={};dashboard.submitted=null;
    document.getElementById('table-search').value='';document.getElementById('page-size').value='10';
    const tooltip=document.getElementById('chart-tooltip');tooltip.hidden=true;tooltip.textContent='';document.body.append(tooltip);
    // Reset discards private DOM rows as well as the request controller's references.
    for(const id of ['kpi-cards','chart-grid','table-body','table-head','filters','quality-details'])
      document.getElementById(id).replaceChildren();
    document.getElementById('reporting-period').textContent='No active dataset';
    document.getElementById('selected-records').textContent='—';
  }
  const badge=document.getElementById('source-badge');badge.hidden=!active;
  if(!active) {badge.textContent='';delete badge.dataset.mode;}
  if(state.mode==='welcome') window.scrollTo({top:0,behavior:'instant'});
  document.getElementById('demo').disabled=!active;
  dashboard.setBusy(busy);
  downloads?.update(state);
  for(const id of ['explore-demo','welcome-upload']) document.getElementById(id).disabled=busy;
  dashboard.setError(state.mode==='error'?state.message:null);
  document.getElementById('encoding-fallback').hidden=!state.encodingRequired;
  showFilename();
  status.textContent=busy?'Updating analysis...':state.mode==='error'?state.message:
    active?`${active.mode==='uploaded'?'Uploaded data':'Sample data'} ready${active.mode==='synthetic'?' · Synthetic demonstration data.':'.'}`:
      'Choose a report or explore the illustrative demo.';
  if(active&&input.files.length&&!busy)
    status.textContent+=` Active ${active.mode==='uploaded'?'report':'sample'}: ${active.source_metadata.source_filename}. Selected file is not analyzed.`;
  window.dispatchEvent(new CustomEvent('analysischange',{detail:state}));
}
session=new AnalysisSession(initial,window.fetch.bind(window),showState);
downloads=bindDownloads(session);
const resetToWelcome=bindLifecycle(session,input);
const choose=()=>input.click();
document.getElementById('choose-file').addEventListener('click',choose);
document.getElementById('welcome-upload').addEventListener('click',choose);
input.addEventListener('change',()=>{
  document.getElementById('encoding').value='';document.getElementById('encoding-fallback').hidden=true;
  dashboard.setError(null);showFilename();dashboard.setBusy(false);
  if(input.files.length) {
    const active=session.analysis;
    status.textContent=active?`Selected file is not analyzed. Active ${active.mode==='uploaded'?'report':'sample'}: ${active.source_metadata.source_filename}.`:
      'File selected. Choose Analyze report to continue.';
  }
});
document.getElementById('upload').addEventListener('click',()=>{
  if(input.files.length!==1) return;
  session.upload(input.files[0]);
});
document.getElementById('explore-demo').addEventListener('click',()=>{
  input.value='';session.exploreDemo();
});
bindInterface(resetToWelcome,()=>session.analysis?.mode==='uploaded',()=>Boolean(session.analysis));
showState({mode:'welcome',analysis:null});
