import {
  ArrowDownUp, Copy, Download, Folder, FolderOpen, Inbox, Pencil, Play, Plus, Search, Square, Trash2, Upload, Users,
} from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { Badge, Button, Card, Empty, ErrorState, Field, Loading, Modal, PageHeader, Segmented, ToggleRow, useConfirm, useToast } from "../components/ui";
import { ProfileEditor } from "./ProfileEditor";
import { useProfileActions } from "../lib/actions";
import { BROWSER_NAMES } from "../lib/constants";
import { useData } from "../lib/data";
import { downloadJson, relativeTime } from "../lib/format";
import { isTauri, pickSavePath, run } from "../lib/ipc";
import type { Profile } from "../lib/types";

type SortKey = "name" | "last_launched" | "created" | "updated";
type StatusFilter = "all" | "running" | "stopped";
const UNFILED = "\u0000unfiled";

export function ProfilesPage() {
  const { profiles, errors, runningIds, proxyById, reloadProfiles } = useData();
  const { launch, stop, busy } = useProfileActions();
  const toast = useToast();
  const confirm = useConfirm();
  const [search, setSearch] = useState("");
  const [folder, setFolder] = useState<string | null>(null);
  const [tag, setTag] = useState<string | null>(null);
  const [status, setStatus] = useState<StatusFilter>("all");
  const [sort, setSort] = useState<SortKey>("name");
  const [editing, setEditing] = useState<Profile | "new" | null>(null);
  const [duplicating, setDuplicating] = useState<Profile | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const all = profiles ?? [];
  const folders = useMemo(() => {
    const counts = new Map<string, number>();
    for (const p of all) if (p.folder) counts.set(p.folder, (counts.get(p.folder) ?? 0) + 1);
    return [...counts.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  }, [all]);
  const tags = useMemo(() => [...new Set(all.flatMap((p) => p.tags))].sort(), [all]);

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = all.filter((p) => {
      if (folder === UNFILED ? p.folder !== "" : folder !== null && p.folder !== folder) return false;
      if (tag && !p.tags.includes(tag)) return false;
      const running = runningIds.has(p.id);
      if (status === "running" && !running) return false;
      if (status === "stopped" && running) return false;
      if (!q) return true;
      const proxy = p.proxy_id ? proxyById.get(p.proxy_id)?.name ?? "" : "";
      return [p.name, p.folder, p.notes, proxy, ...p.tags].some((x) => x.toLowerCase().includes(q));
    });
    const by: Record<SortKey, (a: Profile, b: Profile) => number> = {
      name: (a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: "base" }),
      last_launched: (a, b) => (b.last_launched_at ?? "").localeCompare(a.last_launched_at ?? ""),
      created: (a, b) => b.created_at.localeCompare(a.created_at),
      updated: (a, b) => b.updated_at.localeCompare(a.updated_at),
    };
    return list.sort(by[sort]);
  }, [all, search, folder, tag, status, sort, runningIds, proxyById]);

  const exportProfile = async (p: Profile) => {
    try {
      if (isTauri) {
        const path = await pickSavePath(`${p.name}.enigmaprofile.json`);
        if (!path) return;
        await run("profiles.export", { name: p.name, path });
        toast.success("Profile exported", path);
      } else {
        downloadJson(`${p.name}.enigmaprofile.json`, await run("profiles.export_json", { name: p.name }));
        toast.success("Profile exported", "Configuration only — cookies, history and passwords are never exported.");
      }
    } catch (err) {
      toast.error("Export failed", (err as Error).message);
    }
  };

  const importFile = async (file: File) => {
    try {
      if (file.size > 256 * 1024) throw new Error("file is too large to be a profile export");
      const message = await run("profiles.import_json", { document: await file.text() });
      toast.success("Profile imported", message);
      await reloadProfiles();
    } catch (err) {
      toast.error("Import failed", (err as Error).message);
    }
  };

  const remove = async (p: Profile) => {
    let keepData = false;
    const ok = await confirm({
      title: `Delete ${p.name}?`,
      danger: true,
      confirmLabel: "Delete profile",
      message: (
        <div className="stack">
          <span>The profile configuration is removed. Its cookies, history and storage are deleted from disk unless you keep them.</span>
          <KeepDataToggle onChange={(v) => { keepData = v; }} />
        </div>
      ),
    });
    if (!ok) return;
    try {
      await run("profiles.delete", { name: p.name, keep_data: keepData });
      toast.success(`Deleted ${p.name}`, keepData ? "Browsing data was kept on disk." : undefined);
      await reloadProfiles();
    } catch (err) {
      toast.error("Delete failed", (err as Error).message);
    }
  };

  return (
    <>
      <PageHeader title="Profiles" sub="Each profile is a fully isolated browser identity with its own data directory, proxy and settings."
        actions={
          <>
            <input ref={fileInput} type="file" accept=".json,application/json" hidden
              onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) void importFile(f); }} />
            <Button icon={<Upload size={15} />} onClick={() => fileInput.current?.click()}>Import</Button>
            <Button variant="primary" icon={<Plus size={15} />} onClick={() => setEditing("new")}>New profile</Button>
          </>
        } />
      {errors.profiles && <div style={{ marginBottom: 14 }}><ErrorState error={errors.profiles} onRetry={() => void reloadProfiles()} /></div>}

      <div className="profiles-layout">
        <Card className="folder-list">
          <div className="nav-label">Folders</div>
          <FolderButton icon={<Inbox size={15} />} label="All profiles" count={all.length} on={folder === null} onClick={() => setFolder(null)} />
          <FolderButton icon={<Folder size={15} />} label="Unfiled" count={all.filter((p) => !p.folder).length} on={folder === UNFILED} onClick={() => setFolder(UNFILED)} />
          {folders.map(([name, count]) => (
            <FolderButton key={name} icon={folder === name ? <FolderOpen size={15} /> : <Folder size={15} />} label={name} count={count}
              on={folder === name} onClick={() => setFolder(name)} />
          ))}
          {tags.length > 0 && (
            <>
              <div className="nav-label" style={{ marginTop: 12 }}>Tags</div>
              <div className="chips" style={{ padding: "2px 6px 6px" }}>
                {tags.map((t) => (
                  <button key={t} className={`chip ${tag === t ? "on" : ""}`} onClick={() => setTag(tag === t ? null : t)}>#{t}</button>
                ))}
              </div>
            </>
          )}
        </Card>

        <Card>
          <div className="row wrap" style={{ padding: "14px 16px", borderBottom: "1px solid var(--border)" }}>
            <div className="input-icon" style={{ flex: "1 1 220px", maxWidth: 340 }}>
              <Search size={14} />
              <input className="input" placeholder="Search name, tag, proxy, notes…" value={search} onChange={(e) => setSearch(e.target.value)} />
            </div>
            <Segmented value={status} onChange={setStatus}
              options={[{ value: "all", label: "All" }, { value: "running", label: "Running" }, { value: "stopped", label: "Stopped" }]} />
            <div className="spacer" />
            <div className="row">
              <ArrowDownUp size={14} className="faint" />
              <select className="select" style={{ width: 170 }} value={sort} onChange={(e) => setSort(e.target.value as SortKey)} aria-label="Sort">
                <option value="name">Name</option>
                <option value="last_launched">Last launched</option>
                <option value="created">Newest</option>
                <option value="updated">Recently edited</option>
              </select>
            </div>
          </div>

          {!profiles && !errors.profiles ? <div style={{ padding: 20 }}><Loading rows={4} /></div> : visible.length === 0 ? (
            all.length === 0 ? (
              <Empty icon={<Users size={20} />} title="Create your first profile"
                action={<Button variant="primary" icon={<Plus size={15} />} onClick={() => setEditing("new")}>New profile</Button>}>
                Profiles keep cookies, storage and proxy settings separate so sessions never mix.
              </Empty>
            ) : <Empty icon={<Search size={20} />} title="No matching profiles">Try a different search or filter.</Empty>
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr><th>Profile</th><th>Proxy</th><th>Browser</th><th /></tr>
                </thead>
                <tbody>
                  {visible.map((p) => {
                    const running = runningIds.has(p.id);
                    const proxy = p.proxy_id ? proxyById.get(p.proxy_id) : undefined;
                    const state = busy[p.name];
                    return (
                      <tr key={p.id}>
                        <td>
                          <div className="cell-title">
                            <span className={`dot ${running ? "running" : ""}`} title={running ? "running" : "stopped"} />
                            <span className="ellipsis" style={{ maxWidth: 220 }} title={p.name}>{p.name}</span>
                          </div>
                          <div className="row wrap" style={{ gap: 5, marginTop: 4, paddingLeft: 17 }}>
                            {p.folder && <span className="cell-sub ellipsis" style={{ maxWidth: 200 }} title={p.folder}><Folder size={11} style={{ verticalAlign: -1 }} /> {p.folder}</span>}
                            {p.tags.map((t) => <span key={t} className="tag">#{t}</span>)}
                          </div>
                          <div className="cell-sub faint" style={{ paddingLeft: 17, marginTop: 3 }}>
                            {p.last_launched_at ? `Launched ${relativeTime(p.last_launched_at)}` : "Never launched"}
                          </div>
                        </td>
                        <td style={{ minWidth: 140 }}>
                          {proxy ? (
                            <>
                              <div className="row" style={{ gap: 6, minWidth: 0 }}><span className="ellipsis" style={{ maxWidth: 130 }} title={proxy.name}>{proxy.name}</span>{proxy.provider === "enigmaproxy" && <Badge tone="accent">EP</Badge>}</div>
                              <div className="cell-sub mono ellipsis" style={{ maxWidth: 165 }} title={`${proxy.scheme}://${proxy.host}:${proxy.port}`}>{proxy.scheme}://{proxy.host}:{proxy.port}</div>
                            </>
                          ) : <span className="faint">Direct connection</span>}
                        </td>
                        <td>
                          <div className="small">{[p.settings.locale, p.settings.timezone_id].filter(Boolean).join(" · ") || <span className="faint">System locale</span>}</div>
                          <div className="cell-sub">
                            {p.settings.viewport ? `${p.settings.viewport.width}×${p.settings.viewport.height}` : "default size"}
                            {p.settings.headless ? " · headless" : ""}
                            {p.settings.browser ? ` · ${BROWSER_NAMES[p.settings.browser] ?? p.settings.browser}` : ""}
                          </div>
                        </td>
                        <td>
                          <div className="actions">
                            {running ? (
                              <Button size="sm" variant="danger" icon={<Square size={12} />} loading={state === "stopping"} onClick={() => void stop(p.name)}>Stop</Button>
                            ) : (
                              <Button size="sm" variant="success" icon={<Play size={12} />} loading={state === "launching"} onClick={() => void launch(p.name)}>Launch</Button>
                            )}
                            <Button size="sm" variant="ghost" icon={<Pencil size={14} />} aria-label="Edit" title="Edit" onClick={() => setEditing(p)} />
                            <Button size="sm" variant="ghost" icon={<Copy size={14} />} aria-label="Duplicate" title="Duplicate" onClick={() => setDuplicating(p)} />
                            <Button size="sm" variant="ghost" icon={<Download size={14} />} aria-label="Export" title="Export configuration" onClick={() => void exportProfile(p)} />
                            <Button size="sm" variant="ghost" icon={<Trash2 size={14} />} aria-label="Delete" title={running ? "Stop the profile before deleting" : "Delete"}
                              disabled={running} onClick={() => void remove(p)} />
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>

      {editing && (
        <ProfileEditor profile={editing === "new" ? null : editing} folders={folders.map(([f]) => f)}
          defaultFolder={folder && folder !== UNFILED ? folder : ""} onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); void reloadProfiles(); }} />
      )}
      {duplicating && <DuplicateModal profile={duplicating} onClose={() => setDuplicating(null)} onDone={() => { setDuplicating(null); void reloadProfiles(); }} />}
    </>
  );
}

function FolderButton({ icon, label, count, on, onClick }: { icon: React.ReactNode; label: string; count: number; on: boolean; onClick: () => void }) {
  return (
    <button className={`folder-item ${on ? "on" : ""}`} onClick={onClick}>
      {icon}<span className="ellipsis">{label}</span><span className="count">{count}</span>
    </button>
  );
}

function KeepDataToggle({ onChange }: { onChange: (v: boolean) => void }) {
  const [on, setOn] = useState(false);
  return <ToggleRow title="Keep browsing data on disk" on={on} onChange={(v) => { setOn(v); onChange(v); }} />;
}

function DuplicateModal({ profile, onClose, onDone }: { profile: Profile; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const [name, setName] = useState(`${profile.name} copy`);
  const [copyData, setCopyData] = useState(false);
  const [saving, setSaving] = useState(false);
  const submit = async () => {
    setSaving(true);
    try {
      await run("profiles.duplicate", { name: profile.name, new_name: name.trim(), copy_data: copyData });
      toast.success(`Created ${name.trim()}`);
      onDone();
    } catch (err) {
      toast.error("Duplicate failed", (err as Error).message);
    } finally {
      setSaving(false);
    }
  };
  return (
    <Modal title={`Duplicate ${profile.name}`} sub="Settings, folder, tags and proxy are copied." onClose={onClose}
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" loading={saving} disabled={!name.trim()} onClick={() => void submit()}>Duplicate</Button></>}>
      <div className="stack">
        <Field label="New profile name"><input className="input" value={name} maxLength={64} onChange={(e) => setName(e.target.value)} autoFocus /></Field>
        <ToggleRow title="Also copy browsing data" hint="Cookies, local storage and history. Both profiles will then share the same logged-in sessions."
          on={copyData} onChange={setCopyData} />
      </div>
    </Modal>
  );
}
