import React, { useEffect, useState } from 'react';
import { api } from '../api';
import { useToast, runAction } from '../toast';

const TIP = {
  start: 'Start the scheduler. Workers pick pending jobs from the queue and run real browser sessions. Set concurrency on the right first (3-5 on 8GB RAM, up to 10 on 16GB).',
  stop: 'Stop the scheduler. In-flight sessions finish cleanly; pending jobs stay queued for the next Start.',
  concurrency: 'How many browser sessions run in parallel. 8GB RAM = 3-5. 16GB = up to 10. Higher = faster traffic but more RAM pressure; too high = Chromium crashes.',
  headless: 'Show Chromium windows while sessions run. CHECK = hidden (RAM-friendly, production). UNCHECK = every session opens a visible browser (demo / debugging).',
  sessions: 'Sessions finished in the last 24 hours across every campaign.',
  impressions: 'Ad impressions counted (each session lands on 1-3 ad slots).',
  smartlink_clicks: 'Number of smartlink clicks counted. Zero when every campaign is view-only mode.',
  revenue: 'Rough Adsterra earnings estimate. Live postback data from Adsterra replaces this once the postback URL is pasted into the offer.',
  queue_pending: 'Jobs enqueued (via Plan day) and waiting to be processed.',
  queue_inflight: 'Jobs currently being processed by a worker.',
  queue_ok: 'Jobs that completed cleanly.',
  queue_err: 'Jobs that failed. Check Logs tab for the reason.',
};

function formatAge(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return '—';
  if (seconds < 60)       return `${seconds}s ago`;
  if (seconds < 3600)     return `${Math.round(seconds / 60)}m ago`;
  if (seconds < 86400)    return `${Math.round(seconds / 3600)}h ago`;
  return `${Math.round(seconds / 86400)}d ago`;
}

export function Dashboard() {
  const { push } = useToast();
  const [stats, setStats] = useState<any>({ sessions: 0, impressions: 0,
    smartlink_clicks: 0, revenue_estimate: 0 });
  const [sched, setSched] = useState<any>({ running: false, queue: {} });
  const [concurrency, setConcurrency] = useState(3);
  const [headless, setHeadless] = useState(true);
  const [readiness, setReadiness] = useState<any>(null);
  // v0.12.54: observability trio — proxy GB budget, stealth coverage,
  // live worker trace. These existed as /endpoints already; this surfaces
  // them in the Dashboard so chef doesn't have to open a browser to
  // check them.
  const [proxy, setProxy] = useState<any>(null);
  const [stealth, setStealth] = useState<any>(null);
  const [live, setLive] = useState<any>(null);
  const [roi, setRoi] = useState<any>(null);
  const [adsSync, setAdsSync] = useState<any>(null);
  const [power, setPower] = useState<any>(null);
  // Busy flag: disables Start/Stop and swaps label for visible feedback
  // during the 1-5s preflight+init / shutdown windows. Perception fix —
  // the underlying timing is intentional (preflight protects, shutdown
  // drains Chromium cleanly), but chef shouldn't see a 'dead' button.
  const [schedBusy, setSchedBusy] = useState<'starting' | 'stopping' | 'run_once' | null>(null);

  async function refresh() {
    const s = await runAction(push, 'Load stats',
                               () => api.statsToday(), { silent: true });
    const q = await runAction(push, 'Load scheduler status',
                               () => api.schedStatus(), { silent: true });
    if (s) setStats(s);
    if (q) setSched(q);
    try {
      const r = await api.readiness();
      setReadiness(r);
    } catch {}
    // Observability trio — each wrapped in its own try/catch so one
    // failing endpoint doesn't take out the rest of the refresh.
    try { setProxy(await api.proxyUsage()); } catch {}
    try { setStealth(await api.stealthStatus()); } catch {}
    try { setLive(await api.sessionsLive()); } catch {}
    try { setRoi(await api.proxyRoi()); } catch {}
    try { setAdsSync(await api.adsterraSync()); } catch {}
    try { setPower(await api.powerStats()); } catch {}
  }

  useEffect(() => {
    refresh();
    (async () => {
      try {
        const sm = await api.getSettings();
        setHeadless((sm.values?.GT_HEADLESS || '1') !== '0');
      } catch {}
    })();
    const t = setInterval(refresh, 5000);
    return () => clearInterval(t);
  }, []);

  async function toggleHeadless(next: boolean) {
    setHeadless(next);
    await runAction(push, next ? 'Hide browser windows' : 'Show browser windows',
      () => api.saveSettings({ GT_HEADLESS: next ? '1' : '0' }));
  }

  return (
    <div className="space-y-6">
      {readiness && readiness.issues?.length > 0 && (
        <div className="space-y-2">
          {readiness.issues.map((it: any) => (
            <div key={it.key}
                 className={`panel border-l-4 ${
                   it.level === 'error'
                     ? 'border-red-500 bg-red-950/40'
                     : 'border-amber-500 bg-amber-950/30'
                 }`}>
              <div className="flex items-start gap-2">
                <span className="text-lg leading-6">
                  {it.level === 'error' ? '🛑' : '⚠️'}
                </span>
                <div>
                  <div className="font-semibold">{it.message}</div>
                  <div className="text-sm text-slate-400 mt-1">
                    {it.fix}
                  </div>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">
          Dashboard
          <span className="text-xs text-slate-500 ml-3">hover any control for help</span>
        </h1>
        <div className="flex gap-2 items-center">
          <button className="btn-ghost"
            title="One-click setup: writes recommended Settings, generates the profile pool, creates a Starter campaign. Idempotent — safe to click more than once."
            onClick={async () => {
              const r = await runAction(push, 'Apply recommended preset',
                                         () => api.presetApply());
              if (r) {
                const p = r as any;
                push(`Preset: settings=${p.settings_written} profiles=+${p.profiles_generated} starter=${p.campaign_created}`);
                if (Array.isArray(p.missing_creds) && p.missing_creds.length) {
                  push(`Still need: ${p.missing_creds.join(', ')}`);
                }
                refresh();
              }
            }}>
            Apply Preset
          </button>
          {!sched.running ? (
            <button className="btn" title={TIP.start} disabled={!!schedBusy}
              onClick={async () => {
                setSchedBusy('starting');
                try {
                  const pf = await runAction(push, 'Preflight',
                                              () => api.schedPreflight(),
                                              { silent: true });
                  if (pf && Array.isArray(pf.blockers) && pf.blockers.length) {
                    for (const b of pf.blockers) push('err', b);
                    return;
                  }
                  if (pf && Array.isArray(pf.warnings)) {
                    for (const w of pf.warnings) push('info', w);
                  }
                  push('info', headless
                    ? 'Starting scheduler — first Chromium window opens '
                      + 'hidden within 5-10s. Watch the Queue counters.'
                    : 'Starting scheduler — first Chromium window should '
                      + 'open on screen within 5-10s.');
                  const r = await runAction(push,
                      `Start scheduler (concurrency=${concurrency})`,
                      () => api.schedStart(concurrency, headless));
                  if (r) refresh();
                } finally {
                  setSchedBusy(null);
                }
              }}>
              {schedBusy === 'starting' ? 'Starting…' : 'Start'}
            </button>
          ) : (
            <button className="btn-ghost" title={TIP.stop} disabled={!!schedBusy}
              onClick={async () => {
                setSchedBusy('stopping');
                try {
                  push('info', 'Stopping — waiting for in-flight '
                              + 'sessions to close Chromium cleanly '
                              + '(2-5s so no orphan browsers remain).');
                  const r = await runAction(push, 'Stop scheduler',
                                             () => api.schedStop());
                  if (r) refresh();
                } finally {
                  setSchedBusy(null);
                }
              }}>
              {schedBusy === 'stopping' ? 'Stopping…' : 'Stop'}
            </button>
          )}
          <button
            className="btn btn-secondary text-sm"
            title="v0.12.165 — Fire ONE session immediately. For Sentinel/Adsterra verification. Click 5-10 times in a row for back-to-back test sessions."
            disabled={schedBusy !== null}
            onClick={async () => {
              setSchedBusy('run_once');
              try {
                const r = await runAction(push, 'Run 1 test session',
                                           () => api.schedRunOnce());
                if (r?.status === 'queued') {
                  push('info', `Test session queued: job ${r.job_id?.slice(0, 8)} `
                    + `(${r.country}/${r.device})${r.pool_auto_started ? ' — pool auto-started' : ''}`);
                } else if (r?.status === 'no_campaign') {
                  push('error', 'No active campaign — create one first');
                }
              } finally {
                setSchedBusy(null);
              }
            }}>
            {schedBusy === 'run_once' ? 'Queuing…' : 'Run 1 Test Now'}
          </button>
          <label className="flex items-center gap-1 text-xs text-slate-400"
            title={TIP.headless}>
            <input type="checkbox" checked={headless}
              onChange={e => toggleHeadless(e.target.checked)} />
            headless
          </label>
          <label className="flex items-center gap-1" title={TIP.concurrency}>
            <span className="text-xs text-slate-400">concurrency</span>
            <input type="number" min={1} max={20}
              value={concurrency}
              onChange={e => setConcurrency(+e.target.value)}
              className="input w-20" />
          </label>
        </div>
      </div>

      <div className="grid grid-cols-4 gap-4">
        <KPI label="Sessions (24h)" value={stats.sessions} tip={TIP.sessions} />
        <KPI label="Impressions" value={stats.impressions} tip={TIP.impressions} />
        <KPI label="Smartlink clicks" value={stats.smartlink_clicks} tip={TIP.smartlink_clicks} />
        <KPI label="Revenue est."
          value={'$' + (stats.revenue_estimate || 0).toFixed(2)}
          tip={TIP.revenue} />
      </div>

      <div className="panel">
        <div className="text-sm text-slate-400 mb-2">Queue</div>
        <div className="flex gap-6">
          <div title={TIP.queue_pending}>pending: <b>{sched.queue?.pending ?? 0}</b></div>
          <div title={TIP.queue_inflight}>inflight: <b>{sched.queue?.inflight ?? 0}</b></div>
          <div title={TIP.queue_ok}>ok: <b className="text-accent">{sched.queue?.ok ?? 0}</b></div>
          <div title={TIP.queue_err}>err: <b className="text-danger">{sched.queue?.err ?? 0}</b></div>
        </div>
      </div>

      <div className="grid grid-cols-3 gap-4">
        <div className="panel">
          <div className="text-sm text-slate-400 mb-1">Proxy GB this month</div>
          {proxy ? (
            <>
              <div className="text-2xl font-bold">
                {(proxy.used_gb ?? 0).toFixed(2)} /{' '}
                {(proxy.budget_gb ?? 10).toFixed(0)} GB
              </div>
              <div className={
                (proxy.usage_pct ?? 0) >= 90 ? 'text-danger text-xs mt-1' :
                (proxy.usage_pct ?? 0) >= 80 ? 'text-warning text-xs mt-1' :
                'text-slate-500 text-xs mt-1'
              }>
                {(proxy.usage_pct ?? 0).toFixed(1)}% used ·{' '}
                projected: {(proxy.projected_month_end_gb ?? 0).toFixed(1)} GB
              </div>
            </>
          ) : <div className="text-slate-500">—</div>}
        </div>

        <div className="panel">
          <div className="text-sm text-slate-400 mb-1">Stealth coverage</div>
          {stealth ? (
            <>
              <div className="text-2xl font-bold">
                {stealth.required_active ?? 0} / {stealth.required_total ?? 0}
                {' '}<span className="text-base text-slate-500">
                ({(stealth.coverage_pct ?? 0).toFixed(0)}%)
                </span>
              </div>
              <div className={
                (stealth.coverage_pct ?? 0) >= 100 ? 'text-accent text-xs mt-1' :
                'text-warning text-xs mt-1'
              }>
                {stealth.verdict || '—'}
              </div>
            </>
          ) : <div className="text-slate-500">—</div>}
        </div>

        <div className="panel">
          <div className="text-sm text-slate-400 mb-1">Live sessions</div>
          <div className="text-2xl font-bold">{live?.count ?? 0}</div>
          <div className="text-xs text-slate-500 mt-1 space-y-0.5">
            {(live?.items ?? []).slice(0, 3).map((it: any) => (
              <div key={it.worker_id}>
                {it.worker_id}: {it.current_step}
                {' '}<span className="text-slate-600">
                ({it.elapsed_s?.toFixed?.(0) ?? 0}s)
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="panel">
        <div className="text-sm text-slate-400 mb-1">Adsterra sync</div>
        {adsSync ? (
          adsSync.last_ok_at ? (
            <div>
              <div className="text-2xl font-bold">
                {formatAge(adsSync.last_ok_age_s)}{' '}
                <span className={
                  adsSync.consecutive_fails > 0
                    ? 'text-warning text-sm'
                    : 'text-accent text-sm'
                }>
                  {adsSync.consecutive_fails > 0 ? '⚠ FAILING' : '✓'}
                </span>
              </div>
              <div className="text-xs text-slate-500 mt-1">
                last success: {adsSync.last_ok_items} rows · fails since: {adsSync.consecutive_fails}
                {adsSync.last_fail_reason && adsSync.consecutive_fails > 0 && (
                  <div className="text-danger mt-0.5 truncate">
                    {adsSync.last_fail_reason}
                  </div>
                )}
              </div>
            </div>
          ) : (
            <div className="text-slate-500">
              no sync yet · {adsSync.last_fail_reason
                ? <span className="text-danger">last error: {adsSync.last_fail_reason}</span>
                : 'add Adsterra API key in Settings'}
            </div>
          )
        ) : <div className="text-slate-500">—</div>}
      </div>

      <div className="panel">
        <div className="text-sm text-slate-400 mb-1">
          Click-through rate (CTR)
          <span className="ml-2 text-xs text-slate-500">
            last {power?.ctr_governor?.window_size ?? '0'} sessions
          </span>
        </div>
        {power?.ctr_governor ? (
          <div>
            <div className="text-2xl font-bold">
              {((power.ctr_governor.ctr_observed ?? 0) * 100).toFixed(1)}%
              <span className={
                power.ctr_governor.suppressing
                  ? 'ml-2 text-warning text-sm'
                  : (power.ctr_governor.ctr_observed > (power.ctr_governor.ctr_max ?? 0.35))
                    ? 'ml-2 text-danger text-sm'
                    : 'ml-2 text-accent text-sm'
              }>
                {power.ctr_governor.suppressing ? '⚠ SUPPRESSING' : '✓ safe'}
              </span>
            </div>
            <div className="text-xs text-slate-500 mt-1">
              target: {((power.ctr_governor.ctr_target ?? 0.20) * 100).toFixed(0)}% ·
              cap: {((power.ctr_governor.ctr_max ?? 0.35) * 100).toFixed(0)}%
              {power.ctr_governor.suppressing && (
                <div className="text-warning mt-0.5">
                  clicks auto-paused — waiting for CTR to drop to target
                </div>
              )}
            </div>
          </div>
        ) : <div className="text-slate-500">— (needs sessions)</div>}
      </div>

      <div className="panel">
        <div className="text-sm text-slate-400 mb-1">ROI this month</div>
        {roi ? (
          <div className="flex gap-6 text-sm">
            <div>
              spent: <b>${(roi.spent_usd ?? 0).toFixed(2)}</b>
              {' '}/ ${(roi.plan_cost_usd ?? 9).toFixed(0)}
            </div>
            <div>impressions: <b>{roi.impressions_month ?? 0}</b></div>
            <div>
              cost / 1k imp:{' '}
              <b title="Lower = better. Compare to Adsterra eCPM.">
                ${(roi.cost_per_1k_imp_usd ?? 0).toFixed(3)}
              </b>
            </div>
            <div className="text-slate-500 text-xs self-center">
              (compare to Adsterra eCPM above)
            </div>
          </div>
        ) : <div className="text-slate-500">—</div>}
      </div>
    </div>
  );
}

function KPI({ label, value, tip }: { label: string; value: any; tip?: string }) {
  return (
    <div className="panel" title={tip}>
      <div className="text-slate-400 text-sm">{label}</div>
      <div className="text-3xl font-bold mt-1">{value}</div>
    </div>
  );
}
