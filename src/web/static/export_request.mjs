// Export orchestration only. All analytics remain server-authoritative.
export const EXPORT_ERROR='Unable to process this request. Check the file or try again.';
const formats={
  pdf:{type:'application/pdf',name:/^CSR_Performance_Report_\d{4}-\d{2}-\d{2}\.pdf$/,magic:[37,80,68,70,45]},
  excel:{type:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',name:/^CSR_Analysis_Report_\d{4}-\d{2}-\d{2}\.xlsx$/,magic:[80,75,3,4]},
  png:{type:'image/png',name:/^CSR_Dashboard_\d{4}-\d{2}-\d{2}\.png$/,magic:[137,80,78,71,13,10,26,10]},
};
const viewKeys=['kpis','charts','coverage','table','record_ids','active_filters','reporting_period',
  'billing_date_bounds','provisional','warnings','source_warnings'];
const fingerprint=analysis=>JSON.stringify(viewKeys.map(key=>analysis[key]));
async function code(response){try{return (await response.json()).error;}catch{return null;}}

export async function requestExport(session,format){
  if(!formats[format])throw new Error(EXPORT_ERROR);
  if(!session.analysis||session.processing||session.exporting)return null;
  const selection=session.exportSelection(),analysis=session.analysis,file=session.file;
  const generation=session.generation,encoding=session.encoding,expected=fingerprint(analysis);
  const controller=new AbortController();session.exportController=controller;session.exporting=true;
  let context=session.handleContext??session.boot,renewed=false,recovered=false;
  const current=()=>session.generation===generation&&session.analysis===analysis&&session.file===file&&!controller.signal.aborted;
  const requireCurrent=()=>{if(!current())throw new Error('stale_export');};
  const send=(url,options)=>session.fetcher(url,{credentials:'omit',...options,signal:controller.signal});
  async function renew(){
    if(renewed)throw new Error(EXPORT_ERROR);renewed=true;
    const response=await send('/api/bootstrap',{cache:'no-store'});
    if(!response.ok)throw new Error(EXPORT_ERROR);
    const fresh=await response.json();requireCurrent();context=fresh;
  }
  async function rebuild(){
    if(recovered||selection.mode!=='uploaded'||!file)throw new Error(EXPORT_ERROR);
    recovered=true;
    const upload=()=>{
      requireCurrent();const body=new FormData();body.append('file',file);
      body.append('parameters',JSON.stringify({analysis_date:selection.analysis_date,encoding,
        filters:selection.filters,charts:selection.charts}));
      return send('/api/upload',{method:'POST',headers:session.headers(context),body});
    };
    let response=await upload();
    if(!response.ok){
      const error=await code(response);requireCurrent();
      if(response.status!==403||error!=='security_context_reset')throw new Error(EXPORT_ERROR);
      await renew();response=await upload();
    }
    if(!response.ok)throw new Error(EXPORT_ERROR);
    const rebuilt=await response.json();
    const valid=current()&&rebuilt.handle&&rebuilt.analysis?.mode==='uploaded'&&
      rebuilt.analysis.source_metadata?.sha256===selection.source_sha256&&
      rebuilt.analysis.source_metadata?.analysis_date===selection.analysis_date&&
      fingerprint(rebuilt.analysis)===expected;
    if(!valid){if(rebuilt.handle)session.release(rebuilt.handle,context);throw new Error(EXPORT_ERROR);}
    const oldHandle=session.handle,oldContext=session.handleContext??session.boot;
    session.handle=rebuilt.handle;session.handleContext=context;session.boot=context;
    selection.handle=rebuilt.handle;
    if(oldHandle!==rebuilt.handle)session.release(oldHandle,oldContext);
    // Keep accepted DTO and all pending UI controls intact; only replace the cache capability.
  }
  const generate=()=>{requireCurrent();return send('/api/export/'+format,{method:'POST',
    headers:{...session.headers(context),'Content-Type':'application/json'},body:JSON.stringify(selection)});};
  try{
    let response=await generate();
    if(!response.ok){
      const error=await code(response);requireCurrent();
      if(response.status===403&&error==='security_context_reset'){
        await renew();
        if(selection.mode==='uploaded')await rebuild();else session.boot=context;
        response=await generate();
      }else if(response.status===409&&error==='rebuild_required'&&selection.mode==='uploaded'){
        await rebuild();response=await generate();
      }
    }
    // One retry only: a second missing cache, reset, render error or network error stops.
    if(!response.ok)throw new Error(EXPORT_ERROR);
    requireCurrent();
    const specification=formats[format];
    const type=(response.headers.get('Content-Type')??'').split(';')[0].trim().toLowerCase();
    const match=/(?:^|;\s*)filename=(?:"([^"]+)"|([^;]+))/.exec(response.headers.get('Content-Disposition')??'');
    const filename=(match?.[1]??match?.[2]??'').trim();
    if(type!==specification.type||!specification.name.test(filename))throw new Error(EXPORT_ERROR);
    const blob=await response.blob();requireCurrent();
    if(!blob.size||blob.size>24*1024*1024)throw new Error(EXPORT_ERROR);
    const signature=new Uint8Array(await blob.slice(0,8).arrayBuffer());requireCurrent();
    if(!specification.magic.every((value,i)=>signature[i]===value))throw new Error(EXPORT_ERROR);
    return {blob,filename,isCurrent:current};
  }catch(error){
    if(!current())return null;
    throw new Error(EXPORT_ERROR);
  }finally{
    if(session.exportController===controller){session.exportController=null;session.exporting=false;}
  }
}
