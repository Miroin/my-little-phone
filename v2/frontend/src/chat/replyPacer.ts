// Delay presentation only: the request starts immediately and the server saves normally.
export function createReplyPacer(show:(text:string)=>void,signal:AbortSignal,options={initial:1400,tick:55}){
  let target='',shown=0,started=Date.now(),lastShown=0,finished=false;
  let resolve:(()=>void)|undefined,reject:((reason:unknown)=>void)|undefined;
  const abortError=()=>new DOMException('Reply stopped','AbortError');
  const timer=setInterval(()=>{
    const elapsed=Date.now()-started;
    if(elapsed<options.initial||Date.now()<lastShown)return;
    if(shown<target.length){
      const count=Math.max(2,Math.ceil((target.length-shown)/55));
      shown=Math.min(target.length,shown+count);
      // Keep emoji surrogate pairs intact.
      if(shown<target.length&&/[\uD800-\uDBFF]/.test(target[shown-1]))shown++;
      show(target.slice(0,shown));
      lastShown=Date.now()+(/[。！？!?\n]/.test(target[shown-1])?220:0);
    }
    if(finished&&shown>=target.length){dispose();resolve?.();}
  },options.tick);
  function dispose(){clearInterval(timer);signal.removeEventListener('abort',abort);}
  function abort(){dispose();reject?.(abortError());}
  signal.addEventListener('abort',abort,{once:true});
  return {
    append(chunk:string){target+=chunk;},
    finish(finalText:string){target=finalText;finished=true;if(signal.aborted){dispose();return Promise.reject(abortError());}return new Promise<void>((yes,no)=>{resolve=yes;reject=no;});},
    dispose,
  };
}
