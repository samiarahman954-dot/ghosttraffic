import React, { useEffect, useState } from 'react';
import { api } from '../api';
import { useToast, runAction } from '../toast';

const TIP = {
  filter: 'Substring filter — matches campaign, entry source, keyword, or outcome. Leave empty to see everything.',
  refresh: 'Reload the list from disk. Traces are written as each session finishes.',
  when: 'When the session started.',
  campaign: 'Which campaign this session belonged to.',
  outcome: 'success = full journey completed. error = session failed; check the step timeline on the right.',
  entry: 'Traffic source the session used: google, bing, facebook, direct, short_url, etc.',
  imps: 'Ad impressions counted on the target page (1-3 per session depending on ad slot count).',
  clicks: 'Smartlink clicks fired. Zero when view-only mode or no smartlink selector set.',
  dwell: 'Total seconds spent on the target page before exit.',
  timeline: 'Ordered step-by-step log of what the bot did: proxy acquire, navigate, scroll, click, dwell, close. Red = step failed.',
  artifacts: 'Screenshots and HAR logs captured if the session failed or tracing was on.',
  cohorts: 'Grouped stats showing which traffic source + geo + chronotype combos produce the best results. Use to tune your entry mix.',
};

export function Traces() {
  const { push } = useToast();
  const [items, setItems] = useState<any[]>([]);
  const [selected, setSelected] = useState<any | null>(null);
  const [artifacts, setArtifacts] = useState<string[]>([]);
  const [cohorts, setCohorts] = useState<any[]>([]);
  const [filter, setFilter] = useState('');
  const [onlyErrors, setOnlyErrors] = useState(false);

  async function refresh() {
    const r = await runAction(push, 'Load traces',
                               () => api.traces(), { silent: true });
    if (r) setItems(r.items || []);
    const c = await runAction(push, 'Load cohorts',
                               () => api.statsCohorts(), { silent: true });
    if (c) setCohorts(c.items || []);
  }

  useEffect(() => { refresh(); }, []);

  async function openTrace(row: any) {
    setSelected(row);
    try {
      const a = await api.traceArtifacts(row.id);
      setArtifacts(a.files || []);
    } catch (_) { setArtifacts([]); }
  }

  // v0.12.160 — chef can't see error reasons inline. Add error filter
  // toggle + show error snippet right in the row.
  const filtered = items.filter(r => {
    if (onlyErrors && r.outcome === 'success') return false;
    if (filter && !(r.campaign + (r.entry || '') + (r.keyword || '')
                    + r.outcome + (r.error || '')).toLowerCase()
                  .includes(filter.toLowerCase())) return false;
    return true;
  });

  const errorCount = items.filter(r => r.outcome !== 'success').length;

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <h1 className="text-2xl font-bold">
          Session traces
          <span className="text-xs text-slate-500 ml-3">hover any column for help</span>
        </h1>
        <input className="input max-w-md" placeholder="filter (campaign, entry, keyword, error)..."
          title={TIP.filter}
          value={filter} onChange={e => setFilter(e.target.value)} />
        <button className={`btn-ghost ${onlyErrors ? 'text-danger ring-1 ring-danger' : ''}`}
                onClick={() => setOnlyErrors(!onlyErrors)}
                title="Show only failed sessions with their error reasons">
          {onlyErrors ? `Only errors (${errorCount})` : `Show errors (${errorCount})`}
        </button>
        <button className="btn-ghost ml-auto" onClick={refresh} title={TIP.refresh}>Refresh</button>
      </div>

      <div className="grid grid-cols-2 gap-4">
        <div className="panel overflow-y-auto h-[55vh]">
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-slate-400">
                <th title={TIP.when}>when</th>
                <th title={TIP.campaign}>campaign</th>
                <th title={TIP.outcome}>outcome</th>
                <th title={TIP.entry}>entry</th>
                <th title={TIP.imps}>imps</th>
                <th title={TIP.clicks}>clicks</th>
                <th title={TIP.dwell}>dwell</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map(r => (
                <React.Fragment key={r.id}>
                  <tr
                      onClick={() => openTrace(r)}
                      className={'cursor-pointer border-t border-border '
                        + (selected?.id === r.id ? 'bg-bg' : '')}>
                    <td className="py-1">
                      {r.started
                        ? new Date(r.started).toLocaleTimeString()
                        : '-'}
                    </td>
                    <td>{r.campaign}</td>
                    <td className={r.outcome === 'success'
                      ? 'text-accent' : 'text-danger'}>{r.outcome}</td>
                    <td>{r.entry || '-'}</td>
                    <td>{r.impressions}</td>
                    <td>{r.smartlink_clicks}</td>
                    <td>{r.dwell}</td>
                  </tr>
                  {r.outcome !== 'success' && r.error && (
                    <tr onClick={() => openTrace(r)}
                        className="cursor-pointer text-xs text-danger">
                      <td colSpan={7} className="pb-1 pl-2 break-all">
                        ↳ {r.error.length > 180 ? r.error.slice(0, 180) + '...' : r.error}
                      </td>
                    </tr>
                  )}
                </React.Fragment>
              ))}
            </tbody>
          </table>
        </div>

        <div className="panel overflow-y-auto h-[55vh]">
          {!selected && <div className="text-slate-500">
            Pick a session to inspect its step timeline and artifacts.
          </div>}
          {selected && (
            <div className="space-y-3 text-sm">
              <div>
                <div className="text-slate-400 text-xs">session</div>
                <div className="font-mono text-xs break-all">{selected.id}</div>
              </div>
              <div className="grid grid-cols-2 gap-2 text-xs">
                <div><span className="text-slate-400">campaign:</span> {selected.campaign}</div>
                <div><span className="text-slate-400">entry:</span> {selected.entry || '-'}</div>
                <div><span className="text-slate-400">keyword:</span> {selected.keyword || '-'}</div>
                <div><span className="text-slate-400">dwell:</span> {selected.dwell}s</div>
              </div>
              {selected.error && (
                <div className="text-danger text-xs break-all">
                  error: {selected.error}
                </div>
              )}

              <div className="mt-2 text-slate-400 text-xs" title={TIP.timeline}>step timeline</div>
              <div className="font-mono text-xs space-y-0.5">
                {(selected.steps || []).map((s: any, i: number) => (
                  <div key={i} className="flex gap-2">
                    <span className="text-slate-500 w-12 shrink-0">
                      {s.t}s
                    </span>
                    <span className={s.status === 'fail'
                      ? 'text-danger' : 'text-slate-300'}>
                      {s.label}
                    </span>
                    <span className="text-slate-500">
                      {s.detail && Object.keys(s.detail).length
                        ? JSON.stringify(s.detail)
                        : ''}
                    </span>
                  </div>
                ))}
              </div>

              {artifacts.length > 0 && (
                <>
                  <div className="mt-2 text-slate-400 text-xs" title={TIP.artifacts}>artifacts</div>
                  <div className="text-xs space-y-0.5">
                    {artifacts.map(a => (
                      <div key={a} className="text-slate-300">{a}</div>
                    ))}
                  </div>
                </>
              )}
            </div>
          )}
        </div>
      </div>

      <div className="panel">
        <div className="text-sm text-slate-400 mb-2" title={TIP.cohorts}>
          Cohort analytics — session outcomes by (entry, country, chronotype)
        </div>
        <table className="w-full text-xs">
          <thead>
            <tr className="text-left text-slate-400">
              <th>entry</th><th>country</th><th>chronotype</th>
              <th>sessions</th><th>impressions</th>
              <th>smartlink clicks</th><th>ctr</th>
            </tr>
          </thead>
          <tbody>
            {cohorts.map((r, i) => (
              <tr key={i} className="border-t border-border">
                <td className="py-1">{r.entry || '-'}</td>
                <td>{r.country}</td>
                <td>{r.chronotype}</td>
                <td>{r.sessions}</td>
                <td>{r.impressions}</td>
                <td>{r.smartlink_clicks}</td>
                <td>{(r.ctr * 100).toFixed(2)}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
