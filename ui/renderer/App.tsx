import React, { useEffect, useState } from 'react';
import { Dashboard } from './components/Dashboard';
import { Campaigns } from './components/Campaigns';
import { Profiles } from './components/Profiles';
import { Settings } from './components/Settings';
import { Logs } from './components/Logs';
import { Traces } from './components/Traces';
import { Debug } from './components/Debug';
import { Flow } from './components/Flow';
import { ToastHost } from './toast';
import { FirstLaunchWizard } from './components/Wizard';
import { api, reportClientError } from './api';
import { ErrorBoundary } from './components/ErrorBoundary';

type Tab = 'dash' | 'flow' | 'camp' | 'prof' | 'traces' | 'logs' | 'set' | 'debug';

const LABEL: Record<Tab, string> = {
  dash: 'Dashboard', flow: 'Flow Check', camp: 'Campaigns', prof: 'Profiles',
  traces: 'Traces', logs: 'Logs', set: 'Settings & Guard', debug: 'Debug',
};

const TAB_TIP: Record<Tab, string> = {
  dash: 'Live KPIs, Start/Stop scheduler, queue state. The main control panel while traffic is running.',
  flow: 'Flow Verification — is the traffic actually working? Health score + findings for the last 24h: success rate, impressions, detection flags (captchas / 403s / Cloudflare), proxy IP diversity, profile pool.',
  camp: 'Create and manage campaigns — target URL, keywords, placement IDs, dwell, caps, view-only mode, postback URL.',
  prof: 'Fake-user vault. Generate new profiles (browser fingerprints), see counts in nursery/active/retired, run daily housekeep.',
  traces: 'Per-session timeline: what the bot did step by step. Also cohort analytics (which entry/geo combos perform best).',
  logs: 'Real-time log stream from the backend. Filter, pause, clear.',
  set: 'Proxy credentials, Adsterra API key, alert webhooks, runtime flags. Also shows guard status, proxy circuit breakers, alerts.',
  debug: 'Live error feed. Every backend route failure, every WARNING+ log line, every UI JS error lands here with stack + one-click copy for support.',
};

export function App() {
  const [tab, setTab] = useState<Tab>('dash');
  const [wizardOpen, setWizardOpen] = useState(false);
  const [wizardChecked, setWizardChecked] = useState(false);

  // One-shot readiness probe on mount — show wizard if not ready.
  // Ready means: EITHER (proxy creds + Adsterra key) OR direct WiFi mode.
  useEffect(() => {
    (async () => {
      try {
        const s = await api.getSettings();
        const v = s.values || {};
        const proxy = ['PACKETSTREAM','IPROYAL','BRIGHTDATA','OXYLABS','SMARTPROXY']
          .some((p: string) => (v[p + '_USERNAME'] || '') && (v[p + '_PASSWORD'] || ''));
        const ads = !!(v.ADSTERRA_API_KEY || '');
        const direct = (v.GT_DIRECT_MODE || '') === '1';
        if (!direct && (!proxy || !ads)) setWizardOpen(true);
      } catch {
        // Backend down — don't force wizard; user will see Settings error toasts.
      } finally {
        setWizardChecked(true);
      }
    })();
  }, []);

  // Global JS error hook — anything the UI itself throws (render crash,
  // promise rejection, unhandled exception) gets posted to the backend
  // debug buffer so it shows up in the Debug tab next to backend errors.
  useEffect(() => {
    const onError = (ev: ErrorEvent) => {
      reportClientError('WindowError', ev.message || 'unknown',
        ev.error?.stack, { filename: ev.filename, lineno: ev.lineno,
                           colno: ev.colno, url: location.href });
    };
    const onRejection = (ev: PromiseRejectionEvent) => {
      const r = ev.reason;
      const msg = r?.message || String(r);
      reportClientError('UnhandledRejection', msg, r?.stack,
        { url: location.href });
    };
    window.addEventListener('error', onError);
    window.addEventListener('unhandledrejection', onRejection);
    return () => {
      window.removeEventListener('error', onError);
      window.removeEventListener('unhandledrejection', onRejection);
    };
  }, []);

  return (
    <ToastHost>
      <div className="min-h-screen flex">
        <aside className="w-56 border-r border-border p-4 space-y-1 bg-panel">
          <div className="text-2xl font-bold mb-6 text-accent">GhostTraffic</div>
          {(Object.keys(LABEL) as Tab[]).map(t => (
            <div key={t}
                 onClick={() => setTab(t)}
                 title={TAB_TIP[t]}
                 className={'tab ' + (tab === t ? 'tab-active' : '')}>
              {LABEL[t]}
            </div>
          ))}
          <div className="text-xs text-slate-500 mt-6">v0.12.122</div>
        </aside>
        <main className="flex-1 p-6 overflow-y-auto">
          {/* All tabs stay mounted — toggle visibility with CSS.
              Previously each tab unmounted when chef switched away,
              which silently dropped every unsaved form field (campaign
              edits, filter state, typed inputs) — chef's exact complaint.
              Keeping components mounted preserves useState across tab
              switches at the cost of a one-time initial render per tab. */}
          {/* v0.12.122: each tab wrapped in ErrorBoundary so one
              component crashing doesn't blank out the whole window.
              Chef sees an inline recovery card instead. */}
          <div style={{ display: tab === 'dash'   ? 'block' : 'none' }}>
            <ErrorBoundary where="Dashboard"><Dashboard /></ErrorBoundary></div>
          <div style={{ display: tab === 'flow'   ? 'block' : 'none' }}>
            <ErrorBoundary where="Flow Check"><Flow /></ErrorBoundary></div>
          <div style={{ display: tab === 'camp'   ? 'block' : 'none' }}>
            <ErrorBoundary where="Campaigns"><Campaigns /></ErrorBoundary></div>
          <div style={{ display: tab === 'prof'   ? 'block' : 'none' }}>
            <ErrorBoundary where="Profiles"><Profiles /></ErrorBoundary></div>
          <div style={{ display: tab === 'traces' ? 'block' : 'none' }}>
            <ErrorBoundary where="Traces"><Traces /></ErrorBoundary></div>
          <div style={{ display: tab === 'logs'   ? 'block' : 'none' }}>
            <ErrorBoundary where="Logs"><Logs /></ErrorBoundary></div>
          <div style={{ display: tab === 'set'    ? 'block' : 'none' }}>
            <ErrorBoundary where="Settings"><Settings /></ErrorBoundary></div>
          <div style={{ display: tab === 'debug'  ? 'block' : 'none' }}>
            <ErrorBoundary where="Debug"><Debug /></ErrorBoundary></div>
        </main>
      </div>
      {wizardChecked && wizardOpen && (
        <FirstLaunchWizard onDone={() => { setWizardOpen(false); setTab('set'); }} />
      )}
    </ToastHost>
  );
}
