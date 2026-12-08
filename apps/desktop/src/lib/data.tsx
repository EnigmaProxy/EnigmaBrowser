// Shared, live application state: profiles, proxies and running sessions.
// Sessions are polled so status and resource usage stay current everywhere.
import { createContext, useCallback, useContext, useEffect, useMemo, type ReactNode } from "react";
import { useCommand } from "./hooks";
import type { Profile, ProxyRecord, Session } from "./types";

interface AppData {
  profiles: Profile[] | undefined;
  proxies: ProxyRecord[] | undefined;
  sessions: Session[] | undefined;
  errors: { profiles?: string; proxies?: string; sessions?: string };
  runningIds: Set<string>;
  proxyById: Map<string, ProxyRecord>;
  reloadProfiles: () => Promise<void>;
  reloadProxies: () => Promise<void>;
  reloadSessions: () => Promise<void>;
  reloadAll: () => Promise<void>;
}

const Ctx = createContext<AppData | null>(null);

export function DataProvider({ children }: { children: ReactNode }) {
  const profiles = useCommand("profiles.list");
  const proxies = useCommand("proxies.list");
  const sessions = useCommand("profiles.status", {}, 2500);

  const reloadAll = useCallback(async () => {
    await Promise.all([profiles.reload(), proxies.reload(), sessions.reload()]);
  }, [profiles.reload, proxies.reload, sessions.reload]);

  // Profiles and proxies can also change from the CLI or the SDKs: refresh when the
  // window regains focus and every 20 s while visible.
  useEffect(() => {
    const refresh = () => {
      if (document.visibilityState === "visible") void Promise.all([profiles.reload(), proxies.reload()]);
    };
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", refresh);
    const timer = window.setInterval(refresh, 20000);
    return () => {
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", refresh);
      window.clearInterval(timer);
    };
  }, [profiles.reload, proxies.reload]);

  const value = useMemo<AppData>(() => ({
    profiles: profiles.data,
    proxies: proxies.data,
    sessions: sessions.data,
    errors: { profiles: profiles.error, proxies: proxies.error, sessions: sessions.error },
    runningIds: new Set((sessions.data ?? []).map((s) => s.profile_id)),
    proxyById: new Map((proxies.data ?? []).map((p) => [p.id, p])),
    reloadProfiles: profiles.reload,
    reloadProxies: proxies.reload,
    reloadSessions: sessions.reload,
    reloadAll,
  }), [profiles.data, proxies.data, sessions.data, profiles.error, proxies.error, sessions.error,
    profiles.reload, proxies.reload, sessions.reload, reloadAll]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useData(): AppData {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("DataProvider missing");
  return ctx;
}
