// Flow Verification — chef-facing answer to "is it actually working?"
// Aggregates live signals (success rate, impressions, detection flags,
// proxy IP diversity) into a single health score with findings chef can
// act on, plus the last N sessions with their step-by-step outcome.
import React, { useEffect, useState } from 'react';
import { api } from '../api';
import { useToast, runAction } from '../toast';

export function Flow() {
  const { push } = useToast();
  const [report, setReport] = useState<any>(null);
  const [recent, setRecent] = useState<any[]>([]);
  const [loading, setLoading] = useState(false);
  const [auto, setAuto] = useState(false);
  // v0.12.78 — Full Leak Guard scan state
  const [scanRunning, setScanRunning] = useState(false);
  const [scanReport, setScanReport] = useState<any>(null);

  async function runLeakScan() {
    setScanRunning(true);
    try {
      const r = await runAction(push, 'Leak Guard scan',
        () => api.fullLeakScan('US'));
      if (r) setScanReport(r);
    } finally {
      setScanRunning(false);
    }
  }

  async function refresh() {
    setLoading(true);
    const [v, r] = await Promise.all([
      runAction(push, 'Flow verify', () => api.flowVerify(), { silent: true }),
      runAction(push, 'Flow recent', () => api.flowRecent(10), { silent: true }),
    ]);
    if (v) setReport(v);
    if (r) setRecent(r.items || []);
    setLoading(false);
  }

  useEffect(() => { refresh(); }, []);

  useEffect(() => {
    if (!auto) return;
    const id = setInterval(refresh, 30000);
    return () => clearInterval(id);
  }, [auto]);

  const scoreColor = (s: number) =>
    s >= 80 ? 'text-emerald-400' : s >= 50 ? 'text-amber-400' : 'text-red-400';
  const statusLabel = (st: string) =>
    ({ healthy: 'Healthy', degraded: 'Degraded', critical: 'Critical' } as any)[st] || st;

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-4">
        <h1 className="text-2xl font-bold">Flow Verification</h1>
        <button className="btn-ghost" onClick={refresh} disabled={loading}
          title="Re-run the verification against the last 24 hours of sessions.">
          {loading ? 'Checking...' : 'Re-check'}
        </button>
        <label className="flex items-center gap-1 text-xs text-slate-400"
          title="Auto-refresh every 30 seconds so chef can leave this tab open as a monitor.">
          <input type="checkbox" checked={auto} onChange={e => setAuto(e.target.checked)} />
          auto-refresh (30s)
        </label>
        <button
          className="btn-primary ml-auto"
          onClick={runLeakScan}
          disabled={scanRunning}
          title="Runs every stealth + leak check in one pass: stealth layers, proxy canary, env config, DB health, profile diversity, recent challenges, clock sanity.">
          {scanRunning ? 'Scanning...' : 'Run Full Leak Guard'}
        </button>
      </div>

      {scanReport && (
        <div className="card p-6 space-y-3">
          <div className="flex items-baseline gap-4">
            <div className={'text-2xl font-bold ' + (
              scanReport.verdict === 'pass' ? 'text-emerald-400'
              : scanReport.verdict === 'warn' ? 'text-amber-400'
              : 'text-red-400'
            )}>
              Leak Guard: {scanReport.verdict.toUpperCase()}
            </div>
            <div className="text-sm text-slate-400">
              {scanReport.passed} pass · {scanReport.warned} warn · {scanReport.failed} fail
              <span className="ml-2 text-xs">({scanReport.elapsed_ms}ms)</span>
            </div>
          </div>
          <div className="space-y-1 text-sm">
            {scanReport.checks.map((c: any) => (
              <div key={c.name} className="flex items-start gap-3 py-1 border-b border-slate-800">
                <span className={
                  c.status === 'pass' ? 'text-emerald-400'
                  : c.status === 'warn' ? 'text-amber-400'
                  : 'text-red-400'
                }>
                  {c.status === 'pass' ? '✓' : c.status === 'warn' ? '⚠' : '✗'}
                </span>
                <span className="font-mono text-slate-200 min-w-[160px]">{c.name}</span>
                <span className="text-slate-300 flex-1">{c.detail}</span>
                {c.hint && <span className="text-xs text-slate-500 italic">({c.hint})</span>}
              </div>
            ))}
          </div>
          <div className="text-xs text-slate-500 pt-2 border-t border-slate-800">
            Auto-runs every 24h via cron. Failures surface as alerts.
          </div>
        </div>
      )}

      {report && (
        <div className="card p-6 space-y-4">
          <div className="flex items-baseline gap-4">
            <div className={'text-5xl font-bold ' + scoreColor(report.score)}>
              {report.score}
            </div>
            <div>
              <div className={'text-xl ' + scoreColor(report.score)}>
                {statusLabel(report.status)}
              </div>
              <div className="text-xs text-slate-500">
                Health score — last {report.window_hours}h
              </div>
            </div>
            <div className="flex-1" />
            <div className="text-right text-xs text-slate-500 space-y-0.5">
              <div>Sessions: {report.sessions_last_24h ?? 0}
                   {report.sessions_ok !== undefined
                     ? ` (${report.sessions_ok} ok / ${report.sessions_err} err)`
                     : ''}</div>
              <div>Impressions: {report.impressions_last_24h ?? 0}</div>
              <div>Avg dwell: {report.avg_dwell_seconds ?? '—'}s</div>
              <div>Unique IPs: {report.unique_ips_used ?? 0}</div>
            </div>
          </div>

          {report.findings?.length > 0 && (
            <div className="border border-red-800 bg-red-950/40 rounded p-3 space-y-1">
              <div className="text-xs font-semibold text-red-300">
                Action required ({report.findings.length})
              </div>
              {report.findings.map((f: string, i: number) => (
                <div key={i} className="text-sm text-red-100">▸ {f}</div>
              ))}
            </div>
          )}

          {report.warnings?.length > 0 && (
            <div className="border border-amber-800 bg-amber-950/40 rounded p-3 space-y-1">
              <div className="text-xs font-semibold text-amber-300">
                Warnings ({report.warnings.length})
              </div>
              {report.warnings.map((w: string, i: number) => (
                <div key={i} className="text-sm text-amber-100">▸ {w}</div>
              ))}
            </div>
          )}

          {report.highlights?.length > 0 && (
            <div className="border border-emerald-800 bg-emerald-950/40 rounded p-3 space-y-1">
              <div className="text-xs font-semibold text-emerald-300">
                What's going right
              </div>
              {report.highlights.map((h: string, i: number) => (
                <div key={i} className="text-sm text-emerald-100">▸ {h}</div>
              ))}
            </div>
          )}

          {report.detection_signals && Object.keys(report.detection_signals).length > 0 && (
            <div className="border border-slate-700 rounded p-3">
              <div className="text-xs font-semibold text-slate-300 mb-1">
                Detection signals
              </div>
              <div className="text-sm text-slate-200">
                {Object.entries(report.detection_signals).map(([k, v]: [string, any]) => (
                  <span key={k} className="mr-3">
                    <span className="text-slate-400">{k}:</span> {v}
                  </span>
                ))}
              </div>
            </div>
          )}

          {report.profile_pool && (
            <div className="text-xs text-slate-500">
              Profile pool — active {report.profile_pool.active} /
              nursery {report.profile_pool.nursery} /
              retired {report.profile_pool.retired}
            </div>
          )}
        </div>
      )}

      <div className="card p-4">
        <div className="font-semibold mb-2">Recent sessions</div>
        {recent.length === 0 ? (
          <div className="text-sm text-slate-500">
            No sessions yet. Start the scheduler from the Dashboard.
          </div>
        ) : (
          <table className="w-full text-sm">
            <thead className="text-xs text-slate-500">
              <tr>
                <th className="text-left">Started</th>
                <th className="text-left">Campaign</th>
                <th>Outcome</th>
                <th>Dwell</th>
                <th>Impr.</th>
                <th>IP</th>
                <th>Entry</th>
                <th className="text-left">Error / detection</th>
              </tr>
            </thead>
            <tbody>
              {recent.map((r: any) => (
                <tr key={r.id} className="border-t border-slate-800">
                  <td className="text-xs text-slate-400">
                    {r.started_at?.slice(11, 19) || '—'}
                  </td>
                  <td>{r.campaign_id || '—'}</td>
                  <td className={
                    r.outcome === 'ok' ? 'text-emerald-400 text-center'
                    : r.outcome === 'err' ? 'text-red-400 text-center'
                    : 'text-slate-500 text-center'}>
                    {r.outcome || '—'}
                  </td>
                  <td className="text-center">{Math.round(r.dwell_seconds || 0)}s</td>
                  <td className="text-center">{r.impressions ?? 0}</td>
                  <td className="text-xs text-slate-400">{r.ip_used || '—'}</td>
                  <td className="text-xs text-slate-400">{r.entry_method || '—'}</td>
                  <td className="text-xs text-red-300 max-w-md truncate"
                    title={r.error_reason || ''}>
                    {r.detection_signals?.length > 0
                      ? `⚠ ${r.detection_signals.join(', ')}`
                      : (r.error_reason || '')}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

    </div>
  );
}
