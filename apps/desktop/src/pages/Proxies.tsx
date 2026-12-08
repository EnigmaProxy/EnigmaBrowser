import { Globe2, KeyRound, Plus, Search, ShieldCheck, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import type { Nav } from "../App";
import { Badge, Button, Callout, Card, Empty, ErrorState, Field, Loading, Modal, PageHeader, ToggleRow, useConfirm, useToast } from "../components/ui";
import { CheckList } from "./Diagnostics";
import { useData } from "../lib/data";
import { relativeTime } from "../lib/format";
import { run } from "../lib/ipc";
import type { DiagnosticsReport, ProxyRecord } from "../lib/types";
import { parseProxyString } from "../lib/proxyString";

export function ProxiesPage({ nav }: { nav: Nav }) {
  const { proxies, profiles, errors, reloadProxies, reloadProfiles } = useData();
  const toast = useToast();
  const confirm = useConfirm();
  const [adding, setAdding] = useState(false);
  const [testing, setTesting] = useState<ProxyRecord | null>(null);
  const [search, setSearch] = useState("");

  const usage = useMemo(() => {
    const m = new Map<string, number>();
    for (const p of profiles ?? []) if (p.proxy_id) m.set(p.proxy_id, (m.get(p.proxy_id) ?? 0) + 1);
    return m;
  }, [profiles]);
  const visible = (proxies ?? []).filter((p) => !search || `${p.name} ${p.host} ${p.provider ?? ""}`.toLowerCase().includes(search.toLowerCase()));

  const remove = async (p: ProxyRecord) => {
    const used = usage.get(p.id) ?? 0;
    const ok = await confirm({
      title: `Remove ${p.name}?`, danger: true, confirmLabel: "Remove proxy",
      message: used ? `${used} profile(s) use this proxy and will switch to a direct connection. Its stored password is deleted from the OS credential store.`
        : "Its stored password is deleted from the OS credential store.",
    });
    if (!ok) return;
    try {
      await run("proxies.remove", { name: p.name });
      toast.success(`Removed ${p.name}`);
      await Promise.all([reloadProxies(), reloadProfiles()]);
    } catch (err) {
      toast.error("Remove failed", (err as Error).message);
    }
  };

  return (
    <>
      <PageHeader title="Proxies" sub="Saved proxies for your profiles. Passwords are kept in the OS credential store, never in the database."
        actions={
          <>
            <Button icon={<Globe2 size={15} />} onClick={() => nav.go("enigmaproxy")}>EnigmaProxy packages</Button>
            <Button variant="primary" icon={<Plus size={15} />} onClick={() => setAdding(true)}>Add proxy</Button>
          </>
        } />
      {errors.proxies && <div style={{ marginBottom: 14 }}><ErrorState error={errors.proxies} onRetry={() => void reloadProxies()} /></div>}
      <Card>
        <div className="row" style={{ padding: "14px 16px", borderBottom: "1px solid var(--border)" }}>
          <div className="input-icon" style={{ flex: "0 1 320px" }}>
            <Search size={14} />
            <input className="input" placeholder="Search proxies…" value={search} onChange={(e) => setSearch(e.target.value)} />
          </div>
        </div>
        {!proxies && !errors.proxies ? <div style={{ padding: 20 }}><Loading /></div> : visible.length === 0 ? (
          (proxies ?? []).length === 0 ? (
            <Empty icon={<Globe2 size={20} />} title="No proxies yet"
              action={<Button variant="primary" icon={<Plus size={15} />} onClick={() => setAdding(true)}>Add proxy</Button>}>
              Add HTTP, HTTPS or SOCKS5 proxies from any provider, or save EnigmaProxy proxies from your packages on the EnigmaProxy page.
            </Empty>
          ) : <Empty icon={<Search size={20} />} title="No matching proxies" />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Proxy</th><th>Connection</th><th>Used by</th><th /></tr></thead>
              <tbody>
                {visible.map((p) => (
                  <tr key={p.id}>
                    <td className="cell-clip">
                      <div className="cell-title"><span className="ellipsis" title={p.name}>{p.name}</span>{p.provider === "enigmaproxy" && <Badge tone="accent">EnigmaProxy</Badge>}</div>
                      <div className="cell-sub ellipsis">{origin(p)}</div>
                    </td>
                    <td className="cell-clip">
                      <div className="mono ellipsis" title={p.server}>{p.server}</div>
                      <div className="cell-sub row" style={{ gap: 6, flexWrap: "nowrap" }}>
                        {p.username ? (<>
                          <span className="mono ellipsis" title={p.username}>{p.username}</span>
                          {p.has_password ? <Badge tone="success"><KeyRound size={11} /> keychain</Badge> : <Badge tone="warning">no password</Badge>}
                        </>) : <span>No login</span>}
                      </div>
                    </td>
                    <td className="nowrap">
                      <div className="muted">{usage.get(p.id) ? `${usage.get(p.id)} ${usage.get(p.id) === 1 ? "profile" : "profiles"}` : "—"}</div>
                      <div className="cell-sub">Added {relativeTime(p.created_at)}</div>
                    </td>
                    <td>
                      <div className="actions">
                        <Button size="sm" icon={<ShieldCheck size={13} />} onClick={() => setTesting(p)}>Test</Button>
                        <Button size="sm" variant="ghost" icon={<Trash2 size={14} />} aria-label="Remove" onClick={() => void remove(p)} />
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {adding && <AddProxyModal onClose={() => setAdding(false)} onSaved={() => { setAdding(false); void reloadProxies(); }} />}
      {testing && <TestProxyModal proxy={testing} onClose={() => setTesting(null)} />}
    </>
  );
}

const SCHEMES = ["http", "https", "socks5"] as const;

/** Second line under a proxy's name: the EnigmaProxy product and country it was saved from, or its protocol. */
function origin(p: ProxyRecord): string {
  const words = typeof p.provider_meta.product === "string" ? p.provider_meta.product.split("_") : [];
  const product = words.map((w, i) => (w === "isp" ? "ISP" : i === 0 ? w.charAt(0).toUpperCase() + w.slice(1) : w)).join(" ");
  const country = typeof p.provider_meta.country === "string" ? p.provider_meta.country.toUpperCase() : "";
  if (product) return [product, country].filter(Boolean).join(" · ");
  return `${(p.server.split(":")[0] ?? "").toUpperCase()} proxy`;
}

function AddProxyModal({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const toast = useToast();
  const [name, setName] = useState("");
  const [scheme, setScheme] = useState<(typeof SCHEMES)[number]>("http");
  const [host, setHost] = useState("");
  const [port, setPort] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [saving, setSaving] = useState(false);
  const [pasteError, setPasteError] = useState<string>();

  // Fill the fields from a pasted proxy string; the paste box is cleared so the password only lives in its own field.
  const fillFrom = (text: string) => {
    if (!text.trim()) return setPasteError(undefined);
    const parsed = parseProxyString(text);
    if (!parsed) return setPasteError("Not a proxy string. Use host:port:username:password or scheme://user:pass@host:port.");
    setPasteError(undefined);
    setScheme(parsed.scheme);
    setHost(parsed.host);
    setPort(parsed.port);
    setUsername(parsed.username);
    setPassword(parsed.password);
    if (!name.trim()) setName(`${parsed.host.split(".")[0]}-${parsed.port}`.slice(0, 64));
    return true;
  };

  const portNum = Number(port);
  const valid = name.trim() && !name.startsWith("-") && /^[A-Za-z0-9.:[\]-]+$/.test(host) && !host.startsWith("-")
    && Number.isInteger(portNum) && portNum > 0 && portNum < 65536 && (!password || username);

  const submit = async () => {
    setSaving(true);
    try {
      const user = username ? `${encodeURIComponent(username)}@` : "";
      const url = `${scheme}://${user}${host}:${portNum}`;
      const message = await run("proxies.add", { name: name.trim(), url, has_password: Boolean(password), password: password || undefined });
      toast.success("Proxy saved", message);
      onSaved();
    } catch (err) {
      toast.error("Could not save proxy", (err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal title="Add proxy" sub="Works with any provider." onClose={onClose}
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" loading={saving} disabled={!valid} onClick={() => void submit()}>Save proxy</Button></>}>
      <div className="form-grid">
        <Field label="Paste proxy" className="full" error={pasteError}
          hint="Optional. Paste host:port:username:password (the EnigmaProxy format) or a proxy URL to fill the fields below.">
          <input className="input mono" type="password" autoComplete="off" placeholder="host:port:username:password" aria-label="Paste proxy"
            onChange={(e) => { if (fillFrom(e.target.value)) e.target.value = ""; }} />
        </Field>
        <Field label="Name" className="full"><input className="input" value={name} maxLength={64} placeholder="e.g. us-residential-1" onChange={(e) => setName(e.target.value)} autoFocus /></Field>
        <Field label="Protocol">
          <select className="select" value={scheme} onChange={(e) => setScheme(e.target.value as (typeof SCHEMES)[number])}>
            {SCHEMES.map((s) => <option key={s} value={s}>{s.toUpperCase()}</option>)}
          </select>
        </Field>
        <div />
        <Field label="Host"><input className="input mono" value={host} placeholder="proxy.example.com" onChange={(e) => setHost(e.target.value.trim())} /></Field>
        <Field label="Port"><input className="input mono" value={port} inputMode="numeric" placeholder="8080" onChange={(e) => setPort(e.target.value.replace(/\D/g, ""))} /></Field>
        <Field label="Username" hint="Optional."><input className="input mono" value={username} autoComplete="off" onChange={(e) => setUsername(e.target.value)} /></Field>
        <Field label="Password" hint="Stored in the OS credential store." error={password && !username ? "A password needs a username." : undefined}>
          <input className="input mono" type="password" value={password} autoComplete="new-password" onChange={(e) => setPassword(e.target.value)} />
        </Field>
        {scheme === "socks5" && username && (
          <div className="full"><Callout>Chromium cannot authenticate to SOCKS5 itself. EnigmaBrowser runs a local loopback bridge that performs the authentication; DNS is still resolved by the proxy.</Callout></div>
        )}
      </div>
    </Modal>
  );
}

function TestProxyModal({ proxy, onClose }: { proxy: ProxyRecord; onClose: () => void }) {
  const [external, setExternal] = useState(true);
  const [report, setReport] = useState<DiagnosticsReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const start = async () => {
    setRunning(true);
    setError(null);
    setReport(null);
    try {
      setReport(await run("proxies.test", { name: proxy.name, no_external: !external }));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setRunning(false);
    }
  };
  return (
    <Modal wide title={`Test ${proxy.name}`} sub={proxy.server} onClose={onClose}
      footer={<><Button variant="ghost" onClick={onClose}>Close</Button><Button variant="primary" loading={running} onClick={() => void start()}>{report ? "Run again" : "Run test"}</Button></>}>
      <div className="stack">
        <div className="muted small">Launches a real browser through this proxy: checks reachability and latency, WebRTC exposure and, optionally, the public exit IP.</div>
        <ToggleRow title="Look up the public IP" hint="Contacts the configured IP endpoint (default api.ipify.org) directly and through the proxy." on={external} onChange={setExternal} disabled={running} />
        {running && <div className="row muted"><span className="spinner" /> Running checks in a real browser…</div>}
        {error && <ErrorState error={error} />}
        {report && <CheckList report={report} />}
      </div>
    </Modal>
  );
}
