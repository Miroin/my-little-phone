function withoutPartialMarker(text:string,markers:string[]){
  const pending=markers.flatMap(value=>Array.from({length:value.length-1},(_,i)=>value.slice(0,i+1))).sort((a,b)=>b.length-a.length).find(value=>text.endsWith(value));
  return pending?text.slice(0,-pending.length):text;
}
export function splitThought(text:string){
  const marker=/\[\[(?:心绪|思绪)\]\]|【(?:心绪|思绪)】/.exec(text);
  if(marker)return {dialogue:text.slice(0,marker.index).replace(/^\s*(?:\[\[?voice\]?\]|【voice】)\s*/i,'').trimEnd(),thought:withoutPartialMarker(text.slice(marker.index+marker[0].length).split(/\[\[\/(?:心绪|思绪)\]\]/)[0],['[[/心绪]]','[[/思绪]]']).trim()};
  // A marker may arrive across multiple stream chunks; do not flash it as speech.
  const cleaned=text.replace(/^\s*(?:\[\[?voice\]?\]|【voice】)\s*/i,'');
  return {dialogue:withoutPartialMarker(cleaned,['[[心绪]]','[[思绪]]','【心绪】','【思绪】']),thought:''};
}
