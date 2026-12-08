import { Brush, Cpu, MemoryStick, MonitorPlay, Square } from "lucide-react";
import { useEffect, useState } from "react";
import type { Nav } from "../App";
import { Badge, Button, Card, Empty, ErrorState, Loading, PageHeader, useToast } from "../components/ui";
import { useProfileActions } from "../lib/actions";
import { useData } from "../lib/data";
import { dateTime, duration, formatBytes, pluralize } from "../lib/format";
import { run } from "../lib/ipc";
import type { CleanupEntry } from "../lib/types";

export function SessionsPage({ nav }: { nav: Nav }) {
  const { sessions, errors, reloadSessions } = useData();
  const { stop, busy } = useProfileActions();
  const toast = useToast();
  const [, tick] = useState(0);
  const [cleaning, setCleaning] = useState(false);
  const [cleanup, setCleanup] = useState<CleanupEntry[] | null>(null);

  useEffect(() => {
    const t = window.setInterval(() => tick((n) => n + 1), 1000);
    return () => window.clearInterval(t);
  }, []);

  const list = sessions ?? [];
  const maxRss = Math.max(1, ...list.map((s) => s.usage?.rss_bytes ?? 0));
  const totalRss = list.reduce((n, s) => n + (s.usage?.rss_bytes ?? 0), 0);
  const totalProcs = list.reduce((n, s) => n + (s.usage?.processes ?? 0), 0);

  const runCleanup = async () => {
    setCleaning(true);
    try {
      const report = await run("cleanup");
      setCleanup(report);
      toast.success("Cleanup finished", report.length ? `${pluralize(report.length, "stale session")} handled.` : "No orphaned browsers found.");
      await reloadSessions();
    } catch (err) {
      toast.error("Cleanup failed", (err as Error).message);
    } finally {
      setCleaning(false);
    }
  };

  return (
    <>
      <PageHeader title="Sessions" sub="Browsers currently running from managed profiles, with live resource usage of each browser process tree."
        actions={<Button icon={<Brush size={15} />} loading={cleaning} onClick={() => void runCleanup()}>Clean up orphans</Button>} />

      <div className="grid grid-3" style={{ marginBottom: 14 }}>
        <div className="card stat"><div className="stat-icon"><MonitorPlay size={16} /></div><div className="stat-label">Active sessions</div><div className="stat-value">{list.length}</div></div>
        <div className="card stat"><div className="stat-icon"><MemoryStick size={16} /></div><div className="stat-label">Memory (RSS)</div><div className="stat-value">{formatBytes(totalRss)}</div></div>
        <div className="card stat"><div className="stat-icon"><Cpu size={16} /></div><div className="stat-label">Browser processes</div><div className="stat-value">{totalProcs}</div></div>
      </div>

      <Card>
        {errors.sessions ? <div style={{ padding: 16 }}><ErrorState error={errors.sessions} onRetry={() => void reloadSessions()} /></div>
          : !sessions ? <div style={{ padding: 20 }}><Loading /></div> : list.length === 0 ? (
            <Empty icon={<MonitorPlay size={20} />} title="No running sessions"
              action={<Button variant="primary" onClick={() => nav.go("profiles")}>Go to profiles</Button>}>
              Launch a profile and it will appear here with its memory, CPU time and process count.
            </Empty>
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Profile</th><th>Uptime</th><th>Memory</th><th>CPU time</th><th>Processes</th><th>PIDs</th><th /></tr></thead>
                <tbody>
                  {list.map((s) => (
                    <tr key={s.run_id}>
                      <td>
                        <div className="cell-title"><span className="dot running" />{s.name}{s.headless && <Badge>headless</Badge>}</div>
                        <div className="cell-sub" style={{ paddingLeft: 17 }}>started {dateTime(s.started_at)}</div>
                      </td>
                      <td className="tnum">{duration(s.started_at)}</td>
                      <td style={{ minWidth: 150 }}>
                        <div className="tnum small">{formatBytes(s.usage?.rss_bytes)}</div>
                        <div className="meter" style={{ marginTop: 5 }}><span style={{ width: `${((s.usage?.rss_bytes ?? 0) / maxRss) * 100}%` }} /></div>
                      </td>
                      <td className="tnum">{s.usage ? `${s.usage.cpu_seconds.toFixed(1)} s` : "—"}</td>
                      <td className="tnum">{s.usage?.processes ?? "—"}</td>
                      <td className="mono faint">{s.browser_pid ?? "—"} / {s.owner_pid}</td>
                      <td>
                        <div className="actions">
                          <Button size="sm" variant="danger" icon={<Square size={12} />} loading={busy[s.name] === "stopping"} onClick={() => void stop(s.name)}>Stop</Button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
      </Card>

      {cleanup && cleanup.length > 0 && (
        <Card title="Cleanup report" sub="Browsers whose controlling process had exited" className="" >
          {cleanup.map((c) => (
            <div className="list-item" key={c.run_id}>
              <Badge tone="warning">{c.action}</Badge>
              <span className="mono small">run {c.run_id.slice(0, 8)}</span>
              <span className="muted small">browser pid {c.browser_pid ?? "—"} · {pluralize(c.terminated_processes, "process")} terminated</span>
            </div>
          ))}
        </Card>
      )}
    </>
  );
}
