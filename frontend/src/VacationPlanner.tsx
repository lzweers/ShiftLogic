import ExplainButton from './ExplainButton';
import { useCallback, useEffect, useMemo, useState } from 'react';
import type { FormEvent } from 'react';
import { AlertTriangle, CalendarDays, Check, ChevronLeft, ChevronRight, CircleHelp,
  Clock3, Info, ListFilter, Plus, RefreshCw, ShieldCheck,
  SlidersHorizontal, Users, X } from 'lucide-react';
import './vacation.css';

export type LeaveWorker = { id:number; name:string; skills:string[] };
export type LeaveShift = { id:number; label:string; skill:string; start:string; end:string; required:number };
type LeaveStatus = 'pending'|'approved'|'rejected'|'cancelled';
type Category = 'vacation'|'special'|'training'|'sick';
type LeaveEntry = {id:number;worker_id:number;worker_name:string;start:string;end:string;category:Category;status:LeaveStatus;note:string;days:number};
type Overlap = {start:string;end:string;worker_ids:number[];names:string[]};
type MonthMetric = {month:number;max_simultaneous:number;approved_calendar_person_days:number};
type Impact = {shift_id:number;worker_id:number;day:string;affected_days:string[];shift:string;worker_name:string};
type Overview = {year:number;requests:LeaveEntry[];overlaps:Overlap[];monthly:MonthMetric[];affected_assignments:Impact[];worker_count:number};
type Props = {workers:LeaveWorker[];shifts:LeaveShift[];planOutdated:boolean;
  onChanged:()=>Promise<void>;onMessage:(value:string)=>void;onError:(value:string)=>void;onOpenConflicts:()=>void};
const months=['Jan','Feb','Mär','Apr','Mai','Jun','Jul','Aug','Sep','Okt','Nov','Dez'];
const monthLong=['Januar','Februar','März','April','Mai','Juni','Juli','August','September','Oktober','November','Dezember'];
const statusName:Record<LeaveStatus,string>={approved:'Genehmigt',pending:'Beantragt',rejected:'Abgelehnt',cancelled:'Storniert'};
const categoryName:Record<Category,string>={vacation:'Urlaub',special:'Sonderurlaub',training:'Schulung',sick:'Krankheit'};
const yearDate = (y:number,m:number,d:number)=>`${y}-${String(m+1).padStart(2,'0')}-${String(d).padStart(2,'0')}`;
const initForm = (workers:LeaveWorker[],year:number)=>({worker_id:workers[0]?.id??0,start:yearDate(year,0,1),end:yearDate(year,0,1),category:'vacation' as Category,note:''});
const nameInitials = (name:string)=>name.trim().split(/\s+/).slice(0,2).map(v=>v.charAt(0)).join('').toUpperCase();
const niceDate=(s:string)=>`${s.slice(8,10)}.${s.slice(5,7)}.${s.slice(0,4)}`;
const dayCount=(year:number,m:number)=>new Date(year,m+1,0).getDate();
function axisPercent(dateString:string,year:number,after=false){
  const y=Number(dateString.slice(0,4)),m=Number(dateString.slice(5,7))-1,d=Number(dateString.slice(8,10));
  if(y<year) return 0;
  if(y>year) return 100;
  return ((m+(d-1+(after?1:0))/dayCount(year,m))/12)*100;
}
async function request<T>(path:string,init?:RequestInit):Promise<T>{
  let response:Response;
  try{response=await fetch(path,init);}catch{throw new Error('Backend nicht erreichbar. Bitte Docker prüfen.');}
  if(!response.ok){const body:{detail?:unknown}=await response.json().catch(()=>({}));
    throw new Error(typeof body.detail==='string'?body.detail:`API-Fehler ${response.status}`);}
  return await response.json() as T;
}

export default function VacationPlanner({workers,shifts,planOutdated,onChanged,onMessage,onError,onOpenConflicts}:Props){
  const [year,setYear]=useState(2027);
  const [month,setMonth]=useState(1);
  const [mode,setMode]=useState<'year'|'month'>('year');
  const [data,setData]=useState<Overview|null>(null);
  const [pending,setPending]=useState(false);
  const [busy,setBusy]=useState(false);
  const [role,setRole]=useState('all');
  const [status,setStatus]=useState('all');
  const [modal,setModal]=useState(false);
  const [form,setForm]=useState(()=>initForm(workers,2027));
  const [selectedId,setSelectedId]=useState<number|null>(null);
  const [localError,setLocalError]=useState('');
  const load=useCallback(async()=>{
    setPending(true);
    try{const result=await request<Overview>(`/api/leave/overview?year=${year}`);setData(result);setLocalError('');}
    catch(e){setLocalError((e as Error).message);setData(null);}finally{setPending(false);}
  },[year]);
  useEffect(()=>{void load();},[load]);
  const roles=useMemo(()=>[...new Set(workers.flatMap(w=>w.skills))].sort(),[workers]);
  const visibleWorkers=useMemo(()=>workers.filter(w=>role==='all'||w.skills.includes(role)),[workers,role]);
  const visibleIds=new Set(visibleWorkers.map(w=>w.id));
  const entries=(data?.requests??[]).filter(x=>visibleIds.has(x.worker_id)&&(status==='all'||x.status===status));
  const shownEntries=entries.filter(x=>x.status!=='cancelled');
  const selected=data?.requests.find(x=>x.id===selectedId)??null;
  const monthMetric=data?.monthly.find(x=>x.month===month+1);
  const pendingEntries=(data?.requests??[]).filter(x=>x.status==='pending');
  const monthStart=yearDate(year,month,1),monthEnd=yearDate(year,month,dayCount(year,month));
  const inMonth=(item:LeaveEntry)=>item.start<=monthEnd&&item.end>=monthStart;
  const monthEntries=shownEntries.filter(inMonth);
  const assignmentsAffected=(data?.affected_assignments??[]).flatMap(x=>{const day=(x.affected_days??[x.day]).find(d=>d>=monthStart&&d<=monthEnd);return day?[{...x,day}]:[];});
  const monthOverlaps=(data?.overlaps??[]).filter(x=>x.start<=monthEnd&&x.end>=monthStart);
  const totalApprovedDays=(data?.requests??[]).filter(x=>x.status==='approved').reduce((sum,item)=>{
    const a=Math.max(Date.parse(item.start+'T12:00:00'),Date.parse(`${year}-01-01T12:00:00`));
    const b=Math.min(Date.parse(item.end+'T12:00:00'),Date.parse(`${year}-12-31T12:00:00`));
    return sum+Math.max(0,Math.round((b-a)/86400000)+1);
  },0);
  const monthShifts=shifts.filter(s=>s.start.slice(0,10)<=monthEnd&&s.end>`${monthStart}T00:00:00`);
  async function mutate(path:string,init:RequestInit,success:string):Promise<boolean>{
    setBusy(true);setLocalError('');
    try{await request(path,init);await load();await onChanged();onMessage(success);return true;}
    catch(e){const msg=(e as Error).message;setLocalError(msg);onError(msg);return false;}finally{setBusy(false);}
  }
  async function createEntry(event:FormEvent<HTMLFormElement>){
    event.preventDefault();
    if(busy)return;
    if(!form.worker_id){setLocalError('Bitte eine Person auswählen.');return;}
    if(form.end<form.start){setLocalError('Das Ende darf nicht vor dem Beginn liegen.');return;}
    const saved = await mutate('/api/leave/requests',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(form)},'Urlaubsantrag erfasst. Genehmigungen erfolgen separat.');
    if(saved)setModal(false);
  }
  async function changeStatus(id:number,next:LeaveStatus){
    if(next==='approved'&&!window.confirm('Urlaub genehmigen? Genehmigte Zeiten blockieren die Einsatzplanung; bestehende Pläne müssen danach neu berechnet werden.'))return;
    await mutate(`/api/leave/requests/${id}`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({status:next})},`Status geändert: ${statusName[next]}.`);
  }
  function moveMonth(delta:number){setMonth(old=>{const date=new Date(year,old+delta,1);if(date.getFullYear()!==year)setYear(date.getFullYear());return date.getMonth();});}
  function openForm(){setForm(initForm(workers,year));setModal(true);setLocalError('');}
  return <section className="vacation-module" aria-label="Urlaubsplanung">
    <div className="vacation-intro"><div className="vacation-intro-icon"><CalendarDays size={24}/></div><div><h1>Urlaubsplanung</h1><p>Urlaubsanträge verwalten, Abwesenheiten planen und Überschneidungen erkennen.</p></div></div>
    <div className="vacation-toolbar">
      <label>Qualifikation <select value={role} onChange={e=>setRole(e.target.value)}><option value="all">Alle Qualifikationen</option>{roles.map(x=><option key={x} value={x}>{x}</option>)}</select></label>
      <label>Status <select value={status} onChange={e=>setStatus(e.target.value)}><option value="all">Alle Status</option>{(['approved','pending','rejected','cancelled'] as LeaveStatus[]).map(x=><option value={x} key={x}>{statusName[x]}</option>)}</select></label>
      <label>Jahr <select value={year} onChange={e=>setYear(Number(e.target.value))}>{Array.from({length:9},(_,i)=>2025+i).map(x=><option key={x} value={x}>{x}</option>)}</select></label>
      <div className="vacation-view-switch" role="group" aria-label="Zeitraum"><button className={mode==='year'?'is-active':''} onClick={()=>setMode('year')}>Jahr</button><button className={mode==='month'?'is-active':''} onClick={()=>setMode('month')}>Monat</button></div>
      <div className="vacation-toolbar-end"/>
      <button className="vacation-outline" onClick={()=>document.getElementById('vacation-coverage')?.scrollIntoView({behavior:'smooth'})}><SlidersHorizontal size={16}/>Abdeckung prüfen</button>
      <ExplainButton className="vacation-approve" disabled={busy||!selected||selected.status!=='pending'} reason={busy?"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist.":!selected?"Wählen Sie zuerst einen Urlaubsantrag aus.":"Nur offene, noch nicht entschiedene Anträge können genehmigt werden."} title="Erst einen offenen Antrag auswählen" onClick={()=>selected&&void changeStatus(selected.id,'approved')}><Check size={16}/>Genehmigen</ExplainButton>
      <button className="vacation-new" onClick={openForm}><Plus size={18}/>Antrag erstellen</button>
    </div>
    {localError&&<div className="vacation-error" role="alert"><AlertTriangle size={15}/>{localError}</div>}
    {pending&&<p className="vacation-loading"><RefreshCw size={15}/>Urlaubsübersicht wird geladen …</p>}
    {data&&!pending&&data.requests.length===0&&<div className="vacation-empty"><CalendarDays size={20}/><span>Noch keine Urlaubsanträge für {year} vorhanden.</span>{year===2027&&<ExplainButton disabled={busy} reason={"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist."} onClick={()=>void mutate('/api/leave/demo-2027',{method:'POST'},'Fiktive Urlaubseinträge für 2027 angelegt.')}>Beispieldaten 2027 laden</ExplainButton>}</div>}
    <div className={`vacation-layout ${mode==='month'?'vacation-layout--month':''}`}>
      {mode==='year'&&<div className="vacation-panel vacation-year"><header className="vacation-panel-head"><div><CalendarDays size={18}/><h2>Jahresübersicht {year}</h2></div><span>{visibleWorkers.length} Mitarbeitende <i/> {totalApprovedDays} genehmigte Kalendertage</span></header>
        <div className="vacation-year-scroll"><div className="vacation-year-header"><b>Mitarbeitende</b><div className="vacation-year-axis">{months.map((m,i)=><button key={m} className={month===i?'selected-month':''} onClick={()=>setMonth(i)} title={`${monthLong[i]} in Monatsansicht anzeigen`}>{m}</button>)}</div></div>
        {visibleWorkers.map(w=>{const rows=shownEntries.filter(x=>x.worker_id===w.id);const days=rows.filter(x=>x.status==='approved').reduce((n,x)=>{
          const a=Math.max(Date.parse(x.start+'T12:00:00'),Date.parse(`${year}-01-01T12:00:00`));const b=Math.min(Date.parse(x.end+'T12:00:00'),Date.parse(`${year}-12-31T12:00:00`));return n+Math.max(0,Math.round((b-a)/86400000)+1);
        },0);return <div className="vacation-year-row" key={w.id}><div className="vacation-worker"><span className="vacation-avatar">{nameInitials(w.name)}</span><span className="vacation-worker-name"><strong>{w.name}</strong><small>{w.skills.join(' · ')||'Keine Qualifikation'}</small></span><em>{days} Tg.</em></div><div className="vacation-year-lane">{rows.map(item=>{const left=axisPercent(item.start,year),right=axisPercent(item.end,year,true);return <button type="button" key={item.id} className={`vacation-range vacation-range--${item.status} ${selectedId===item.id?'selected':''}`} style={{left:`${left}%`,width:`${Math.max(right-left,.5)}%`}} title={`${categoryName[item.category]}: ${niceDate(item.start)} – ${niceDate(item.end)} (${statusName[item.status]})`} onClick={()=>{setSelectedId(item.id);setMonth(Number(item.start.slice(5,7))-1);}} aria-label={`${w.name}: ${categoryName[item.category]}, ${niceDate(item.start)} bis ${niceDate(item.end)}`}/>;})}</div></div>;})}
        </div><footer className="vacation-legend"><span><i className="vacation-dot approved"/>Genehmigt</span><span><i className="vacation-dot pending"/>Beantragt</span><span><i className="vacation-dot rejected"/>Abgelehnt</span><span><Info size={14}/>Farben zeigen den Antragsstatus. Überschneidungen werden rechts ausgewertet.</span></footer></div>}
      <div className="vacation-panel vacation-month"><header className="vacation-panel-head"><div><CalendarDays size={18}/><h2>{monthLong[month]} {year}</h2></div><div className="vacation-month-nav"><button aria-label="Vorheriger Monat" onClick={()=>moveMonth(-1)}><ChevronLeft size={17}/></button><button aria-label="Nächster Monat" onClick={()=>moveMonth(1)}><ChevronRight size={17}/></button></div></header>
        <div className="vacation-month-stats"><div><Users size={16}/><small>Gleichzeitig abwesend (max.)</small><strong>{monthMetric?.max_simultaneous??0}</strong></div><div><CalendarDays size={16}/><small>Genehmigte Tage*</small><strong>{monthMetric?.approved_calendar_person_days??0}</strong></div><div><Clock3 size={16}/><small>Offene Anträge</small><strong>{pendingEntries.filter(inMonth).length}</strong></div></div>
        <div className="vacation-month-scroll"><div className="vacation-month-grid" style={{gridTemplateColumns:`minmax(126px,145px) repeat(${dayCount(year,month)}, minmax(22px,1fr))`}}>
          <div className="vacation-day-label vacation-month-head">Mitarbeitende</div>{Array.from({length:dayCount(year,month)},(_,i)=>i+1).map(day=><div key={day} className={`vacation-month-head vacation-day-header ${(new Date(year,month,day).getDay()%6===0)?'is-weekend':''}`}><small>{['So','Mo','Di','Mi','Do','Fr','Sa'][new Date(year,month,day).getDay()]}</small><b>{String(day).padStart(2,'0')}</b></div>)}
          {visibleWorkers.map(w=><div className="vacation-month-row" key={w.id} style={{display:'contents'}}><div className="vacation-day-label"><span className="vacation-avatar vacation-avatar--small">{nameInitials(w.name)}</span><span>{w.name}</span></div>{Array.from({length:dayCount(year,month)},(_,i)=>i+1).map(day=>{const key=yearDate(year,month,day);const item=monthEntries.find(x=>x.worker_id===w.id&&x.start<=key&&x.end>=key);return item?<button type="button" className={`vacation-day-cell vacation-day-cell--${item.status} ${selectedId===item.id?'is-selected':''}`} key={day} onClick={()=>setSelectedId(item.id)} title={`${w.name}: ${categoryName[item.category]} (${statusName[item.status]})`}/>:<span key={day} className={`vacation-day-cell ${(new Date(year,month,day).getDay()%6===0)?'is-weekend':''}`} />;})}</div>)}
        </div></div>
        <div className="vacation-bottom-panels"><div className="vacation-mini-panel"><h3><AlertTriangle size={16}/>Gleichzeitige Abwesenheiten <span>{monthOverlaps.length}</span></h3>{monthOverlaps.length?monthOverlaps.slice(0,4).map((x,i)=><div className="vacation-overlap" key={i}><strong>{x.names.join(' & ')}</strong><small>{niceDate(x.start)} – {niceDate(x.end)} · {x.worker_ids.length} Personen</small></div>):<p>Keine Überschneidungen in diesem Monat.</p>}</div>
        <div className="vacation-mini-panel" id="vacation-coverage"><h3><ShieldCheck size={16}/>Auswirkungen auf den Einsatzplan</h3><div className="vacation-number-row"><span>Schichten in diesem Monat</span><strong>{monthShifts.length}</strong></div><div className="vacation-number-row"><span>Zuordnungen mit genehmigter Abwesenheit</span><strong className={assignmentsAffected.length?'has-alert':''}>{assignmentsAffected.length}</strong></div>{monthShifts.length===0?<p>Für diesen Monat sind noch keine Schichten angelegt.</p>:<p>{planOutdated?'Planänderung erkannt. Bitte Einsatzplan neu optimieren.':'Prüfung des zuletzt gespeicherten Einsatzplans.'}</p>}{assignmentsAffected.slice(0,3).map((x,i)=><p key={i} className="vacation-risk">{niceDate(x.day)} · {x.worker_name} / {x.shift}</p>)}<button type="button" className="vacation-conflicts-link" onClick={onOpenConflicts}>Konflikte & Vertretungen prüfen <span aria-hidden="true">→</span></button></div></div>
        <div className="vacation-mini-foot"><CircleHelp size={14}/> *Kalendertage je Person, keine gesetzliche Urlaubskontoberechnung. Gleichzeitige Abwesenheit allein ist noch kein Regelkonflikt.</div>
      </div>
    </div>
    <section className="vacation-panel vacation-requests"><header className="vacation-panel-head"><div><ListFilter size={18}/><h2>Anträge & Entscheidungen</h2></div><span>Eintrag auswählen, um Details und Aktionen zu sehen</span></header>
      <div className="vacation-requests-grid"><div className="vacation-request-list">{entries.length?entries.map(item=><button key={item.id} className={`vacation-request ${selectedId===item.id?'active':''}`} onClick={()=>setSelectedId(item.id)}><span className={`vacation-dot ${item.status}`}/><strong>{item.worker_name}</strong><span>{niceDate(item.start)} – {niceDate(item.end)}</span><small>{statusName[item.status]}</small></button>):<p className="vacation-no-requests">Keine Einträge für den ausgewählten Filter.</p>}</div>
        <aside className="vacation-request-detail">{selected?<><h3>{selected.worker_name}</h3><div className="vacation-detail-line">{categoryName[selected.category]} · {statusName[selected.status]}</div><div className="vacation-detail-line">{niceDate(selected.start)} bis {niceDate(selected.end)} · {selected.days} Kalendertage</div>{selected.note&&<p>{selected.note}</p>}<div className="vacation-detail-buttons">{selected.status==='pending'&&<><ExplainButton className="vacation-approve" disabled={busy} reason={"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist."} onClick={()=>void changeStatus(selected.id,'approved')}><Check size={15}/>Genehmigen</ExplainButton><ExplainButton className="vacation-outline" disabled={busy} reason={"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist."} onClick={()=>void changeStatus(selected.id,'rejected')}><X size={15}/>Ablehnen</ExplainButton></>}{(selected.status==='pending'||selected.status==='approved')&&<ExplainButton className="vacation-outline" disabled={busy} reason={"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist."} onClick={()=>{if(window.confirm('Eintrag stornieren?'))void changeStatus(selected.id,'cancelled');}}>Stornieren</ExplainButton>}</div></>:<p>Wählen Sie links einen Antrag aus.</p>}</aside></div>
    </section>
    {modal&&<div className="vacation-modal-backdrop" onClick={e=>{if(e.target===e.currentTarget)setModal(false)}}><div className="vacation-modal" role="dialog" aria-modal="true" aria-labelledby="vacation-form-title"><div className="vacation-modal-top"><h2 id="vacation-form-title">Neuen Antrag erfassen</h2><button onClick={()=>setModal(false)} aria-label="Schließen"><X size={18}/></button></div><form onSubmit={e=>void createEntry(e)}><label>Mitarbeitende<select value={form.worker_id} required onChange={e=>setForm(f=>({...f,worker_id:Number(e.target.value)}))}>{workers.map(w=><option key={w.id} value={w.id}>{w.name}</option>)}</select></label><div className="vacation-form-two"><label>Von<input type="date" required value={form.start} onChange={e=>setForm(f=>({...f,start:e.target.value}))}/></label><label>Bis<input type="date" required value={form.end} onChange={e=>setForm(f=>({...f,end:e.target.value}))}/></label></div><label>Art<select value={form.category} onChange={e=>setForm(f=>({...f,category:e.target.value as Category}))}>{(Object.keys(categoryName) as Category[]).map(x=><option value={x} key={x}>{categoryName[x]}</option>)}</select></label><label>Notiz (optional)<textarea value={form.note} maxLength={240} onChange={e=>setForm(f=>({...f,note:e.target.value}))}/></label><p>Neue Einträge erhalten zunächst den Status <b>Beantragt</b>. Erst die Genehmigung sperrt die Person für die Einsatzplanung.</p><div className="vacation-modal-actions"><button type="button" className="vacation-outline" onClick={()=>setModal(false)}>Abbrechen</button><ExplainButton className="vacation-new" type="submit" disabled={busy} reason={"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist."}><Plus size={16}/>Antrag speichern</ExplainButton></div></form></div></div>}
  </section>;
}
