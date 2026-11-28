import ExplainButton from './ExplainButton';
import { useCallback, useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import Management from './Management';
import VacationPlanner from './VacationPlanner';
import { formatIsoDay } from './dateFormat';
import ConflictCenter from './ConflictCenter';
import ScenarioCenter from './ScenarioCenter';
import type {Optimization} from './ScenarioCenter';
import type { ManageCatalog } from './Management';
import {
  Activity, AlertCircle, AlertTriangle, ArrowRight, BarChart3, CalendarDays,
  Check, CheckCircle2, ChevronDown, ChevronLeft, ChevronRight,
  Clock3, Download, Filter, Grid2X2, Info, LayoutDashboard, List, ClipboardList, Trash2,
  MapPin, Menu, Play, RefreshCw, RotateCcw, Search, Settings2,
  ShieldCheck, SlidersHorizontal, Users, X, Zap, Umbrella, ShieldAlert,
} from 'lucide-react';

type Worker = { id: number; name: string; skills: string[]; max_hours: number; unavailable_dates: string[] };
type Shift = { id: number; event_id:number; event: string; venue: string; label: string; skill: string; start: string; end: string; required: number };
type Assignment = { shift_id: number; worker_id: number };
type Shortfall = { shift_id: number; missing: number; reason: string };
type ShiftCoverage = {shift_id:number; assigned_count:number; valid_count:number; overstaffed_count:number; invalid_count:number};
type Plan = { optimization?: Optimization|null; shift_coverage:ShiftCoverage[]; invalid_assignment_count:number; overstaffed_positions:number; orphaned_assignment_count:number; id: number; created_at: string; status: string; required_count: number; assigned_count: number; coverage_percent: number; assignments: Assignment[]; qualification_overrides:{shift_id:number;worker_id:number}[]; shortfalls: Shortfall[]; removed_from_previous: number; added_since_previous: number };
type SimulatedAbsence = {worker_id:number;name:string;date:string};
type PlanHistory = {id:number;created_at:string;status:string;assignments:number;previous_plan_id:number|null};
type Workspace = { assignment_locks:Assignment[]; approved_leave_dates:{worker_id:number;date:string}[]; simulated_absences:SimulatedAbsence[]; plan_history:PlanHistory[]; workers: Worker[]; shifts: Shift[]; manage: ManageCatalog; events: {id:number;name:string;venue:string}[]; plan: Plan | null; plan_outdated: boolean; rules: { min_rest_hours: number; max_one_overlapping_shift: boolean; skills_required: boolean; absences_hard: boolean; max_hours_hard: boolean } };
type Candidate = { weekly_hours?: {week_start:string;other_hours:number;shift_hours:number}[]; worker_id: number; name: string; skills: string[]; state: 'eligible' | 'assigned' | 'excluded'; reasons: string[]; already_assigned: boolean; qualification_match:boolean; assigned_hours_other: number; max_hours: number };
type CandidateResponse = { shift_id: number; plan_id: number | null; required_skill: string; candidates: Candidate[]; hidden_unqualified_count:number; include_unqualified:boolean };
type Section = 'scenarios' | 'conflicts' | 'vacation' | 'schedule' | 'overview' | 'team' | 'skills' | 'availability' | 'analytics' | 'rules' | 'manage';
type ViewMode = 'week' | 'month';

async function api<T>(path: string, options?: RequestInit): Promise<T> {
  let response: Response;
  try { response = await fetch(path, options); }
  catch { throw new Error('Backend nicht erreichbar. Bitte Verbindung prüfen und erneut versuchen.'); }
  if (!response.ok) {
    const data: { detail?: string } = await response.json().catch(() => ({}));
    throw new Error(typeof data.detail === 'string' ? data.detail : `API-Fehler (${response.status})`);
  }
  return response.json() as Promise<T>;
}
const longDate = new Intl.DateTimeFormat('de-DE', { day: '2-digit', month: 'short', year: 'numeric' });
const tinyDate = new Intl.DateTimeFormat('de-DE', { weekday: 'short', day: '2-digit', month: 'short' });
const weekday = new Intl.DateTimeFormat('de-DE', { weekday: 'short' });
const shortDate = new Intl.DateTimeFormat('de-DE', { day: '2-digit', month: 'short' });
const hour = new Intl.DateTimeFormat('de-DE', { hour: '2-digit', minute: '2-digit', hour12: false });
const toDate = (date: string) => new Date(`${date.slice(0, 10)}T12:00:00`);
const dayKey = (date: string) => date.slice(0, 10);
const dateISO = (date: Date) => `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`;
const offsetDays = (date: Date, days: number) => new Date(date.getFullYear(), date.getMonth(), date.getDate() + days, 12);
const startMonday = (date: Date) => offsetDays(date, -(date.getDay() + 6) % 7);
const initials = (name: string) => name.split(/\s+/).map(x => x.charAt(0)).slice(0, 2).join('').toUpperCase();
const shortWorkerName = (name: string) => name.split(/\s+/).slice(0, 2).map((part, idx) => idx === 0 ? part : `${part.charAt(0)}.`).join(' ');
const time = (iso: string) => hour.format(new Date(iso));
const pct = (n: number, d: number) => d > 0 ? Math.round(n * 1000 / d) / 10 : 0;

function saveCSV(data: Workspace) {
  if (!data.plan) return;
  const names = new Map(data.workers.map(w => [w.id, w.name]));
  const rows: string[][] = [['Datum','Von','Bis','Veranstaltung','Schicht','Qualifikation','Bedarf','Besetzt','Mitarbeitende']];
  for (const s of data.shifts) {
    const ids = data.plan.assignments.filter(a => a.shift_id === s.id).map(a => a.worker_id);
    rows.push([dayKey(s.start),time(s.start),time(s.end),s.event,s.label,s.skill,String(s.required),String(ids.length),ids.map(id => names.get(id) ?? '').join(', ')]);
  }
  const cell = (v: string) => `"${(/^[\s]*[=+@\-]/.test(v) ? "'" + v : v).replace(/"/g,'""')}"`;
  const file = new Blob(['\uFEFF' + rows.map(r=>r.map(cell).join(';')).join('\r\n')], {type:'text/csv;charset=utf-8'});
  const url = URL.createObjectURL(file);
  const link = document.createElement('a'); link.href = url; link.download = 'shiftlogic-einsatzplan.csv'; link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function Avatar({ name, size='md' }: { name: string; size?: 'sm' | 'md' }) {
  const tones = ['indigo','slate','teal','violet','blue'];
  let hash = 0; for (const char of name) hash = (hash + char.charCodeAt(0)) % 997;
  return <span title={name} className={`avatar avatar--${size} avatar--${tones[hash % tones.length]}`}>{initials(name)}</span>;
}
function Tag({children,tone='neutral'}:{children:ReactNode;tone?:'neutral'|'green'|'amber'|'red'|'blue'}) {
  return <span className={`tag tag--${tone}`}>{children}</span>;
}
function SmallEmpty({children}:{children:ReactNode}) { return <div className="small-empty">{children}</div>; }

export default function App({publicDemo = false, onReset}: {publicDemo?: boolean; onReset?: () => void} = {}) {
  const [workspace,setWorkspace] = useState<Workspace|null>(null);
  const [section,setSection] = useState<Section>('schedule');
  const [selectedShiftId,setSelectedShiftId] = useState<number|null>(null);
  const [candidates,setCandidates] = useState<CandidateResponse|null>(null);
  const [showUnqualified,setShowUnqualified] = useState(false);
  const [candidateError,setCandidateError] = useState('');
  const [selectedWorkerId,setSelectedWorkerId] = useState<number|null>(null);
  const [loading,setLoading] = useState(true);
  const [working,setWorking] = useState(false);
  const [strategy,setStrategy] = useState<'stability'|'fairness'>('stability');
  const [error,setError] = useState('');
  const [notice,setNotice] = useState('');
  const [mobileNav,setMobileNav] = useState(false);
  const [weekOffset,setWeekOffset] = useState(0);
  const [monthOffset,setMonthOffset] = useState(0);
  const [viewMode,setViewMode] = useState<ViewMode>('week');
  const [roleFilter,setRoleFilter] = useState('all');
  const [eventFilter,setEventFilter] = useState('all');
  const [onlyOpen,setOnlyOpen] = useState(false);
  const [cardView,setCardView] = useState(true);
  const [search,setSearch] = useState('');

  const refresh = useCallback(async () => {
    try {
      const data = await api<Workspace>('/api/workspace');
      setWorkspace(data);
      setSelectedShiftId(id => data.shifts.some(s=>s.id===id) ? id : (data.shifts[0]?.id ?? null));
      setError('');
    } catch (e) { setError((e as Error).message); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void refresh(); }, [refresh]);

  useEffect(() => {
    if (selectedShiftId == null || !workspace) { setCandidates(null); return; }
    let active = true;
    setCandidateError('');
    setCandidates(null);
    void api<CandidateResponse>(`/api/shifts/${selectedShiftId}/candidates?include_unqualified=${showUnqualified}`)
      .then(result => { if (active) setCandidates(result); })
      .catch(e => { if (active) { setCandidates(null); setCandidateError((e as Error).message); } });
    return () => { active=false; };
  }, [selectedShiftId,workspace,showUnqualified]);

  const plan = workspace?.plan ?? null;
  const shifts = workspace?.shifts ?? [];
  const eventList = workspace?.events ?? [];
  const selectedEventFilter = eventList.some(e=>String(e.id)===eventFilter)?eventFilter:'all';
  const scopedShifts = shifts.filter(s=>selectedEventFilter==='all'||s.event_id===Number(selectedEventFilter));
  const workers = workspace?.workers ?? [];
  const workerMap = useMemo(()=>new Map(workers.map(w=>[w.id,w])),[workers]);
  const firstDay = scopedShifts[0]?.start ? toDate(scopedShifts[0].start) : new Date();
  const currentWeek = offsetDays(startMonday(firstDay),weekOffset * 7);
  const viewStart = viewMode === 'week' ? currentWeek : new Date(firstDay.getFullYear(),firstDay.getMonth()+monthOffset,1,12);
  const viewDays = useMemo(() => {
    const count = viewMode === 'week' ? 7 : new Date(viewStart.getFullYear(),viewStart.getMonth()+1,0).getDate();
    return Array.from({length:count},(_,i)=>dateISO(offsetDays(viewStart,i)));
  },[viewMode,viewStart.getFullYear(),viewStart.getMonth(),viewStart.getDate()]);
  const viewSet = new Set(viewDays);
  const availableRoles = [...new Set(shifts.map(s=>s.skill))].sort();
  const visibleShifts = scopedShifts.filter(s=>viewSet.has(dayKey(s.start)) && (roleFilter==='all' || roleFilter===s.skill));
  const pairsByShift = useMemo(()=>{
    const map = new Map<number,number[]>();
    plan?.assignments.forEach(a=>map.set(a.shift_id,[...(map.get(a.shift_id)??[]),a.worker_id]));
    return map;
  },[plan]);
  const assignedFor = (id:number) => pairsByShift.get(id)??[];
  const coverageMap = new Map((plan?.shift_coverage ?? []).map(row=>[row.shift_id,row]));
  const validFor = (s:Shift) => coverageMap.get(s.id)?.valid_count ?? 0;
  const missingFor = (s:Shift) => Math.max(0,s.required-validFor(s));
  const filteredShifts = visibleShifts.filter(s=>!onlyOpen || missingFor(s)>0);
  const openShifts = visibleShifts.filter(s=>missingFor(s)>0);
  const selectedShift = shifts.find(s=>s.id===selectedShiftId) ?? null;
  const dayGroups = viewDays.map(key=>({key,shifts:filteredShifts.filter(s=>dayKey(s.start)===key)}));
  const needed = scopedShifts.reduce((sum,s)=>sum+s.required,0);
  const filled = scopedShifts.reduce((sum,s)=>sum+validFor(s),0);
  const gaps = plan ? Math.max(0,needed-filled) : null;
  const openCount = plan ? visibleShifts.reduce((n,s)=>n+(missingFor(s)>0?1:0),0) : null;
  const coverageByDate = [...new Set(scopedShifts.map(s=>dayKey(s.start)))].sort().map(day=>{
    const dayShifts = scopedShifts.filter(s=>dayKey(s.start)===day);
    return {day,need:dayShifts.reduce((n,s)=>n+s.required,0),filled:dayShifts.reduce((n,s)=>n+validFor(s),0)};
  });
  const maxBar = Math.max(1,...coverageByDate.map(d=>d.need));
  const pageTitles: Record<Section,string>={scenarios:'Szenarien',overview:'Übersicht',schedule:'Einsatzplanung',conflicts:'Konfliktanalyse',vacation:'Urlaubsplanung',team:'Mitarbeitende',skills:'Qualifikationen',availability:'Verfügbarkeit',analytics:'Auswertungen',rules:'Regeln & Vorgaben',manage:'Verwaltung'};
  const navigation:{key:Section;title:string;icon:ReactNode}[]=[
    {key:'overview',title:'Übersicht',icon:<LayoutDashboard size={17}/>},
    {key:'schedule',title:'Einsatzplanung',icon:<CalendarDays size={17}/>},
    {key:'conflicts',title:'Konfliktanalyse',icon:<ShieldAlert size={17}/>},
    {key:'scenarios',title:'Szenarien',icon:<SlidersHorizontal size={17}/>},
    {key:'vacation',title:'Urlaub',icon:<Umbrella size={17}/>},
    {key:'manage',title:'Verwaltung',icon:<ClipboardList size={17}/>},
    {key:'team',title:'Mitarbeitende',icon:<Users size={17}/>},
    {key:'skills',title:'Qualifikationen',icon:<ShieldCheck size={17}/>},
    {key:'availability',title:'Verfügbarkeit',icon:<Clock3 size={17}/>},
    {key:'analytics',title:'Auswertungen',icon:<BarChart3 size={17}/>},
    {key:'rules',title:'Regeln & Vorgaben',icon:<Settings2 size={17}/>},
  ];

  async function optimize() {
    setWorking(true); setNotice(''); setError('');
    try {
      const result=await api<Plan>(`/api/plans/optimize?strategy=${strategy}`,{method:'POST'});
      await refresh();
      setNotice(`Plan #${result.id} berechnet: ${result.assigned_count} von ${result.required_count} Positionen besetzt. ${result.status==='OPTIMAL'?'Alle Optimierungsziele nachgewiesen.':'Beste gefundene gültige Lösung (Optimalität nicht vollständig nachgewiesen).'}`);
      setSection('schedule');
    } catch(e) {setError((e as Error).message);} finally{setWorking(false);}
  }
  async function setAbsence(worker:Worker,day:string,unavailable:boolean) {
    setWorking(true);setNotice('');setError('');
    try {
      await api(`/api/workers/${worker.id}/absence`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({date:day,unavailable})});
      await refresh();
      setNotice(`${worker.name}: ${unavailable?'Abwesenheit eingetragen':'Abwesenheit entfernt'} (${shortDate.format(toDate(day))}). Plan ggf. neu berechnen.`);
    } catch(e){setError((e as Error).message);} finally{setWorking(false);}
  }
  async function simulate() {
    if (!plan || !workspace || working) {if(!plan)setNotice('Bitte zuerst einen Plan berechnen.');return;}
    const assignment=(selectedShift ? plan.assignments.filter(a=>a.shift_id===selectedShift.id):plan.assignments)
      .find(a=>{const w=workerMap.get(a.worker_id),s=shifts.find(x=>x.id===a.shift_id);return !!(w&&s&&!w.unavailable_dates.includes(dayKey(s.start)));});
    const pick=assignment ?? plan.assignments.find(a=>{const w=workerMap.get(a.worker_id),s=shifts.find(x=>x.id===a.shift_id);return !!(w&&s&&!w.unavailable_dates.includes(dayKey(s.start)));});
    if (!pick) {setNotice('Keine weitere zugewiesene Person kann für die Demo ausfallen.');return;}
    const who=workerMap.get(pick.worker_id)!,shift=shifts.find(s=>s.id===pick.shift_id)!;
    setWorking(true);setError('');setNotice('');
    try {
      await api('/api/simulations/absences',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({worker_id:who.id,date:dayKey(shift.start)})});
      await refresh();setSelectedShiftId(shift.id);
      setNotice(`Simulierter Ausfall: ${who.name} am ${shortDate.format(toDate(shift.start))}. Über „Ausfall zurücksetzen“ jederzeit rückgängig machen.`);
    } catch(e){setError((e as Error).message);}finally{setWorking(false);}
  }
  async function resetSimulations(workerId?:number,day?:string) {
    if (working) return;
    const count=workspace?.simulated_absences.length??0;
    if (workerId===undefined && count>1 && !window.confirm(`Alle ${count} simulierten Ausfälle zurücksetzen? Manuelle Abwesenheiten bleiben erhalten.`))return;
    setWorking(true);setError('');setNotice('');
    try {
      const path=workerId===undefined?'/api/simulations/absences':`/api/simulations/absences/${workerId}?day=${day}`;
      const result=await api<{restored:number}>(path,{method:'DELETE'});
      await refresh();
      setNotice(`${result.restored} simulierte Abwesenheit(en) zurückgesetzt. Plan danach bitte neu optimieren.`);
    }catch(e){setError((e as Error).message);}finally{setWorking(false);}
  }
  async function clearAllAbsences() {
    const phrase='ALLE_ABWESENHEITEN_ZURUECKSETZEN';
    if (window.prompt(`ACHTUNG: Damit werden alle manuell eingetragenen Abwesenheiten sowie Simulationen gelöscht. Genehmigte Urlaubsanträge bleiben erhalten!\nZum Fortfahren bitte exakt ${phrase} eingeben:`)!==phrase)return;
    setWorking(true);setNotice('');setError('');
    try{
      const result=await api<{removed_dates:number}>('/api/absences/clear-all',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({confirmation:phrase})});
      await refresh();
      setNotice(`${result.removed_dates} Abwesenheitsdatum/-daten entfernt. Bitte neuen Plan berechnen.`);
    }catch(e){setError((e as Error).message);}finally{setWorking(false);}
  }

  async function changeAssignment(worker: Candidate, action: 'add' | 'remove') {
    if (!selectedShift || !workspace || working || workspace.plan_outdated || (action==='remove' && !plan)) return;
    const override = action==='add' && !worker.qualification_match;
    if (override && !window.confirm(`AUSNAHME OHNE QUALIFIKATION\n\n${worker.name} erfüllt die Anforderung „${selectedShift.skill}“ nicht.\n\nDiese Zuweisung erfolgt auf eigene Verantwortung. Verfügbarkeit, Ruhezeiten und Stundenlimits werden trotzdem geprüft.\n\nAusnahme bewusst zulassen?`)) return;
    setWorking(true); setNotice(''); setError('');
    try {
      const path = `/api/shifts/${selectedShift.id}/assignments`;
      if (action === 'add') {
        await api<Plan>(path, {method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({worker_id: worker.worker_id, expected_plan_id: plan?.id ?? null, override_qualification: override, confirmation: override?'QUALIFIKATION_BEWUSST_UMGEHEN':''})});
      } else if (plan) {
        await api<Plan>(`${path}/${worker.worker_id}?expected_plan_id=${plan.id}`, {method: 'DELETE'});
      }
      await refresh();
      setSelectedWorkerId(null);
      setNotice(`${worker.name} wurde ${action === 'add' ? 'der Schicht zugewiesen' : 'aus der Schicht entfernt'}. ${plan?'Die vorherige Planversion bleibt erhalten.':'Der erste manuelle Plan wurde erstellt.'}`);
    } catch (e) {
      const reason = (e as Error).message;
      await refresh();
      setError(reason);
    } finally { setWorking(false); }
  }

  function chooseShift(id:number){setSelectedShiftId(id);setSelectedWorkerId(null);setShowUnqualified(false);setSection('schedule');}
  function changePeriod(delta:number){if(viewMode==='week')setWeekOffset(o=>o+delta);else setMonthOffset(o=>o+delta);setOnlyOpen(false);}

  const matching=candidates?.shift_id===selectedShiftId ? candidates.candidates : [];
  const suitable=matching.filter(c=>c.state==='eligible');
  const allocated=matching.filter(c=>c.state==='assigned');
  const excluded=matching.filter(c=>c.state==='excluded');
  const highlighted=matching.find(c=>c.worker_id===selectedWorkerId) ?? null;

  return <div className="application">
    <aside className={`rail ${mobileNav?'rail--open':''}`}>
      <div className="brand"><span className="brand-glyph"><i/><i/></span><span>ShiftLogic</span></div>
      <div className="rail-division">WORKSPACE</div>
      <nav className="rail-nav" aria-label="Hauptnavigation">
        {navigation.map(item=><button type="button" key={item.key} className={`rail-link ${section===item.key?'rail-link--active':''}`}
          onClick={()=>{setSection(item.key);setMobileNav(false);}} aria-current={section===item.key?'page':undefined}>{item.icon}<span>{item.title}</span></button>)}
      </nav>
      <div className="rail-footer"><div className="venue"><MapPin size={16}/><span><b>{shifts[0]?.venue ?? 'Demo-Standort'}</b><small>{publicDemo ? 'Isolierte öffentliche Demo' : 'Lokale Entwicklungsumgebung'}</small></span></div><div className="rail-version"><span className="live-dot"/>DEMO · v1.0.0</div></div>
    </aside>
    {mobileNav&&<button className="mobile-shade" aria-label="Menü schließen" onClick={()=>setMobileNav(false)}/>}
    <div className="stage">
      <header className="app-header">
        <button className="menu-toggle icon-button" aria-label="Menü" onClick={()=>setMobileNav(v=>!v)}>{mobileNav?<X size={19}/>:<Menu size={19}/>}</button>
        <div className="app-header-brand">{pageTitles[section]}</div>
        <div className="header-tab">Operations Center <span className="tab-note">/ {shifts[0]?.event || 'Eventplanung'}</span></div>
        <div className="header-right"><span className="header-demo"><span className="live-dot"/>{publicDemo ? 'PUBLIC DEMO' : 'LOCAL DEMO'}</span><span className="header-avatar">SL</span></div>
      </header>
      <main className="viewport">
        {publicDemo&&<div className="sandbox-banner" role="note"><Info size={17}/><span><b>Öffentliche Sandbox</b> · Fiktive Daten, eigene Sitzung (30 Min.). Bitte keine personenbezogenen Echtdaten eingeben.</span><ExplainButton type="button" disabled={working} reason={"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist."} onClick={onReset}><RotateCcw size={15}/> Demo zurücksetzen</ExplainButton></div>}
        {error&&<div className="message message--error" role="alert"><AlertCircle size={16}/>{error}<button onClick={()=>void refresh()}>Erneut laden</button></div>}
        {notice&&<div className="message message--info" role="status"><Info size={16}/><span>{notice}</span><button aria-label="Hinweis schließen" onClick={()=>setNotice('')}><X size={16}/></button></div>}
        {workspace?.plan_outdated&&<div className="message message--warning"><AlertTriangle size={16}/><span>Planungsdaten wurden geändert. Der angezeigte Plan ist veraltet – bitte neu berechnen.</span></div>}
        {plan&&(plan.invalid_assignment_count>0||plan.overstaffed_positions>0||plan.orphaned_assignment_count>0)&&<div className="message message--warning"><AlertTriangle size={16}/><span>Plan enthält Regelkonflikte. Kennzahlen zählen nur rechnerisch gültige Positionen. <button type="button" onClick={()=>setSection('conflicts')}>Konflikte prüfen</button></span></div>}
        {loading&&!workspace?<div className="loading-pane"><RefreshCw size={20} className="spinning"/>Demo-Daten werden geladen …</div>:workspace?<>
          {section==='schedule'&&<>
            {!plan&&<div className="message message--info" role="note"><Info size={16}/><span>Beginnen Sie direkt mit einer manuellen Zuweisung im Matching oder berechnen Sie automatisch einen Einsatzplan. Mit der ersten Zuweisung wird Ihr Plan erstellt.</span></div>}
            <div className="toolbar">
              <div className="period-nav"><CalendarDays size={17}/><span>{viewMode==='week' ? `${longDate.format(currentWeek)} – ${longDate.format(offsetDays(currentWeek,6))}` : new Intl.DateTimeFormat('de-DE',{month:'long',year:'numeric'}).format(viewStart)}</span><button aria-label="Vorheriger Zeitraum" onClick={()=>changePeriod(-1)}><ChevronLeft size={17}/></button><button aria-label="Nächster Zeitraum" onClick={()=>changePeriod(1)}><ChevronRight size={17}/></button></div>
              <div className="mode-segment"><button className={viewMode==='week'?'is-active':''} onClick={()=>{setViewMode('week');setWeekOffset(0);}}>Woche</button><button className={viewMode==='month'?'is-active':''} onClick={()=>{setViewMode('month');setMonthOffset(0);}}>Monat</button></div>
              <div className="toolbar-gap"/>
              <label className="select-wrap"><CalendarDays size={15}/><select aria-label="Veranstaltung filtern" value={selectedEventFilter} onChange={e=>{setEventFilter(e.target.value);setWeekOffset(0);setMonthOffset(0);setOnlyOpen(false);}}><option value="all">Alle Veranstaltungen</option>{eventList.map(e=><option key={e.id} value={e.id}>{e.name}</option>)}</select><ChevronDown size={14}/></label>
              <label className="select-wrap"><Filter size={15}/><select aria-label="Qualifikation filtern" value={roleFilter} onChange={e=>setRoleFilter(e.target.value)}><option value="all">Alle Rollen</option>{availableRoles.map(r=><option key={r}>{r}</option>)}</select><ChevronDown size={14}/></label>
              <button className={`tool-button ${onlyOpen?'tool-button--active':''}`} onClick={()=>setOnlyOpen(v=>!v)}><SlidersHorizontal size={16}/>{onlyOpen?'Nur offene':'Alle Schichten'}</button>
              <button className="tool-button" onClick={()=>setSection('conflicts')}><ShieldAlert size={16}/>Risiken prüfen</button>
              <label className="select-wrap" title={working?"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist.":undefined}><select aria-label="Optimierungsstrategie" value={strategy} disabled={working} onChange={e=>setStrategy(e.target.value==='fairness'?'fairness':'stability')}><option value="stability">Planstabilität</option><option value="fairness">Faire Verteilung</option></select><ChevronDown size={14}/></label><ExplainButton className="action-button action-button--primary" disabled={working} reason={"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist."} onClick={()=>void optimize()}><Zap size={17}/>{working?'Wird berechnet …':plan?'Neu optimieren':'Plan berechnen'}</ExplainButton>
            </div>
            <div className="status-ribbon"><span className={`status-pill ${plan&&!workspace.plan_outdated&&!plan.invalid_assignment_count&&!plan.overstaffed_positions&&!plan.orphaned_assignment_count?'status-pill--green':''}`}>{plan?<>{workspace.plan_outdated||plan.invalid_assignment_count||plan.overstaffed_positions||plan.orphaned_assignment_count?<AlertTriangle size={16}/>:<CheckCircle2 size={16}/>} {pct(filled,needed).toLocaleString('de-DE')} % {workspace.plan_outdated?'gültig (veralteter Plan)':'gültig besetzt'}</>:<><Clock3 size={16}/>Noch kein Plan</>}</span><span><b>{openCount??'—'}</b> offene Schichten im Zeitraum</span><span><b>{gaps??'—'}</b> offene Positionen gesamt</span><span><b>{workers.length}</b> Mitarbeitende</span>{selectedEventFilter!=='all'&&<span>Nur gewählte Veranstaltung · Optimierung berechnet alle aktiven Events</span>}{plan?.status==='MANUAL'&&<span className="manual-status">Manuell angepasst · Version #{plan.id}</span>}{plan?.status==='SCENARIO'&&<span className="manual-status">Szenario übernommen · Version #{plan.id}</span>}{workspace.assignment_locks.length>0&&<button className="tool-button" onClick={()=>setSection('scenarios')}>{workspace.assignment_locks.length} fixiert</button>}{workspace.simulated_absences.length>0&&<><span className="sim-indicator"><AlertTriangle size={14}/> {workspace.simulated_absences.length} simuliert</span><ExplainButton className="tool-button sim-reset" disabled={working} reason={"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist."} onClick={()=>void resetSimulations()}><RotateCcw size={14}/>Ausfälle zurücksetzen</ExplainButton></>}<div className="status-spacer"/>{plan&&<ExplainButton className="quiet-icon" title={workspace.plan_outdated?"Bitte zuerst neu optimieren":"Plan als CSV exportieren"} aria-label="CSV exportieren" disabled={workspace.plan_outdated} reason={"Die Planungsdaten wurden geändert. Bitte optimieren Sie den Plan neu."} onClick={()=>saveCSV(workspace)}><Download size={16}/> CSV</ExplainButton>}</div>
            <div className="planning-layout">
              <section className="board left-board" aria-label="Offene Schichten"><div className="board-title"><h2>Offene Schichten</h2><span className="count-bubble">{openCount??'—'}</span></div>
                <div className="left-scroll">{!visibleShifts.length?<SmallEmpty>Keine Schichten im gewählten Zeitraum.</SmallEmpty>:openShifts.length===0&&plan?<div className="success-empty"><span className="empty-art" aria-hidden="true"><CalendarDays size={45} strokeWidth={1.5}/><CheckCircle2 size={23}/></span><strong>Alle Schichten vollständig besetzt.</strong><p>Für den gewählten Zeitraum sind keine offenen Positionen vorhanden.</p></div>:viewDays.map(day=>{
                  const list=openShifts.filter(s=>dayKey(s.start)===day);
                  if(!list.length)return null;
                  const missing=list.reduce((n,s)=>n+missingFor(s),0);
                  return <div className="open-day" key={day}><div className="open-day-head"><span>{tinyDate.format(toDate(day))}</span><Tag tone={plan?'amber':'neutral'}>{plan?`${missing} offen`:`${missing} Bedarf`}</Tag></div>{list.map(s=><button key={s.id} className={`open-item ${s.id===selectedShiftId?'open-item--active':''}`} onClick={()=>chooseShift(s.id)}><span className="open-item-time">{time(s.start)}–{time(s.end)}</span><span className="role-label">{s.skill}</span><b>{validFor(s)}/{s.required}</b><AlertTriangle size={13}/></button>)}</div>;
                })}</div>
                <div className="board-foot"><span className="live-dot"/> {plan?.status==='MANUAL'?'Status des manuellen Plans':plan?'Status des aktuellen Plans':'Personalbedarf der Demo-Schichten'}</div>
              </section>
              <div className="center-stack">
                <section className="board schedule-board"><div className="board-title board-title--wide"><h2><CalendarDays size={17} aria-hidden="true"/>Besetzungsübersicht</h2><div className="legend"><span><i className="legend-green"/>Voll besetzt</span><span><i className="legend-amber"/>Teilweise</span><span><i className="legend-red"/>Unbesetzt</span></div></div>
                  <div className="board-actions"><span>{visibleShifts.length} Schichten im Zeitraum</span><div className="mode-segment mode-segment--small"><button className={cardView?'is-active':''} aria-label="Kartenansicht" title="Kartenansicht" onClick={()=>setCardView(true)}><Grid2X2 size={14}/></button><button className={!cardView?'is-active':''} aria-label="Listenansicht" title="Listenansicht" onClick={()=>setCardView(false)}><List size={14}/></button></div></div>
                  <div className={`schedule-content ${cardView?'':'schedule-content--list'}`}>
                    {dayGroups.filter(g=>g.shifts.length>0).map(group=><div className="schedule-day" key={group.key}><div className="schedule-day-label"><strong>{weekday.format(toDate(group.key))}</strong><span>{shortDate.format(toDate(group.key))}</span></div><div className="schedule-cards">{group.shifts.map(s=>{
                      const assigned=assignedFor(s.id);
                      const risk=coverageMap.get(s.id);
                      const kind=!plan?'pending':risk?.overstaffed_count||risk?.invalid_count?'partial':validFor(s)===s.required?'filled':validFor(s)===0?'empty':'partial';
                      return <button className={`shift-tile shift-tile--${kind} ${selectedShiftId===s.id?'shift-tile--selected':''}`} key={s.id} onClick={()=>chooseShift(s.id)} aria-pressed={selectedShiftId===s.id}>
                        <div className="shift-tile-top"><span className="shift-role">{s.skill}</span><strong>{plan?`${validFor(s)}/${s.required}`:`0/${s.required}`}</strong></div>
                        <span className="shift-clock">{time(s.start)} – {time(s.end)}</span>{!!risk?.overstaffed_count&&<span className="role-label">{risk.overstaffed_count} überbesetzt</span>}{!!risk?.invalid_count&&<span className="role-label">{risk.invalid_count} ungültig</span>}
                        <div className="shift-bottom">{assigned.length?(
                          <div className="shift-assignees">{assigned.slice(0,3).map(wid=>{const worker=workerMap.get(wid);return <span key={wid} className="shift-person" title={worker?.name??'Unbekannt'}><Avatar name={worker?.name??'?'} size="sm"/><small>{shortWorkerName(worker?.name??'?')}</small></span>;})}{assigned.length>3&&<span className="shift-person shift-person--more"><span className="more-avatars">+{assigned.length-3}</span><small>weitere</small></span>}{missingFor(s)>0&&<span className="shift-person shift-person--empty"><span className="shift-add">+{missingFor(s)}</span><small>offen</small></span>}</div>
                        ):(<span className="no-assignment">{plan?'Noch unbesetzt':'Ungeplant'}</span>)}</div>
                      </button>;
                    })}</div></div>)}
                    {filteredShifts.length===0&&<SmallEmpty>Keine passenden Schichten. Filter oder Zeitraum anpassen.</SmallEmpty>}
                  </div>
                </section>
                <section className="board chart-board"><div className="board-title board-title--wide"><h2><BarChart3 size={17} aria-hidden="true"/>Auslastung & Abdeckung</h2><span className="muted-label">Alle Termine im Veranstaltungsfilter</span></div><div className="coverage-chart"><div className="chart-bars">{coverageByDate.map(d=><div className="chart-col" key={d.day}><span className="chart-value">{plan?`${d.filled}/${d.need}`:`–/${d.need}`}</span><div className="bar-track" style={{height:`${Math.max(20,d.need/maxBar*110)}px`}}><div className="bar-filled" style={{height:plan?`${pct(d.filled,d.need)}%`:'0%'}}/><div className="bar-empty" style={{height:plan?`${100-pct(d.filled,d.need)}%`:'100%'}}/></div><span className="chart-day">{weekday.format(toDate(d.day))}</span><span className="chart-date">{shortDate.format(toDate(d.day))}</span></div>)}</div><div className="coverage-summary"><div className="coverage-ring" style={{background:`conic-gradient(var(--plum) ${plan&&needed?pct(filled,needed):0}%, var(--chart-open) 0)`}}><div className="coverage-ring-inner"><strong>{plan&&needed?`${pct(filled,needed).toLocaleString('de-DE')} %`:'—'}</strong><small>Abdeckung</small></div></div><div className="chart-legend"><span><i className="legend-green"/>Besetzt</span><span><i className="legend-blue"/>Noch offen</span>{plan&&<span className="chart-total">Gesamt: {filled}/{needed}</span>}</div></div></div></section>
              </div>
              <section className="board match-board"><div className="board-title"><h2><Users size={17} aria-hidden="true"/>Matching</h2><span className="matching-kicker">Regelbasiert</span></div>
                {selectedShift?<><div className="match-context"><span className="match-context-label">AUSGEWÄHLTE SCHICHT</span><div className="match-context-title"><strong>{selectedShift.label}</strong><Tag tone="blue">{selectedShift.skill}</Tag></div><span><CalendarDays size={13}/>{tinyDate.format(toDate(selectedShift.start))} · {time(selectedShift.start)}–{time(selectedShift.end)}</span><span><MapPin size={13}/>{selectedShift.venue}</span><div className="match-progress"><span>Besetzung</span><b>{validFor(selectedShift)}/{selectedShift.required}</b></div><div className="progress-track"><span style={{width:`${pct(validFor(selectedShift),selectedShift.required)}%`}}/></div></div>
                  <div className="match-scroll">
                    {candidateError&&<div className="candidate-error">{candidateError}</div>}
                    {!candidates&&!candidateError&&<SmallEmpty>Verfügbarkeiten werden geprüft …</SmallEmpty>}
                    {allocated.length>0&&<div className="candidate-section"><div className="candidate-heading candidate-heading--blue"><Users size={15}/> Bereits eingeplant <span>{allocated.length}</span></div>{allocated.map(c=><div className="candidate-row" key={c.worker_id}><button type="button" className={`candidate ${selectedWorkerId===c.worker_id?'candidate--selected':''}`} onClick={()=>setSelectedWorkerId(c.worker_id)}><Avatar name={c.name}/><span className="candidate-main"><strong>{c.name}</strong><small>{c.reasons.length?c.reasons.join(' · '):'Aktuell in dieser Schicht'}</small></span></button><ExplainButton type="button" className="candidate-action candidate-action--remove" onClick={()=>void changeAssignment(c,'remove')} disabled={working||!!workspace.plan_outdated} reason={working?"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist.":"Die Planungsdaten wurden geändert. Bitte optimieren Sie den Plan neu."} aria-label={`${c.name} aus der Schicht entfernen`} title="Aus dieser Schicht entfernen">Entfernen</ExplainButton></div>)}</div>}
                    {suitable.length>0&&<div className="candidate-section"><div className="candidate-heading candidate-heading--green"><CheckCircle2 size={15}/> Gutes Match <span>{suitable.length}</span></div>{suitable.map((c,i)=><div className="candidate-row" key={c.worker_id}><button type="button" className={`candidate ${selectedWorkerId===c.worker_id?'candidate--selected':''}`} onClick={()=>setSelectedWorkerId(c.worker_id)}><span className="candidate-rank">{i+1}</span><Avatar name={c.name}/><span className="candidate-main"><strong>{c.name}</strong><small>{c.assigned_hours_other} / {c.max_hours} h in betroffener KW</small></span></button><ExplainButton type="button" className="candidate-action candidate-action--add" onClick={()=>void changeAssignment(c,'add')} disabled={working||!!workspace.plan_outdated||assignedFor(selectedShift.id).length>=selectedShift.required} reason={working?"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist.":workspace.plan_outdated?"Die Planungsdaten wurden geändert. Bitte optimieren Sie den Plan neu.":"Die Schicht ist vollständig besetzt. Entfernen Sie zuerst eine Zuweisung oder erhöhen Sie den Personalbedarf."} title={working?"Bitte laufende Aktion abwarten":workspace.plan_outdated?"Planungsdaten geändert: bitte neu optimieren":assignedFor(selectedShift.id).length>=selectedShift.required?"Schicht vollständig besetzt":!plan?"Ersten manuellen Plan erstellen und Person zuweisen":"Person zuweisen"} aria-label={`${c.name} dieser Schicht zuweisen`}>{assignedFor(selectedShift.id).length>=selectedShift.required?'Voll':'Zuweisen'}</ExplainButton></div>)}</div>}
                    {excluded.length>0&&<div className="candidate-section"><div className="candidate-heading candidate-heading--red"><AlertCircle size={15}/> Nicht einsetzbar <span>{excluded.length}</span></div>{excluded.map(c=><div className="candidate-row" key={c.worker_id}><button type="button" className={`candidate candidate--excluded ${selectedWorkerId===c.worker_id?'candidate--selected':''}`} onClick={()=>setSelectedWorkerId(c.worker_id)}><Avatar name={c.name}/><span className="candidate-main"><strong>{c.name}</strong><small>{c.reasons.join(' · ')}</small></span></button>{!c.qualification_match&&c.reasons.length===1&&c.reasons[0]==='Qualifikation fehlt'&&<ExplainButton type="button" className="candidate-action candidate-action--override" onClick={()=>void changeAssignment(c,'add')} disabled={working||!!workspace.plan_outdated||assignedFor(selectedShift.id).length>=selectedShift.required} reason={working?"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist.":workspace.plan_outdated?"Die Planungsdaten wurden geändert. Bitte optimieren Sie den Plan neu.":"Die Schicht ist vollständig besetzt. Entfernen Sie zuerst eine Zuweisung oder erhöhen Sie den Personalbedarf."} title="Manuelle Ausnahme mit Bestätigung">Ausnahme</ExplainButton>}</div>)}</div>}
                    <div className="candidate-qualification-filter"><Info size={14}/><span>Standardmäßig nur Personen mit Qualifikation <b>{selectedShift.skill}</b>.</span><button type="button" onClick={()=>setShowUnqualified(v=>!v)}>{showUnqualified?'Weitere Mitarbeitende ausblenden':`Weitere Mitarbeitende ohne Qualifikation anzeigen (${candidates?.hidden_unqualified_count??0})`}</button></div>
                    {highlighted&&<div className="match-details"><div className="match-details-heading"><strong>{highlighted.name}</strong><button onClick={()=>setSelectedWorkerId(null)} aria-label="Details schließen"><X size={15}/></button></div><div>Qualifikationen: {highlighted.skills.join(', ')}</div><div>Wochenlimit: {highlighted.max_hours} h</div>{highlighted.weekly_hours?.map(w=><div key={w.week_start}>Woche ab {formatIsoDay(w.week_start)}: {w.other_hours} h + {w.shift_hours} h</div>)}<div>{highlighted.reasons.length?highlighted.reasons.join(' · '):'Für diese Schicht liegen keine erkannten Ausschlussgründe vor.'}</div></div>}
                  </div>
                  <div className="match-actions"><ExplainButton className="action-button action-button--secondary" disabled={!plan||working} reason={working?"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist.":"Erstellen Sie zuerst einen manuellen oder automatischen Einsatzplan."} onClick={()=>void simulate()}><Play size={15}/>Ausfall simulieren</ExplainButton>{workspace.simulated_absences.length>0&&<ExplainButton className="action-button action-button--outline" disabled={working} reason={"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist."} onClick={()=>void resetSimulations()}><RotateCcw size={15}/>Ausfälle zurücksetzen ({workspace.simulated_absences.length})</ExplainButton>}<p>{!plan?"Manuell zuweisen oder automatisch starten.":"Stammdaten- und Abwesenheitsänderungen markieren den Plan als veraltet. Zum Aktualisieren neu optimieren."}</p></div>
                </>:<SmallEmpty>Wählen Sie eine Schicht in der Übersicht aus.</SmallEmpty>}
              </section>
            </div>
          </>}
          {section==='scenarios'&&<ScenarioCenter workers={workers} shifts={shifts} plan={plan} locks={workspace.assignment_locks} onChanged={refresh}/>}
          {section==='conflicts'&&<ConflictCenter workspaceRevision={workspace} busy={working} onRefresh={refresh} onNotice={setNotice} onError={setError} onOptimize={()=>void optimize()} onOpenShift={(id)=>{chooseShift(id);}}/>}
          {section==='vacation'&&<VacationPlanner workers={workers} shifts={shifts} planOutdated={workspace.plan_outdated} onChanged={refresh} onMessage={setNotice} onError={setError} onOpenConflicts={()=>setSection('conflicts')}/>}
          {section==='manage'&&<Management catalog={workspace.manage} onChanged={refresh} onNotice={setNotice} onError={setError}/>}
          {section==='overview'&&<section className="subpage"><div className="subpage-heading"><span className="eyebrow">OPERATIONS CENTER</span><h1>Planung im Überblick</h1><p>Aktueller Stand der Personal- und Einsatzplanung.</p></div><div className="kpi-grid"><Metric label="Planabdeckung" value={plan?`${pct(filled,needed).toLocaleString('de-DE')} %`:'—'} description={plan?`${filled} von ${needed} Positionen`:'Plan noch nicht berechnet'} icon={<Activity size={18}/>}/><Metric label="Schichten" value={shifts.length} description={`${new Set(shifts.map(s=>dayKey(s.start))).size} Einsatztage`} icon={<CalendarDays size={18}/>}/><Metric label="Offene Positionen" value={gaps??'—'} description="Bedarf nicht abgedeckt" icon={<AlertTriangle size={18}/>}/><Metric label="Team" value={workers.length} description="Demo-Personen" icon={<Users size={18}/>}/></div><div className="subpage-panels"><div className="board padded-board"><h2>Personalbedarf</h2><div className="large-chart">{coverageByDate.map(d=><div key={d.day} className="summary-day"><strong>{tinyDate.format(toDate(d.day))}</strong><div className="horizontal-track"><span style={{width:plan?`${pct(d.filled,d.need)}%`:'0%'}}/></div><span>{plan?`${d.filled} / ${d.need}`:`— / ${d.need}`}</span></div>)}</div></div><div className="board padded-board"><h2>Nächste Schritte</h2><p className="subpage-copy">Berechnen Sie einen Einsatzplan und prüfen Sie, welche Positionen mit Qualifikationen und Verfügbarkeiten besetzt werden können.</p><label className="select-wrap" title={working?"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist.":undefined}><select aria-label="Optimierungsstrategie" value={strategy} disabled={working} onChange={e=>setStrategy(e.target.value==='fairness'?'fairness':'stability')}><option value="stability">Planstabilität</option><option value="fairness">Faire Verteilung</option></select><ChevronDown size={14}/></label><ExplainButton className="action-button action-button--primary" disabled={working} reason={"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist."} onClick={()=>void optimize()}><Zap size={17}/>Plan {plan?'neu ':''}berechnen</ExplainButton><button className="text-link" onClick={()=>setSection('schedule')}>Zur Einsatzplanung <ArrowRight size={15}/></button></div></div></section>}
          {section==='team'&&<section className="subpage"><div className="subpage-heading"><span className="eyebrow">PERSONAL</span><h1>Mitarbeitende</h1><p>{workers.length} fiktive Personen mit Qualifikationen und Stundenkontingenten.</p></div><div className="board padded-board"><div className="table-controls"><h2>Teamübersicht</h2><button className="tool-button" onClick={()=>setSection('manage')}><ClipboardList size={15}/>Personal verwalten</button><label className="search-field"><Search size={16}/><input value={search} onChange={e=>setSearch(e.target.value)} placeholder="Person oder Qualifikation suchen" aria-label="Team durchsuchen"/></label></div><div className="table-scroll"><table className="data-table"><thead><tr><th>Mitarbeitende</th><th>Qualifikationen</th><th>Wochenkontingent</th><th>Aktuelle Abwesenheiten</th></tr></thead><tbody>{workers.filter(w=>`${w.name} ${w.skills.join(' ')}`.toLowerCase().includes(search.toLowerCase())).map(w=><tr key={w.id}><td><span className="worker-name"><Avatar name={w.name}/><strong>{w.name}</strong></span></td><td>{w.skills.map(s=><Tag key={s} tone="blue">{s}</Tag>)}</td><td>{w.max_hours} h</td><td>{w.unavailable_dates.length?w.unavailable_dates.map(formatIsoDay).join(', '):<Tag tone="green">Keine gemeldet</Tag>}</td></tr>)}</tbody></table></div></div></section>}
          {section==='skills'&&<section className="subpage"><div className="subpage-heading"><span className="eyebrow">TEAM / SKILL MATCH</span><h1>Qualifikationen</h1><p>Welche Personen erfüllen die Anforderungen der vorhandenen Schichten?</p></div><div className="board padded-board"><div className="table-controls"><h2>Qualifikationsmatrix</h2><button className="tool-button" onClick={()=>setSection('manage')}><ClipboardList size={15}/>Qualifikationen verwalten</button></div><div className="table-scroll"><table className="data-table matrix"><thead><tr><th>Mitarbeitende</th>{availableRoles.map(role=><th key={role}>{role}</th>)}</tr></thead><tbody>{workers.map(w=><tr key={w.id}><td><span className="worker-name"><Avatar name={w.name} size="sm"/><strong>{w.name}</strong></span></td>{availableRoles.map(role=><td key={role} className={w.skills.includes(role)?'matrix-yes':'matrix-no'}>{w.skills.includes(role)?<Check size={17}/>:<X size={16}/>}</td>)}</tr>)}</tbody></table></div></div></section>}
          {section==='availability'&&<section className="subpage"><div className="subpage-heading"><span className="eyebrow">TEAM / ABWESENHEITEN</span><h1>Verfügbarkeit</h1><p>Simulierte Ausfälle lassen sich zurücknehmen. Manuelle Abwesenheiten bleiben davon unberührt.</p></div>
            <div className="board padded-board"><div className="table-controls"><h2>Verfügbarkeiten nach Einsatztag</h2><ExplainButton className="tool-button danger-outline" type="button" disabled={working} reason={"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist."} onClick={()=>void clearAllAbsences()}><Trash2 size={15}/>Manuelle Abwesenheiten zurücksetzen</ExplainButton></div><div className="table-scroll"><table className="data-table availability-matrix"><thead><tr><th>Mitarbeitende</th>{coverageByDate.map(d=><th key={d.day}>{tinyDate.format(toDate(d.day))}</th>)}</tr></thead><tbody>{workers.map(w=><tr key={w.id}><td><span className="worker-name"><Avatar name={w.name} size="sm"/><strong>{w.name}</strong></span></td>{coverageByDate.map(d=>{const absent=w.unavailable_dates.includes(d.day);const sim=workspace.simulated_absences.some(x=>x.worker_id===w.id&&x.date===d.day);const leave=workspace.approved_leave_dates.some(x=>x.worker_id===w.id&&x.date===d.day);return <td key={d.day}><ExplainButton disabled={working||leave} reason={working?"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist.":"Diese Abwesenheit ist genehmigt. Ändern Sie diese im Bereich Urlaub."} className={`availability-toggle ${absent?'availability-toggle--absent':''} ${sim?'availability-toggle--simulated':''}`} title={leave?'Genehmigte Abwesenheit: im Bereich Urlaub ändern':sim?'Simulierten Ausfall rückgängig machen':undefined} onClick={()=>sim?void resetSimulations(w.id,d.day):void setAbsence(w,d.day,!absent)}>{leave?'Genehmigt ✓':sim?'Simuliert ↩':absent?'Abwesend':'Verfügbar'}</ExplainButton></td>;})}</tr>)}</tbody></table></div></div>
            <div className="board padded-board simulation-log"><div className="table-controls"><h2>Simulierte Ausfälle <span className="count-bubble">{workspace.simulated_absences.length}</span></h2><ExplainButton className="tool-button" disabled={working||workspace.simulated_absences.length===0} reason={working?"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist.":"Es gibt keine simulierten Ausfälle zum Zurücksetzen."} onClick={()=>void resetSimulations()}><RotateCcw size={15}/>Alle Simulationen zurücksetzen</ExplainButton></div>
              {workspace.simulated_absences.length ? <div className="simulation-rows">{workspace.simulated_absences.map(x=><div className="simulation-row" key={`${x.worker_id}-${x.date}`}><span className="worker-name"><Avatar name={x.name} size="sm"/><strong>{x.name}</strong></span><span>{shortDate.format(toDate(x.date))}</span><Tag tone="amber">Simulation</Tag><ExplainButton className="tool-button" disabled={working} reason={"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist."} onClick={()=>void resetSimulations(x.worker_id,x.date)}><RotateCcw size={14}/>Zurücksetzen</ExplainButton></div>)}</div>:<p className="subpage-copy">Keine aktiven Simulationen. Bereits vor diesem Update eingetragene Ausfälle können oben manuell entfernt werden.</p>}
              <p className="subpage-copy">„Manuelle Abwesenheiten zurücksetzen“ betrifft auch echte und vor v0.5 eingetragene Abwesenheiten. Genehmigte Urlaubsanträge bleiben erhalten. Eine besondere Bestätigung ist erforderlich.</p>
            </div></section>}
          {section==='analytics'&&<section className="subpage"><div className="subpage-heading"><span className="eyebrow">PLAN / KENNZAHLEN</span><h1>Auswertungen</h1><p>Planabdeckung und Änderungen zwischen Optimierungsläufen.</p></div><div className="kpi-grid"><Metric label="Planabdeckung" value={plan?`${pct(filled,needed).toLocaleString('de-DE')} %`:'—'} description="Nach aktuellen Regeln · gewählte Events" icon={<BarChart3 size={18}/>}/><Metric label="Besetzte Positionen" value={plan?filled:'—'} description={`von ${needed} benötigt`} icon={<CheckCircle2 size={18}/>}/><Metric label="Entfernte Zuordnungen" value={plan?plan.removed_from_previous:'—'} description="Gegenüber vorherigem Plan" icon={<RotateCcw size={18}/>}/><Metric label="Neue Zuordnungen" value={plan?plan.added_since_previous:'—'} description="Gegenüber vorherigem Plan" icon={<Users size={18}/>}/></div><div className="board padded-board"><h2>Abdeckung je Einsatztag</h2><div className="large-chart">{coverageByDate.map(d=><div key={d.day} className="summary-day"><strong>{tinyDate.format(toDate(d.day))}</strong><div className="horizontal-track"><span style={{width:plan?`${pct(d.filled,d.need)}%`:'0%'}}/></div><span>{plan?`${d.filled}/${d.need}`:`—/${d.need}`}</span></div>)}</div></div><div className="board padded-board plan-history"><h2>Letzte Planversionen</h2><div className="table-scroll"><table className="data-table"><thead><tr><th>Version</th><th>Zeitpunkt</th><th>Art</th><th>Zuordnungen*</th></tr></thead><tbody>{workspace.plan_history.map(item=><tr key={item.id}><td>#{item.id}</td><td>{new Date(item.created_at).toLocaleString('de-DE')}</td><td>{item.status==='MANUAL'?'Manuell':item.status}</td><td>{item.assignments}</td></tr>)}</tbody></table></div><p className="subpage-copy">*Bei endgültigem Löschen einer Person werden ihre Zuordnungen auch aus älteren Planversionen entfernt. Die Zählwerte sind dann rückwirkend bereinigt.</p></div></section>}
          {section==='rules'&&<section className="subpage"><div className="subpage-heading"><span className="eyebrow">CONSTRAINT ENGINE</span><h1>Regeln & Vorgaben</h1><p>Die verbindlichen Bedingungen unseres lokalen Demo-Optimierers.</p></div><div className="subpage-panels"><div className="board padded-board"><h2>Hard Constraints</h2>{[['Qualifikation','Passende Rolle erforderlich'],['Abwesenheiten','Gesperrte Tage dürfen nicht belegt werden'],['Überschneidung','Keine zeitgleich geplanten Schichten'],['Mindestruhezeit',`${workspace.rules.min_rest_hours} Stunden zwischen Schichten`],['Stundenlimit','Individuelles Kontingent je Kalenderwoche (Mo–So); Nachtschichten anteilig']].map(([label,desc])=><div className="rule-line" key={label}><ShieldCheck size={17}/><span><strong>{label}</strong><small>{desc}</small></span></div>)}</div><div className="board padded-board"><h2>Offene Positionen</h2>{plan?.shortfalls.length?plan.shortfalls.map(item=>{const s=shifts.find(s=>s.id===item.shift_id);return <div className="shortfall-line" key={item.shift_id}><AlertTriangle size={17}/><div><strong>{s?.label??'Schicht'} · {item.missing} offen</strong><p>{item.reason}</p></div></div>;}):<p className="subpage-copy">{plan?'Keine Unterbesetzung im aktuellen Plan.':'Noch keine Berechnung. Fehlende Positionen werden nach dem Optimieren ausgewiesen.'}</p>}<div className="rule-note"><Info size={16}/>Die Engpassgründe sind Hinweise, kein mathematischer Unmöglichkeitsbeweis. Arbeitszeitregeln sind nur beispielhaft konfiguriert. Beide Strategien maximieren zuerst die Besetzung; danach Planstabilität oder faire Verteilung.</div></div></div></section>}
        </>:null}
      </main>
    </div>
  </div>;
}

function Metric({label,value,description,icon}:{label:string;value:string|number;description:string;icon:ReactNode}){
  return <div className="metric"><div className="metric-label">{label}{icon}</div><strong>{value}</strong><small>{description}</small></div>;
}
