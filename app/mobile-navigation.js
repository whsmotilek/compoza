/* iOS changes the visible viewport when the keyboard or browser bars move.
   Position the root-level dock from that viewport, independently of page scroll. */
export function setupMobileNavigation(root){
 const mobile=matchMedia('(max-width:900px)');
 const viewport=window.visualViewport;
 let nav=null,frame=0,settleTimer=null;
 const resize=typeof ResizeObserver==='function'?new ResizeObserver(schedule):null;
 function schedule(){if(!frame)frame=requestAnimationFrame(position);}
 function position(){
  frame=0;if(!nav?.isConnected)return;
  if(!mobile.matches){nav.removeAttribute('data-viewport');nav.removeAttribute('data-keyboard');nav.style.removeProperty('--mobile-nav-top');document.documentElement.style.removeProperty('--mobile-nav-clearance');return;}
  const height=viewport?.height||innerHeight;
  const offset=viewport?.offsetTop||0;
  const layoutHeight=Math.max(document.documentElement.clientHeight,innerHeight);
  const editing=document.activeElement?.matches('input:not([type=checkbox]):not([type=radio]),textarea,[contenteditable=true]');
  const keyboard=editing&&(!viewport||Math.abs(viewport.scale-1)<.05)&&layoutHeight-height>120;
  nav.toggleAttribute('data-keyboard',!!keyboard);
  // The home-indicator inset belongs outside a floating capsule, not inside it.
  const safe=Math.max(0,parseFloat(getComputedStyle(nav).getPropertyValue('--dock-safe-bottom'))||0);
  nav.style.setProperty('--mobile-nav-top',`${Math.max(offset,offset+height-nav.offsetHeight-10-safe).toFixed(2)}px`);
  document.documentElement.style.setProperty('--mobile-nav-clearance',`${nav.offsetHeight+safe+30}px`);
  nav.setAttribute('data-viewport','');
 }
 function bind(){
  const next=root.querySelector('.mobile-nav');
  if(next===nav)return;
  resize?.disconnect();nav=next;
  if(nav){resize?.observe(nav);schedule();}
 }
 function settled(){schedule();clearTimeout(settleTimer);settleTimer=setTimeout(schedule,350);}
 new MutationObserver(bind).observe(root,{childList:true,subtree:true});
 viewport?.addEventListener('resize',schedule,{passive:true});
 viewport?.addEventListener('scroll',schedule,{passive:true});
 window.addEventListener('resize',settled,{passive:true});
 window.addEventListener('orientationchange',settled,{passive:true});
 window.addEventListener('pageshow',settled);
 document.addEventListener('visibilitychange',settled);
 document.addEventListener('focusin',settled);
 document.addEventListener('focusout',settled);
 mobile.addEventListener('change',schedule);
 bind();
}
