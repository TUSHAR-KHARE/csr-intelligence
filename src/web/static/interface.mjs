// Theme is the sole persistent preference. Analysis state never enters storage.
export function bindInterface(resetData, isUploaded, hasAnalysis=()=>true) {
  const root=document.documentElement;
  const toggle=document.getElementById('theme-toggle');
  function setTheme(theme) {
    root.dataset.theme=theme;
    toggle.textContent=theme==='dark'?'☀':'☾';
    toggle.setAttribute('aria-pressed',String(theme==='dark'));
    toggle.setAttribute('aria-label',`Switch to ${theme==='dark'?'light':'dark'} mode`);
    window.dispatchEvent(new Event('resize'));
  }
  let saved='light';
  try {if(localStorage.getItem('csr-theme')==='dark') saved='dark';} catch { /* Storage is optional. */ }
  setTheme(saved);
  toggle.addEventListener('click',()=>{
    const theme=root.dataset.theme==='dark'?'light':'dark';setTheme(theme);
    try {localStorage.setItem('csr-theme',theme);} catch { /* View still switches. */ }
  });

  const menu=document.getElementById('mobile-menu');
  const menuButton=document.getElementById('mobile-menu-toggle');
  function closeMenu(focus=false) {
    menu.hidden=true;menuButton.setAttribute('aria-expanded','false');
    if(focus) menuButton.focus();
  }
  menuButton.addEventListener('click',()=>{
    const opening=menu.hidden;menu.hidden=!opening;
    menuButton.setAttribute('aria-expanded',String(opening));
    if(opening) menu.querySelector('a').focus();
  });
  menu.addEventListener('click',event=>{
    const link=event.target.closest('a');if(!link) return;
    closeMenu();
    const destination=document.querySelector(!hasAnalysis()&&link.hash!=='#about-project'?'#welcome':link.hash);
    if(destination) {destination.setAttribute('tabindex','-1');destination.focus({preventScroll:true});}
  });
  document.querySelectorAll('.sidebar nav a').forEach(link=>link.addEventListener('click',event=>{
    if(!hasAnalysis()&&link.hash!=='#about-project') {
      event.preventDefault();document.getElementById('welcome').scrollIntoView({block:'start'});
      document.getElementById('welcome').focus({preventScroll:true});
    }
  }));
  menu.querySelectorAll('a').forEach(link=>link.addEventListener('click',event=>{
    if(!hasAnalysis()&&link.hash!=='#about-project') {
      event.preventDefault();document.getElementById('welcome').scrollIntoView({block:'start'});
    }
  }));
  document.addEventListener('click',event=>{
    if(!menu.hidden && !menu.contains(event.target) && !menuButton.contains(event.target)) closeMenu();
  });
  document.addEventListener('keydown',event=>{
    if(event.key==='Escape'&&!menu.hidden) closeMenu(true);
  });
  const header=document.querySelector('.page-header');
  const observer=new ResizeObserver(()=>root.style.setProperty('--header-height',`${header.offsetHeight}px`));
  observer.observe(header);
  window.addEventListener('resize',()=>{if(window.innerWidth>520) closeMenu();});

  const dialog=document.getElementById('reset-dialog');
  dialog.addEventListener('close',()=>document.getElementById('demo').focus());
  document.getElementById('demo').addEventListener('click',()=>{
    closeMenu();
    if(isUploaded()) {dialog.showModal();document.getElementById('cancel-reset').focus();}
    else resetData();
  });
  document.getElementById('cancel-reset').addEventListener('click',()=>dialog.close());
  document.getElementById('confirm-reset').addEventListener('click',()=>{dialog.close();resetData();});

  const backToTop=document.getElementById('back-to-top');
  const updateBackToTop=()=>{
    // Do not cover analytical marks/cells when their card reaches this corner.
    backToTop.style.pointerEvents='none';
    const style=getComputedStyle(backToTop);
    const right=document.documentElement.clientWidth-parseFloat(style.right);
    const bottom=window.innerHeight-parseFloat(style.bottom);
    const left=right-parseFloat(style.width),top=bottom-parseFloat(style.height);
    const analyticalContent=[[left+2,top+2],[right-2,top+2],[left+2,bottom-2],[right-2,bottom-2]]
      .some(([x,y])=>document.elementFromPoint(x,y)?.closest('.chart-card,#analysis-table'));
    backToTop.style.pointerEvents='';
    backToTop.hidden=Boolean(analyticalContent)||window.scrollY<Math.max(400,window.innerHeight*.65)||Boolean(document.fullscreenElement)||
      document.body.classList.contains('has-expanded-chart')||!menu.hidden;
  };
  window.addEventListener('scroll',updateBackToTop,{passive:true});
  window.addEventListener('resize',updateBackToTop);
  document.addEventListener('fullscreenchange',updateBackToTop);
  new MutationObserver(updateBackToTop).observe(menu,{attributes:true,attributeFilter:['hidden']});
  backToTop.addEventListener('click',()=>window.scrollTo({top:0,
    behavior:window.matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'}));
  updateBackToTop();
}
