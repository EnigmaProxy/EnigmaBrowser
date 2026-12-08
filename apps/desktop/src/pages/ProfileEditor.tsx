import { MapPin } from "lucide-react";
import { useState } from "react";
import { Badge, Button, Callout, Drawer, ErrorState, Field, TagInput, ToggleRow, useToast } from "../components/ui";
import { PERMISSIONS, WEBRTC_POLICIES } from "../lib/constants";
import { useData } from "../lib/data";
import { useCommand } from "../lib/hooks";
import { run, type Params } from "../lib/ipc";
import type { ExitLocation, Profile, WebRtcPolicy } from "../lib/types";

type Tab = "general" | "network" | "browser" | "permissions";

interface Form {
  name: string; folder: string; tags: string[]; notes: string; proxy: string;
  locale: string; timezone: string; viewport: string; webrtc: WebRtcPolicy; headless: boolean;
  startUrl: string; blockThirdParty: boolean; permissions: string[]; matchLocation: boolean; browser: string;
}

const MANAGED = "chrome-for-testing";

function fromProfile(p: Profile | null, defaultFolder: string): Form {
  const s = p?.settings;
  return {
    name: p?.name ?? "", folder: p?.folder ?? defaultFolder, tags: p?.tags ?? [], notes: p?.notes ?? "", proxy: p?.proxy_id ?? "",
    locale: s?.locale ?? "", timezone: s?.timezone_id ?? "", viewport: s?.viewport ? `${s.viewport.width}x${s.viewport.height}` : "",
    webrtc: s?.webrtc_policy ?? "auto", headless: s?.headless ?? false, startUrl: s?.start_url ?? "",
    blockThirdParty: s?.block_third_party_cookies ?? true, permissions: s?.permissions ?? [],
    matchLocation: s?.match_proxy_location ?? false, browser: s?.browser ?? "",
  };
}

// Mirrors the SDK rule (1–64 chars, no slashes/control characters) plus the CLI argv rule (no leading '-').
const NAME_RE = /^(?![-\s])[^\u0000-\u001f/\\]{1,64}$/;

function validate(f: Form): Partial<Record<keyof Form, string>> {
  const e: Partial<Record<keyof Form, string>> = {};
  if (!NAME_RE.test(f.name.trim())) e.name = "1–64 characters, no slashes, and must not start with '-'.";
  if (f.folder.startsWith("-")) e.folder = "Folder must not start with '-'.";
  if (f.viewport && !/^\d{3,5}x\d{3,5}$/.test(f.viewport)) e.viewport = "Use WIDTHxHEIGHT, e.g. 1366x768.";
  if (f.startUrl && !/^https?:\/\//.test(f.startUrl)) e.startUrl = "Must start with http:// or https://.";
  if (f.locale && !/^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$/.test(f.locale)) e.locale = "Use a BCP 47 tag such as en-US.";
  if (f.timezone && !/^[A-Za-z_]+(\/[A-Za-z0-9_+-]+)*$/.test(f.timezone)) e.timezone = "Use an IANA zone such as Europe/Berlin.";
  return e;
}

export function ProfileEditor({ profile, folders, defaultFolder, onClose, onSaved }:
  { profile: Profile | null; folders: string[]; defaultFolder: string; onClose: () => void; onSaved: () => void }) {
  const toast = useToast();
  const { proxies, runningIds } = useData();
  const [tab, setTab] = useState<Tab>("general");
  const [form, setForm] = useState<Form>(() => fromProfile(profile, defaultFolder));
  const [saving, setSaving] = useState(false);
  const [touched, setTouched] = useState(false);
  const errors = validate(form);
  const set = <K extends keyof Form>(key: K, value: Form[K]) => setForm((f) => ({ ...f, [key]: value }));
  const running = profile ? runningIds.has(profile.id) : false;

  const save = async () => {
    setTouched(true);
    const firstError = Object.keys(errors)[0];
    if (firstError) {
      setTab(["name", "folder", "tags", "notes"].includes(firstError) ? "general" : "browser");
      return;
    }
    setSaving(true);
    const common: Params = {
      tags: form.tags, webrtc_policy: form.webrtc, headless: form.headless, permissions: form.permissions,
      third_party_cookies: form.blockThirdParty ? "block" : "allow",
      match_proxy_location: form.matchLocation ? "on" : "off",
    };
    const opt = (v: string) => (v.trim() ? v.trim() : undefined);
    try {
      if (profile) {
        await run("profiles.update", {
          ...common, name: profile.name, new_name: form.name.trim() !== profile.name ? form.name.trim() : undefined,
          folder: form.folder.trim(), notes: form.notes, proxy: form.proxy, locale: form.locale, timezone: form.timezone,
          viewport: form.viewport, start_url: form.startUrl, browser: form.browser,
          clear_tags: form.tags.length === 0, clear_permissions: form.permissions.length === 0,
        });
        toast.success("Profile saved", running ? "Changes apply the next time the profile is launched." : undefined);
      } else {
        await run("profiles.create", {
          ...common, name: form.name.trim(), folder: opt(form.folder), notes: opt(form.notes), proxy: opt(form.proxy),
          locale: opt(form.locale), timezone: opt(form.timezone), viewport: opt(form.viewport), start_url: opt(form.startUrl),
          browser: opt(form.browser),
        });
        toast.success(`Created ${form.name.trim()}`);
      }
      onSaved();
    } catch (err) {
      toast.error("Could not save profile", (err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const show = (k: keyof Form) => (touched ? errors[k] : undefined);
  const policy = WEBRTC_POLICIES.find((p) => p.value === form.webrtc);

  return (
    <Drawer title={profile ? `Edit ${profile.name}` : "New profile"} sub={profile ? `ID ${profile.id}` : "An isolated browser identity"}
      onClose={onClose}
      tabs={
        <div className="tabs">
          {(["general", "network", "browser", "permissions"] as Tab[]).map((t) => (
            <button key={t} className={tab === t ? "on" : ""} onClick={() => setTab(t)}>{t[0]!.toUpperCase() + t.slice(1)}</button>
          ))}
        </div>
      }
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" loading={saving} onClick={() => void save()}>{profile ? "Save changes" : "Create profile"}</Button></>}>
      {running && <div style={{ marginBottom: 14 }}><Callout tone="warning">This profile is running. Changes take effect on the next launch.</Callout></div>}

      {tab === "general" && (
        <div className="form-grid">
          <Field label="Name" className="full" error={show("name")}>
            <input className={`input ${show("name") ? "invalid" : ""}`} value={form.name} maxLength={64} autoFocus onChange={(e) => set("name", e.target.value)} />
          </Field>
          <Field label="Folder" hint="Group related profiles." error={show("folder")}>
            <input className="input" list="eb-folders" value={form.folder} maxLength={128} placeholder="e.g. Clients" onChange={(e) => set("folder", e.target.value)} />
            <datalist id="eb-folders">{folders.map((f) => <option key={f} value={f} />)}</datalist>
          </Field>
          <Field label="Tags" hint="Press Enter to add.">
            <TagInput value={form.tags} onChange={(v) => set("tags", v)} placeholder="Add tag" />
          </Field>
          <Field label="Notes" className="full">
            <textarea className="textarea" value={form.notes} maxLength={2000} onChange={(e) => set("notes", e.target.value)} />
          </Field>
        </div>
      )}

      {tab === "network" && (
        <div className="stack">
          <Field label="Proxy" hint="Each profile routes all traffic through its own proxy. Manage proxies on the Proxies page.">
            <select className="select" value={form.proxy} onChange={(e) => set("proxy", e.target.value)}>
              <option value="">Direct connection (no proxy)</option>
              {(proxies ?? []).map((p) => <option key={p.id} value={p.id}>{p.name} — {p.scheme}://{p.host}:{p.port}</option>)}
            </select>
          </Field>
          <Field label="WebRTC IP handling" hint={policy?.hint}>
            <select className="select" value={form.webrtc} onChange={(e) => set("webrtc", e.target.value as WebRtcPolicy)}>
              {WEBRTC_POLICIES.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
            </select>
          </Field>
          <div>
            <ToggleRow title="Match language and time zone to the proxy" on={form.matchLocation} onChange={(v) => set("matchLocation", v)}
              disabled={!form.proxy && !form.matchLocation}
              hint={form.proxy
                ? "Before each launch, one request through the proxy finds where it exits; an empty locale and time zone are filled to match. Values you set on the Browser tab win."
                : "Choose a proxy first."} />
            {form.matchLocation && form.proxy && <LocationPreview proxyId={form.proxy} />}
          </div>
          <Callout>
            With a proxy attached, local DNS resolution is blocked and hostnames are resolved by the proxy. Run Diagnostics to verify
            leak protection for a saved proxy.
          </Callout>
        </div>
      )}

      {tab === "browser" && (
        <div className="form-grid">
          <BrowserChoice value={form.browser} onChange={(v) => set("browser", v)} />
          <Field label="Locale" hint={form.matchLocation ? "BCP 47, e.g. en-US. Empty = the proxy's location (Network tab)." : "BCP 47, e.g. en-US. Empty = system."} error={show("locale")}>
            <input className="input" value={form.locale} maxLength={35} placeholder="en-US" onChange={(e) => set("locale", e.target.value)} />
          </Field>
          <Field label="Timezone" hint={`IANA zone. Empty = ${form.matchLocation ? "the proxy's location" : "system"}. On Windows, visible windows always use the system time zone; headless sessions apply this.`} error={show("timezone")}>
            <input className="input" value={form.timezone} maxLength={64} placeholder="Europe/Berlin" onChange={(e) => set("timezone", e.target.value)} />
          </Field>
          <Field label="Window / viewport size" hint="WIDTHxHEIGHT. Window size for visible windows, viewport for headless sessions. Empty = default." error={show("viewport")}>
            <input className="input" value={form.viewport} placeholder="1366x768" onChange={(e) => set("viewport", e.target.value.toLowerCase())} />
          </Field>
          <Field label="Start page" hint="Opened when the profile launches." error={show("startUrl")}>
            <input className="input" value={form.startUrl} maxLength={2048} placeholder="https://" onChange={(e) => set("startUrl", e.target.value)} />
          </Field>
          <div className="full">
            <ToggleRow title="Block third-party cookies" hint="Recommended. Prevents cross-site tracking cookies." on={form.blockThirdParty} onChange={(v) => set("blockThirdParty", v)} />
            <ToggleRow title="Headless by default" hint="Run without a visible window (automation)." on={form.headless} onChange={(v) => set("headless", v)} />
          </div>
        </div>
      )}

      {tab === "permissions" && (
        <div className="stack">
          <div className="muted small">Permissions granted to every site without prompting in headless sessions. Visible windows open as a normal browser and ask as usual.</div>
          <div className="chips">
            {PERMISSIONS.map((perm) => {
              const on = form.permissions.includes(perm);
              return (
                <button key={perm} type="button" className={`chip ${on ? "on" : ""}`}
                  onClick={() => set("permissions", on ? form.permissions.filter((x) => x !== perm) : [...form.permissions, perm])}>
                  {perm}
                </button>
              );
            })}
          </div>
        </div>
      )}
    </Drawer>
  );
}

/** Which browser runs the profile: the app default, Chrome for Testing, or one installed on this PC. */
function BrowserChoice({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const system = useCommand("browsers.system");
  const version = useCommand("version");
  const installed = system.data ?? [];
  const active = version.data?.active_browser;
  const activeName = active ? (active.kind === "custom" ? "custom executable" : active.name) : null;
  const chosen = installed.find((b) => b.id === value);
  const missing = value !== "" && value !== MANAGED && system.data !== undefined && !chosen;
  return (
    <Field label="Browser" className="full"
      hint={value === "" ? "The browser chosen on Browser & updates. Every profile keeps its own data folder, whichever browser runs it."
        : value === MANAGED ? "The Chrome for Testing runtime downloaded by EnigmaBrowser (installed on first launch if needed)."
          : "This profile always opens in this browser, with its own data folder. Your everyday profile in that browser is not used."}>
      <select className="select" value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">Default{activeName ? ` (${activeName})` : ""}</option>
        <option value={MANAGED}>Chrome for Testing</option>
        {installed.map((b) => <option key={b.id} value={b.id}>{b.name}{b.version ? ` ${b.version}` : ""}</option>)}
        {missing && <option value={value}>{value} (not installed on this PC)</option>}
      </select>
      {chosen?.notes.map((n) => <div key={n} className="field-hint">{n}.</div>)}
      {missing && <div style={{ marginTop: 8 }}><Callout tone="warning">This browser is not installed on this PC, so the profile will not launch here. Pick another one.</Callout></div>}
    </Field>
  );
}

/** "Check location": runs the same lookup a launch would, through the selected saved proxy, on request only. */
function LocationPreview({ proxyId }: { proxyId: string }) {
  const [state, setState] = useState<{ id: string; loc?: ExitLocation; error?: string } | null>(null);
  const [loading, setLoading] = useState(false);
  const current = state?.id === proxyId ? state : null;
  const check = async () => {
    setLoading(true);
    try {
      setState({ id: proxyId, loc: await run("proxies.locate", { name: proxyId }) });
    } catch (err) {
      setState({ id: proxyId, error: (err as Error).message });
    } finally {
      setLoading(false);
    }
  };
  const loc = current?.loc;
  return (
    <div className="stack" style={{ gap: 8, marginTop: 8 }}>
      <div className="row" style={{ gap: 8 }}>
        <Button size="sm" icon={<MapPin size={13} />} loading={loading} onClick={() => void check()}>{current ? "Check again" : "Check location"}</Button>
        {loc && (
          <span className="small">
            {[loc.city, loc.region, loc.country].filter(Boolean).join(", ") || loc.country_code}
            <span className="muted"> · exit IP <span className="mono">{loc.ip}</span></span>
          </span>
        )}
      </div>
      {loc && (
        <div className="row" style={{ gap: 6 }}>
          <Badge tone={loc.locale ? "accent" : undefined}>Language {loc.locale ?? "unchanged"}</Badge>
          <Badge tone={loc.timezone_id ? "accent" : undefined}>Time zone {loc.timezone_id ?? "unchanged"}</Badge>
        </div>
      )}
      {loc?.notes.map((n) => <div key={n} className="field-hint">{n}</div>)}
      {current?.error && <ErrorState error={current.error} />}
      {loc && <div className="field-hint">A rotating proxy can exit elsewhere on the next connection; launches look it up again.</div>}
    </div>
  );
}
