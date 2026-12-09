import { Monitor, Moon, Sun } from "lucide-react";
import { useEffect, useState } from "react";
import { Button, Card, ErrorState, Field, Loading, PageHeader, Segmented, ToggleRow, useToast } from "../components/ui";
import { REFERRAL_URL } from "../lib/constants";
import { useCommand } from "../lib/hooks";
import { isTauri, openExternal, run } from "../lib/ipc";
import type { ThemeChoice } from "../lib/theme";
import type { AppConfig } from "../lib/types";
import { MANAGER_VERSION } from "../lib/version";

export function SettingsPage({ theme, setTheme }: { theme: ThemeChoice; setTheme: (t: ThemeChoice) => void }) {
  const config = useCommand("config.list");
  const toast = useToast();

  const set = async (key: string, value: string, label: string) => {
    try {
      await run("config.set", { key, value });
      toast.success(`${label} updated`);
      await config.reload();
    } catch (err) {
      toast.error(`Could not update ${label.toLowerCase()}`, (err as Error).message);
    }
  };

  return (
    <>
      <PageHeader title="Settings" sub="Application preferences. Browser settings for individual profiles are edited on the Profiles page." />
      <div className="split">
        <div className="stack">
          <Card title="Appearance">
            <div className="toggle-row">
              <div><div style={{ fontWeight: 550 }}>Theme</div><div className="field-hint">Stored on this device only.</div></div>
              <Segmented value={theme} onChange={setTheme} options={[
                { value: "dark", label: <><Moon size={13} /> Dark</> }, { value: "light", label: <><Sun size={13} /> Light</> },
                { value: "system", label: <><Monitor size={13} /> System</> },
              ]} />
            </div>
          </Card>
          {config.error ? <ErrorState error={config.error} onRetry={() => void config.reload()} /> : !config.data ? <Card pad><Loading /></Card> : (
            <>
              <BrowserSettings config={config.data} set={set} />
              <DiagnosticsSettings config={config.data} set={set} />
            </>
          )}
        </div>
        <div className="stack">
          <Card title="Privacy & data">
            <div className="stack small muted">
              <p style={{ margin: 0 }}>EnigmaBrowser Manager sends <strong>no telemetry</strong> and has no analytics. Network requests happen only when you:</p>
              <ul style={{ margin: 0, paddingLeft: 18 }}>
                <li>install or update the browser (Chrome for Testing metadata and archives on googleapis.com, or your configured signed manifest);</li>
                <li>use the EnigmaProxy API (packages, generation) — enigmaproxy.net with your API key;</li>
                <li>run external diagnostics — the IP endpoints listed below;</li>
                <li>browse in a launched profile.</li>
              </ul>
              <p style={{ margin: 0 }}>Proxy passwords and API keys are kept in the operating system's credential store. Profiles and the activity log are stored locally in SQLite.</p>
            </div>
          </Card>
          <Card title="About">
            <dl className="kv">
              <dt>Product</dt><dd>EnigmaBrowser Manager {MANAGER_VERSION}</dd>
              <dt>Publisher</dt><dd>EnigmaProxy</dd>
              <dt>Mode</dt><dd>{isTauri ? "Desktop app" : "Web development build"}</dd>
              <dt>License</dt><dd>Apache-2.0</dd>
            </dl>
            <div className="divider" />
            <div className="faint small">EnigmaBrowser is an independent project built on the open-source Chromium project. It is not affiliated with or endorsed by Google.</div>
            <div style={{ marginTop: 12 }}><Button size="sm" onClick={() => void openExternal(REFERRAL_URL)}>Visit enigmaproxy.net</Button></div>
          </Card>
        </div>
      </div>
    </>
  );
}

type Setter = (key: string, value: string, label: string) => Promise<void>;

function BrowserSettings({ config, set }: { config: AppConfig; set: Setter }) {
  return (
    <Card title="Browser runtime">
      <ToggleRow title="Install the browser automatically" hint="Download the runtime on first launch if none is installed."
        on={config.auto_install} onChange={(v) => void set("auto_install", v ? "true" : "false", "Auto-install")} />
      <div className="toggle-row">
        <div><div style={{ fontWeight: 550 }}>Release channel</div><div className="field-hint">Used by “Install latest”.</div></div>
        <select className="select" style={{ width: 140 }} value={config.channel} onChange={(e) => void set("channel", e.target.value, "Channel")}>
          {["Stable", "Beta", "Dev", "Canary"].map((c) => <option key={c}>{c}</option>)}
        </select>
      </div>
      <div className="toggle-row">
        <div><div style={{ fontWeight: 550 }}>SDK log level</div><div className="field-hint">Logs are written to standard error only.</div></div>
        <select className="select" style={{ width: 140 }} value={config.log_level} onChange={(e) => void set("log_level", e.target.value, "Log level")}>
          {["debug", "info", "warning", "error"].map((c) => <option key={c}>{c}</option>)}
        </select>
      </div>
    </Card>
  );
}

function ListSetting({ label, hint, value, configKey, set, placeholder }:
  { label: string; hint: string; value: string[]; configKey: string; set: Setter; placeholder: string }) {
  const [draft, setDraft] = useState(value.join(", "));
  useEffect(() => {
    setDraft(value.join(", "));
  }, [value]);
  const dirty = draft.trim() !== value.join(", ");
  return (
    <Field label={label} hint={hint} aside={dirty ? <Button size="sm" variant="primary" onClick={() => void set(configKey, draft, label)}>Save</Button> : null}>
      <input className="input mono" value={draft} placeholder={placeholder} onChange={(e) => setDraft(e.target.value)} />
    </Field>
  );
}

function DiagnosticsSettings({ config, set }: { config: AppConfig; set: Setter }) {
  return (
    <Card title="Diagnostics endpoints" sub="Contacted only when you run external checks.">
      <div className="stack">
        <ListSetting label="Public IP endpoints" hint="Comma-separated HTTPS URLs returning JSON {ip} or plain text." value={config.diagnostics.ip_endpoints}
          configKey="diagnostics.ip_endpoints" set={set} placeholder="https://api.ipify.org?format=json" />
        <ListSetting label="STUN servers for the WebRTC check" hint="Empty = local-only WebRTC check. Example: stun:stun.example.org:3478" value={config.diagnostics.stun_servers}
          configKey="diagnostics.stun_servers" set={set} placeholder="(none)" />
      </div>
    </Card>
  );
}
