import { Check, ExternalLink, Eye, EyeOff, Info, KeyRound, MapPin, Package, RefreshCw, Save, Server, Trash2, Wand2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { LocationPicker } from "../components/LocationPicker";
import { Badge, Button, Callout, Card, CopyButton, ErrorState, Field, Loading, Modal, PageHeader, ToggleRow, useConfirm, useToast } from "../components/ui";
import { REFERRAL_URL } from "../lib/constants";
import { useData } from "../lib/data";
import { useCommand } from "../lib/hooks";
import { openExternal, run } from "../lib/ipc";
import {
  COUNTRY_RE, describeTargeting, LOCATION_RE, locationProductFor, targetingFor, useLocations,
  type LocationList, type LocationProduct,
} from "../lib/locations";
import { dateTime, timeUntil } from "../lib/format";
import { isRetired, splitPackages, STATUS_LABEL, STATUS_TONE } from "../lib/packages";
import { parseProxyString } from "../lib/proxyString";
import type { CustomerPackage, GeneratedProxies } from "../lib/types";

export function EnigmaProxyPage() {
  const keyState = useCommand("enigmaproxy.has_api_key");
  const hasKey = keyState.data === "present";

  return (
    <>
      <PageHeader title="EnigmaProxy" sub="Your EnigmaProxy packages and proxies, fetched from the official Customer API with your API key."
        actions={<Button icon={<ExternalLink size={15} />} onClick={() => void openExternal(REFERRAL_URL)}>View plans</Button>} />
      <AccountBar hasKey={hasKey} loading={keyState.loading} error={keyState.error} reload={keyState.reload} />
      <PackagesCard hasKey={hasKey} />
    </>
  );
}

/** API key status and actions, and the documented Customer API endpoints this page uses, in one slim bar. */
function AccountBar({ hasKey, loading, error, reload }: { hasKey: boolean; loading: boolean; error?: string; reload: () => Promise<void> }) {
  const caps = useCommand("enigmaproxy.capabilities");
  const available = caps.data ? Object.entries(caps.data).filter(([, v]) => v).map(([k]) => k.replace(/_/g, " ")) : [];
  const toast = useToast();
  const confirm = useConfirm();
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState("");
  const [saving, setSaving] = useState(false);
  const save = async () => {
    setSaving(true);
    try {
      await run("enigmaproxy.set_api_key", { api_key: value.trim() });
      setValue("");
      setEditing(false);
      toast.success("API key saved", "Stored in the OS credential store.");
      await reload();
    } catch (err) {
      toast.error("Could not store API key", (err as Error).message);
    } finally {
      setSaving(false);
    }
  };
  const remove = async () => {
    if (!(await confirm({ title: "Remove API key?", message: "The key is deleted from the OS credential store.", danger: true, confirmLabel: "Remove" }))) return;
    try {
      await run("enigmaproxy.delete_api_key");
      toast.success("API key removed");
      await reload();
    } catch (err) {
      toast.error("Could not remove API key", (err as Error).message);
    }
  };
  return (
    <section className="card account-bar">
      <div className="account-bar-main">
        <KeyRound size={16} className="account-bar-icon" />
        <div className="account-bar-text">
          <div className="row" style={{ gap: 8 }}>
            <strong>API key</strong>
            {loading ? <span className="faint small">Checking…</span>
              : hasKey ? <Badge tone="success">Stored in OS credential store</Badge> : <Badge tone="warning">Not configured</Badge>}
          </div>
          {error ? <div className="small" style={{ color: "var(--danger)" }}>{error}</div>
            : <div className="cell-sub">{hasKey ? "Sent only to enigmaproxy.net. Never written to disk in plain text." : "Create a key in your EnigmaProxy dashboard to load your packages."}</div>}
        </div>
        <span className="spacer" />
        {hasKey && <Button size="sm" variant="ghost" icon={<Trash2 size={13} />} onClick={() => void remove()}>Remove</Button>}
        <Button size="sm" variant={hasKey ? "default" : "primary"} disabled={loading} onClick={() => setEditing(true)}>{hasKey ? "Replace" : "Add key"}</Button>
      </div>
      {(available.length > 0 || caps.error) && (
        <div className="account-bar-apis">
          <span className="faint">Customer API</span>
          {caps.error ? <span className="small" style={{ color: "var(--danger)" }}>{caps.error}</span>
            : available.map((name) => <Badge key={name}><Check size={11} /> {name}</Badge>)}
        </div>
      )}
      {editing && (
        <Modal title="EnigmaProxy API key" onClose={() => setEditing(false)}
          footer={<><Button variant="ghost" onClick={() => setEditing(false)}>Cancel</Button><Button variant="primary" loading={saving} disabled={!value.trim()} onClick={() => void save()}>Save</Button></>}>
          <Field label="API key" hint="Sent only to https://enigmaproxy.net as a Bearer token.">
            <input className="input mono" type="password" autoComplete="off" value={value} onChange={(e) => setValue(e.target.value)} autoFocus />
          </Field>
        </Modal>
      )}
    </section>
  );
}

const humanize = (value: string | null | undefined) =>
  value ? value.split("_").map((w, i) => (w === "isp" ? "ISP" : i === 0 ? w.charAt(0).toUpperCase() + w.slice(1) : w)).join(" ") : "—";
const proxies = (n: number) => `${n} ${n === 1 ? "proxy" : "proxies"}`;
const day = (iso: string | null | undefined) => (iso ? dateTime(iso) : "—");
const endsLabel = (iso: string) => {
  const left = timeUntil(iso);
  return left === "ended" ? "Ended" : `Ends ${left}`;
};

function StatusBadge({ pkg }: { pkg: CustomerPackage }) {
  if (pkg.details_error) return <Badge tone="warning" title={pkg.details_error}>Details unavailable</Badge>;
  const state = pkg.status ?? "unknown";
  return <Badge tone={STATUS_TONE[state]} title={pkg.status_reason ?? undefined}>{STATUS_LABEL[state]}</Badge>;
}

function PackagesCard({ hasKey }: { hasKey: boolean }) {
  const [packages, setPackages] = useState<CustomerPackage[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [showRetired, setShowRetired] = useState(false);
  const [details, setDetails] = useState<CustomerPackage | null>(null);
  const [generating, setGenerating] = useState<CustomerPackage | null>(null);
  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      // Details give each package's status and end date, so expired plans can be left out of the list.
      setPackages(await run("enigmaproxy.packages", { details: true }));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  };
  const { current, retired } = splitPackages(packages ?? []);
  const shown = showRetired ? [...current, ...retired] : current;
  const open = (p: CustomerPackage) => setGenerating(p);
  return (
    <Card title={<><Package size={15} /> Packages</>} sub="Your packages, from the EnigmaProxy Customer API. Generate proxies, or create ready-to-launch browser profiles from any package. Expired and used-up plans are hidden."
      actions={hasKey && <Button size="sm" variant="primary" icon={<RefreshCw size={13} />} loading={loading} onClick={() => void load()}>{packages ? "Refresh" : "Load packages"}</Button>}>
      {!hasKey ? <Callout>Add your API key to load packages and generate proxy lists.</Callout>
        : error ? <ErrorState error={error} onRetry={() => void load()} />
        : !packages ? <div className="faint small">Packages are fetched only when you ask.</div>
        : packages.length === 0 ? <div className="faint small">This account has no packages.</div> : (
          <div className="stack" style={{ gap: 10 }}>
            {shown.length === 0 ? <div className="faint small">No active packages. Every package on this account has expired or used its bandwidth.</div> : (
              <div className="table-wrap">
                <table className="table">
                  <thead><tr><th>Package</th><th>Status</th><th>Username</th><th /></tr></thead>
                  <tbody>
                    {shown.map((p) => {
                      const retiredRow = isRetired(p);
                      return (
                        <tr key={p.id} className={retiredRow ? "row-retired" : undefined}>
                          <td><div className="mono">{p.id}</div><div className="cell-sub">{humanize(p.product)}</div></td>
                          <td>
                            <StatusBadge pkg={p} />
                            {p.end_date && <div className="cell-sub" title={dateTime(p.end_date)}>{endsLabel(p.end_date)}</div>}
                          </td>
                          <td className="mono ellipsis" style={{ maxWidth: 220 }} title={p.username ?? undefined}>{p.username ?? "—"}</td>
                          <td>
                            <div className="actions">
                              <Button size="sm" variant="ghost" icon={<Info size={13} />} onClick={() => setDetails(p)}>Details</Button>
                              {p.assigned_ips
                                ? <Button size="sm" icon={<Server size={13} />} disabled={retiredRow} title={retiredRow ? p.status_reason ?? undefined : "Use this package's fixed IPs"} onClick={() => open(p)}>Proxies</Button>
                                : <Button size="sm" icon={<Wand2 size={13} />} disabled={retiredRow} title={retiredRow ? p.status_reason ?? undefined : undefined} onClick={() => open(p)}>Generate</Button>}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
            {retired.length > 0 && (
              <div className="row small muted" style={{ gap: 8 }}>
                <span>{retired.length} expired or used-up {retired.length === 1 ? "package" : "packages"} {showRetired ? "shown" : "hidden"}.</span>
                <button type="button" className="link-btn" onClick={() => setShowRetired(!showRetired)}>{showRetired ? "Hide them" : "Show them"}</button>
              </div>
            )}
          </div>
        )}
      {details && <PackageDetails summary={details} onClose={() => setDetails(null)} onUse={() => { setGenerating(details); setDetails(null); }} />}
      {generating && (generating.assigned_ips
        ? <AssignedProxiesModal pkg={generating} onClose={() => setGenerating(null)} />
        : <GenerateModal pkg={generating} onClose={() => setGenerating(null)} />)}
    </Card>
  );
}

function PackageDetails({ summary, onClose, onUse }: { summary: CustomerPackage; onClose: () => void; onUse: () => void }) {
  const [pkg, setPkg] = useState<CustomerPackage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    setError(null);
    try {
      setPkg(await run("enigmaproxy.package", { id: summary.id }));
    } catch (err) {
      setError((err as Error).message);
    }
  }, [summary.id]);
  useEffect(() => {
    void load();
  }, [load]);
  const used = pkg?.used_bandwidth;
  const left = pkg?.remaining_bandwidth;
  const fraction = pkg?.bandwidth_used_fraction;
  const assigned = (pkg ?? summary).assigned_ips === true;
  const retired = pkg ? isRetired(pkg) : isRetired(summary);
  return (
    <Modal wide title={<>Package <span className="mono">{summary.id}</span></>} sub={humanize(summary.product)} onClose={onClose}
      footer={<><Button variant="ghost" onClick={onClose}>Close</Button>
        <Button variant="primary" icon={assigned ? <Server size={14} /> : <Wand2 size={14} />} disabled={retired} title={retired ? (pkg ?? summary).status_reason ?? undefined : undefined} onClick={onUse}>
          {assigned ? "Use proxies" : "Generate proxies"}</Button></>}>
      {error ? <ErrorState error={error} onRetry={() => void load()} /> : !pkg ? <Loading /> : (
        <div className="stack">
          <dl className="kv">
            <dt>Status</dt>
            <dd className="row" style={{ gap: 8 }}><StatusBadge pkg={pkg} />{pkg.status_reason && <span className="muted small">{pkg.status_reason}</span>}</dd>
            <dt>Plan</dt><dd className="mono">{pkg.plan_id ?? "—"}</dd>
            <dt>Location targeting</dt>
            <dd>{locationProductFor(pkg.product ?? summary.product)
              ? <Badge tone="accent">{describeTargeting(targetingFor(locationProductFor(pkg.product ?? summary.product)))}</Badge>
              : <span className="faint">{assigned ? "Not available: each IP has its own fixed location" : "Not available: EnigmaProxy assigns the exit location"}</span>}</dd>
            <dt>Username</dt><dd className="mono">{pkg.username ?? "—"}</dd>
            <dt>Created</dt><dd>{day(pkg.created_at)}</dd>
            <dt>Starts</dt><dd>{day(pkg.start_date)}</dd>
            <dt>Ends</dt><dd>{day(pkg.end_date)}{pkg.end_date && <span className="muted small"> · {timeUntil(pkg.end_date)}</span>}</dd>
            {assigned ? (pkg.proxies?.length ?? 0) > 0 && (<>
              {/* ISP IPs are reached directly; the API's connection.hostname is not where they are served. */}
              <dt>Ports</dt><dd className="mono">HTTP {pkg.connection?.port_http ?? "—"} · SOCKS5 {pkg.socks5_port ?? "not reported"}</dd>
            </>) : pkg.connection && (<>
              <dt>Gateway</dt><dd className="mono">{pkg.connection.hostname ?? "—"}</dd>
              <dt>Ports</dt><dd className="mono">HTTP {pkg.connection.port_http ?? "—"} · SOCKS5 {pkg.connection.port_socks ?? "—"}</dd>
            </>)}
          </dl>
          {!assigned && (used != null || left != null) && (
            <div>
              <div className="row small" style={{ marginBottom: 6 }}>
                <span>Bandwidth</span><span className="spacer" />
                <span className="muted">{used ?? "—"} used · {left ?? "—"} left</span>
              </div>
              {fraction != null && <div className="meter" role="meter" aria-label="Bandwidth used" aria-valuenow={Math.round(fraction * 100)} aria-valuemin={0} aria-valuemax={100}><span style={{ width: `${Math.min(100, fraction * 100)}%` }} /></div>}
              <div className="field-hint" style={{ marginTop: 6 }}>Numbers as returned by the API, which does not state the unit.</div>
            </div>
          )}
          {(pkg.proxies?.length ?? 0) > 0 && (
            <div>
              <div className="small" style={{ marginBottom: 6 }}>{assigned ? "Assigned IPs" : "Assigned proxies"} ({pkg.proxies!.length})</div>
              <pre className="code" style={{ maxHeight: 180, overflow: "auto" }}>{pkg.proxies!.join("\n")}</pre>
              <div className="field-hint" style={{ marginTop: 6 }}>Passwords are hidden. {assigned ? "Use proxies" : "Generate"} to copy them or save them with their passwords in the OS credential store.</div>
            </div>
          )}
          {assigned && pkg.status === "expired" && <Callout tone="warning">No IPs are assigned to this package any more: its plan has ended. Renew it on enigmaproxy.net.</Callout>}
          {(pkg.unparsed_proxies ?? 0) > 0 && <Callout tone="warning">{pkg.unparsed_proxies} proxy entries were not in a recognised format.</Callout>}
        </div>
      )}
    </Modal>
  );
}

const PROXY_LINE_FORMATS = [
  "host:port:username:password",
  "username:password@host:port",
  "host:port@username:password",
  "username:password:host:port",
] as const;
type CopyFormat = "url" | (typeof PROXY_LINE_FORMATS)[number];

/**
 * Re-format a proxy URL from the CLI for display or copying, with the password shown or masked.
 * An entry that cannot be parsed is shown only when passwords are shown, otherwise as a placeholder.
 */
function formatLine(url: string, format: CopyFormat, reveal: boolean): string {
  const p = parseProxyString(url);
  if (!p) return reveal ? url : "(unrecognised line hidden)";
  if (format === "url" && reveal) return url;
  const password = reveal ? p.password : "***";
  if (format === "url") {
    const auth = p.username ? `${encodeURIComponent(p.username)}${p.password ? `:${reveal ? encodeURIComponent(p.password) : "***"}` : ""}@` : "";
    return `${p.scheme}://${auth}${p.host}:${p.port}`;
  }
  const prefix = p.scheme === "http" ? "" : `${p.scheme}://`;
  const values: Record<string, string> = { host: p.host, port: p.port, username: p.username, password };
  return prefix + format.replace(/username|password|host|port/g, (token) => values[token] ?? token);
}

const PREFIX_RE = /^[^\s/\\-][^/\\]{0,59}$/;
type LocationField = "country" | "state" | "city";

/**
 * Country, state and city selection backed by the EnigmaProxy locations lists.
 * `typed` records fields entered as free text (only possible when a list failed to load); those are checked by the CLI.
 */
function useLocationFields(product: LocationProduct | null) {
  const targeting = targetingFor(product);
  const [country, setCountryValue] = useState("");
  const [state, setStateValue] = useState("");
  const [city, setCityValue] = useState("");
  const [typed, setTyped] = useState<Record<LocationField, boolean>>({ country: false, state: false, city: false });
  const countryOk = COUNTRY_RE.test(country);
  const countries = useLocations(targeting.country, "countries", product);
  const states = useLocations(targeting.state && countryOk, "states", product, country);
  const cities = useLocations(targeting.city && countryOk, "cities", product, country, targeting.state && LOCATION_RE.test(state) ? state : undefined);
  const mark = (field: LocationField, picked: boolean) => setTyped((t) => ({ ...t, [field]: !picked }));
  const setCountry = (code: string, picked: boolean) => {
    setCountryValue(picked ? code : code.replace(/[^A-Za-z]/g, "").slice(0, 2).toUpperCase());
    setStateValue("");
    setCityValue("");
    setTyped({ country: !picked, state: false, city: false });
  };
  const setState = (code: string, picked: boolean) => {
    setStateValue(code);
    setCityValue("");
    setTyped((t) => ({ ...t, state: !picked, city: false }));
  };
  const setCity = (code: string, picked: boolean) => {
    setCityValue(code);
    mark("city", picked);
  };
  const reset = () => {
    setCountryValue("");
    setStateValue("");
    setCityValue("");
    setTyped({ country: false, state: false, city: false });
  };
  const valid = (!country || countryOk) && (!state || (LOCATION_RE.test(state) && !!country)) && (!city || (LOCATION_RE.test(city) && !!country));
  const label = (list: LocationList, code: string) => list.items?.find((l) => l.code === code)?.label ?? code;
  const summary = [country && label(countries, country), state && label(states, state), city && label(cities, city)].filter(Boolean).join(" · ");
  return {
    targeting, country, state, city, setCountry, setState, setCity, reset, valid, summary, countries, states, cities,
    /** Every value came from a loaded list, so the CLI does not need to look the package and lists up again. */
    verified: !typed.country && !typed.state && !typed.city,
  };
}
type LocationFields = ReturnType<typeof useLocationFields>;

function LocationPickers({ loc }: { loc: LocationFields }) {
  const needCountry = "Choose a country first";
  return (
    <>
      <LocationPicker label="Country" noun="country" plural="countries" value={loc.country} onChange={loc.setCountry} list={loc.countries}
        placeholder="Any country" hint="Empty = any country." />
      {loc.targeting.state && (
        <LocationPicker label="State / region" noun="state" plural="states" value={loc.state} onChange={loc.setState} list={loc.states}
          placeholder="Any state" disabled={!loc.country} disabledHint={needCountry} hint="Optional. Narrows the city list." />
      )}
      {loc.targeting.city && (
        <LocationPicker label="City" noun="city" plural="cities" value={loc.city} onChange={loc.setCity} list={loc.cities}
          placeholder="Any city" disabled={!loc.country} disabledHint={needCountry}
          hint={loc.state ? "Cities in the chosen state. Small towns may have no free IP at times." : "Optional. Small towns may have no free IP at times."} />
      )}
    </>
  );
}

const slug = (v: string) => v.toLowerCase().replace(/[^a-z0-9]+/g, "");

/**
 * Proxy lines from the API (generated, or an ISP package's fixed IPs): masked view, copy formats, save to Proxies.
 * Mount it with a new `key` per result so the prefix and save state start fresh.
 */
function ProxyResult({ result, pkg, initialPrefix, country, badge, rotating = false }: {
  result: GeneratedProxies; pkg: CustomerPackage; initialPrefix: string; country?: string; badge?: ReactNode;
  /** The proxies rotate (no sticky session): a profile would get a different IP on each launch. */
  rotating?: boolean;
}) {
  const toast = useToast();
  const { reloadProxies, reloadProfiles } = useData();
  // One browser profile per proxy, ready to launch. Off by default for rotating proxies.
  const [makeProfiles, setMakeProfiles] = useState(!rotating);
  const [folder, setFolder] = useState(`EnigmaProxy ${pkg.id}`.slice(0, 128));
  const [matchLocation, setMatchLocation] = useState(true);
  const [createdProfiles, setCreatedProfiles] = useState(0);
  const [reveal, setReveal] = useState(false);
  const [copyFormat, setCopyFormat] = useState<CopyFormat>("url");
  const [prefix, setPrefix] = useState(initialPrefix.slice(0, 60));
  const [saving, setSaving] = useState(false);
  const [savedAs, setSavedAs] = useState<string[]>([]);

  const save = async () => {
    setSaving(true);
    try {
      const product = result.product ?? pkg.product;
      const out = await run("proxies.import", {
        prefix: prefix.trim(), lines: result.proxies.join("\n"), provider: "enigmaproxy", package: pkg.id,
        product: product && /^[A-Za-z0-9_]+$/.test(product) ? product : undefined, country: country || undefined,
        session: !rotating && !pkg.assigned_ips, profiles: makeProfiles,
        folder: makeProfiles && folder.trim() ? folder.trim() : undefined, match_proxy_location: makeProfiles && matchLocation,
      });
      setSavedAs(out.saved);
      setCreatedProfiles(out.profiles.length);
      if (out.profiles.length) {
        toast.success(`Created ${out.profiles.length} ${out.profiles.length === 1 ? "profile" : "profiles"}`,
          `${out.profiles.join(", ")}${folder.trim() ? ` in the folder ${folder.trim()}` : ""}. Launch them from the Profiles page.`);
      } else {
        toast.success(`Saved ${proxies(out.saved.length)} to Proxies`, `${out.saved.join(", ")}. Passwords are in the OS credential store.`);
      }
      await Promise.all([reloadProxies(), out.profiles.length ? reloadProfiles() : Promise.resolve()]);
    } catch (err) {
      toast.error("Could not save proxies", (err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const shown = result.proxies.map((u) => formatLine(u, copyFormat, reveal)).join("\n");
  const full = result.proxies.map((u) => formatLine(u, copyFormat, true)).join("\n");
  const names = prefix.trim()
    ? result.proxies.length === 1 ? prefix.trim() : `${prefix.trim()}-1 … ${prefix.trim()}-${result.proxies.length}`
    : "";
  return (
    <>
      <div className="row" style={{ gap: 8 }}>
        <span className="small">{proxies(result.count)}</span>
        {badge}
        <span className="spacer" />
        <Button size="sm" variant="ghost" icon={reveal ? <EyeOff size={13} /> : <Eye size={13} />} onClick={() => setReveal(!reveal)}>{reveal ? "Hide passwords" : "Show passwords"}</Button>
        <select className="select" style={{ width: "auto" }} aria-label="Copy format" value={copyFormat} onChange={(e) => setCopyFormat(e.target.value as CopyFormat)}>
          <option value="url">scheme://user:pass@host:port</option>
          {PROXY_LINE_FORMATS.map((f) => <option key={f} value={f}>{f}</option>)}
        </select>
      </div>
      <div className="code-wrap">
        <pre className="code" style={{ maxHeight: 220, overflow: "auto" }}>{shown}</pre>
        <CopyButton text={full} />
      </div>
      <div className="field-hint">The copy button copies complete lines, passwords included.</div>
      <div className="card" style={{ padding: 14 }}>
        <div className="row" style={{ gap: 8, marginBottom: 8 }}>
          <Save size={15} /><strong className="small">Save to the app</strong><span className="spacer" />
          {savedAs.length > 0 && <Badge tone="success">Saved: {savedAs.length === 1 ? savedAs[0] : `${savedAs[0]} … ${savedAs[savedAs.length - 1]}`}{createdProfiles ? ` · ${createdProfiles} ${createdProfiles === 1 ? "profile" : "profiles"}` : ""}</Badge>}
        </div>
        <ToggleRow title="Create a browser profile for each proxy" on={makeProfiles} onChange={setMakeProfiles}
          hint="Each profile gets its own proxy, its own cookies and storage, and the same name. Launch them from the Profiles page." />
        {makeProfiles && (
          <div className="stack" style={{ gap: 10, margin: "6px 0 10px" }}>
            <Field label="Profile folder" hint="Empty = no folder.">
              <input className="input" value={folder} maxLength={128} onChange={(e) => setFolder(e.target.value)} />
            </Field>
            <ToggleRow title="Match language and time zone to the proxy" on={matchLocation} onChange={setMatchLocation}
              hint="Before each launch, one request through the proxy finds where it exits." />
            {rotating && <Callout tone="warning">These proxies rotate, so a profile can get a different IP on every launch. Turn on sticky sessions above and generate again for profiles that keep their IP.</Callout>}
          </div>
        )}
        <div className="row" style={{ gap: 8, alignItems: "flex-start" }}>
          <div style={{ flex: 1 }}>
            <Field label="Name prefix" hint={names ? `${makeProfiles ? "Proxies and profiles" : "Will be saved as"} ${names}. Passwords go to the OS credential store.` : "Names are the prefix, or prefix-1, prefix-2, … for several."}>
              <input className="input" value={prefix} maxLength={60} onChange={(e) => setPrefix(e.target.value)} />
            </Field>
          </div>
          <Button variant="primary" icon={<Save size={14} />} loading={saving} disabled={!PREFIX_RE.test(prefix.trim()) || folder.trim().startsWith("-")} onClick={() => void save()} style={{ marginTop: 22 }}>
            {savedAs.length ? "Save again" : makeProfiles ? `Create ${result.proxies.length === 1 ? "profile" : `${result.proxies.length} profiles`}` : "Save to Proxies"}
          </Button>
        </div>
      </div>
    </>
  );
}

function GenerateModal({ pkg, onClose }: { pkg: CustomerPackage; onClose: () => void }) {
  const [protocol, setProtocol] = useState<"http" | "socks5">("http");
  const [qty, setQty] = useState("5");
  // Only Residential and Budget Residential packages can choose a location; EnigmaProxy ignores it for the rest.
  const locProduct = locationProductFor(pkg.product);
  const loc = useLocationFields(locProduct);
  const { country, state, city } = loc;
  const [session, setSession] = useState(false);
  const [sessionTime, setSessionTime] = useState("");
  const [fastMode, setFastMode] = useState(false);
  const [result, setResult] = useState<{ id: number; out: GeneratedProxies; target: string; country: string; prefix: string; sticky: boolean } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const resultRef = useRef<HTMLDivElement>(null);
  // Block body on purpose: with smooth scrolling, scrollIntoView returns a Promise in current Chromium/WebView2,
  // and React would call a returned value as the effect's cleanup.
  useEffect(() => {
    if (result) resultRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [result]);
  const n = Number(qty);
  const minutes = Number(sessionTime);
  const valid = Number.isInteger(n) && n >= 1 && n <= 100 && loc.valid
    && (!session || !sessionTime || (Number.isInteger(minutes) && minutes >= 1 && minutes <= 1440));

  const submit = async () => {
    setLoading(true);
    setError(null);
    try {
      // Passwords are requested so the lines can be copied or saved without generating new (different) proxies.
      // They stay in this dialog's memory, are masked on screen unless revealed, and are dropped when it closes.
      const out = await run("enigmaproxy.generate", {
        id: pkg.id, protocol, format: "host:port:username:password", qty: n,
        country: country || undefined, state: state || undefined, city: city || undefined,
        no_location_check: Boolean(country) && loc.verified,
        session, session_time: session && sessionTime ? minutes : undefined, fast_mode: fastMode, show_passwords: true,
      });
      setResult((r) => ({
        id: (r?.id ?? 0) + 1, out, target: loc.summary, country, sticky: session,
        prefix: [pkg.id.toLowerCase(), slug(country), slug(city)].filter(Boolean).join("-"),
      }));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <Modal wide title="Generate proxies" sub={<>From package <span className="mono">{pkg.id}</span> · {humanize(pkg.product)}</>} onClose={onClose}
      footer={<><Button variant="ghost" onClick={onClose}>Close</Button><Button variant="primary" loading={loading} disabled={!valid} onClick={() => void submit()}>{result ? "Generate new" : "Generate"}</Button></>}>
      <div className="stack">
        <div className="form-grid">
          <Field label="Protocol">
            <select className="select" value={protocol} onChange={(e) => setProtocol(e.target.value as "http" | "socks5")}><option value="http">HTTP</option><option value="socks5">SOCKS5</option></select>
          </Field>
          <Field label="Quantity" hint="1–100"><input className="input" value={qty} inputMode="numeric" onChange={(e) => setQty(e.target.value.replace(/\D/g, ""))} /></Field>
          {locProduct ? <LocationPickers loc={loc} /> : (
            <div className="full">
              <Callout><MapPin size={13} style={{ verticalAlign: -2 }} /> {humanize(pkg.product)} packages cannot choose a location: EnigmaProxy assigns the exit location.
                Country, state and city targeting is available on Residential and Budget Residential packages.</Callout>
            </div>
          )}
          <Field label="Session length (minutes)" hint={session ? "Optional; empty = package default" : "Turn on sticky sessions first"}>
            <input className="input" value={sessionTime} inputMode="numeric" disabled={!session} onChange={(e) => setSessionTime(e.target.value.replace(/\D/g, ""))} />
          </Field>
          <div className="full"><ToggleRow title="Sticky sessions" hint="Each proxy keeps its exit IP for the session length instead of rotating. Turn this on for browser profiles." on={session} onChange={setSession} /></div>
          <div className="full"><ToggleRow title="Fast mode" hint="Passed to the API as fastMode. Which packages honour it is decided by EnigmaProxy." on={fastMode} onChange={setFastMode} /></div>
        </div>
        {error && <ErrorState error={error} />}
        {result && (
          <div ref={resultRef} className="stack" style={{ gap: 10 }}>
            <ProxyResult key={result.id} result={result.out} pkg={pkg} initialPrefix={result.prefix} country={result.country} rotating={!result.sticky}
              badge={result.target ? <Badge tone="accent" title="Location requested"><MapPin size={11} style={{ verticalAlign: -1 }} /> {result.target}</Badge>
                : locProduct ? <Badge title="No location requested">Any location</Badge> : null} />
          </div>
        )}
      </div>
    </Modal>
  );
}

/**
 * ISP packages: fixed IPs listed in the package. Nothing is generated: there is no quantity, rotation, sticky session
 * or location choice. SOCKS5 uses the same IPs on the SOCKS5 port the API reports.
 */
function AssignedProxiesModal({ pkg, onClose }: { pkg: CustomerPackage; onClose: () => void }) {
  const socks = pkg.socks5_port != null;
  const [protocol, setProtocol] = useState<"http" | "socks5">("http");
  const [result, setResult] = useState<GeneratedProxies | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let live = true;
    setResult(null);
    setError(null);
    // Passwords are requested so the lines can be copied or saved; they stay in this dialog's memory, masked on screen.
    run("enigmaproxy.package_proxies", { id: pkg.id, protocol, show_passwords: true }).then(
      (out) => { if (live) setResult(out); },
      (err: unknown) => { if (live) setError((err as Error).message); },
    );
    return () => {
      live = false;
    };
  }, [pkg.id, protocol, attempt]);
  const count = pkg.proxies?.length;
  return (
    <Modal wide title="ISP proxies" sub={<>Package <span className="mono">{pkg.id}</span> · {humanize(pkg.product)}{count ? ` · ${count} ${count === 1 ? "IP" : "IPs"}` : ""}</>} onClose={onClose}
      footer={<Button variant="ghost" onClick={onClose}>Close</Button>}>
      <div className="stack">
        <Callout>These are the package&apos;s own static IPs: each proxy always exits from its IP. There is nothing to generate, rotate or make sticky, and no location to choose.</Callout>
        <div className="form-grid">
          <Field label="Protocol" hint={socks ? `HTTP port ${pkg.connection?.port_http ?? "—"}, SOCKS5 port ${pkg.socks5_port}` : "The API reports no SOCKS5 port for this package."}>
            <select className="select" value={protocol} onChange={(e) => setProtocol(e.target.value as "http" | "socks5")}>
              <option value="http">HTTP</option><option value="socks5" disabled={!socks}>SOCKS5</option>
            </select>
          </Field>
          {pkg.end_date && <Field label="Plan ends"><div className="input" style={{ display: "flex", alignItems: "center" }}>{day(pkg.end_date)} · {timeUntil(pkg.end_date)}</div></Field>}
        </div>
        {error ? <ErrorState error={error} onRetry={() => setAttempt((a) => a + 1)} />
          : !result ? <Loading rows={2} />
          : (
            <div className="stack" style={{ gap: 10 }}>
              <ProxyResult key={`${protocol}-${attempt}`} result={result} pkg={pkg} initialPrefix={[pkg.id.toLowerCase(), protocol === "socks5" ? "socks5" : ""].filter(Boolean).join("-")}
                badge={<Badge tone="accent">Static IP{result.count === 1 ? "" : "s"}</Badge>} />
            </div>
          )}
      </div>
    </Modal>
  );
}
