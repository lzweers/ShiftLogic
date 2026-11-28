import ExplainButton from './ExplainButton';
import React, {useEffect, useState} from 'react';
import ReactDOM from 'react-dom/client';
import {CalendarDays, ShieldCheck, RefreshCw} from 'lucide-react';
import App from './App';
import './style.css';

type DemoStatus = {active: boolean; remaining_seconds: number; ttl_seconds: number};
async function request<T>(path: string, method = 'GET'): Promise<T> {
  const response = await fetch(path, {method, cache: 'no-store'});
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === 'string' ? body.detail : `API-Fehler (${response.status})`);
  }
  return response.json() as Promise<T>;
}

function Bootstrap() {
  const [mode, setMode] = useState<'loading'|'local'|'demo'|'error'>('loading');
  const [until, setUntil] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [generation, setGeneration] = useState(0);
  const accept = (session: DemoStatus) => setUntil(session.active ? Date.now() + session.remaining_seconds * 1000 : 0);
  async function boot() {
    setMode('loading'); setError('');
    try {
      const health = await request<{sandbox?: boolean}>('/api/health');
      if (!health.sandbox) { setMode('local'); return; }
      accept(await request<DemoStatus>('/api/demo/session'));
      setMode('demo');
    } catch (e) { setError((e as Error).message); setMode('error'); }
  }
  useEffect(() => { void boot(); }, []);
  useEffect(() => {
    if (!until) return;
    const timer = window.setTimeout(() => setUntil(0), Math.max(0, until - Date.now()));
    return () => window.clearTimeout(timer);
  }, [until]);
  async function start(reset = false) {
    if (reset && !window.confirm('Alle Änderungen in dieser Demo-Sitzung löschen und Beispieldaten neu laden?')) return;
    setBusy(true); setError('');
    try {
      accept(await request<DemoStatus>(reset ? '/api/demo/reset' : '/api/demo/session', 'POST'));
      setGeneration(x => x + 1);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  if (mode === 'local') return <App/>;
  if (mode === 'demo' && until) return <>{error&&<div className="sandbox-reset-error" role="alert">{error}<button onClick={()=>setError('')}>Schließen</button></div>}<App key={generation} publicDemo onReset={()=>{if(!busy)void start(true);}}/></>;
  return <div className="sandbox-gate"><section className="sandbox-welcome">
    <div className="sandbox-wordmark"><span className="brand-glyph"><i/><i/></span>ShiftLogic</div>
    <span className="sandbox-eyebrow">WORKFORCE PLANNING & OPTIMIZATION</span>
    <h1>{mode==='loading'?'Anwendung wird geladen …':mode==='error'?'Verbindung nicht verfügbar':'Einsatzplanung ausprobieren'}</h1>
    <p>Weisen Sie Personal direkt manuell zu oder berechnen Sie automatisch einen Einsatzplan. Simulieren Sie anschließend einen Personalausfall oder vergleichen Sie im Bereich Szenarien zwei Optimierungsstrategien.</p>
    <div className="sandbox-perks"><span><CalendarDays size={20}/>12 fiktive Mitarbeitende · 9 Schichten</span><span><ShieldCheck size={20}/>Eigene temporäre Sitzung · 30 Minuten</span></div>
    <p className="sandbox-note">Keine Anmeldung nötig. Änderungen werden nicht dauerhaft gespeichert. Bitte keine echten Personal- oder Kontaktdaten eingeben.</p>
    {error&&<p role="alert" className="sandbox-error">{error}</p>}
    <ExplainButton className="action-button action-button--primary" disabled={busy||mode==='loading'} reason={"Die Anwendung wird gerade vorbereitet. Bitte warten Sie einen Moment."} onClick={()=>mode==='error'?void boot():void start()}>{busy||mode==='loading'?<RefreshCw size={18} className="spinning"/>:<CalendarDays size={18}/>} {mode==='error'?'Erneut verbinden':busy||mode==='loading'?'Wird vorbereitet …':'Demo starten'}</ExplainButton>
  </section></div>;
}
ReactDOM.createRoot(document.getElementById('root')!).render(<React.StrictMode><Bootstrap/></React.StrictMode>);
