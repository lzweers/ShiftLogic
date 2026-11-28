import {useEffect, useId, useRef, useState} from 'react';
import type {ButtonHTMLAttributes, MouseEvent} from 'react';
import {createPortal} from 'react-dom';
import {Info} from 'lucide-react';
import './action-hints.css';

type Props = ButtonHTMLAttributes<HTMLButtonElement> & {reason?: string};

/** A blocked action remains discoverable by keyboard, pointer and touch, but never runs its handler or submits a form. */
export default function ExplainButton({disabled, reason, onClick, type, title, ...props}: Props) {
  const id = useId();
  const button = useRef<HTMLButtonElement>(null);
  const [position, setPosition] = useState<{left:number; top:number; above:boolean}|null>(null);
  const blocked = Boolean(disabled);
  const message = reason || 'Diese Aktion ist momentan nicht verfügbar.';
  function show() {
    if (!blocked || !button.current) return;
    const r = button.current.getBoundingClientRect();
    const width = Math.min(300, window.innerWidth - 24);
    const left = Math.max(12, Math.min(r.left + r.width/2 - width/2, window.innerWidth - width - 12));
    const above = r.bottom + 130 > window.innerHeight && r.top > 130;
    setPosition({left, top: above ? r.top - 8 : r.bottom + 8, above});
  }
  function hide() {setPosition(null);}
  useEffect(() => {
    if (!blocked || !position) return;
    const dismiss = () => setPosition(null);
    const outside = (event: PointerEvent) => {if (!button.current?.contains(event.target as Node)) dismiss();};
    const keyboard = (event: KeyboardEvent) => {if (event.key === 'Escape') dismiss();};
    window.addEventListener('scroll', dismiss, true);
    window.addEventListener('resize', dismiss);
    document.addEventListener('pointerdown', outside);
    document.addEventListener('keydown', keyboard);
    return () => {window.removeEventListener('scroll', dismiss, true);window.removeEventListener('resize', dismiss);document.removeEventListener('pointerdown', outside);document.removeEventListener('keydown', keyboard);};
  }, [blocked, position]);
  useEffect(() => {if (!blocked) setPosition(null);}, [blocked]);
  function click(event: MouseEvent<HTMLButtonElement>) {
    if (blocked) {event.preventDefault();event.stopPropagation();show();return;}
    onClick?.(event);
  }
  return <><button {...props} ref={button} type={blocked?'button':type} aria-disabled={blocked||undefined}
    aria-describedby={blocked?[props['aria-describedby'],id].filter(Boolean).join(' '):props['aria-describedby']}
    title={blocked?undefined:title} onClick={click} onPointerEnter={show} onPointerLeave={hide} onFocus={show} onBlur={hide}/>
    {blocked&&createPortal(<div id={id} role="tooltip" className={position?'action-hint-popup':'action-hint-sr'} style={position?{left:position.left,top:position.top,transform:position.above?'translateY(-100%)':undefined}:undefined}><Info size={17} aria-hidden="true"/><div><strong>Aktion derzeit nicht möglich</strong><span>{message}</span></div></div>,document.body)}</>;
}
