import type {CSSProperties} from 'react';

const paths={
  play:'M9 5l11 7-11 7V5Z', pause:'M8 5v14M16 5v14',
  previous:'M5 5v14M19 5 8 12l11 7V5Z', next:'M19 5v14M5 5l11 7-11 7V5Z',
  repeat:'M20 7H7a4 4 0 0 0-4 4M16 3l4 4-4 4M4 17h13a4 4 0 0 0 4-4M8 21l-4-4 4-4',
  photo:'M4 3h16v18H4V3Zm0 13 5-5 4 4 3-3 4 4M15 7h.01',
  send:'m3 4 18 8-18 8 4-8-4-8Zm4 8h14',
  palette:'M12 3a9 9 0 1 0 0 18h1a2 2 0 0 0 0-4h-1a2 2 0 0 1 0-4h5a4 4 0 0 0 4-4c0-3-4-6-9-6ZM7 9h.01M11 6h.01M16 8h.01M6 14h.01',
  music:'M9 18V5l11-2v13M9 8l11-2M9 18c0 3-6 4-6 1s6-4 6-1Zm11-2c0 3-6 4-6 1s6-4 6-1Z',
  close:'m6 6 12 12M6 18 18 6', heart:'M20 5c-3-3-7-1-8 1-1-2-5-4-8-1-5 5 8 15 8 15S25 10 20 5Z',
};
export function QuietIcon({name,style}:{name:keyof typeof paths;style?:CSSProperties}){
  return <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" style={style}><path d={paths[name]}/></svg>;
}
