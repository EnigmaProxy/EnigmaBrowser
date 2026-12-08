import {
  Activity, Boxes, Code2, Gauge, Globe2, LayoutDashboard, MonitorPlay, Moon, RefreshCw, Settings as SettingsIcon,
  ShieldCheck, Sun, Users,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Button, ConfirmProvider, ToastProvider } from "./components/ui";
import { DataProvider, useData } from "./lib/data";
import { REFERRAL_URL } from "./lib/constants";
import { openExternal } from "./lib/ipc";
import { useTheme, type ThemeChoice } from "./lib/theme";
import { ActivityPage } from "./pages/Activity";
import { AutomationPage } from "./pages/Automation";
import { Dashboard } from "./pages/Dashboard";
import { DiagnosticsPage } from "./pages/Diagnostics";
import { EnigmaProxyPage } from "./pages/EnigmaProxy";
import { ProfilesPage } from "./pages/Profiles";
import { ProxiesPage } from "./pages/Proxies";
import { SessionsPage } from "./pages/Sessions";
import { SettingsPage } from "./pages/Settings";
import { UpdatesPage } from "./pages/Updates";



export type PageId =
  | "dashboard" | "profiles" | "sessions" | "proxies" | "enigmaproxy" | "diagnostics" | "automation" | "activity" | "updates" | "settings";

const NAV: { group: string; items: { id: PageId; label: string; icon: ReactNode }[] }[] = [
  { group: "Overview", items: [{ id: "dashboard", label: "Dashboard", icon: <LayoutDashboard size={16} /> }] },
  {
    group: "Browsers", items: [
      { id: "profiles", label: "Profiles", icon: <Users size={16} /> },
      { id: "sessions", label: "Sessions", icon: <MonitorPlay size={16} /> },
    ],
  },
  {
    group: "Network", items: [
      { id: "proxies", label: "Proxies", icon: <Globe2 size={16} /> },
      { id: "enigmaproxy", label: "EnigmaProxy", icon: <Boxes size={16} /> },
      { id: "diagnostics", label: "Diagnostics", icon: <ShieldCheck size={16} /> },
    ],
  },
  {
    group: "Developer", items: [
      { id: "automation", label: "Automation", icon: <Code2 size={16} /> },
      { id: "activity", label: "Activity log", icon: <Activity size={16} /> },
    ],
  },
  {
    group: "System", items: [
      { id: "updates", label: "Browser & updates", icon: <RefreshCw size={16} /> },
      { id: "settings", label: "Settings", icon: <SettingsIcon size={16} /> },
    ],
  },
];

const PAGE_IDS = NAV.flatMap((g) => g.items.map((i) => i.id));

function pageFromHash(): PageId {
  const id = window.location.hash.replace(/^#\/?/, "") as PageId;
  return PAGE_IDS.includes(id) ? id : "dashboard";
}

export interface Nav { go: (page: PageId) => void }

export function App() {
  return (
    <ToastProvider>
      <ConfirmProvider>
        <DataProvider>
          <Shell />
        </DataProvider>
      </ConfirmProvider>
    </ToastProvider>
  );
}

function Shell() {
  const [page, setPage] = useState<PageId>(pageFromHash);
  const [theme, setTheme] = useTheme();
  const { profiles, sessions, proxies } = useData();

  useEffect(() => {
    const onHash = () => setPage(pageFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  const go = (id: PageId) => {
    window.location.hash = `/${id}`;
    setPage(id);
  };
  const nav: Nav = { go };

  const counts: Partial<Record<PageId, number | undefined>> = { profiles: profiles?.length, proxies: proxies?.length };
  const running = sessions?.length ?? 0;

  return (
    <div className="app">
      <aside className="sidebar">
        <div className="brand">
          <img src="./logo.svg" alt="" />
          <div>
            <div className="brand-name"><span className="brand-mark">Enigma</span>Browser</div>
            <div className="brand-sub">Manager · by EnigmaProxy</div>
          </div>
        </div>
        <nav>
          {NAV.map((g) => (
            <div className="nav-group" key={g.group}>
              <div className="nav-label">{g.group}</div>
              {g.items.map((item) => (
                <button key={item.id} className={`nav-item ${page === item.id ? "active" : ""}`} onClick={() => go(item.id)}
                  aria-current={page === item.id ? "page" : undefined}>
                  {item.icon}
                  {item.label}
                  {item.id === "sessions" && running > 0 ? (
                    <span className="live"><span className="dot running" />{running}</span>
                  ) : counts[item.id] !== undefined ? <span className="count">{counts[item.id]}</span> : null}
                </button>
              ))}
            </div>
          ))}
        </nav>
        <div className="sidebar-footer">
          <div className="promo">
            <div className="promo-title">Need proxies?</div>
            <p>Residential, ISP, datacenter and IPv6 proxies from EnigmaProxy.</p>
            <Button size="sm" variant="primary" icon={<Gauge size={13} />} onClick={() => void openExternal(REFERRAL_URL)}>
              Visit EnigmaProxy
            </Button>
          </div>
          <div className="sidebar-meta">
            <span>EnigmaBrowser by EnigmaProxy</span>
            <ThemeButton theme={theme} setTheme={setTheme} />
          </div>
        </div>
      </aside>
      <main className="main">
        <div className="page" key={page}>
          {page === "dashboard" && <Dashboard nav={nav} />}
          {page === "profiles" && <ProfilesPage />}
          {page === "sessions" && <SessionsPage nav={nav} />}
          {page === "proxies" && <ProxiesPage nav={nav} />}
          {page === "enigmaproxy" && <EnigmaProxyPage />}
          {page === "diagnostics" && <DiagnosticsPage />}
          {page === "automation" && <AutomationPage />}
          {page === "activity" && <ActivityPage />}
          {page === "updates" && <UpdatesPage />}
          {page === "settings" && <SettingsPage theme={theme} setTheme={setTheme} />}
        </div>
      </main>
    </div>
  );
}

function ThemeButton({ theme, setTheme }: { theme: ThemeChoice; setTheme: (t: ThemeChoice) => void }) {
  const dark = theme === "dark" || (theme === "system" && !window.matchMedia("(prefers-color-scheme: light)").matches);
  return (
    <Button size="sm" variant="ghost" aria-label={dark ? "Switch to light theme" : "Switch to dark theme"}
      icon={dark ? <Sun size={14} /> : <Moon size={14} />} onClick={() => setTheme(dark ? "light" : "dark")} />
  );
}
