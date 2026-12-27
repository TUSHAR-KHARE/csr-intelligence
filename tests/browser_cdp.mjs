// Dependency-free real Chrome checks using its local DevTools connection.
import {spawn} from 'node:child_process';
import {mkdtemp, mkdir, writeFile} from 'node:fs/promises';
import path from 'node:path';
import {tmpdir} from 'node:os';

export const pause = ms => new Promise(resolve=>setTimeout(resolve,ms));
export async function eventually(check, message, timeout=20000) {
  const end=Date.now()+timeout;
  while(Date.now()<end) {if(await check()) return;await pause(100);}
  throw new Error(`Timed out: ${message}`);
}
export async function launchBrowser({downloadDirectory}={}) {
  await mkdir('.pytest_cache',{recursive:true});
  const profile=await mkdtemp(path.join(tmpdir(),'csr-synthetic-browser-'));
  if(downloadDirectory){
    await mkdir(path.join(profile,'Default'),{recursive:true});
    await writeFile(path.join(profile,'Default','Preferences'),JSON.stringify({download:{default_directory:downloadDirectory,prompt_for_download:false}}));
  }
  const executable=process.env.CSR_CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe';
  const child=spawn(executable,['--headless=new','--remote-debugging-port=0',`--user-data-dir=${profile}`,
    '--no-first-run','--no-default-browser-check','--disable-background-networking','--disable-sync',
    '--disable-extensions','--disable-component-update','--disable-default-apps','about:blank'],{windowsHide:true});
  let output='';child.stderr.on('data',data=>{output+=data;});
  let endpoint;
  await eventually(()=>{endpoint=output.match(/DevTools listening on (ws:\/\/[^\s]+)/)?.[1];return endpoint;},'Chrome startup');
  const socket=new WebSocket(endpoint);
  await new Promise((resolve,reject)=>{const timer=setTimeout(()=>{child.kill();reject(new Error('Chrome connection failed'));},10000);
    socket.addEventListener('open',()=>{clearTimeout(timer);resolve();},{once:true});socket.addEventListener('error',event=>{clearTimeout(timer);child.kill();reject(event);},{once:true});});
  let sequence=0;const pending=new Map(),events=[];
  socket.addEventListener('message',event=>{
    const message=JSON.parse(event.data);
    if(message.id) {const item=pending.get(message.id);if(!item)return;pending.delete(message.id);clearTimeout(item.timer);
      message.error?item.reject(new Error(JSON.stringify(message.error))):item.resolve(message.result);}
    else events.push(message);
  });
  function send(method,params={},sessionId) {
    return new Promise((resolve,reject)=>{
      const id=++sequence,timer=setTimeout(()=>{pending.delete(id);reject(new Error(`CDP timeout: ${method}`));},30000);
      pending.set(id,{resolve,reject,timer});socket.send(JSON.stringify({id,method,params,...(sessionId?{sessionId}:{})}));
    });
  }
  async function page(width=1440,height=1050) {
    const {targetId}=await send('Target.createTarget',{url:'about:blank'});
    const {sessionId}=await send('Target.attachToTarget',{targetId,flatten:true});
    const call=(method,params={})=>send(method,params,sessionId);
    await call('Page.enable');await call('Runtime.enable');await call('Log.enable');await call('Network.enable');
    await call('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:width<600});
    await call('Page.addScriptToEvaluateOnNewDocument',{source:"window.addEventListener('analysischange',e=>{if(e.detail.mode!=='processing' && window.__analysisState?.mode==='processing') window.__completed=(window.__completed||0)+1;if(e.detail.mode==='processing') window.__loadingObserved=document.querySelector('#dashboard').getAttribute('aria-busy')==='true' && document.querySelector('#apply-filters').disabled;window.__analysisState=e.detail;});"});
    const evaluate=async(expression)=>{
      const result=await call('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true,userGesture:true});
      if(result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description??result.exceptionDetails.text);
      return result.result.value;
    };
    async function navigate(activateDemo=false) {
      await call('Page.navigate',{url:process.env.CSR_PREVIEW_URL??'http://127.0.0.1:5000/'});
      await eventually(()=>evaluate("window.__analysisState?.mode==='welcome' && !document.querySelector('#welcome').hidden"),'welcome modules ready');
      if(activateDemo) await action("document.querySelector('#explore-demo').click()");
    }
    async function action(expression) {
      const before=await evaluate('window.__completed||0');await evaluate(expression);
      await eventually(()=>evaluate(`(window.__completed||0)>${before} && document.querySelector('#dashboard').getAttribute('aria-busy')==='false'`),'analysis completed');
    }
    return {targetId,sessionId,call,evaluate,navigate,action,
      analysis:()=>evaluate("window.__analysisState?.analysis ?? null"),
      click:selector=>evaluate(`document.querySelector(${JSON.stringify(selector)}).click()`),
      pointer:async selector=>{
        const point=await evaluate(`(()=>{const n=document.querySelector(${JSON.stringify(selector)});n.scrollIntoView({block:'center',behavior:'instant'});const r=n.getBoundingClientRect();if(!r.width||!r.height)throw Error('Pointer target is hidden');return {x:r.left+r.width/2,y:r.top+r.height/2};})()`);
        await call('Input.dispatchMouseEvent',{type:'mouseMoved',...point});
        await call('Input.dispatchMouseEvent',{type:'mousePressed',button:'left',clickCount:1,...point});
        await call('Input.dispatchMouseEvent',{type:'mouseReleased',button:'left',clickCount:1,...point});
      },
      screenshot:async filename=>{const result=await call('Page.captureScreenshot',{format:'png',captureBeyondViewport:true});await writeFile(filename,Buffer.from(result.data,'base64'));},
      close:()=>send('Target.closeTarget',{targetId})};
  }
  return {page,events,send,close:async()=>{try {await send('Browser.close');}finally {socket.close();if(child.exitCode===null)child.kill();}}};
}
