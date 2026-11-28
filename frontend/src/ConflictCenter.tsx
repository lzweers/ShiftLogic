import ExplainButton from './ExplainButton';
import { useEffect, useMemo, useState } from 'react';
import { AlertCircle, AlertTriangle, ArrowRight, CalendarDays, Check, CheckCircle2, ChevronRight,
  Clock3, Info, RefreshCw, ShieldCheck, Shuffle, Zap } from 'lucide-react';
import './conflicts.css';

type Invalid = {worker_id:number; worker_name:string; reasons:string[]};
type Hint = {worker_id:number;worker_name:string;message:string};
type Direct = {type:'direct';worker_id:number;worker_name:string;other_hours:number;remaining_hours_after:number;can_apply:boolean;reason:string};
type Swap = {type:'swap';worker_id:number;worker_name:string;replacement_id:number;replacement_name:string;source_shift_id:number;source_shift_label:string;reason:string;can_apply:false};
type RiskShift = {shift_id:number;shift:string;event:string;venue:string;skill:string;start:string;end:string;
  required:number;assigned_count:number;valid_count:number;missing:number;overstaffed_count:number;invalid_assignments:Invalid[];
  pending_leave_notes:Hint[];direct_suggestions:Direct[];swap_suggestions:Swap[];
  reject_reasons:{reason:string;count:number}[];status:'critical'|'warning'|'covered';actionable:boolean};
type Report = {plan_id:number|null;plan_outdated:boolean;can_apply_direct:boolean;
  analysis_mode:string;summary:{total_shifts:number;affected_shifts:number;invalid_assignments:number;orphaned_assignments:number;overstaffed_positions:number;
    open_positions:number;required_positions:number;effective_assigned:number;effective_coverage_percent:number;pending_leave_warnings:number};
  shifts:RiskShift[];disclaimer:string};
type Props = {workspaceRevision:object;busy:boolean;
  onRefresh:()=>Promise<void>;onNotice:(value:string)=>void;onError:(value:string)=>void;
  onOptimize:()=>void;onOpenShift:(id:number)=>void};

const dateText = (value:string) => new Date(value).toLocaleDateString('de-DE',{weekday:'short',day:'2-digit',month:'2-digit',year:'numeric'});
const hourText = (value:string) => value.slice(11,16);
function badge(initials:string){return <span className="risk-avatar">{initials.split(/\s+/).slice(0,2).map(x=>x.charAt(0)).join('').toUpperCase()}</span>;}
async function fetchJSON<T>(path:string,init?:RequestInit):Promise<T>{
  let response:Response;
  try{response=await fetch(path,init);}catch{throw new Error('Backend nicht erreichbar.');}
  if(!response.ok){const body:{detail?:unknown}=await response.json().catch(()=>({}));throw new Error(typeof body.detail==='string'?body.detail:`API-Fehler ${response.status}`);}
  return response.json() as Promise<T>;
}

export default function ConflictCenter({workspaceRevision,busy,onRefresh,onNotice,onError,onOptimize,onOpenShift}:Props){
  const [report,setReport]=useState<Report|null>(null);
  const [loadError,setLoadError]=useState('');
  const [loading,setLoading]=useState(true);
  const [saving,setSaving]=useState(false);
  const [selectedId,setSelectedId]=useState<number|null>(null);
  const [filter,setFilter]=useState<'needs'|'all'|'leave'>('needs');
  const [event,setEvent]=useState('all');
  const [query,setQuery]=useState('');
  const [reload,setReload]=useState(0);

  useEffect(()=>{
    let alive=true;setLoading(true);
    void fetchJSON<Report>('/api/conflicts/analysis')
      .then(data=>{if(alive){setReport(data);setLoadError('');}})
      .catch(err=>{if(alive){setLoadError((err as Error).message);setReport(null);}})
      .finally(()=>{if(alive)setLoading(false);});
    return()=>{alive=false;};
  },[workspaceRevision,reload]);

  const events=useMemo(()=>[...new Set(report?.shifts.map(s=>s.event)??[])].sort(),[report]);
  const shown=useMemo(()=>(report?.shifts??[]).filter(s=>{
    if(event!=='all'&&s.event!==event)return false;
    if(filter==='needs'&&s.status==='covered'&&!s.pending_leave_notes.length)return false;
    if(filter==='leave'&&!s.invalid_assignments.some(i=>i.reasons.some(r=>/urlaub|abwesen/i.test(r)))&&!s.pending_leave_notes.length)return false;
    return `${s.shift} ${s.event} ${s.skill} ${s.venue}`.toLowerCase().includes(query.trim().toLowerCase());
  }),[report,event,filter,query]);
  const selected=shown.find(s=>s.shift_id===selectedId)??shown[0]??null;

  async function assign(s:RiskShift,c:Direct){
    if(!report?.plan_id||!report.can_apply_direct||busy||saving)return;
    setSaving(true);
    try{
      await fetchJSON(`/api/shifts/${s.shift_id}/assignments`,{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({worker_id:c.worker_id,expected_plan_id:report.plan_id})});
      onNotice(`${c.worker_name} wurde „${s.shift}“ zugewiesen. Neue Planversion gespeichert.`);
      await onRefresh();setReload(n=>n+1);
    }catch(err){onError((err as Error).message);await onRefresh();setReload(n=>n+1);}
    finally{setSaving(false);}
  }

  return <section className="risk-page">
    <div className="risk-heading"><div><div className="eyebrow">OPERATIONS / CONSTRAINT ANALYSIS</div>
      <h1>Konfliktanalyse & Vertretungen</h1>
      <p>Planungsrisiken erkennen, qualifizierte Alternativen prüfen und Besetzungen nachvollziehbar absichern.</p></div>
      <ExplainButton className="action-button action-button--primary" type="button" disabled={busy} reason={"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist."} onClick={onOptimize}><Zap size={16}/>Plan neu optimieren</ExplainButton>
    </div>
    {loadError&&<div className="risk-error" role="alert"><AlertCircle size={17}/>{loadError}<button type="button" onClick={()=>setReload(n=>n+1)}>Erneut laden</button></div>}
    {loading&&!report?<div className="loading-pane"><RefreshCw size={20} className="spinning"/>Konflikte werden geprüft …</div>:report&&<>
      <div className="risk-stats">
        <div><span>Betroffene Schichten</span><strong>{report.summary.affected_shifts}</strong><small>von {report.summary.total_shifts} aktiven Schichten</small></div>
        <div><span>Regelwidrige Zuordnungen</span><strong className={report.summary.invalid_assignments?'risk-text-red':''}>{report.summary.invalid_assignments}</strong><small>{report.summary.overstaffed_positions} überbesetzt · {report.summary.orphaned_assignments} inaktiv</small></div>
        <div><span>Rechnerisch offene Positionen</span><strong className={report.summary.open_positions?'risk-text-amber':''}>{report.summary.open_positions}</strong><small>nach Ausschluss ungültiger Zuordnungen</small></div>
        <div><span>Gültige Planabdeckung</span><strong>{report.plan_id?`${report.summary.effective_coverage_percent.toLocaleString('de-DE')} %`:'—'}</strong><small>{report.summary.effective_assigned}/{report.summary.required_positions} gültig besetzt</small></div>
      </div>
      <div className={`risk-plan-state ${report.plan_outdated?'risk-plan-state--warning':''}`}>
        {report.plan_outdated?<AlertTriangle size={17}/>:<Info size={17}/>}
        <span>{!report.plan_id?'Es liegt noch kein Plan vor. Bitte zuerst optimieren.':
          report.plan_outdated?'Planungsdaten haben sich geändert. Vorschläge sind eine unverbindliche Vorschau; für eine gültige Zuweisung zuerst neu optimieren.':
          (report.summary.invalid_assignments||report.summary.orphaned_assignments||report.summary.overstaffed_positions)?'Es bestehen Regelkonflikte. Vorschläge zeigen mögliche Bereinigungen; Änderungen zunächst über eine neue Optimierung absichern.':
          `Plan #${report.plan_id} ist aktuell. Direkte Vorschläge können als neue Planversion übernommen werden.`}</span>
      </div>
      <div className="risk-controls"><div className="risk-tabs" aria-label="Konfliktfilter">
        <button className={filter==='needs'?'active':''} onClick={()=>setFilter('needs')}>Handlungsbedarf</button>
        <button className={filter==='all'?'active':''} onClick={()=>setFilter('all')}>Alle Schichten</button>
        <button className={filter==='leave'?'active':''} onClick={()=>setFilter('leave')}>Urlaub & Abwesenheit</button></div>
        <label>Event<select aria-label="Veranstaltung filtern" value={event} onChange={e=>setEvent(e.target.value)}><option value="all">Alle Veranstaltungen</option>{events.map(e=><option key={e} value={e}>{e}</option>)}</select></label>
        <label>Suche<input aria-label="Schichten durchsuchen" placeholder="Rolle, Schicht, Ort …" value={query} onChange={e=>setQuery(e.target.value)}/></label>
        <button className="risk-refresh" type="button" onClick={()=>setReload(v=>v+1)} aria-label="Analyse aktualisieren" title="Analyse aktualisieren"><RefreshCw size={17}/></button>
      </div>
      <div className="risk-columns">
        <section className="board risk-list" aria-label="Analysierte Schichten"><div className="board-title"><h2>Schichten</h2><span className="count-bubble">{shown.length}</span></div>
          <div className="risk-shift-list">{shown.map(s=><button key={s.shift_id} type="button" className={`risk-shift risk-shift--${s.status} ${s.shift_id===selected?.shift_id?'risk-shift--active':''}`} onClick={()=>setSelectedId(s.shift_id)}>
            <span className="risk-shift-top"><strong>{s.shift}</strong><span>{s.valid_count}/{s.required} gültig</span></span>
            <span className="risk-shift-sub">{s.event} · {dateText(s.start)} · {hourText(s.start)}–{hourText(s.end)}</span>
            <span className="risk-chip-row">{s.overstaffed_count>0&&<em className="risk-chip risk-chip--red">{s.overstaffed_count} überbesetzt</em>}{s.invalid_assignments.length>0&&<em className="risk-chip risk-chip--red">{s.invalid_assignments.length} Konflikt(e)</em>}{s.missing>0&&<em className="risk-chip risk-chip--amber">{s.missing} offen</em>}{s.pending_leave_notes.length>0&&<em className="risk-chip risk-chip--blue">Urlaubsantrag</em>}{s.status==='covered'&&!s.pending_leave_notes.length&&<em className="risk-chip risk-chip--green">Abgedeckt</em>}</span>
            <ChevronRight size={16} className="risk-shift-chevron"/>
          </button>)}
          {!shown.length&&<p className="risk-empty">Keine Schichten im gewählten Filter. {filter==='needs'?'Bei einem vollständig besetzten und gültigen Plan ist das ein gutes Zeichen.':''}</p>}</div>
        </section>
        <div className="risk-detail">
          {selected?<>
            <section className="board risk-selected"><div className="board-title"><h2>Analyse der Schicht</h2><button className="risk-text-button" onClick={()=>onOpenShift(selected.shift_id)}>Im Einsatzplan öffnen <ArrowRight size={15}/></button></div>
              <div className="risk-selected-body"><div className="risk-detail-top"><div><small>ANFORDERUNG</small><h2>{selected.shift}</h2><p>{selected.event} · {selected.venue}<span className="risk-detail-separator">/</span>{selected.skill}</p></div><div className={`risk-ratio risk-ratio--${selected.status}`}><strong>{selected.valid_count}/{selected.required}</strong><small>gültig besetzt</small></div></div>
              <div className="risk-date"><CalendarDays size={15}/>{dateText(selected.start)} · {hourText(selected.start)}–{hourText(selected.end)}</div>
              <div className="risk-meter"><div style={{width:`${selected.required?Math.min(100,selected.valid_count/selected.required*100):0}%`}}/></div>
              {selected.overstaffed_count>0&&<div className="risk-violation"><AlertTriangle size={16}/><div><strong>Schicht überbesetzt</strong><span>{selected.assigned_count} gespeichert / {selected.required} benötigt. Bitte neu optimieren.</span></div></div>}{selected.invalid_assignments.map(item=><div className="risk-violation" key={item.worker_id}><AlertTriangle size={16}/><div><strong>{item.worker_name} – Zuordnung prüfen</strong><span>{item.reasons.join(' · ')}</span></div></div>)}
              {selected.pending_leave_notes.map(item=><div className="risk-pending" key={item.worker_id}><Info size={16}/><span>{item.worker_name}: Urlaub beantragt, aber noch nicht genehmigt.</span></div>)}
              {!selected.invalid_assignments.length&&!selected.missing&&!selected.overstaffed_count&&<div className="risk-valid"><CheckCircle2 size={17}/>Alle gespeicherten Zuordnungen bestehen die geprüften Regeln.</div>}
              </div></section>
            {selected.missing>0&&<section className="board risk-suggestions"><div className="board-title"><h2>Direkte Vertretungsvorschläge</h2><span className="count-bubble">{selected.direct_suggestions.length}</span></div>
              <div className="risk-candidates">{selected.direct_suggestions.map((c,i)=><div className="risk-candidate" key={c.worker_id}>
                <span className="risk-rank">{i+1}</span>{badge(c.worker_name)}<div className="risk-candidate-copy"><strong>{c.worker_name}</strong><small>{c.other_hours} h in betroffener KW · {c.remaining_hours_after} h Rest (knappste KW)</small></div>
                {c.can_apply&&<ExplainButton type="button" disabled={saving||busy} reason={"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist."} className="risk-assign" onClick={()=>void assign(selected,c)}><Check size={14}/>Zuweisen</ExplainButton>}
                {!c.can_apply&&<span className="risk-preview-label">Vorschau</span>}
              </div>)}
              {!selected.direct_suggestions.length&&<p className="risk-empty">Keine unmittelbar einsetzbare qualifizierte Person unter den aktuellen Regeln gefunden.</p>}
              </div><div className="risk-note"><ShieldCheck size={15}/>{report.can_apply_direct?'Eine Zuweisung wird serverseitig geprüft und als neue Planversion gespeichert.':'Die Vorschläge setzen die rechnerische Bereinigung ungültiger Zuordnungen voraus. Bitte zunächst neu optimieren.'}</div>
            </section>}
            {selected.swap_suggestions.length>0&&<section className="board risk-suggestions"><div className="board-title"><h2>Tausch-Alternativen</h2><span className="count-bubble">{selected.swap_suggestions.length}</span></div>
              <div className="risk-candidates">{selected.swap_suggestions.map(c=><div className="risk-swap" key={`${c.worker_id}-${c.source_shift_id}-${c.replacement_id}`}><Shuffle size={18}/><div><strong>{c.worker_name} → {selected.shift}</strong><p>{c.replacement_name} übernimmt dafür „{c.source_shift_label}“.</p><small>Nur hypothetisch geprüft; keine Änderung gespeichert.</small></div></div>)}</div>
            </section>}
            {selected.missing>0&&selected.reject_reasons.length>0&&<section className="board risk-suggestions"><div className="board-title"><h2>Häufige Ausschlussgründe</h2></div><div className="risk-reasons">{selected.reject_reasons.map(r=><div key={r.reason}><span>{r.reason}</span><strong>{r.count}</strong></div>)}</div></section>}
          </>:<div className="board"><p className="risk-empty">Links eine Schicht auswählen, um die Analyse zu öffnen.</p></div>}
        </div>
      </div>
      <p className="risk-disclaimer"><Clock3 size={15}/>{report.disclaimer} Genehmigte Abwesenheiten sind verbindlich; offene Urlaubsanträge werden nur als Hinweis dargestellt. Arbeitszeitgrenzen sind Demo-Regeln.</p>
    </>}
  </section>;
}
