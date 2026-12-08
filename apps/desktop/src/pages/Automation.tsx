import { Code2, Play, Plug, TerminalSquare } from "lucide-react";
import { useState } from "react";
import { Button, Callout, Card, CodeBlock, Field, PageHeader, Segmented } from "../components/ui";
import { useProfileActions } from "../lib/actions";
import { useData } from "../lib/data";

type Lang = "python" | "python-async" | "javascript" | "puppeteer" | "cli";

function snippet(lang: Lang, profile: string, cdpPort: number): string {
  const name = JSON.stringify(profile || "my-profile");
  switch (lang) {
    case "python":
      return `from enigmabrowser import launch_persistent_context

# Opens the managed profile with its own proxy, cookies and settings.
with launch_persistent_context(profile=${name}) as ctx:
    page = ctx.new_page()
    page.goto("https://example.com")
    print(page.title())`;
    case "python-async":
      return `import asyncio
from enigmabrowser import launch_persistent_context_async

async def main():
    async with await launch_persistent_context_async(profile=${name}) as ctx:
        page = await ctx.new_page()
        await page.goto("https://example.com")
        print(await page.title())

asyncio.run(main())`;
    case "javascript":
      return `import { launch } from "enigmabrowser";

// Managed profiles are created in the Manager or with the Python CLI;
// the JS SDK launches the same installed browser with privacy defaults.
const browser = await launch({ proxy: process.env.PROXY_URL });
const page = await browser.newPage();
await page.goto("https://example.com");
console.log(await page.title());
await browser.close();`;
    case "puppeteer":
      return `import puppeteer from "puppeteer-core";

// Launch ${name} from the Manager with "Expose CDP" on port ${cdpPort}, then:
const browser = await puppeteer.connect({ browserURL: "http://127.0.0.1:${cdpPort}" });
const [page] = await browser.pages();
await page.goto("https://example.com");
console.log(await page.title());
browser.disconnect(); // leaves the profile running`;
    case "cli":
      return `# Launch the profile (blocks until the window closes)
enigmabrowser profiles launch ${name}

# Launch with Chrome DevTools Protocol on loopback for external tools
enigmabrowser profiles launch ${name} --cdp-port ${cdpPort}

# Stop it gracefully from another terminal
enigmabrowser profiles stop ${name}

# Verify leak protection through the profile's proxy
enigmabrowser doctor --profile ${name} --external`;
  }
}

export function AutomationPage() {
  const { profiles, runningIds } = useData();
  const { launch, busy } = useProfileActions();
  const [lang, setLang] = useState<Lang>("python");
  const [profile, setProfile] = useState("");
  const [port, setPort] = useState("9222");
  const selected = profile || profiles?.[0]?.name || "";
  const selectedProfile = profiles?.find((p) => p.name === selected);
  const portNum = Number(port);
  const portValid = Number.isInteger(portNum) && portNum >= 1024 && portNum <= 65535;

  return (
    <>
      <PageHeader title="Automation" sub="Drive profiles from Python, JavaScript, Puppeteer or the command line. Snippets use the selected profile." />
      <div className="split">
        <Card title={<><Code2 size={15} /> Code</>} actions={
          <Segmented value={lang} onChange={setLang} options={[
            { value: "python", label: "Python" }, { value: "python-async", label: "Async" }, { value: "javascript", label: "JS / TS" },
            { value: "puppeteer", label: "Puppeteer" }, { value: "cli", label: "CLI" },
          ]} />}>
          <CodeBlock code={snippet(lang, selected, portValid ? portNum : 9222)} />
          <div className="faint small" style={{ marginTop: 10 }}>
            Install: <code>pip install enigmabrowser</code> · <code>npm install enigmabrowser</code>
          </div>
        </Card>
        <div className="stack">
          <Card title={<><TerminalSquare size={15} /> Profile</>}>
            <Field label="Use profile">
              <select className="select" value={selected} onChange={(e) => setProfile(e.target.value)}>
                {(profiles ?? []).length === 0 && <option value="">No profiles yet</option>}
                {(profiles ?? []).map((p) => <option key={p.id} value={p.name}>{p.name}</option>)}
              </select>
            </Field>
          </Card>
          <Card title={<><Plug size={15} /> Expose DevTools Protocol</>} sub="Launch the profile with CDP on 127.0.0.1 so Puppeteer or other tools can attach.">
            <div className="stack">
              <Field label="Port" error={portValid ? undefined : "Use a port between 1024 and 65535."}>
                <input className="input mono" value={port} inputMode="numeric" onChange={(e) => setPort(e.target.value.replace(/\D/g, ""))} />
              </Field>
              <Callout tone="warning">While CDP is exposed, any program on this computer can control this browser. Stop the profile when finished.</Callout>
              <Button variant="primary" icon={<Play size={14} />} disabled={!selectedProfile || !portValid || runningIds.has(selectedProfile.id)}
                loading={busy[selected] === "launching"} onClick={() => void launch(selected, { cdp_port: portNum })}>
                {selectedProfile && runningIds.has(selectedProfile.id) ? "Already running" : "Launch with CDP"}
              </Button>
            </div>
          </Card>
        </div>
      </div>
    </>
  );
}
