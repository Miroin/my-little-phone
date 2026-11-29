import {useEffect,useRef,useState} from 'react';
import type {QQMusicSong} from '../api';
import {QuietIcon} from '../ui/QuietIcon';

// Owned by App rather than a route: navigation never recreates the audio element.
export function useListeningAudio(song:QQMusicSong|null){
  const audio=useRef<HTMLAudioElement>(null);
  const [playing,setPlaying]=useState(false),[failure,setFailure]=useState(''),[mediaState,setMediaState]=useState('点播放，听一会儿');
  const [position,setPosition]=useState(0),[duration,setDuration]=useState(0),[loop,setLoop]=useState(false),[volume,setVolume]=useState(100);
  const source=song?.audioUrl||song?.playUrl||song?.songUrl;
  useEffect(()=>{setPlaying(false);setFailure('');setMediaState('点播放，听一会儿');setPosition(0);setDuration(0);},[source]);
  useEffect(()=>{if(audio.current)audio.current.volume=volume/100;},[source,volume]);
  useEffect(()=>{if(!source){audio.current?.pause();audio.current?.load();}},[source]);
  useEffect(()=>{
    const pauseForSpeech=(event:Event)=>{if(event.target instanceof HTMLAudioElement&&event.target!==audio.current)audio.current?.pause();};
    document.addEventListener('play',pauseForSpeech,true);
    return()=>document.removeEventListener('play',pauseForSpeech,true);
  },[]);
  async function play(){try{await audio.current?.play();}catch{setPlaying(false);setFailure('暂时无法播放，点播放重试或更换音源。');}}
  function pause(){audio.current?.pause();}
  function togglePlayback(){if(audio.current?.paused)void play();else pause();}
  function seek(value:number){if(audio.current&&duration){audio.current.currentTime=Math.max(0,Math.min(duration,value));setPosition(audio.current.currentTime);}}
  useEffect(()=>{
    if(!('mediaSession' in navigator))return;
    navigator.mediaSession.metadata=song?new MediaMetadata({title:song.songName,artist:song.singerName||'我的音乐'}):null;
    navigator.mediaSession.setActionHandler('play',()=>void play());
    navigator.mediaSession.setActionHandler('pause',pause);
    return()=>{navigator.mediaSession.metadata=null;navigator.mediaSession.setActionHandler('play',null);navigator.mediaSession.setActionHandler('pause',null);};
  },[song]);
  useEffect(()=>{if('mediaSession' in navigator)navigator.mediaSession.playbackState=playing?'playing':'paused';},[playing]);
  const element=<audio ref={audio} hidden autoPlay src={source} loop={loop}
    onLoadedMetadata={event=>setDuration(Number.isFinite(event.currentTarget.duration)?event.currentTarget.duration:0)}
    onDurationChange={event=>setDuration(Number.isFinite(event.currentTarget.duration)?event.currentTarget.duration:0)}
    onTimeUpdate={event=>setPosition(event.currentTarget.currentTime)}
    onPlaying={()=>{setPlaying(true);setFailure('');}}
    onPause={()=>{setPlaying(false);setMediaState('已暂停 · 随时继续听');}}
    onWaiting={()=>{setPlaying(false);setMediaState('正在缓冲…');}}
    onEnded={()=>{setPlaying(false);setMediaState('播放完毕 · 可以再听一次');}}
    onError={()=>{if(source){setPlaying(false);setFailure('这份音频无法播放，请换一个文件。');}}}/>;
  return {element,playing,failure,mediaState,position,duration,loop,setLoop,volume,setVolume,togglePlayback,seek,pause};
}
export type ListeningAudio=ReturnType<typeof useListeningAudio>;

export function MiniPlayer({song,playback,onOpen,onClose}:{song:QQMusicSong;playback:ListeningAudio;onOpen:()=>void;onClose:()=>void}){
  return <aside className="mini-listening" aria-label="迷你播放器">
    <button className="mini-track" onClick={onOpen}><QuietIcon name="music"/><span><b>{song.songName}</b><small>{playback.failure?'播放遇到问题，点此查看':playback.playing?'正在播放 · 打开唱片角':'已暂停 · 打开唱片角'}</small></span></button>
    <button disabled={!(song.audioUrl||song.playUrl||song.songUrl)} aria-label={playback.playing?'暂停音乐':'播放音乐'} onClick={playback.togglePlayback}><QuietIcon name={playback.playing?'pause':'play'}/></button>
    <button aria-label="停止并关闭音乐" onClick={()=>{playback.pause();onClose();}}><QuietIcon name="close"/></button>
  </aside>;
}
