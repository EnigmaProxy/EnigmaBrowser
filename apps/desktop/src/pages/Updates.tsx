import { CheckCircle2, Download, HardDrive, Monitor, ShieldCheck, Trash2 } from "lucide-react";
import { useState } from "react";
import { Badge, Button, Callout, Card, Empty, ErrorState, Loading, PageHeader, useConfirm, useToast } from "../components/ui";
import { dateTime } from "../lib/format";
import { useCommand } from "../lib/hooks";
import { run } from "../lib/ipc";
import type { ActiveBrowser, Installation, SystemBrowser } from "../lib/types";
import { MANAGER_VERSION } from "../lib/version";

function activeLabel(a: ActiveBrowser | null | undefined): string {
  if (!a) return "not installed";
  if (a.kind === "custom") return "custom executable";
  return `${a.name}${a.version ? ` ${a.version}` : ""}`;
}

export function UpdatesPage() {
  const version = useCommand("version");
  const browsers = useCommand("browsers.list");
  const system = useCommand("browsers.system");
  const toast = useToast();
  const confirm = useConfirm();
  const [updating, setUpdating] = useState(false);
  const [switching, setSwitching] = useState<string | null>(null);

  const active = version.data?.active_browser;
  const fromEnv = active?.source === "environment";
  const reloadAll = () => Promise.all([browsers.reload(), version.reload(), system.reload()]);

  const update = async () => {
    setUpdating(true);
    try {
      const result = await run("browsers.update");
      toast.success(result.updated ? `Installed ${result.version}` : "Already up to date", result.updated ? "Archive hash verified and set as default." : result.version);
      await reloadAll();
    } catch (err) {
      toast.error("Update failed", (err as Error).message);
    } finally {
      setUpdating(false);
    }
  };
  const use = async (b: Installation) => {
    setSwitching(b.version);
    try {
      await run("browsers.use", { version: b.version });
      toast.success(`Profiles now launch with Chrome for Testing ${b.version}`);
      await reloadAll();
    } catch (err) {
      toast.error("Could not switch", (err as Error).message);
    } finally {
      setSwitching(null);
    }
  };
  const useSystem = async (b: SystemBrowser) => {
    if (!(await confirm({
      title: `Launch profiles with ${b.name}?`,
      message: `Every profile opens in ${b.name} from now on, each with its own data folder as before. Your everyday ${b.name} profile, its passwords, extensions and sign-ins are not opened or changed. You can switch back to Chrome for Testing here at any time.`,
      confirmLabel: `Use ${b.name}`,
    }))) return;
    setSwitching(b.id);
    try {
      await run("browsers.use_system", { id: b.id });
      toast.success(`Profiles now launch with ${b.name}`, b.version ?? undefined);
      await reloadAll();
    } catch (err) {
      toast.error("Could not switch", (err as Error).message);
    } finally {
      setSwitching(null);
    }
  };
  const uninstall = async (b: Installation) => {
    if (!(await confirm({ title: `Uninstall ${b.version}?`, message: "Browser files are removed. Profiles are not affected.", danger: true, confirmLabel: "Uninstall" }))) return;
    try {
      await run("browsers.uninstall", { version: b.version });
      toast.success(`Removed ${b.version}`);
      await reloadAll();
    } catch (err) {
      toast.error("Uninstall failed", (err as Error).message);
    }
  };

  const v = version.data;
  return (
    <>
      <PageHeader title="Browser & updates" sub="Choose the browser your profiles run in: the built-in Chrome for Testing runtime, or a Chromium-based browser already installed on this PC."
        actions={<Button variant="primary" icon={<Download size={15} />} loading={updating} onClick={() => void update()}>Install latest</Button>} />
      {fromEnv && (
        <Callout tone="warning">
          The environment variable ENIGMABROWSER_EXECUTABLE_PATH is set, so every launch uses <span className="mono">{active?.path}</span> whatever you pick here. Unset it to choose on this page.
        </Callout>
      )}
      {active && !active.exists && (
        <Callout tone="danger">The selected browser is missing: <span className="mono">{active.path}</span>. Pick another one below.</Callout>
      )}
      <div className="split">
        <div className="stack">
          <Card title="Installed on this PC" sub="Chromium-based browsers found in their usual install folders. Firefox and Safari are not supported.">
            {system.error ? <ErrorState error={system.error} /> : !system.data ? <Loading /> : system.data.length === 0 ? (
              <Empty icon={<Monitor size={20} />} title="No supported browser found">
                Google Chrome, Microsoft Edge, Brave, Chromium and Vivaldi are detected when installed in their default folders.
              </Empty>
            ) : system.data.map((b) => (
              <div className="list-item" key={b.id} style={{ alignItems: "flex-start" }}>
                <div className="stat-icon" style={{ position: "static", flex: "none" }}><Monitor size={16} /></div>
                <div style={{ minWidth: 0, flex: 1 }}>
                  <div className="row" style={{ gap: 8 }}>
                    <strong>{b.name}</strong>
                    {b.version && <span className="faint small">{b.version}</span>}
                    {b.in_use && <Badge tone="success"><CheckCircle2 size={11} /> in use</Badge>}
                  </div>
                  <div className="cell-sub mono ellipsis" title={b.path}>{b.path}</div>
                  {b.notes.map((n) => <div className="cell-sub" key={n}>{n}.</div>)}
                </div>
                {!b.in_use && (
                  <Button size="sm" loading={switching === b.id} disabled={fromEnv || switching !== null} onClick={() => void useSystem(b)}>Use this browser</Button>
                )}
              </div>
            ))}
          </Card>
          <Card title="Chrome for Testing runtimes" sub="Downloaded by EnigmaBrowser and shared by every profile.">
            {browsers.error ? <ErrorState error={browsers.error} /> : !browsers.data ? <Loading /> : browsers.data.length === 0 ? (
              <Empty icon={<HardDrive size={20} />} title="No runtime installed"
                action={<Button variant="primary" loading={updating} onClick={() => void update()}>Install now</Button>}>
                Not needed when you use a browser installed on this PC.
              </Empty>
            ) : browsers.data.map((b) => {
              const inUse = active?.kind === "managed" && !!b.default;
              return (
                <div className="list-item" key={`${b.source}-${b.version}-${b.platform}`} style={{ alignItems: "flex-start" }}>
                  <div className="stat-icon" style={{ position: "static", flex: "none" }}><HardDrive size={16} /></div>
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div className="row" style={{ gap: 8 }}>
                      <strong>{b.version}</strong>
                      {inUse && <Badge tone="success"><CheckCircle2 size={11} /> in use</Badge>}
                      <Badge>{b.channel}</Badge>
                      {b.signature_verified ? <Badge tone="success"><ShieldCheck size={11} /> signed manifest</Badge> : <Badge tone="info" title="No upstream checksum; SHA-256 recorded at install">hash recorded</Badge>}
                    </div>
                    <div className="cell-sub">{b.source} · {b.platform} · installed {dateTime(b.installed_at)}</div>
                    <div className="cell-sub mono ellipsis" title={b.executable_path}>{b.executable_path}</div>
                  </div>
                  <div className="row">
                    {!inUse && <Button size="sm" loading={switching === (b.version)} disabled={fromEnv || switching !== null} onClick={() => void use(b)}>Use this</Button>}
                    <Button size="sm" variant="ghost" icon={<Trash2 size={14} />} aria-label="Uninstall" onClick={() => void uninstall(b)} />
                  </div>
                </div>
              );
            })}
          </Card>
        </div>
        <div className="stack">
          <Card title="Versions">
            {version.error ? <ErrorState error={version.error} /> : !v ? <Loading /> : (
              <dl className="kv">
                <dt>Manager</dt><dd>{MANAGER_VERSION}</dd>
                <dt>SDK / CLI</dt><dd>{v.sdk}</dd>
                <dt>Playwright</dt><dd>{v.playwright ?? "not installed"}</dd>
                <dt>Profiles run in</dt><dd>{activeLabel(v.active_browser)}</dd>
                {v.active_browser && <><dt>Browser path</dt><dd className="mono ellipsis" title={v.active_browser.path}>{v.active_browser.path}</dd></>}
                <dt>Data folder</dt><dd className="mono">{v.home}</dd>
              </dl>
            )}
          </Card>
          <Callout>
            <strong>Which browser?</strong> Chrome for Testing is the default: it is downloaded and checked by EnigmaBrowser and is the build the privacy
            tests are run against. A browser installed on this PC looks like the one people use every day and keeps itself updated, but it can include its
            vendor's own services. Either way, each profile gets its own data folder, proxy and settings.
          </Callout>
          {active?.kind === "managed" && v?.browser && <div className="row faint small"><CheckCircle2 size={13} /> Executable hash recorded at install: <span className="mono ellipsis">{v.browser.executable_sha256.slice(0, 16)}…</span></div>}
        </div>
      </div>
    </>
  );
}
