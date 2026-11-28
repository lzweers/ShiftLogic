import ExplainButton from './ExplainButton';
import { useState } from 'react';
import type { FormEvent } from 'react';
import { Archive, CheckCircle2, ClipboardList, Plus, RotateCcw, Save, ShieldCheck, Trash2, AlertTriangle, Info, X } from 'lucide-react';

export type ManagedWorker = { id:number; name:string; skills:string[]; max_hours:number; unavailable_dates:string[]; archived:boolean };
export type ManagedEvent = { id:number; name:string; venue:string; archived:boolean };
export type ManagedShift = { id:number; event_id:number; label:string; skill:string; start:string; end:string; required:number; archived:boolean; directly_archived:boolean };
export type ManagedSkill = { id:number; name:string; archived:boolean };
export type ManageCatalog = { workers:ManagedWorker[]; events:ManagedEvent[]; shifts:ManagedShift[]; skills:ManagedSkill[] };
type DeletionPreview = {worker_id:number;name:string;assignments:number;plan_versions:number;linked_shifts:number;simulated_absences:number;leave_requests:number;scenarios:number;warning:string};
type Area = 'workers'|'events'|'shifts'|'skills';
type Entry = ManagedWorker|ManagedEvent|ManagedShift|ManagedSkill;
type Fields = { name:string; venue:string; skills:string[]; max_hours:string; event_id:string; label:string; skill:string; start:string; end:string; required:string };
type Props = { catalog:ManageCatalog; onChanged:()=>Promise<void>; onNotice:(msg:string)=>void; onError:(msg:string)=>void };
const areas:{ id:Area; title:string; description:string }[] = [
  {id:'workers', title:'Mitarbeitende', description:'Personen und Arbeitszeitkontingente'},
  {id:'events', title:'Veranstaltungen', description:'Einsatzorte und Veranstaltungen'},
  {id:'shifts', title:'Schichten', description:'Personalbedarf und Einsatzzeiten'},
  {id:'skills', title:'Qualifikationen', description:'Rollen und erforderliche Kenntnisse'},
];
const emptyFields = ():Fields=>({name:'',venue:'',skills:[],max_hours:'18',event_id:'',label:'',skill:'',start:'',end:'',required:'1'});
const formatDate = (iso:string) => new Intl.DateTimeFormat('de-DE',{dateStyle:'short',timeStyle:'short'}).format(new Date(iso));

function initialFrom(area:Area, entry:Entry|null):Fields {
  const form=emptyFields();
  if(!entry) return form;
  if(area==='workers') { const w=entry as ManagedWorker; form.name=w.name; form.skills=[...w.skills]; form.max_hours=String(w.max_hours); }
  if(area==='events') { const e=entry as ManagedEvent; form.name=e.name; form.venue=e.venue; }
  if(area==='shifts') { const s=entry as ManagedShift; form.event_id=String(s.event_id); form.label=s.label; form.skill=s.skill; form.start=s.start.slice(0,16); form.end=s.end.slice(0,16); form.required=String(s.required); }
  if(area==='skills') form.name=(entry as ManagedSkill).name;
  return form;
}

async function request(path:string, method:string, body?:unknown) {
  let response:Response;
  try { response=await fetch(path,{method,headers:body ? {'Content-Type':'application/json'}:undefined,body:body ? JSON.stringify(body):undefined}); }
  catch {throw new Error('Backend nicht erreichbar. Bitte Docker Compose prüfen.');}
  if(!response.ok) { const data:{detail?:string|Array<{msg:string}>}=await response.json().catch(()=>({}));
    throw new Error(typeof data.detail==='string'?data.detail:Array.isArray(data.detail)?data.detail.map(x=>x.msg).join(' · '):`API-Fehler ${response.status}`); }
  return response.json();
}

export default function Management({catalog,onChanged,onNotice,onError}:Props) {
  const [area,setArea]=useState<Area>('workers');
  const [editing,setEditing]=useState<number|null>(null);
  const [fields,setFields]=useState<Fields>(emptyFields);
  const [busy,setBusy]=useState(false);
  const [includeArchived,setIncludeArchived]=useState(false);
  const [deletion,setDeletion]=useState<DeletionPreview|null>(null);
  const [deletionText,setDeletionText]=useState('');
  const chosenArea=areas.find(a=>a.id===area)!;
  const records=(catalog[area] as Entry[]).filter(item=>includeArchived||!item.archived);
  const skillOptions=catalog.skills.filter(s=>!s.archived||fields.skills.includes(s.name));
  const activeEvents=catalog.events.filter(e=>!e.archived);
  const activeSkills=catalog.skills.filter(s=>!s.archived);
  const editingRecord=(catalog[area] as Entry[]).find(item=>item.id===editing)??null;

  function selectArea(next:Area){setArea(next);setEditing(null);setFields(emptyFields());}
  function selectRecord(row:Entry){setEditing(row.id);setFields(initialFrom(area,row));}
  function update<K extends keyof Fields>(key:K,value:Fields[K]){setFields(form=>({...form,[key]:value}));}
  function reset(){setEditing(null);setFields(emptyFields());}

  async function save(e:FormEvent<HTMLFormElement>){
    e.preventDefault();if(busy||editingRecord?.archived||(area==='workers'&&fields.skills.length===0))return;
    let payload:unknown;
    if(area==='workers')payload={name:fields.name,skills:fields.skills,max_hours:Number(fields.max_hours)};
    else if(area==='events')payload={name:fields.name,venue:fields.venue};
    else if(area==='shifts')payload={event_id:Number(fields.event_id),label:fields.label,skill:fields.skill,start:fields.start,end:fields.end,required:Number(fields.required)};
    else payload={name:fields.name};
    setBusy(true);onError('');
    try {
      const isEdit=editing!==null;
      const saved:{id:number}=await request(`/api/manage/${area}${isEdit?`/${editing}`:''}`,isEdit?'PUT':'POST',payload);
      await onChanged();
      onNotice(`${chosenArea.title}: ${isEdit?'Änderungen gespeichert':'Datensatz angelegt'}. Der Einsatzplan muss neu berechnet werden.`);
      if(!isEdit)reset();else setEditing(saved.id);
    }catch(err){onError((err as Error).message);}finally{setBusy(false);}
  }
  async function toggleArchive(row:Entry){
    if(busy)return;
    const mode=row.archived?'restore':'archive';
    if(mode==='archive'&&!window.confirm('Datensatz archivieren? Er wird aus der aktiven Planung entfernt. Vorhandene Planversionen bleiben gespeichert.'))return;
    setBusy(true);onError('');
    try{
      await request(`/api/manage/${area}/${row.id}/${mode}`,'POST');
      await onChanged();
      onNotice(`${chosenArea.title}: ${mode==='archive'?'archiviert':'wiederhergestellt'}. Plan bitte neu berechnen.`);
      reset();
    }catch(err){onError((err as Error).message);}finally{setBusy(false);}
  }
  async function previewDelete(row:Entry) {
    if(busy || area!=='workers')return;
    setBusy(true);onError('');
    try{
      const preview:DeletionPreview=await request(`/api/manage/workers/${row.id}/deletion-preview`,'GET');
      setDeletion(preview);setDeletionText('');
    }catch(err){onError((err as Error).message);}finally{setBusy(false);}
  }
  async function confirmDelete() {
    if(!deletion||busy||deletionText!==deletion.name)return;
    setBusy(true);onError('');
    try{
      await request(`/api/manage/workers/${deletion.worker_id}`,'DELETE',{
        confirmation_name:deletionText,
        expected_assignments:deletion.assignments,
        expected_plan_versions:deletion.plan_versions,
        expected_leave_requests:deletion.leave_requests,
        expected_scenarios:deletion.scenarios,
      });
      setDeletion(null);setDeletionText('');reset();
      await onChanged();
      onNotice(`${deletion.name} wurde endgültig gelöscht. ${deletion.assignments} historische Zuordnungen entfernt. Plan bitte neu optimieren.`);
    }catch(err){setDeletion(null);setDeletionText('');onError((err as Error).message);}finally{setBusy(false);}
  }
  const summary=(row:Entry):string=>{
    if(area==='workers')return `${(row as ManagedWorker).skills.join(', ')} · ${(row as ManagedWorker).max_hours} h`;
    if(area==='events')return (row as ManagedEvent).venue;
    if(area==='shifts'){
      const s=row as ManagedShift;return `${formatDate(s.start)} · ${s.skill} · ${s.required} Person(en)`;
    }
    return 'Qualifikationskatalog';
  };
  const title=(row:Entry):string=>area==='shifts'?(row as ManagedShift).label:(row as ManagedWorker|ManagedEvent|ManagedSkill).name;
  function field<K extends keyof Fields>(key:K, label:string, type:'text'|'number'|'datetime-local'='text',attrs?:{min?:string;max?:string;step?:string}) {return (
    <label className="manage-field" key={key}><span>{label}</span><input type={type} value={fields[key] as string} min={attrs?.min} max={attrs?.max} step={attrs?.step} required onChange={e=>update(key,e.target.value as Fields[K])}/></label>
  );}

  return <section className="subpage manage-page">
    <div className="subpage-heading"><span className="eyebrow">STAMMDATEN / PLANUNG</span><h1>Verwaltung</h1><p>Mitarbeitende, Qualifikationen und Schichtbedarf selbst erfassen. Änderungen bleiben gespeichert.</p></div>
    <div className="manage-tabs" role="tablist" aria-label="Verwaltungsbereiche">
      {areas.map(a=><button role="tab" aria-selected={area===a.id} key={a.id} className={area===a.id?'is-selected':''} onClick={()=>selectArea(a.id)}>{a.title}<span>{catalog[a.id].filter(row=>!row.archived).length}</span></button>)}
    </div>
    <div className="manage-grid">
      <div className="board manage-list"><div className="board-title manage-list-heading"><h2>{chosenArea.title}</h2><button className="tool-button" onClick={reset}><Plus size={15}/>Neu</button></div>
        <div className="manage-list-toolbar"><span>{chosenArea.description}</span><label><input type="checkbox" checked={includeArchived} onChange={e=>setIncludeArchived(e.target.checked)}/> Archivierte zeigen</label></div>
        <div className="manage-records">{records.length?records.map(row=><div className={`manage-record ${editing===row.id?'manage-record--selected':''} ${row.archived?'manage-record--archived':''}`} key={row.id}>
          <button className="manage-record-content" onClick={()=>selectRecord(row)}><strong>{title(row)}</strong><small>{summary(row)}</small>{row.archived&&<em>Archiviert</em>}</button>
          <ExplainButton title={row.archived?'Wiederherstellen':'Archivieren'} aria-label={`${title(row)} ${row.archived?'wiederherstellen':'archivieren'}`} className="manage-archive" disabled={busy || (area==='shifts'&&row.archived&&!(row as ManagedShift).directly_archived)} reason={busy?"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist.":"Diese Schicht ist über ihre Veranstaltung archiviert. Stellen Sie zuerst die Veranstaltung wieder her."} onClick={()=>void toggleArchive(row)}>{row.archived?<RotateCcw size={15}/>:<Archive size={15}/>}</ExplainButton>
          {area==='workers'&&<ExplainButton type="button" className="manage-delete" title="Endgültig löschen" aria-label={`${title(row)} endgültig löschen`} disabled={busy} reason={"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist."} onClick={()=>void previewDelete(row)}><Trash2 size={15}/></ExplainButton>}
        </div>):<p className="manage-empty">Noch keine Einträge vorhanden. Rechts einen neuen Datensatz anlegen.</p>}</div>
      </div>
      <div className="board manage-editor"><div className="board-title"><h2>{editing===null?`Neue ${area==='workers'?'Person':area==='events'?'Veranstaltung':area==='shifts'?'Schicht':'Qualifikation'}`:`Bearbeiten · ${editing}`}</h2></div>
        <form className="manage-form" onSubmit={e=>void save(e)}>
          {editingRecord?.archived&&<p className="manage-hint manage-hint--warning">Dieser Datensatz ist archiviert. Vor der Bearbeitung bitte wiederherstellen.</p>}
          {(area==='workers'||area==='events'||area==='skills')&&field('name',area==='workers'?'Name der Person':area==='events'?'Veranstaltungsname':'Qualifikationsname')}
          {area==='workers'&&<>
            {field('max_hours','Stundenlimit je Kalenderwoche','number',{min:'0.5',max:'80',step:'0.5'})}
            <fieldset className="manage-skills"><legend>Qualifikationen · mindestens eine</legend>
              {skillOptions.map(s=><label key={s.id}><input type="checkbox" checked={fields.skills.includes(s.name)} onChange={e=>update('skills',e.target.checked?[...fields.skills,s.name]:fields.skills.filter(x=>x!==s.name))}/>{s.name}</label>)}
              {!skillOptions.length&&<p>Bitte zuerst unter „Qualifikationen“ eine Rolle anlegen.</p>}
            </fieldset>
          </>}
          {area==='events'&&field('venue','Veranstaltungsort')}
          {area==='shifts'&&<>
            <label className="manage-field"><span>Veranstaltung</span><select required value={fields.event_id} onChange={e=>update('event_id',e.target.value)}><option value="">Bitte auswählen</option>{activeEvents.map(e=><option value={e.id} key={e.id}>{e.name} · {e.venue}</option>)}</select></label>
            {field('label','Schichtbezeichnung')}
            <label className="manage-field"><span>Benötigte Qualifikation</span><select required value={fields.skill} onChange={e=>update('skill',e.target.value)}><option value="">Bitte auswählen</option>{activeSkills.map(s=><option key={s.id} value={s.name}>{s.name}</option>)}</select></label>
            <div className="manage-form-row">{field('start','Beginn','datetime-local')}{field('end','Ende','datetime-local')}</div>
            {field('required','Benötigte Personen','number',{min:'1',max:'50',step:'1'})}
          </>}
          <div className="manage-actions"><ExplainButton className="action-button action-button--primary" type="submit" disabled={busy||!!editingRecord?.archived||(area==='workers'&&fields.skills.length===0)} reason={busy?"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist.":editingRecord?.archived?"Stellen Sie den archivierten Datensatz zuerst wieder her.":"Wählen Sie mindestens eine Qualifikation aus."}><Save size={16}/>{busy?'Wird gespeichert …':'Speichern'}</ExplainButton><button className="tool-button" type="button" onClick={reset}><X size={15}/>Abbrechen</button></div>
          <div className="manage-hint"><CheckCircle2 size={16}/> Änderungen markieren bestehende Pläne als veraltet. Sie werden nicht automatisch umgeschrieben.</div>
        </form>
      </div>
    </div>
    <div className="manage-footnote"><ClipboardList size={17}/> Archivieren ist rückgängig zu machen. Endgültiges Löschen entfernt Personen auch aus alten Planversionen. <ShieldCheck size={16}/> Demo ohne Login – nicht öffentlich bereitstellen.</div>
    {deletion&&<div className="destructive-overlay" role="presentation" onClick={()=>!busy&&setDeletion(null)}>
      <div className="destructive-dialog" role="dialog" aria-modal="true" aria-labelledby="delete-title" onClick={e=>e.stopPropagation()}>
        <div className="destructive-title"><AlertTriangle size={22}/><h2 id="delete-title">Person endgültig löschen?</h2><ExplainButton type="button" disabled={busy} reason={"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist."} onClick={()=>setDeletion(null)} aria-label="Abbrechen"><X size={18}/></ExplainButton></div>
        <p><strong>{deletion.name}</strong> wird unwiderruflich aus ShiftLogic entfernt.</p>
        <div className="destructive-stats"><div><strong>{deletion.assignments}</strong><span>Zuordnungen über alle Versionen</span></div><div><strong>{deletion.plan_versions}</strong><span>betroffene Planversionen</span></div><div><strong>{deletion.linked_shifts}</strong><span>betroffene Schichten</span></div></div>
        <p className="destructive-warning"><Info size={17}/><span>Zusätzlich werden {deletion.leave_requests} Urlaubs-/Abwesenheitsanträge dieser Person entfernt. Auch historische Zuordnungen und Fixierungen dieser Person sowie alle {deletion.scenarios} gespeicherten Szenarien werden gelöscht. Die Schichten und Veranstaltungen bleiben bestehen und können erneut besetzt werden. <b>Es gibt keine Rückgängig-Funktion.</b></span></p>
        <label className="manage-field"><span>Zum Bestätigen bitte exakt <strong>{deletion.name}</strong> eingeben:</span><input autoFocus autoComplete="off" value={deletionText} onChange={e=>setDeletionText(e.target.value)} placeholder={deletion.name}/></label>
        <div className="manage-actions"><ExplainButton type="button" className="tool-button" disabled={busy} reason={"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist."} onClick={()=>setDeletion(null)}>Abbrechen</ExplainButton><ExplainButton type="button" className="action-button destructive-submit" disabled={busy||deletionText!==deletion.name} reason={busy?"Bitte warten Sie, bis die laufende Aktion abgeschlossen ist.":"Geben Sie zur Bestätigung den Namen der Person exakt ein."} onClick={()=>void confirmDelete()}><Trash2 size={16}/>{busy?'Wird gelöscht …':'Endgültig löschen'}</ExplainButton></div>
      </div>
    </div>}
  </section>;
}
