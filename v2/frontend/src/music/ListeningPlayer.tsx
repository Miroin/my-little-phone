import type {ListeningAudio} from './useListeningAudio';
import type {QQMusicSong} from '../api';
import {QuietIcon} from '../ui/QuietIcon';

const durationLabel=(seconds:number)=>Number.isFinite(seconds)?`${Math.floor(seconds/60)}:${String(Math.floor(seconds%60)).padStart(2,'0')}`:'0:00';

/** All controls and animation reflect the real audio element. */
export function ListeningPlayer({song,together,onToggle,onPrevious,onNext,playback}:{
  playback:ListeningAudio;song:QQMusicSong|null;together:boolean;onToggle:()=>void;onPrevious?:()=>void;onNext?:()=>void;
}){
  const {playing,failure,mediaState,position,duration,loop,setLoop,volume,setVolume,togglePlayback,seek}=playback;
  const source=song?.audioUrl||song?.playUrl||song?.songUrl;
  const status=failure||(!song?'导入一首自己的音乐，开始今天的聆听。':!source?'这首歌暂时没有可用的站内音源。':playing?'正在播放':mediaState);
  return <div className={`listening-deck${playing?' is-playing':''}`}>
    <div className="deck-caption"><span>THE LISTENING ROOM</span><span>VOL. 01</span></div>
    <div className="vinyl-stage" aria-hidden="true"><div className={`quiet-vinyl${playing?' spinning':''}`}><div className="vinyl-label"><QuietIcon name="music"/><span>just us</span><i/></div></div><div className="quiet-tonearm"><i/></div></div>
    <div className="track-copy"><small>{song?'ON THE TURNTABLE':'A SOUNDTRACK FOR US'}</small><h3>{song?.songName||'把喜欢，放给彼此听。'}</h3><p>{song?.singerName||'属于我们的小小唱片角'}</p></div>
    <div className="audio-timeline"><input type="range" aria-label="播放进度" min="0" max={duration||1} step="0.1" value={Math.min(position,duration||1)} disabled={!source||!duration} onChange={event=>{seek(Number(event.target.value));}}/><div><time>{durationLabel(position)}</time><time>{durationLabel(duration)}</time></div></div>
    <div className="deck-controls"><button type="button" aria-label="单曲循环" aria-pressed={loop} onClick={()=>setLoop(value=>!value)} disabled={!source}><QuietIcon name="repeat"/></button><button type="button" aria-label="上一首可播放歌曲" onClick={onPrevious} disabled={!onPrevious}><QuietIcon name="previous"/></button><button className="main-play" type="button" aria-label={playing?'暂停音乐':'播放音乐'} disabled={!source} onClick={()=>void togglePlayback()}><QuietIcon name={playing?'pause':'play'}/></button><button type="button" aria-label="下一首可播放歌曲" onClick={onNext} disabled={!onNext}><QuietIcon name="next"/></button><button type="button" aria-label="查看唱片架" onClick={()=>{const shelf=document.querySelector<HTMLDetailsElement>('.music-library');if(shelf){shelf.open=true;shelf.scrollIntoView({behavior:window.matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth',block:'start'});}}}><QuietIcon name="music"/></button></div>
    <details className="deck-volume"><summary>音量与播放</summary><label>音量 <input aria-label="音乐音量" type="range" min="0" max="100" value={volume} onChange={event=>setVolume(Number(event.target.value))}/><span>{volume}%</span></label><small>手机也可以用侧边音量键调整。</small></details>
    <p className={`playback-status${failure?' failed':''}`} role="status">{status}</p>
    <div className="together-strip"><div className="listener-pair" aria-hidden="true"><span>我</span><span>·</span></div><div><b>{together?'留一首歌的时间':'两个人的音乐角落'}</b><small>本机陪伴 · AI 互动尚未接入</small></div><button type="button" aria-pressed={together} onClick={onToggle}>{together?'已开启':'陪伴模式'}</button></div>
  </div>;
}
