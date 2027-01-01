// Backend address resolver. The preload exposes two shapes:
//   gt.apiBase       — the default 127.0.0.1:8787
//   gt.apiBaseAsync  — async, reads live port from main (backend may have
//                      fallen back to 8788/8789 if 8787 was busy)
// We resolve once lazily then cache, so every subsequent fetch is sync-fast.

const win = (window as any);
let _base: string | null = null;
let _basePromise: Promise<string> | null = null;
const TOKEN = win.gt?.apiToken || '';

async function resolveBase(): Promise<string> {
  if (_base) return _base;
  if (_basePromise) return _basePromise;
  _basePromise = (async () => {
    try {
      if (typeof win.gt?.apiBaseAsync === 'function') {
        _base = await win.gt.apiBaseAsync();
        return _base!;
      }
    } catch { /* fall through */ }
    _base = win.gt?.apiBase || 'http://127.0.0.1:8787';
    return _base!;
  })();
  return _basePromise;
}

async function j<T>(path: string, init?: RequestInit): Promise<T> {
  const base = await resolveBase();
  const headers: Record<string, string> = { 'content-type': 'application/json' };
  const tok = (typeof win.gt?.rereadToken === 'function')
      ? (win.gt.rereadToken() || TOKEN) : TOKEN;
  if (tok) headers['X-GT-Token'] = tok;
  const r = await fetch(base + path, { headers, ...init });
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
}

export async function wsUrl(path: string): Promise<string> {
  const base = await resolveBase();
  const u = new URL(base);
  u.protocol = u.protocol === 'https:' ? 'wss:' : 'ws:';
  u.pathname = path;
  const tok = (typeof win.gt?.rereadToken === 'function')
      ? (win.gt.rereadToken() || TOKEN) : TOKEN;
  if (tok) u.searchParams.set('token', tok);
  return u.toString();
}

export const api = {
  health: () => j<{ ok: boolean; version: string }>('/health'),
  statsToday: () => j<any>('/stats/today'),
  statsCohorts: () => j<any>('/stats/cohorts'),
  profilesList: () => j<any>('/profiles?limit=50'),
  profilesGenerate: (count: number) =>
    j<any>('/profiles/generate', { method: 'POST',
      body: JSON.stringify({ count }) }),
  profilesHousekeep: () => j<any>('/profiles/housekeep', { method: 'POST' }),
  // v0.12.157 — bulk delete: pass {ids: [...]} for selected OR
  // {delete_all: true} to wipe everything.
  profilesDelete: (body: { ids?: string[]; delete_all?: boolean }) =>
    j<any>('/profiles/delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
  campaigns: () => j<any>('/campaigns'),
  campaignCreate: (body: any) =>
    j<any>('/campaigns', { method: 'POST', body: JSON.stringify(body) }),
  campaignDelete: (cid: string) =>
    j<any>(`/campaigns/${cid}`, { method: 'DELETE' }),
  planDay: (campaign_id: string, sessions: number) =>
    j<any>('/scheduler/plan-day', { method: 'POST',
            body: JSON.stringify({ campaign_id, sessions }) }),
  schedStart: (concurrency: number, headless: boolean = true) =>
    j<any>(`/scheduler/start?concurrency=${concurrency}&headless=${headless}`,
            { method: 'POST' }),
  schedStop: () => j<any>('/scheduler/stop', { method: 'POST' }),
  schedPreflight: () => j<any>('/scheduler/preflight'),
  schedRunOnce: (campaign_id?: string) =>
    j<any>(`/scheduler/run-once${campaign_id ? '?campaign_id=' + encodeURIComponent(campaign_id) : ''}`,
            { method: 'POST' }),
  flowVerify: () => j<any>('/flow/verify'),
  flowRecent: (limit = 10) => j<any>(`/flow/recent-sessions?limit=${limit}`),
  flowIntegrity: () => j<any>('/flow/integrity'),
  testProxy: (provider: string, country = 'US') =>
    j<any>('/settings/test-proxy', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ provider, country })
    }),
  schedStatus: () => j<any>('/scheduler/status'),
  guardSweep: () => j<any>('/guard/sweep', { method: 'POST' }),
  guardStatus: () => j<any>('/guard/status'),
  guardResume: (cid: string) =>
    j<any>(`/guard/resume/${cid}`, { method: 'POST' }),
  proxyCircuits: () => j<any>('/proxy/circuits'),
  alerts: () => j<any>('/alerts'),
  logsSnapshot: () => j<any>('/logs?limit=500'),
  traces: (campaignId?: string) =>
    j<any>('/traces' + (campaignId ? `?campaign_id=${campaignId}` : '')),
  traceArtifacts: (sessionId: string) =>
    j<any>(`/traces/${sessionId}/artifacts`),
  // Settings — v0.10.0
  getSettings: () => j<any>('/settings'),
  readiness: () => j<any>('/settings/readiness'),
  saveSettings: (values: Record<string, string>) =>
    j<any>('/settings', { method: 'POST', body: JSON.stringify({ values }) }),
  postbackUrl: (campaignId: string, host?: string) =>
    j<{ url: string }>('/settings/postback-url/' + encodeURIComponent(campaignId) +
                       (host ? ('?host=' + encodeURIComponent(host)) : '')),
  // Debug feed — v0.10.8
  debugErrors: (level?: string, source?: string) => {
    const q = new URLSearchParams();
    q.set('limit', '500');
    if (level) q.set('level', level);
    if (source) q.set('source', source);
    return j<any>('/debug/errors?' + q.toString());
  },
  debugSystem: () => j<any>('/debug/system'),
  debugClear: () => j<any>('/debug/clear', { method: 'POST' }),
  debugClientError: (body: any) =>
    j<any>('/debug/client-error', { method: 'POST', body: JSON.stringify(body) }),
  presetStatus: () => j<any>('/presets/status'),
  presetApply: () => j<any>('/presets/apply', { method: 'POST' }),
  // v0.12.54: observability trio surfaced on the Dashboard
  proxyUsage: () => j<any>('/proxy/usage'),
  stealthStatus: () => j<any>('/stealth/status'),
  // v0.12.78: full leak guard scan — one button, 7 checks
  fullLeakScan: (country: string = 'US') =>
    j<any>('/audit/full-scan?country=' + encodeURIComponent(country),
           { method: 'POST' }),
  sessionsLive: () => j<any>('/sessions/live'),
  // v0.12.55: ROI — cost per 1000 impressions this month
  proxyRoi: () => j<any>('/proxy/roi'),
  // v0.12.57: Adsterra API sync health
  adsterraSync: () => j<any>('/adsterra/sync-status'),
  // v0.12.89: CTR governor live stats (rolling window + hysteresis)
  powerStats: () => j<any>('/power/stats'),
};

// Fire-and-forget: push a UI-side JS error to the backend debug buffer.
// Used by window.onerror + unhandledrejection handlers in main.tsx.
export function reportClientError(kind: string, message: string, stack?: string,
                                  detail?: any) {
  try {
    api.debugClientError({ kind, message, stack, detail }).catch(() => {});
  } catch { /* can't do anything if the fetch itself throws */ }
}
