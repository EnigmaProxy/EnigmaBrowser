import { Activity, ArrowRight, Cpu, Globe2, MonitorPlay, Plus, ShieldCheck, Square, Users } from "lucide-react";
import type { Nav } from "../App";
import { Badge, Button, Card, Empty, ErrorState, Loading } from "../components/ui";
import { useProfileActions } from "../lib/actions";
import { useData } from "../lib/data";
import { duration, formatBytes, relativeTime } from "../lib/format";
import { useCommand } from "../lib/hooks";

export function Dashboard({ nav }: { nav: Nav }) {
  const { profiles, proxies, sessions, errors } = useData();
  const version = useCommand("version");
  const activity = useCommand("activity.list", { limit: 8 }, 10000);
  const { stop, busy } = useProfileActions();
  const totalRss = (sessions ?? []).reduce((sum, s) => sum + (s.usage?.rss_bytes ?? 0), 0);
  const browser = version.data?.browser;
  // ENIGMABROWSER_EXECUTABLE_PATH (or the config key) wins over any installed runtime for every launch.
  const override = version.data?.executable_override;

  return (
    <div className="stack" style={{ gap: 18 }}>
      <section className="hero">
        <div style={{ position: "relative", zIndex: 1 }}>
          <Badge tone="accent">EnigmaBrowser by EnigmaProxy</Badge>
          <h2 style={{ marginTop: 12 }}>Isolated browser profiles, <span className="gradient-text">one proxy each.</span></h2>
          <p>
            Every profile keeps its own cookies, storage and proxy route. WebRTC and DNS leak protections are applied
            automatically when a proxy is attached.
          </p>
          <div className="row wrap">
            <Button variant="primary" icon={<Plus size={15} />} onClick={() => nav.go("profiles")}>New profile</Button>
            <Button icon={<Globe2 size={15} />} onClick={() => nav.go("proxies")}>Add proxy</Button>
            <Button variant="ghost" icon={<ShieldCheck size={15} />} onClick={() => nav.go("diagnostics")}>Run diagnostics</Button>
          </div>
        </div>
      </section>

      <div className="grid grid-4">
        <Stat label="Profiles" icon={<Users size={16} />} value={profiles?.length} foot={`${new Set((profiles ?? []).map((p) => p.folder).filter(Boolean)).size} folders`} />
        <Stat label="Running now" icon={<MonitorPlay size={16} />} value={sessions?.length} foot={sessions?.length ? `${formatBytes(totalRss)} memory in use` : "No active sessions"} />
        <Stat label="Saved proxies" icon={<Globe2 size={16} />} value={proxies?.length}
          foot={`${(proxies ?? []).filter((p) => p.provider === "enigmaproxy").length} EnigmaProxy`} />
        <Stat label="Browser runtime" icon={<Cpu size={16} />}
          value={override ? "Custom" : browser ? browser.version.split(".")[0] : version.loading ? undefined : "—"}
          foot={override ? "Executable override in use" : browser ? `${browser.version} · ${browser.source}` : "Not installed yet"} />
      </div>

      <div className="split">
        <Card title={<><MonitorPlay size={15} /> Running sessions</>} sub="Live status, refreshed every few seconds"
          actions={<Button size="sm" variant="ghost" onClick={() => nav.go("sessions")}>All sessions <ArrowRight size={13} /></Button>}>
          {errors.sessions ? <ErrorState error={errors.sessions} /> : !sessions ? <Loading /> : sessions.length === 0 ? (
            <Empty icon={<MonitorPlay size={20} />} title="Nothing running">Launch a profile to start an isolated browser session.</Empty>
          ) : sessions.map((s) => (
            <div className="list-item" key={s.run_id}>
              <span className="dot running" />
              <div style={{ minWidth: 0, flex: 1 }}>
                <div style={{ fontWeight: 600 }}>{s.name}</div>
                <div className="cell-sub tnum">
                  up {duration(s.started_at)} · {formatBytes(s.usage?.rss_bytes)} · {s.usage?.processes ?? "—"} processes
                </div>
              </div>
              {s.headless && <Badge>headless</Badge>}
              <Button size="sm" variant="danger" icon={<Square size={12} />} loading={busy[s.name] === "stopping"}
                onClick={() => void stop(s.name)}>Stop</Button>
            </div>
          ))}
        </Card>

        <Card title={<><Activity size={15} /> Recent activity</>}
          actions={<Button size="sm" variant="ghost" onClick={() => nav.go("activity")}>Log <ArrowRight size={13} /></Button>}>
          {activity.error ? <ErrorState error={activity.error} /> : !activity.data ? <Loading /> : activity.data.length === 0 ? (
            <div className="faint small">No activity recorded yet.</div>
          ) : activity.data.map((a) => (
            <div className="list-item" key={a.id} style={{ alignItems: "flex-start" }}>
              <span className={`badge ${a.level === "error" ? "danger" : a.level === "warning" ? "warning" : ""}`}>{a.category}</span>
              <div style={{ minWidth: 0, flex: 1 }}>
                <div className="ellipsis">{a.message}</div>
                <div className="cell-sub">{relativeTime(a.ts)}</div>
              </div>
            </div>
          ))}
        </Card>
      </div>
      {errors.profiles && <ErrorState error={errors.profiles} />}
    </div>
  );
}

function Stat({ label, icon, value, foot }: { label: string; icon: React.ReactNode; value: number | string | undefined; foot: string }) {
  return (
    <div className="card stat">
      <div className="stat-icon">{icon}</div>
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value ?? <span className="skeleton" style={{ display: "inline-block", width: 40, height: 26 }} />}</div>
      <div className="stat-foot">{foot}</div>
    </div>
  );
}
