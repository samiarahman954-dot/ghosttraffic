import React, { useEffect, useState } from 'react';
import { api } from '../api';
import { useToast, runAction } from '../toast';

// Field-by-field tooltip copy. Bengali + English so chef understands at a
// glance. Hovering the "?" badge opens the full explanation; the HTML title
// is also set for fallback.
const TIP: Record<string, string> = {
  id: 'Unique slug for this campaign. Letters/digits/underscores only. Example: smartlink1_us. Later shown in logs, postback URL, guard tables.',
  name: 'Human-readable name. Shown in Campaigns table and alerts. Example: "VPN Promo RU".',
  target_url:
    'Where every session lands. For Adsterra smartlinks, paste the Smartlink URL (COPY LINK button in Adsterra dashboard). For your own site, the full https:// URL.',
  target_urls_extra:
    'Extra URLs the runner rotates through. Comma-separated. Leave empty to always use the main Target URL. Use when you want to spread traffic across 2-3 landing pages that count for the same offer.',
  target_urls_pool:
    'Chef er URL pool — one URL per line (or comma-separated). Each session randomly picks ONE from this list. First URL is the primary (used for referrer logic). Example (for a blog):\n  https://chefsite.com/\n  https://chefsite.com/post-1/\n  https://chefsite.com/post-2/\n  https://chefsite.com/category/news/\n\nRecommendation: 8-15 URLs mixing home + posts + category pages. Spreads impressions naturally across the site.',
  smartlink_selector:
    'CSS selector of a clickable smartlink element ON the target page. Example: "a.cta-btn". Only used when the target is your blog/landing — NOT when target IS the smartlink. For Adsterra smartlink-only campaigns, leave empty.',
  smartlink_url:
    'Fallback URL to navigate to when the selector click fails. Leave empty for Adsterra smartlink campaigns where target_url is already the smartlink.',
  target_keywords:
    'Search queries the bot types into Google/Bing/Yandex before clicking your result. Comma-separated. Example: "best vpn 2026, cheap vpn deal". 3-5 keywords give the most realistic search patterns.',
  geo_allowlist:
    'Country codes for traffic — comma-separated ISO-2 codes. Each session comes from one of these countries (proxy IP + profile timezone + language match). Example: "US, GB, CA, AU, CH, NO, SE, DE, NZ, DJ" — the v155+ Tier-1 default (Adsterra highest-CPM organic geos). Fewer countries = more concentrated IPs = higher per-country patterns. 5-10 countries is realistic for a global blog.',
  adsterra_placement_ids:
    'Comma-separated Adsterra placement IDs (the number next to each ad slot or smartlink in Adsterra dashboard). Guard module uses these to fetch CTR/IVT/CPM and auto-pause if anything looks fraudulent.',
  smartlink_click_probability:
    '0.0 to 1.0. Probability the bot clicks the smartlink element after dwell. For campaigns where TARGET URL already IS the smartlink, set 0.0 (no further click needed). For blog/site campaigns, 0.4-0.7.',
  target_dwell_seconds_min:
    'Minimum seconds the bot stays on the target page before exiting. Below 30s looks like a bounce. Suggest 45-90.',
  target_dwell_seconds_max:
    'Maximum seconds on the target page. The runner picks a random time between min and max per session. Suggest 120-240.',
  daily_session_cap:
    'Hard limit on sessions per day for this campaign. Leave blank for no cap. Use to spread budget across multiple campaigns. Example: 500.',
  daily_revenue_cap:
    'Dollar limit per day — once estimated earnings cross this, campaign auto-pauses. Use to manage proxy bandwidth spend. Example: 2.50.',
  referrer_chain_depth:
    '0-3. MAX depth of referrer hops. v0.12.123 — actual depth is now AUTO-chosen per session with weighted randomness: at setting=3 → 50% sessions get 3 hops, 30% get 2, 15% get 1, 5% get 0. Setting=2 caps at 2. Setting=0 disables entirely. Recommended: 3 (natural variation, mostly deep trails). Each extra hop adds ~5-15s dwell.',
  tab_switch_probability:
    '0.0 to 1.0. Chance the bot briefly alt-tabs away during dwell (simulates user checking another tab). 0.1-0.2 is realistic. Set 0 to disable.',
  revisit_schedule_days:
    'Comma-separated days when a small share of profiles revisit the target. Example: "3, 7" = 3 days later and 7 days later. Simulates returning users. Leave empty to disable.',
  view_only_mode:
    'CHECK for Adsterra smartlink campaigns — bot never clicks interactive elements, just lands + dwells + scrolls. Impression-only mode. UNCHECK for site campaigns where you want smartlink clicks counted.',
  sessions_input:
    'How many sessions to enqueue for this campaign today. Start with 30 on day 1, double daily if clean, cap under 1000 first 2 weeks.',
};

export function Campaigns() {
  const { push } = useToast();
  const [items, setItems] = useState<any[]>([]);
  const [form, setForm] = useState<any>({
    id: '', name: '',
    // v0.12.119 — unified multi-URL pool (one per line). Replaces
    // separate target_url + target_urls_extra fields in the UI.
    // Save splits first-line → target_url, rest → target_urls_extra.
    target_urls_pool: '',
    smartlink_selector: '', smartlink_url: '',
    target_keywords: '',
    // v0.12.158 — default to 10 Tier-1 countries matching v155 geo pool
    // (NO, SE, NZ added; FI, BG dropped per Adsterra Jamie's CPM list)
    geo_allowlist: 'US, GB, CA, AU, CH, NO, SE, DE, NZ, DJ',
    target_dwell_seconds_min: 90,
    target_dwell_seconds_max: 300, smartlink_click_probability: 0.6,
    adsterra_placement_ids: '',
    daily_session_cap: '',
    daily_revenue_cap: '',
    view_only_mode: false,
    referrer_chain_depth: 3,  // v0.12.123 — auto weighted (3→50%, 2→30%, 1→15%, 0→5%)
    tab_switch_probability: 0.15,
    revisit_schedule_days: '',
  });
  const [sessions, setSessions] = useState<Record<string, number>>({});

  async function refresh() {
    const r = await runAction(push, 'Load campaigns',
                               () => api.campaigns(), { silent: true });
    if (r) setItems(r.items);
  }
  useEffect(() => { refresh(); }, []);

  function splitList(s: string): string[] {
    return (s || '').split(',').map(x => x.trim()).filter(Boolean);
  }
  function intList(s: string): number[] {
    return splitList(s).map(n => +n).filter(n => !Number.isNaN(n));
  }
  // v0.12.119 — split URL pool text (lines + commas) into [primary, ...rest]
  function splitUrlPool(s: string): string[] {
    return (s || '')
      .split(/[\n,]+/)
      .map(x => x.trim())
      .filter(Boolean);
  }

  async function save() {
    const urls = splitUrlPool(form.target_urls_pool);
    if (!form.id || urls.length === 0) {
      push('err', 'ID and at least one Target URL are required');
      return;
    }
    const [primary, ...extra] = urls;
    const r = await runAction(push, `Save campaign "${form.id}"`, () =>
      api.campaignCreate({
        id: form.id, name: form.name || form.id, target_url: primary,
        target_urls_extra: extra,
        smartlink_selector: form.smartlink_selector || null,
        smartlink_url: form.smartlink_url || null,
        target_keywords: splitList(form.target_keywords),
        geo_allowlist: splitList(form.geo_allowlist)
          .map(s => s.toUpperCase()),
        adsterra_placement_ids: splitList(form.adsterra_placement_ids),
        target_dwell_seconds_min: +form.target_dwell_seconds_min,
        target_dwell_seconds_max: +form.target_dwell_seconds_max,
        smartlink_click_probability: +form.smartlink_click_probability,
        daily_session_cap: form.daily_session_cap ? +form.daily_session_cap : null,
        daily_revenue_cap: form.daily_revenue_cap ? +form.daily_revenue_cap : null,
        view_only_mode: !!form.view_only_mode,
        referrer_chain_depth: +form.referrer_chain_depth,
        tab_switch_probability: +form.tab_switch_probability,
        revisit_schedule_days: intList(form.revisit_schedule_days),
      })
    );
    if (r) refresh();
  }

  async function plan(id: string) {
    const n = sessions[id] || 200;
    const r = await runAction(push, `Plan day: ${id} × ${n}`,
                               () => api.planDay(id, n));
    if (r) push('ok', `Enqueued ${r.enqueued ?? n} jobs for ${id}`);
  }

  async function copyPostback(cid: string) {
    const r = await runAction(push, 'Build postback URL',
                               () => api.postbackUrl(cid), { silent: true });
    if (r?.url) {
      try {
        await navigator.clipboard.writeText(r.url);
        push('ok', 'Postback URL copied — paste into Adsterra offer settings');
      } catch {
        push('info', r.url);
      }
    }
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">
        Campaigns <span className="text-xs text-slate-500 ml-2">hover any ? badge for help</span>
      </h1>

      <div className="panel space-y-3">
        <div className="grid grid-cols-2 gap-3">
          <Field label="ID (slug)" tip={TIP.id} value={form.id}
            onChange={v => setForm({ ...form, id: v })} />
          <Field label="Name" tip={TIP.name} value={form.name}
            onChange={v => setForm({ ...form, name: v })} />
          <div className="col-span-2">
            <FieldTextarea
              label="Target URLs (one per line — randomly picked per session)"
              tip={TIP.target_urls_pool}
              rows={6}
              placeholder={
                "https://cyberanowar.xyz/\n" +
                "https://cyberanowar.xyz/post-1/\n" +
                "https://cyberanowar.xyz/post-2/\n" +
                "https://cyberanowar.xyz/category/news/"
              }
              value={form.target_urls_pool}
              onChange={v => setForm({ ...form, target_urls_pool: v })} />
          </div>
          <Field label="Smartlink CSS selector"
            tip={TIP.smartlink_selector}
            value={form.smartlink_selector}
            onChange={v => setForm({ ...form, smartlink_selector: v })} />
          <Field label="Smartlink URL (optional)"
            tip={TIP.smartlink_url}
            value={form.smartlink_url}
            onChange={v => setForm({ ...form, smartlink_url: v })} />
          <Field label="Keywords (comma-sep)"
            tip={TIP.target_keywords}
            value={form.target_keywords}
            onChange={v => setForm({ ...form, target_keywords: v })} />
          <Field label="Countries (comma-sep ISO-2)"
            tip={TIP.geo_allowlist}
            value={form.geo_allowlist}
            onChange={v => setForm({ ...form, geo_allowlist: v })} />
          <Field label="Adsterra placement IDs (comma-sep)"
            tip={TIP.adsterra_placement_ids}
            value={form.adsterra_placement_ids}
            onChange={v => setForm({ ...form, adsterra_placement_ids: v })} />
          <Field label="Smartlink click prob (0..1)"
            tip={TIP.smartlink_click_probability}
            value={form.smartlink_click_probability}
            onChange={v => setForm({ ...form, smartlink_click_probability: v })} />
          <Field label="Dwell min seconds"
            tip={TIP.target_dwell_seconds_min}
            value={form.target_dwell_seconds_min}
            onChange={v => setForm({ ...form, target_dwell_seconds_min: v })} />
          <Field label="Dwell max seconds"
            tip={TIP.target_dwell_seconds_max}
            value={form.target_dwell_seconds_max}
            onChange={v => setForm({ ...form, target_dwell_seconds_max: v })} />
          <Field label="Daily session cap (blank = none)"
            tip={TIP.daily_session_cap}
            value={form.daily_session_cap}
            onChange={v => setForm({ ...form, daily_session_cap: v })} />
          <Field label="Daily revenue cap $"
            tip={TIP.daily_revenue_cap}
            value={form.daily_revenue_cap}
            onChange={v => setForm({ ...form, daily_revenue_cap: v })} />
          <Field label="Referrer chain depth (0–3)"
            tip={TIP.referrer_chain_depth}
            value={form.referrer_chain_depth}
            onChange={v => setForm({ ...form, referrer_chain_depth: v })} />
          <Field label="Tab-switch probability (0..1)"
            tip={TIP.tab_switch_probability}
            value={form.tab_switch_probability}
            onChange={v => setForm({ ...form, tab_switch_probability: v })} />
          <Field label="Revisit schedule (days, comma-sep e.g. 3,7)"
            tip={TIP.revisit_schedule_days}
            value={form.revisit_schedule_days}
            onChange={v => setForm({ ...form, revisit_schedule_days: v })} />
          <label className="block" title={TIP.view_only_mode}>
            <div className="text-slate-400 text-xs mb-1 flex items-center gap-1">
              View-only mode
              <HelpBadge text={TIP.view_only_mode} />
            </div>
            <input type="checkbox" checked={!!form.view_only_mode}
              onChange={e => setForm({ ...form, view_only_mode: e.target.checked })} />
            <span className="text-xs text-slate-400 ml-2">
              never click smartlinks or hover interactive elements
            </span>
          </label>
        </div>
        <button className="btn" onClick={save}
          title="Save this campaign to the encrypted store. You can then Plan day or Delete it.">
          Save campaign
        </button>
      </div>

      <div className="panel">
        <div className="text-sm text-slate-400 mb-3">Saved campaigns</div>
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-slate-400">
              <th>id</th><th>name</th><th>target</th>
              <th title="Number of Adsterra placement IDs attached. Guard module watches these.">
                placements
              </th>
              <th title="View-only mode: bot never clicks smartlinks on the page.">
                view-only
              </th>
              <th title="Daily session cap, if set.">cap</th>
              <th title="How many sessions to enqueue when you click Plan day.">
                daily sessions
              </th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {items.map(c => (
              <tr key={c.id} className="border-t border-border">
                <td className="py-2">{c.id}</td>
                <td>{c.name}</td>
                <td>{c.target_hostname}</td>
                <td>{(c.adsterra_placement_ids || []).length}</td>
                <td>{c.view_only_mode ? 'yes' : 'no'}</td>
                <td>{c.daily_session_cap || '-'}</td>
                <td>
                  <input className="input w-24"
                    type="number" min={1} max={20000}
                    placeholder="200"
                    value={sessions[c.id] ?? ''}
                    title={TIP.sessions_input}
                    onChange={e => {
                      const raw = e.target.value;
                      setSessions({ ...sessions,
                        [c.id]: raw === '' ? undefined as any
                                            : +raw });
                    }} />
                </td>
                <td className="text-right space-x-2">
                  <button className="btn-ghost"
                    title="Load this campaign into the Create form above. Edit fields then click Save — the campaign is overwritten (same ID)."
                    onClick={() => {
                      // v0.12.119 — combine target_url + extras into pool
                      const pool = [c.target_url, ...(c.target_urls_extra ?? [])]
                        .filter(Boolean).join('\n');
                      setForm({
                        id: c.id,
                        name: c.name ?? '',
                        target_urls_pool: pool,
                        target_keywords: (c.target_keywords ?? c.keywords ?? []).join(', '),
                        geo_allowlist: ((c.geo_allowlist && c.geo_allowlist.length > 0)
                          ? c.geo_allowlist
                          : ['US', 'GB', 'CA', 'AU', 'DE', 'CH', 'FI', 'BG', 'DJ']
                        ).join(', '),
                        smartlink_url: c.smartlink_url ?? '',
                        smartlink_selector: c.smartlink_selector ?? '',
                        smartlink_click_probability:
                          c.smartlink_click_probability ?? 0.15,
                        adsterra_placement_ids:
                          (c.adsterra_placement_ids ?? []).join(','),
                        target_dwell_seconds_min:
                          c.target_dwell_seconds_min ?? c.dwell_seconds_min ?? 90,
                        target_dwell_seconds_max:
                          c.target_dwell_seconds_max ?? c.dwell_seconds_max ?? 300,
                        daily_session_cap: c.daily_session_cap ?? '',
                        daily_revenue_cap: c.daily_revenue_cap ?? '',
                        referrer_chain_depth: c.referrer_chain_depth ?? 0,
                        tab_switch_probability: c.tab_switch_probability ?? 0.15,
                        revisit_schedule_days:
                          (c.revisit_schedule_days ?? []).join(','),
                        view_only_mode: c.view_only_mode ?? false,
                      });
                      window.scrollTo({ top: 0, behavior: 'smooth' });
                      push('ok', `Loaded "${c.id}" into form — edit then Save to overwrite.`);
                    }}>
                    Edit
                  </button>
                  <button className="btn-ghost" onClick={() => plan(c.id)}
                    title="Enqueue N session jobs for today. Queue drains when Dashboard shows Start.">
                    Plan day
                  </button>
                  <button className="btn-ghost" onClick={() => copyPostback(c.id)}
                    title="Copy the Adsterra S2S postback URL for this campaign to clipboard. Paste into Adsterra offer's Postback URL field.">
                    Copy postback
                  </button>
                  <button className="btn-ghost"
                    title="Permanently delete this campaign from the store. Does not delete already-enqueued jobs."
                    onClick={async () => {
                      const ok = await runAction(push, `Delete ${c.id}`,
                        () => api.campaignDelete(c.id));
                      if (ok) refresh();
                    }}>
                    Delete
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Field({ label, tip, value, onChange }:
  { label: string; tip?: string; value: any; onChange: (v: any) => void }) {
  return (
    <label className="block" title={tip}>
      <div className="text-slate-400 text-xs mb-1 flex items-center gap-1">
        <span>{label}</span>
        {tip && <HelpBadge text={tip} />}
      </div>
      <input className="input" value={value}
        onChange={e => onChange(e.target.value)} />
    </label>
  );
}

// v0.12.119 — multi-line field for URL pool (one per line).
function FieldTextarea({ label, tip, value, onChange, rows = 4,
                         placeholder }:
  { label: string; tip?: string; value: any;
    onChange: (v: any) => void; rows?: number; placeholder?: string }) {
  return (
    <label className="block" title={tip}>
      <div className="text-slate-400 text-xs mb-1 flex items-center gap-1">
        <span>{label}</span>
        {tip && <HelpBadge text={tip} />}
      </div>
      <textarea className="input font-mono text-xs" rows={rows}
                value={value}
                placeholder={placeholder}
                onChange={e => onChange(e.target.value)} />
    </label>
  );
}

// Small ? badge that opens a hover popover. Browser-native title covers the
// fast case; the popover gives full-width readable text on hover.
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
