import {useEffect} from 'react';

// iOS can pan the visual viewport as well as shrink it for the keyboard.
export function useChatViewport(){
  useEffect(()=>{
    const viewport=window.visualViewport;
    const root=document.documentElement;
    let frame=0;
    const update=()=>{
      // Keep native pinch zoom usable; it is not a keyboard resize.
      if(viewport&&Math.abs(viewport.scale-1)>.05)return;
      root.style.setProperty('--chat-viewport-height',`${viewport?.height||window.innerHeight}px`);
      root.style.setProperty('--chat-viewport-top',`${viewport?.offsetTop||0}px`);
    };
    const schedule=()=>{cancelAnimationFrame(frame);frame=requestAnimationFrame(update);};
    update();
    viewport?.addEventListener('resize',schedule);
    viewport?.addEventListener('scroll',schedule);
    window.addEventListener('resize',schedule);
    return()=>{
      cancelAnimationFrame(frame);
      viewport?.removeEventListener('resize',schedule);
      viewport?.removeEventListener('scroll',schedule);
      window.removeEventListener('resize',schedule);
      root.style.removeProperty('--chat-viewport-height');
      root.style.removeProperty('--chat-viewport-top');
    };
  },[]);
}
