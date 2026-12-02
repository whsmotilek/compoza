// A viewport header avoids adding a second scrolling area to the plan.
export function setupGanttHeader(root){
 let source=null,scroller=null,floating=null,days=null,frame=0;
 const sizes=new ResizeObserver(schedule);
 function clear(){sizes.disconnect();floating?.remove();source=scroller=floating=days=null;}
 function schedule(){if(!frame)frame=requestAnimationFrame(position);}
 function position(){
  frame=0;
  const next=root.querySelector('.gantt-header');
  if(next!==source){
   clear();if(!next)return;
   source=next;scroller=source.closest('.gantt-scroll');
   floating=document.createElement('div');floating.className='gantt-pinned-header';floating.hidden=true;floating.setAttribute('aria-hidden','true');
   floating.append(source.querySelector('.gantt-label').cloneNode(true));
   const viewport=document.createElement('div');viewport.className='gantt-pinned-viewport';days=source.querySelector('.gantt-days').cloneNode(true);viewport.append(days);floating.append(viewport);document.body.append(floating);
   sizes.observe(scroller);sizes.observe(source);
  }
  if(!source?.isConnected)return;
  const rect=scroller.getBoundingClientRect(),head=source.getBoundingClientRect(),top=window.visualViewport?.offsetTop||0;
  const height=44,visible=head.top<top&&rect.bottom>top+height;
  floating.hidden=!visible;if(!visible)return;
  const label=source.querySelector('.gantt-label');
  floating.style.left=`${rect.left+scroller.clientLeft}px`;floating.style.top=`${top}px`;floating.style.width=`${scroller.clientWidth}px`;
  floating.style.setProperty('--gantt-label-width',`${label.getBoundingClientRect().width}px`);
  days.style.width=`${source.querySelector('.gantt-days').getBoundingClientRect().width}px`;days.style.transform=`translateX(${-scroller.scrollLeft}px)`;
 }
 new MutationObserver(schedule).observe(root,{childList:true,subtree:true});
 window.addEventListener('scroll',schedule,{passive:true,capture:true});window.addEventListener('resize',schedule,{passive:true});
 window.visualViewport?.addEventListener('resize',schedule,{passive:true});window.visualViewport?.addEventListener('scroll',schedule,{passive:true});schedule();
}
