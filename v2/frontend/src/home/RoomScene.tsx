import type {ReactNode} from 'react';
import {roomMeta,type HomeModule,type HomeState,type RoomId} from './model';
import type {HomeMember,HomePet,MemberInteraction} from './model';
import {FamilyLayer} from './FamilyLayer';

export interface RoomProps{state:HomeState;onPatch:(patch:Partial<HomeState['roomStates'][RoomId]>,message:string)=>void;onOpen:(page:HomeModule)=>void;onLifeAction:(area:'kitchen'|'garden'|'wardrobe',action:string,payload?:string)=>void}
export function Hotspot({label,detail,onClick,className='' }:{label:string;detail:string;onClick:()=>void;className?:string}){return <button className={`home-hotspot ${className}`.trim()} onClick={onClick}><i>+</i><span><b>{label}</b><small>{detail}</small></span></button>}
const roomTimeStatus:Record<RoomId,{day:string;evening:string;night:string}>={
  living:{day:'客厅里光线柔和，适合慢慢待着',evening:'傍晚的客厅亮起暖光，适合听唱片',night:'夜里客厅安静下来，落地灯还亮着'},
  kitchen:{day:'厨房里飘着日常的饭菜香',evening:'傍晚的厨房正在准备晚餐',night:'夜深了，厨房只留一盏小灯'},
  bedroom:{day:'卧室被日光轻轻照着，床铺很松软',evening:'傍晚的卧室染上暖色，适合歇一会儿',night:'夜里卧室安静下来，床头灯亮着'},
  study:{day:'书房里适合安静阅读和工作',evening:'傍晚的书房光线变柔，适合翻几页书',night:'夜里书房只剩台灯，适合独处'},
  dressing:{day:'衣帽间里光线明亮，适合整理衣物',evening:'傍晚的衣帽间安静下来，适合挑衣服',night:'夜里衣帽间只留柔和的小灯'},
  balcony:{day:'阳台上晒着日光，适合看看远处',evening:'傍晚的阳台吹着微风，适合坐一会儿',night:'夜里阳台很安静，适合看看夜色'},
};
export function RoomScene({room,state,onBack,onSwitch,onMemberAction,onInviteMember,onPetAction,onOpen,feedback,children}:{room:RoomId;state:HomeState;onBack:()=>void;onSwitch:(room:RoomId)=>void;onMemberAction:(action:MemberInteraction)=>void;onInviteMember:()=>void;onPetAction:(id:HomePet['id'],action:string)=>void;onOpen:(page:HomeModule)=>void;feedback:{subject:string;action:string}|null;children:ReactNode}){
  const timeStatus=roomTimeStatus[room][state.environment.mode];
  return <main className={`room-scene room-${room} environment-${state.environment.mode}`}><header className="room-heading"><button onClick={onBack}>← 房屋总览</button><div className="room-heading-copy"><small>{roomMeta[room].english}</small><h1>{roomMeta[room].name}</h1><p>{state.roomStates[room].note}</p><p className="room-time-status" aria-live="polite">{timeStatus}</p></div><span className={state.roomStates[room].lights?'light-on':''}>{state.roomStates[room].lights?'灯光亮着':'自然光'}</span></header><section className="room-stage">{children}<FamilyLayer room={room} state={state} onMemberAction={onMemberAction} onInviteMember={onInviteMember} onPetAction={onPetAction} onChat={()=>onOpen('chat')} feedback={feedback}/></section><nav className="room-switcher" aria-label="切换房间"><span className="room-switcher-hint" aria-live="polite">当前在{roomMeta[room].name}，可选择其他房间</span>{state.floorPlan.filter(id=>id!==room).map(id=><button key={id} onClick={()=>onSwitch(id)} aria-label={`切换到${roomMeta[id].name}`}>{roomMeta[id].name}</button>)}</nav></main>;
}
