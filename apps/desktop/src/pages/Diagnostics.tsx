import { AlertTriangle, Check, MinusCircle, Play, ShieldCheck, X } from "lucide-react";
import { useState } from "react";
import { Badge, Button, Callout, Card, Empty, ErrorState, Field, PageHeader, ToggleRow } from "../components/ui";
import { useData } from "../lib/data";
import { dateTime } from "../lib/format";
import { run } from "../lib/ipc";
import type { CheckStatus, DiagnosticsReport } from "../lib/types";

const ICONS: Record<CheckStatus, React.ReactNode> = {
  pass: <Check size={15} />, fail: <X size={15} />, error: <X size={15} />, warn: <AlertTriangle size={14} />, skip: <MinusCircle size={14} />,
};

export function CheckList({ report }: { report: DiagnosticsReport }) {
  const counts = report.results.reduce<Record<string, number>>((m, r) => ({ ...m, [r.status]: (m[r.status] ?? 0) + 1 }), {});
  return (
    <div>
      <div className="row wrap" style={{ marginBottom: 6 }}>
        {report.ok ? <Badge tone="success">All required checks passed</Badge> : <Badge tone="danger">Problems found</Badge>}
        {(["pass", "warn", "fail", "error", "skip"] as CheckStatus[]).filter((s) => counts[s]).map((s) => (
          <span key={s} className="faint small">{counts[s]} {s}</span>
        ))}
        <span className="spacer" />
        <span className="faint small">{dateTime(report.started_at)}</span>
      </div>
      {report.results.map((r) => (
        <div className="check" key={r.id}>
          <div className={`check-icon ${r.status}`}>{ICONS[r.status]}</div>
          <div style={{ minWidth: 0 }}>
            <div className="check-title">{r.title} {r.external && <Badge tone="info">external</Badge>}</div>
            <div className="check-summary">{r.summary}</div>
            {Object.keys(r.data).length > 0 && (
              <details className="details">
                <summary>Measured data</summary>
                <pre className="code" style={{ marginTop: 6, whiteSpace: "pre-wrap" }}>{JSON.stringify(r.data, null, 2)}</pre>
              </details>
            )}
          </div>
          <div className="faint small tnum">{r.duration_ms} ms</div>
        </div>
      ))}
    </div>
  );
}

export function DiagnosticsPage() {
  const { proxies } = useData();
  const [proxy, setProxy] = useState("");
  const [external, setExternal] = useState(false);
  const [running, setRunning] = useState(false);
  const [report, setReport] = useState<DiagnosticsReport | null>(null);
  const [error, setError] = useState<string | null>(null);

  const start = async () => {
    setRunning(true);
    setError(null);
    try {
      setReport(await run("doctor", { external, proxy: proxy || undefined }));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setRunning(false);
    }
  };

  return (
    <>
      <PageHeader title="Diagnostics" sub="Real tests in a real browser: installation integrity, proxy routing, DNS and WebRTC leaks, isolation and permissions. Nothing here is simulated."
        actions={<Button variant="primary" icon={<Play size={15} />} loading={running} onClick={() => void start()}>Run diagnostics</Button>} />
      <div className="split">
        <div className="stack">
          {error && <ErrorState error={error} />}
          <Card title="Results" sub={running ? "Running… this launches several headless browsers and takes a few seconds." : undefined}>
            {report ? <CheckList report={report} /> : running ? (
              <div className="row muted" style={{ padding: "30px 0", justifyContent: "center" }}><span className="spinner lg" /></div>
            ) : (
              <Empty icon={<ShieldCheck size={20} />} title="No results yet">Choose options and run diagnostics.</Empty>
            )}
          </Card>
        </div>
        <div className="stack">
          <Card title="Options">
            <div className="stack">
              <Field label="Test through a saved proxy" hint="Adds reachability, fail-closed and DNS delegation checks for this proxy.">
                <select className="select" value={proxy} onChange={(e) => setProxy(e.target.value)} disabled={running}>
                  <option value="">No proxy (local checks only)</option>
                  {(proxies ?? []).map((p) => <option key={p.id} value={p.name}>{p.name} — {p.server}</option>)}
                </select>
              </Field>
              <ToggleRow title="Include external checks" hint="Public IP, IPv4/IPv6 connectivity and TLS validation contact third-party endpoints." on={external} onChange={setExternal} disabled={running} />
            </div>
          </Card>
          <Callout>
            Local checks use a test site and test proxy started on 127.0.0.1 for the duration of the run. External checks contact only the endpoints
            configured in Settings → Diagnostics (default: api.ipify.org / api6.ipify.org).
          </Callout>
        </div>
      </div>
    </>
  );
}
