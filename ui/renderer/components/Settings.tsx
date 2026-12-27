import React, { useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import { useToast, runAction } from '../toast';

// Fields grouped for presentation — shape matches settings_routes._KNOWN_KEYS.
// Every field has a `hint` shown inline AND a fuller `tip` used in the hover
// tooltip beside the label.
const GROUPS: { title: string; groupTip?: string;
    fields: { key: string; label: string;
    type?: 'text'|'password'; hint?: string; tip?: string }[] }[] = [
  {
    title: 'Residential proxy (choose one — SmartProxy or PacketStream recommended)',
    groupTip: 'Only one provider is needed. The router picks whichever credentials are filled. Keep the others empty. For SmartProxy, use a sub-account username (starts with "smart-"), not your main account email.',
    fields: [
      { key: 'PACKETSTREAM_USERNAME', label: 'PacketStream username',
        hint: 'From PacketStream dashboard → API tab',
        tip: 'Sign up at packetstream.io, top up $5, then go to the API tab. The username is the API user, not the login email.' },
      { key: 'PACKETSTREAM_PASSWORD', label: 'PacketStream password', type: 'password',
        hint: 'API password — not login password',
        tip: 'PacketStream shows an API password beside the username. Paste that one. Login password will NOT work.' },
      { key: 'IPROYAL_USERNAME', label: 'IPRoyal username',
        tip: 'IPRoyal residential endpoint username. Only fill if you are using IPRoyal instead of PacketStream.' },
      { key: 'IPROYAL_PASSWORD', label: 'IPRoyal password', type: 'password',
        tip: 'IPRoyal residential endpoint password.' },
      { key: 'BRIGHTDATA_USERNAME', label: 'BrightData username',
        tip: 'BrightData residential zone username. Only fill if using BrightData.' },
      { key: 'BRIGHTDATA_PASSWORD', label: 'BrightData password', type: 'password',
        tip: 'BrightData residential zone password.' },
      { key: 'OXYLABS_USERNAME', label: 'Oxylabs username',
        tip: 'Oxylabs residential endpoint username. Only fill if using Oxylabs.' },
      { key: 'OXYLABS_PASSWORD', label: 'Oxylabs password', type: 'password',
        tip: 'Oxylabs residential endpoint password.' },
      { key: 'SMARTPROXY_USERNAME', label: 'SmartProxy username',
        hint: 'Sub-account username (starts with "smart-")',
        tip: 'SmartProxy dashboard → Sub-accounts → copy the generated username. It starts with "smart-" followed by random digits. NOT your main login email.' },
      { key: 'SMARTPROXY_PASSWORD', label: 'SmartProxy password', type: 'password',
        hint: 'Sub-account password (not your main account password)',
        tip: 'SmartProxy sub-account password shown beside the username. Each sub-account has its own password — not the one you use to log in to the dashboard.' },
    ]
  },
  { title: 'Adsterra', fields: [
    { key: 'ADSTERRA_API_KEY', label: 'Adsterra API key', type: 'password',
      hint: 'Profile → API tab → Generate token',
      tip: 'Adsterra publisher dashboard → Profile → API → Generate Token. Guard module uses this to pull CTR/IVT/CPM every hour and auto-pause flagged campaigns.' },
    { key: 'GT_POSTBACK_SECRET', label: 'Postback HMAC secret', type: 'password',
      hint: 'Any random string — used to sign S2S postback URLs',
      tip: 'Random 32+ character string (any). Signs the Adsterra S2S postback URL so only Adsterra can push conversions. Change once; changing it later invalidates existing postback URLs.' },
  ]},
  {
    title: 'Alert webhooks (optional — any set, alerts fan out)',
    groupTip: 'Leave everything blank to disable alerts. Any webhook filled = alerts send there. You can set more than one; events fan out to all configured channels.',
    fields: [
      { key: 'SLACK_ALERT_WEBHOOK_URL', label: 'Slack webhook URL',
        tip: 'Slack → Apps → Incoming Webhooks → Add. Paste the hooks.slack.com URL. Fires when campaigns auto-pause, proxies fail, IVT spikes.' },
      { key: 'DISCORD_ALERT_WEBHOOK_URL', label: 'Discord webhook URL',
        tip: 'Discord channel → Edit Channel → Integrations → Webhooks → New. Paste the URL.' },
      { key: 'TELEGRAM_BOT_TOKEN', label: 'Telegram bot token', type: 'password',
        tip: 'Create a bot via @BotFather in Telegram. Paste the token it gives (format: 123456:ABC-...). Needs TELEGRAM_CHAT_ID below.' },
      { key: 'TELEGRAM_CHAT_ID', label: 'Telegram chat ID',
        tip: 'Message your bot once, then open https://api.telegram.org/bot<TOKEN>/getUpdates. Copy the "chat":{"id": NNN} number.' },
      { key: 'ALERT_WEBHOOK_URL', label: 'Generic webhook URL',
        tip: 'Any HTTPS endpoint that accepts JSON POST. Alerts send as {kind, scope, message, created_at}. Use for Zapier, custom dashboards, etc.' },
    ]
  },
  { title: 'Runtime flags', fields: [
    { key: 'GT_RAM_MODE', label: 'RAM mode (low / normal / high / auto)',
      hint: '8 GB machine → low. 16 GB+ → normal.',
      tip: 'low: ~300 MB per session (5-7 concurrent on 8GB). normal: ~400 MB. high: ~600 MB (full fidelity). auto: psutil picks based on free RAM. Low mode disables WebGL rendering.' },
    { key: 'GT_RESOURCE_BLOCK_MODE', label: 'Resource block (off / balanced / aggressive)',
      hint: 'balanced strips images/fonts — saves 90% bandwidth.',
      tip: 'off: load everything (highest fidelity, most bandwidth). balanced: images served as 1x1 PNG, fonts/media aborted (90% bandwidth cut). aggressive: also kills CSS + 3rd-party XHR (risks breaking page).' },
    { key: 'GT_CURL_IMPERSONATE_FLAVOR', label: 'TLS impersonation flavor',
      hint: 'chrome, chrome116, ff117, safari15_5, edge101',
      tip: 'Which real browser TLS/JA3 fingerprint curl-impersonate copies for fetch calls. Match your dominant browser value on profiles. "chrome" = latest Chrome.' },
    { key: 'GT_DIRECT_MODE', label: 'Direct WiFi mode — TESTING ONLY',
      hint: 'Set to 1 to run without proxy. Every session uses your real IP. Clear to go back to proxy mode.',
      tip: 'TEST MODE: skip proxy entirely. Every session uses your home WiFi IP. Adsterra WILL flag the same IP after ~10 sessions. Use only to understand the app — never for real earning.' },
    { key: 'GT_HEADLESS', label: 'Headless mode (1 = hidden, 0 = show browser)',
      hint: 'Set to 0 to see every Chromium window pop up as the bot works. 1 = hidden.',
      tip: '1 (default) = Chromium runs invisibly, RAM-friendly. 0 = every session opens a visible window so you can watch the bot scroll/click. Use 0 for demos and debugging only.' },
    { key: 'GT_USE_CHROME', label: 'Use real Chrome (1 = on, recommended)',
      hint: 'Set to 1 (default) to use your installed Google Chrome. Set to 0 to use Playwright\'s bundled Chromium (older, more detectable).',
      tip: 'Default 1: launches your real Chrome via channel="chrome". Fixes Adsterra/Monetag "no-fill" because Chromium binary fingerprint differs from Chrome. Fallback to Chromium happens automatically if Chrome not installed. Keep at 1 unless testing.' },
    { key: 'GT_MOBILE_SHARE', label: 'Mobile profile share (0.0 to 1.0)',
      hint: 'Fraction of new profiles that are mobile (iOS/Android). Default 0.90 = 90% mobile, 10% desktop.',
      tip: 'Default 0.90 (90% mobile) per the mobile-heavy mix request. Set 0.50 for 50/50 mix, 1.00 for mobile-only, 0.00 for desktop-only. Real web is ~60% mobile. Mobile profiles get Chrome Android + Safari iOS fingerprints with touch events.' },
    { key: 'GT_FULL_SPOOF', label: 'Full per-profile spoofing (1 = on, default)',
      hint: '1 = each profile gets unique User-Agent, Sec-CH-UA, WebGL vendor/renderer, fonts, codec support. 0 = use browser natural values.',
      tip: 'Default 1: maximum per-profile uniqueness. Each profile looks like a different Chrome version with different GPU, fonts, codec support. All values internally consistent (UA matches Sec-CH-UA). If Adsterra ads stop loading after enable, flip to 0 to use natural fingerprint instead.' },
  ]},
];

export function Settings() {
  const { push } = useToast();
  const [values, setValues] = useState<Record<string, string>>({});
  const [original, setOriginal] = useState<Record<string, string>>({});
  const [path, setPath] = useState('');
  const [exists, setExists] = useState(false);
  const [guard, setGuard] = useState<any>({ items: [] });
  const [circuits, setCircuits] = useState<any>({});
  const [alerts, setAlerts] = useState<any[]>([]);
  const [saving, setSaving] = useState(false);

  async function refresh() {
    const s = await runAction(push, 'Load settings',
                              () => api.getSettings(), { silent: true });
    if (s) {
      setValues(s.values);
      setOriginal(s.values);
      setPath(s.path);
      setExists(s.env_file_exists);
    }
    try { setGuard(await api.guardStatus()); } catch {}
    try { setCircuits(await api.proxyCircuits()); } catch {}
    try { setAlerts((await api.alerts()).items || []); } catch {}
  }

  useEffect(() => { refresh(); const t = setInterval(refresh, 10000);
                    return () => clearInterval(t); }, []);

  const dirty = useMemo(
    () => Object.keys(values).some(k => (values[k] || '') !== (original[k] || '')),
    [values, original]
  );

  async function save() {
    setSaving(true);
    try {
      const payload: Record<string, string> = {};
      for (const k of Object.keys(values)) {
        if ((values[k] || '') === (original[k] || '')) continue;
        let v = values[k] || '';
        // Defensive: if the field was pre-filled with the "***" mask
        // and chef typed on top of it, the state now reads
        // "***realvalue". Strip the leading mask so chef's actual
        // input is what gets saved (not "***W5creative" in .env).
        while (v.startsWith('***')) v = v.slice(3);
        // Empty after stripping = chef cleared the masked field with
        // no intent to change. Skip — do not blank the stored secret.
        if (v === '' && (original[k] || '') === '***') continue;
        payload[k] = v;
      }
      if (Object.keys(payload).length === 0) {
        push('info', 'No changes to save.');
        return;
      }
      const r = await runAction(push, 'Save settings',
                                 () => api.saveSettings(payload));
      if (r) await refresh();
    } finally { setSaving(false); }
  }

  const haveAnyProxy = ['PACKETSTREAM','IPROYAL','BRIGHTDATA','OXYLABS','SMARTPROXY']
    .some(p => (values[p + '_USERNAME'] || '') && (values[p + '_PASSWORD'] || ''));
  const haveAdsterra = !!(values.ADSTERRA_API_KEY || '');
  const directMode = (values.GT_DIRECT_MODE || '') === '1';

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">
            Settings &amp; Guard
            <span className="text-xs text-slate-500 ml-3 font-normal">
              hover any ? badge for help
            </span>
          </h1>
          <div className="text-xs text-slate-500 mt-1"
            title="Location of the .env file this UI writes to. Delete the file manually here if you want a clean slate.">
            Config file: <code className="text-slate-300">{path || '(loading)'}</code>
            {exists ? <span className="ml-2 text-emerald-400">✓ file exists</span>
                    : <span className="ml-2 text-amber-400">not created yet — hit Save</span>}
          </div>
        </div>
        <div className="flex gap-2">
          <button className={'btn ' + (dirty ? '' : 'opacity-40 pointer-events-none')}
                  onClick={save} disabled={saving}
                  title="Write changed fields to the .env file and reload the backend. Unchanged fields are untouched. Button only lights up when something changed.">
            {saving ? 'Saving…' : (dirty ? 'Save changes' : 'No changes')}
          </button>
          <button className="btn-ghost"
                  title="Pull latest CTR/IVT/CPM from Adsterra for every campaign and run the guard logic (auto-pause / throttle)."
                  onClick={() => runAction(push, 'Adsterra sweep',
                                            () => api.guardSweep())}>
            Sweep Adsterra now
          </button>
        </div>
      </div>

      {/* Readiness banner */}
      <div className="panel">
        <div className="text-sm text-slate-400 mb-2"
          title="Quick visual check whether the app has what it needs to start running sessions.">
          Readiness
        </div>
        {directMode ? (
          <div className="bg-amber-950 border border-amber-700 rounded p-3 text-amber-200 text-sm">
            🧪 <b>Direct WiFi mode</b> — sessions use your own IP, no proxy.
            Testing only. To switch to production: fill proxy credentials
            below, then clear GT_DIRECT_MODE under Runtime flags, then Save.
          </div>
        ) : (
          <div className="flex gap-6 text-sm">
            <span className={haveAnyProxy ? 'text-emerald-400' : 'text-red-400'}
              title="At least one proxy provider's username + password must be set (PacketStream / IPRoyal / BrightData / Oxylabs / SmartProxy).">
              {haveAnyProxy ? '✓' : '✗'} Proxy credentials
            </span>
            <span className={haveAdsterra ? 'text-emerald-400' : 'text-red-400'}
              title="Adsterra API key is needed so the guard module can read CTR/IVT and auto-pause bad campaigns.">
              {haveAdsterra ? '✓' : '✗'} Adsterra API key
            </span>
            <span className="text-slate-400">
              (both required before sessions can run)
            </span>
          </div>
        )}
      </div>

      {GROUPS.map(g => (
        <div key={g.title} className="panel space-y-3">
          <div className="font-semibold flex items-center gap-2" title={g.groupTip}>
            <span>{g.title}</span>
            {g.groupTip && <HelpBadge text={g.groupTip} />}
          </div>
          <div className="grid grid-cols-2 gap-4">
            {g.fields.map(f => (
              <label key={f.key} className="flex flex-col gap-1" title={f.tip}>
                <span className="text-xs text-slate-400 flex items-center gap-1">
                  <span>{f.label}</span>
                  {f.tip && <HelpBadge text={f.tip} />}
                </span>
                <input className="input"
                       type={f.type === 'password' ? 'password' : 'text'}
                       // When the stored value is masked ("***") we
                       // show the input EMPTY so chef can type a fresh
                       // value without it being concatenated onto the
                       // mask. Placeholder reminds chef that the slot
                       // has a saved secret already.
                       value={values[f.key] === '***' ? '' : (values[f.key] ?? '')}
                       placeholder={values[f.key] === '***'
                                      ? '(saved — type to change, leave blank to keep)'
                                      : ''}
                       onChange={e => setValues(v => ({ ...v, [f.key]: e.target.value }))} />
                {f.hint && <span className="text-[11px] text-slate-500">{f.hint}</span>}
              </label>
            ))}
          </div>
          {/* Test connection row: only for the proxy credentials group,
              so chef can confirm the username/password actually work
              against the live provider before trying to run a session. */}
          {g.title.startsWith('Residential proxy') && (
            <ProxyTesters values={values} dirty={dirty} />
          )}
        </div>
      ))}

      {/* Operational panels below the form */}
      <div className="panel">
        <div className="font-semibold mb-2"
          title="For each campaign: whether it's paused, throttled, how many sessions ran today, when its cooldown ends, and the last alert raised.">
          Guard state per campaign
        </div>
        {(guard.items || []).length === 0
          ? <div className="text-sm text-slate-500">No campaigns yet.</div>
          : (
            <table className="w-full text-sm">
              <thead><tr className="text-slate-400">
                <th className="text-left py-1" title="Campaign ID / slug.">campaign</th>
                <th title="🔴 paused = guard auto-paused due to IVT or CTR breach. 🟢 = running.">paused</th>
                <th title="Current throttle factor. 100% = full speed. 60% = guard reduced rate due to warning signal.">throttle</th>
                <th title="Sessions dispatched today for this campaign.">today sessions</th>
                <th title="If paused, when the cooldown lifts automatically.">cooldown</th>
                <th title="Last alert raised for this campaign (reason).">alert</th>
              </tr></thead>
              <tbody>
                {guard.items.map((r: any) => (
                  <tr key={r.campaign_id}>
                    <td className="py-1">{r.campaign_id}</td>
                    <td className="text-center">{r.paused ? '🔴 paused' : '🟢'}</td>
                    <td className="text-center">{((r.throttle_factor ?? r.throttle ?? 1) * 100).toFixed(0)}%</td>
                    <td className="text-center">{r.today_sessions ?? '—'}</td>
                    <td className="text-center">{r.cooldown_until || '—'}</td>
                    <td className="text-center">{r.last_alert || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
      </div>

      <div className="panel">
        <div className="font-semibold mb-2"
          title="Per proxy pool (provider + country). Open circuit = pool disabled after 3 failures, probing periodically. Closed = healthy.">
          Proxy circuit breakers
        </div>
        {Object.keys(circuits || {}).length === 0
          ? <div className="text-sm text-slate-500">No circuits recorded yet.</div>
          : (
            <table className="w-full text-sm">
              <thead><tr className="text-slate-400">
                <th className="text-left py-1" title="Provider and country of this proxy pool.">provider:country</th>
                <th title="closed = healthy, open = disabled, half-open = probing a comeback.">state</th>
                <th title="Consecutive failure count. Opens the circuit at 3.">fails</th>
                <th title="Last time a probe was attempted.">last probe</th>
              </tr></thead>
              <tbody>
                {Object.entries(circuits).map(([k, v]: any) => (
                  <tr key={k}>
                    <td className="py-1">{k}</td>
                    <td className="text-center">{v.state}</td>
                    <td className="text-center">{v.fail_count ?? 0}</td>
                    <td className="text-center">{v.last_probe || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
      </div>

      <div className="panel">
        <div className="font-semibold mb-2"
          title="Last few alerts raised by guard / circuit breaker / resource governor. Also sent to any webhook you configured above.">
          Recent alerts
        </div>
        {alerts.length === 0
          ? <div className="text-sm text-slate-500">No alerts.</div>
          : (
            <table className="w-full text-sm">
              <thead><tr className="text-slate-400">
                <th className="text-left py-1" title="Alert timestamp (UTC).">when</th>
                <th className="text-left" title="Alert kind: pause, throttle, circuit_open, ram_pressure, etc.">kind</th>
                <th className="text-left" title="Which campaign / proxy pool / subsystem raised it.">scope</th>
                <th className="text-left" title="Human-readable detail.">message</th>
                <th title="✓ if sent to webhook(s) successfully.">delivered</th>
              </tr></thead>
              <tbody>
                {alerts.map(a => (
                  <tr key={a.id}>
                    <td className="py-1">{a.created_at?.slice(0, 19).replace('T', ' ')}</td>
                    <td>{a.kind}</td><td>{a.scope}</td>
                    <td className="text-slate-300">{a.message}</td>
                    <td className="text-center">{a.delivered ? '✓' : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
      </div>
    </div>
  );
}

function HelpBadge({ text }: { text: string }) {
  return (
    <span className="relative group inline-block">
      <span className="inline-flex items-center justify-center w-4 h-4 rounded-full
                       bg-slate-700 text-slate-300 text-[10px] cursor-help select-none">
        ?
      </span>
      <span className="absolute z-20 bottom-full left-1/2 -translate-x-1/2 mb-2
                       w-80 p-3 rounded-md bg-slate-800 border border-slate-600
                       text-xs text-slate-200 leading-relaxed shadow-xl
                       opacity-0 invisible group-hover:opacity-100 group-hover:visible
                       transition pointer-events-none">
        {text}
      </span>
    </span>
  );
}


// Chef's Test Connection widget. For each provider whose username and
// password are both filled (or saved as ***), chef can click Test and
// get back the live IP, country and ISP seen through that proxy, or
// the specific error (407 wrong credentials, 403 banned, timeout).
// Needs savings persisted first — otherwise backend tests old values.
function ProxyTesters({ values, dirty }:
                      { values: Record<string, string>; dirty: boolean }) {
  const { push } = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const [results, setResults] = useState<Record<string, any>>({});
  const providers = [
    { name: 'packetstream', label: 'PacketStream' },
    { name: 'iproyal',      label: 'IPRoyal' },
    { name: 'brightdata',   label: 'BrightData' },
    { name: 'oxylabs',      label: 'Oxylabs' },
    { name: 'smartproxy',   label: 'SmartProxy' },
  ];
  const ready = (name: string) => {
    const u = values[name.toUpperCase() + '_USERNAME'] || '';
    const p = values[name.toUpperCase() + '_PASSWORD'] || '';
    return u.length > 0 && p.length > 0;
  };
  async function test(name: string) {
    if (dirty) {
      push('info', 'Save your changes first — test runs against the saved creds.');
      return;
    }
    setBusy(name);
    try {
      const r = await runAction(push, `Test ${name}`,
                  () => api.testProxy(name, 'US'), { silent: true });
      if (r) {
        setResults(prev => ({ ...prev, [name]: r }));
        if (r.ok) {
          push('ok', `${name}: ${r.ip} (${r.actual_country || '?'}) — `
                    + `${r.isp || 'unknown ISP'}`);
        } else {
          push('err', `${name}: ${r.error
            || (r.issues && r.issues.join('; '))
            || 'failed'}`);
        }
      }
    } finally {
      setBusy(null);
    }
  }
  return (
    <div className="border-t border-slate-700 pt-3 mt-3 space-y-2">
      <div className="text-xs text-slate-400">
        Test connection — mint one IP through each provider and show
        what it returned. Run this after Save to verify the credentials.
      </div>
      <div className="grid grid-cols-5 gap-2">
        {providers.map(p => {
          const r = results[p.name];
          const canTest = ready(p.name);
          return (
            <div key={p.name} className="space-y-1">
              <button className={'btn-ghost w-full text-xs ' +
                      (canTest ? '' : 'opacity-40 cursor-not-allowed')}
                disabled={!canTest || busy === p.name}
                onClick={() => test(p.name)}
                title={canTest
                  ? `Open a probe through ${p.label} and check the IP, country and ISP it returned.`
                  : `Fill ${p.label} username AND password first, then Save.`}>
                {busy === p.name ? 'Testing…' : `Test ${p.label}`}
              </button>
              {r && (
                <div className={'text-[10px] p-1 rounded ' +
                    (r.ok ? 'bg-emerald-950 text-emerald-200'
                          : 'bg-red-950 text-red-200')}>
                  {r.ok
                    ? <>✓ {r.ip}<br/>{r.actual_country || '?'} · {r.isp
                        ? r.isp.slice(0, 20) : ''}</>
                    : <>✗ {(r.error || (r.issues && r.issues[0])
                           || 'failed').slice(0, 80)}
                       {r.hint && (
                         <div className="mt-1 pt-1 border-t
                                         border-red-800 text-[9px]
                                         leading-tight">
                           {r.hint}
                         </div>
                       )}</>}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
