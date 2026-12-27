// Document memory only: no cookies, persistent report state, heartbeat or expiry.
import {requestExport} from './export_request.mjs';
export class AnalysisSession {
  constructor(bootstrap, fetcher=globalThis.fetch.bind(globalThis), emit=()=>{}) {
    this.boot=bootstrap; this.fetcher=fetcher; this.emit=emit; this.generation=0;
    this.file=null; this.handle=null; this.handleContext=null; this.analysis=null;
    this.analysisDate=null; this.encoding=null; this.filters={}; this.charts={};
    this.candidate=null; this.retryRequest=null;
    this.processing=false;this.exporting=false;this.exportController=null;
  }
  headers(context=this.boot) {
    return {'X-Tab-Key':context.tab,'X-CSRF-Token':context.csrf};
  }
  release(handle, context) {
    if(!handle) return;
    this.fetcher('/api/clear',{method:'POST',headers:{...this.headers(context),'Content-Type':'application/json'},
      credentials:'omit',keepalive:true,body:JSON.stringify({handle})}).catch(()=>{});
  }
  reset() {
    this.cancelExport();this.processing=false;
    this.release(this.handle,this.handleContext??this.boot);
    this.generation++; this.file=null; this.handle=null; this.handleContext=null;
    this.analysis=null; this.analysisDate=null; this.encoding=null;
    this.filters={}; this.charts={}; this.candidate=null; this.retryRequest=null;
    this.emit({mode:'welcome',analysis:null});
  }
  dispose() {this.reset();}
  async exploreDemo() {
    this.reset();
    return this.run(++this.generation,'demo',{filters:{},charts:{}});
  }
  async upload(file, analysisDate=null, encoding=null) {
    this.cancelExport();this.processing=true;
    const generation=++this.generation; this.candidate=null;
    this.emit({mode:'processing',analysis:this.analysis});
    try {
      if(file.size>(this.boot.upload_bytes??5*1024*1024)) throw new Error();
      const bytes=await file.arrayBuffer();
      if(generation!==this.generation) return;
      // Keep accepted data intact until a replacement has succeeded. Snapshot the
      // candidate separately so failed decoding/retry cannot overwrite the active file.
      this.candidate={file:new File([bytes],file.name,{type:file.type}),analysisDate,encoding};
      return this.run(generation,'candidate',{filters:{},charts:{}});
    } catch {
      if(generation===this.generation){this.processing=false;this.emit({mode:'error',analysis:this.analysis,
        message:'Unable to read this file. Check its size and try again.'});}
    }
  }
  async analyze(filters={},charts={}) {
    if(!this.analysis) return;
    this.cancelExport();
    this.candidate=null;
    return this.run(++this.generation,this.file?'active':'demo',
      {filters:structuredClone(filters),charts:structuredClone(charts)});
  }
  async retry(encoding=null) {
    if(this.candidate) {
      this.candidate.encoding=encoding;
      return this.run(++this.generation,'candidate',{filters:{},charts:{}});
    }
    return this.analyze(this.retryRequest?.filters??this.filters,this.retryRequest?.charts??this.charts);
  }
  exportSelection() {
    if(!this.analysis) return null;
    // Only the accepted response is authoritative. Pending UI selections,
    // candidate files and failed-request drafts never enter this contract.
    const analysis=this.analysis;
    return structuredClone({mode:analysis.mode,handle:analysis.mode==='uploaded'?this.handle:null,
      source_sha256:analysis.source_metadata.sha256,analysis_date:analysis.source_metadata.analysis_date,
      filters:analysis.active_filters,
      charts:{distributor_top:analysis.charts.distributor_analysis.limit,
        city_top:analysis.charts.city_analysis.limit,transporter_top:analysis.charts.transporter_performance.limit}});
  }
  cancelExport(){this.exportController?.abort();}
  exportReport(format){return requestExport(this,format);}
  async run(generation, operation, request, renewed=false) {
    this.processing=true;
    const context=this.boot;
    const candidate=operation==='candidate'?this.candidate:null;
    const input=candidate??{file:this.file,analysisDate:this.analysisDate,encoding:this.encoding};
    const uploading=operation==='candidate'||operation==='rebuild';
    const params={analysis_date:input.analysisDate,encoding:input.encoding,...request};
    const options={method:'POST',credentials:'omit',headers:this.headers(context)};
    const url=uploading?'/api/upload':operation==='demo'?'/api/demo':'/api/analyze';
    if(uploading) {
      const body=new FormData();body.append('file',input.file);
      body.append('parameters',JSON.stringify(params));options.body=body;
    } else {
      options.headers['Content-Type']='application/json';
      options.body=JSON.stringify(operation==='active'?{...params,handle:this.handle}:params);
    }
    this.retryRequest=request;this.emit({mode:'processing',analysis:this.analysis});
    try {
      const response=await this.fetcher(url,options),data=await response.json();
      if(generation!==this.generation) {this.release(data.handle,context);return;}
      if(!renewed&&response.status===403&&data.error==='security_context_reset') {
        const fresh=await this.fetcher('/api/bootstrap',{credentials:'omit',cache:'no-store'});
        if(!fresh.ok) throw new Error();
        const boot=await fresh.json();if(generation!==this.generation) return;
        this.boot=boot;
        return this.run(generation,candidate?'candidate':this.file?'rebuild':'demo',request,true);
      }
      if(operation==='active'&&response.status===409&&data.error==='rebuild_required')
        return this.run(generation,'rebuild',request,renewed);
      if(!response.ok) {
        this.processing=false;
        const encodingRequired=data.error==='csv_encoding_required';
        const message=encodingRequired?'The CSV encoding could not be determined safely. Select its source encoding and retry, or save a clean UTF-8 CSV.':
          data.error==='billing_date_range'?'Choose valid Billing Dates within the complete active dataset range.':
          'Unable to process this request. Check the file or try again.';
        this.emit({mode:'error',analysis:this.analysis,encodingRequired,message});return;
      }
      if(this.handle&&this.handle!==data.handle) this.release(this.handle,this.handleContext??context);
      if(candidate) {this.file=candidate.file;this.candidate=null;}
      this.handle=data.handle??null;this.handleContext=context;this.analysis=data.analysis;
      this.filters=structuredClone(request.filters);this.charts=structuredClone(request.charts);
      if(this.file) {
        this.analysisDate=data.analysis.source_metadata?.analysis_date??input.analysisDate;
        this.encoding=data.analysis.source_metadata?.encoding??input.encoding;
      }
      this.processing=false;
      this.emit({mode:data.analysis.mode,analysis:this.analysis,replaced:Boolean(candidate)});return this.analysis;
    } catch {
      if(generation===this.generation){this.processing=false;this.emit({mode:'error',analysis:this.analysis,
        message:'Unable to process this request. Check the file or try again.'});}
    }
  }
}
