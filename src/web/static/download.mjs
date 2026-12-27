import {EXPORT_ERROR} from './export_request.mjs';

export function bindDownloads(session,document_=document,window_=window){
  const root=document_.getElementById('download-control'),toggle=document_.getElementById('download-toggle');
  const menu=document_.getElementById('download-options'),status=document_.getElementById('download-status');
  const items=[...menu.querySelectorAll('[data-export]')];let busy=false,processing=false;
  const urls=new Set();
  function close(focus=false){menu.hidden=true;toggle.setAttribute('aria-expanded','false');if(focus&&!toggle.disabled)toggle.focus();}
  function open(index=0){if(toggle.disabled||root.hidden)return;menu.hidden=false;toggle.setAttribute('aria-expanded','true');focusItem(index);}
  function focusItem(index){items.forEach((item,i)=>item.tabIndex=i===index?0:-1);items[index].focus();}
  function controls(){toggle.disabled=busy||processing;toggle.textContent=busy?'Generating…':'Download ▾';root.setAttribute('aria-busy',String(busy));items.forEach(item=>item.disabled=busy||processing);}
  toggle.addEventListener('click',()=>menu.hidden?open():close());
  toggle.addEventListener('keydown',event=>{if(['ArrowDown','ArrowUp'].includes(event.key)){event.preventDefault();open(event.key==='ArrowUp'?items.length-1:0);}});
  menu.addEventListener('keydown',event=>{
    let index=items.indexOf(document_.activeElement);
    if(event.key==='ArrowDown'||event.key==='ArrowUp'){event.preventDefault();focusItem((index+(event.key==='ArrowDown'?1:items.length-1))%items.length);}
    else if(event.key==='Home'||event.key==='End'){event.preventDefault();focusItem(event.key==='Home'?0:items.length-1);}
    else if(event.key==='Escape'){event.preventDefault();close(true);}
    else if(event.key==='Tab')close(true);
  });
  document_.addEventListener('click',event=>{if(!root.contains(event.target))close();});
  document_.addEventListener('keydown',event=>{if(event.key==='Escape'&&!menu.hidden){event.preventDefault();close(true);}});
  // Native focusout fires while activeElement can temporarily be body. Use
  // the destination, or a pointer moving between menu items can hide its target
  // before mouseup/click. Programmatic .click() does not expose that transition.
  root.addEventListener('focusout',event=>{if(!root.contains(event.relatedTarget))close();});
  window_.addEventListener('pagehide',()=>{session.cancelExport();for(const url of urls)window_.URL.revokeObjectURL(url);urls.clear();});
  for(const item of items)item.addEventListener('click',async()=>{
    if(busy||processing||!session.analysis)return;
    close(true);busy=true;status.textContent='Generating '+item.textContent+'…';status.classList.remove('download-error');controls();
    try{
      const report=await session.exportReport(item.dataset.export);
      if(!report||!report.isCurrent()){if(session.analysis)throw new Error(EXPORT_ERROR);status.textContent='';return;}
      const url=window_.URL.createObjectURL(report.blob);urls.add(url);
      const anchor=document_.createElement('a');anchor.href=url;anchor.download=report.filename;anchor.hidden=true;
      document_.body.append(anchor);
      try{if(report.isCurrent())anchor.click();else throw new Error(EXPORT_ERROR);}finally{
        anchor.remove();
        // Release on the next browser task, after the attachment navigation has captured the URL.
        window_.setTimeout(()=>{window_.URL.revokeObjectURL(url);urls.delete(url);},0);
      }
      status.textContent='Download started.';
    }catch{status.textContent=session.analysis?EXPORT_ERROR:'';status.classList.add('download-error');}
    finally{busy=false;controls();if(document_.activeElement===document_.body&&!root.hidden&&!toggle.disabled)toggle.focus();}
  });
  return {update(state){processing=state.mode==='processing';root.hidden=!state.analysis;if(root.hidden||processing)close();if(root.hidden)status.textContent='';controls();}};
}
