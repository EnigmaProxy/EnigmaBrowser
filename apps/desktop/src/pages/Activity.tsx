import { Activity as ActivityIcon, RefreshCw, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { Badge, Button, Card, Empty, ErrorState, Loading, PageHeader, Segmented } from "../components/ui";
import { dateTime } from "../lib/format";
import { useCommand } from "../lib/hooks";

type Level = "all" | "info" | "warning" | "error";

export function ActivityPage() {
  const [limit, setLimit] = useState(200);
  const log = useCommand("activity.list", { limit }, 5000);
  const [level, setLevel] = useState<Level>("all");
  const [category, setCategory] = useState("");
  const [search, setSearch] = useState("");
  const categories = useMemo(() => [...new Set((log.data ?? []).map((a) => a.category))].sort(), [log.data]);
  const rows = (log.data ?? []).filter((a) => (level === "all" || a.level === level) && (!category || a.category === category)
    && (!search || a.message.toLowerCase().includes(search.toLowerCase())));

  return (
    <>
      <PageHeader title="Activity log" sub="Local record of profile, proxy and browser operations. It never leaves this computer."
        actions={<Button icon={<RefreshCw size={15} />} onClick={() => void log.reload()}>Refresh</Button>} />
      <Card>
        <div className="row wrap" style={{ padding: "14px 16px", borderBottom: "1px solid var(--border)" }}>
          <div className="input-icon" style={{ flex: "0 1 300px" }}>
            <Search size={14} />
            <input className="input" placeholder="Search messages…" value={search} onChange={(e) => setSearch(e.target.value)} />
          </div>
          <Segmented value={level} onChange={setLevel} options={[
            { value: "all", label: "All" }, { value: "info", label: "Info" }, { value: "warning", label: "Warnings" }, { value: "error", label: "Errors" },
          ]} />
          <select className="select" style={{ width: 160 }} value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category">
            <option value="">All categories</option>
            {categories.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
          <span className="spacer" />
          <select className="select" style={{ width: 130 }} value={limit} onChange={(e) => setLimit(Number(e.target.value))} aria-label="Entries">
            {[100, 200, 500, 1000].map((n) => <option key={n} value={n}>Last {n}</option>)}
          </select>
        </div>
        {log.error ? <div style={{ padding: 16 }}><ErrorState error={log.error} /></div> : !log.data ? <div style={{ padding: 20 }}><Loading rows={5} /></div>
          : rows.length === 0 ? <Empty icon={<ActivityIcon size={20} />} title="No entries">Operations you perform appear here.</Empty> : (
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th style={{ width: 180 }}>Time</th><th style={{ width: 90 }}>Level</th><th style={{ width: 110 }}>Category</th><th>Message</th><th style={{ width: 80 }}>Source</th></tr></thead>
                <tbody>
                  {rows.map((a) => (
                    <tr key={a.id}>
                      <td className="small muted tnum">{dateTime(a.ts)}</td>
                      <td><Badge tone={a.level === "error" ? "danger" : a.level === "warning" ? "warning" : undefined}>{a.level}</Badge></td>
                      <td className="small">{a.category}</td>
                      <td style={{ overflowWrap: "anywhere" }}>{a.message}</td>
                      <td className="small faint">{a.source}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
      </Card>
    </>
  );
}
