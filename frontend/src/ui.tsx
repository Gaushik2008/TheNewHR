import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { statusTone } from './api';

export function Badge({ children, tone }: { children: React.ReactNode; tone?: string }) {
  return <span className={`badge ${tone || ''}`}>{children}</span>;
}

export function StatusBadge({ status }: { status?: string }) {
  const text = (status || 'unknown').replace(/_/g, ' ');
  return <Badge tone={statusTone(status)}>{text.charAt(0).toUpperCase() + text.slice(1)}</Badge>;
}

export function Card({ title, actions, children, className = '' }: { title?: React.ReactNode; actions?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && (
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-neutral-200 px-4 py-3">
          {title && <h2 className="text-[14px] font-semibold text-neutral-900">{title}</h2>}
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className="min-w-0 p-4">{children}</div>
    </section>
  );
}

export function Stat({ label, value, hint }: { label: string; value: React.ReactNode; hint?: string }) {
  return (
    <div className="card px-4 py-3">
      <div className="text-[11px] font-medium uppercase tracking-wide text-neutral-500">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums text-neutral-950">{value}</div>
      {hint && <div className="mt-0.5 text-[12px] text-neutral-500">{hint}</div>}
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <div className="rounded border border-dashed border-neutral-300 px-4 py-8 text-center">
      <div className="text-[13px] font-medium text-neutral-700">{title}</div>
      {children && <div className="mx-auto mt-1 max-w-md text-[12px] text-neutral-500">{children}</div>}
    </div>
  );
}

export function Loading() {
  return <div className="px-4 py-8 text-center text-[13px] text-neutral-500" role="status">Loading…</div>;
}

export function ErrorBox({ message }: { message?: string }) {
  if (!message) return null;
  return <div role="alert" className="rounded border border-red-200 bg-red-50 px-3 py-2 text-[13px] text-red-800">{message}</div>;
}

export function Notice({ children, tone = 'neutral' }: { children: React.ReactNode; tone?: 'neutral' | 'blue' | 'amber' }) {
  const tones: Record<string, string> = {
    neutral: 'border-neutral-200 bg-neutral-50 text-neutral-700',
    blue: 'border-blue-200 bg-blue-50 text-blue-900',
    amber: 'border-amber-200 bg-amber-50 text-amber-900',
  };
  return <div className={`rounded border px-3 py-2 text-[12.5px] ${tones[tone]}`}>{children}</div>;
}

export function Modal({ title, onClose, children, footer }: { title: string; onClose: () => void; children: React.ReactNode; footer?: React.ReactNode }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-neutral-950/40 p-4 sm:items-center" role="dialog" aria-modal="true" aria-label={title} onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="w-full max-w-lg rounded-md border border-neutral-200 bg-white shadow-lg">
        <header className="flex items-center justify-between border-b border-neutral-200 px-4 py-3">
          <h2 className="text-[14px] font-semibold">{title}</h2>
          <button className="btn" onClick={onClose} aria-label="Close dialog">Close</button>
        </header>
        <div className="max-h-[70vh] overflow-y-auto px-4 py-3">{children}</div>
        {footer && <footer className="flex justify-end gap-2 border-t border-neutral-200 px-4 py-3">{footer}</footer>}
      </div>
    </div>
  );
}

type Toast = { id: number; message: string; tone: 'ok' | 'error' };
const ToastCtx = createContext<(message: string, tone?: 'ok' | 'error') => void>(() => {});
export const useToast = () => useContext(ToastCtx);

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const push = useCallback((message: string, tone: 'ok' | 'error' = 'ok') => {
    const id = Date.now() + Math.random();
    setItems((list) => [...list, { id, message, tone }]);
    setTimeout(() => setItems((list) => list.filter((x) => x.id !== id)), 4500);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="fixed bottom-4 right-4 z-[60] flex w-[min(360px,90vw)] flex-col gap-2" aria-live="polite">
        {items.map((t) => (
          <div key={t.id} className={`rounded border px-3 py-2 text-[13px] shadow-sm ${t.tone === 'error' ? 'border-red-300 bg-red-50 text-red-900' : 'border-neutral-200 bg-white text-neutral-800'}`}>
            {t.message}
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

export function KeyValue({ rows }: { rows: [string, React.ReactNode][] }) {
  return (
    <dl className="grid grid-cols-1 gap-x-6 gap-y-2 sm:grid-cols-2">
      {rows.map(([k, v], i) => (
        <div key={i} className="min-w-0">
          <dt className="text-[11px] font-medium uppercase tracking-wide text-neutral-500">{k}</dt>
          <dd className="break-words text-[13px] text-neutral-900">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Field({ label, children, hint }: { label: string; children: React.ReactNode; hint?: string }) {
  return (
    <label className="block">
      <span className="label">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[11.5px] text-neutral-500">{hint}</span>}
    </label>
  );
}

export function Tabs({ tabs, active, onChange }: { tabs: { id: string; label: string }[]; active: string; onChange: (id: string) => void }) {
  return (
    <div role="tablist" className="flex flex-wrap gap-1 border-b border-neutral-200">
      {tabs.map((t) => (
        <button
          key={t.id}
          role="tab"
          aria-selected={active === t.id}
          className={`-mb-px border-b-2 px-3 py-2 text-[13px] font-medium ${active === t.id ? 'border-blue-700 text-blue-800' : 'border-transparent text-neutral-600 hover:text-neutral-900'}`}
          onClick={() => onChange(t.id)}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}
