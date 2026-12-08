import { useCallback, useState } from "react";
import { useToast } from "../components/ui";
import { useData } from "./data";
import { launchProfile, run } from "./ipc";

/** Launch/stop helpers with toasts, pending state and live-state refresh. */
export function useProfileActions() {
  const toast = useToast();
  const { reloadSessions, reloadProfiles } = useData();
  const [busy, setBusy] = useState<Record<string, "launching" | "stopping">>({});

  const mark = (name: string, state?: "launching" | "stopping") =>
    setBusy((b) => {
      const next = { ...b };
      if (state) next[name] = state;
      else delete next[name];
      return next;
    });

  const launch = useCallback(async (name: string, opts: { cdp_port?: number; url?: string } = {}) => {
    mark(name, "launching");
    try {
      await launchProfile({ name, ...opts });
      toast.success(`${name} is running`, opts.cdp_port ? `CDP endpoint http://127.0.0.1:${opts.cdp_port}` : undefined);
      await Promise.all([reloadSessions(), reloadProfiles()]);
      return true;
    } catch (err) {
      toast.error(`Could not launch ${name}`, (err as Error).message);
      return false;
    } finally {
      mark(name);
    }
  }, [toast, reloadSessions, reloadProfiles]);

  const stop = useCallback(async (name: string) => {
    mark(name, "stopping");
    try {
      const result = await run("profiles.stop", { name });
      if (result.action === "not_running") toast.info(`${name} was not running`);
      else toast.success(`${name} stopped`, result.graceful ? "Closed gracefully." : `Forced: ${result.terminated_processes ?? 0} processes terminated.`);
      await reloadSessions();
    } catch (err) {
      toast.error(`Could not stop ${name}`, (err as Error).message);
    } finally {
      mark(name);
    }
  }, [toast, reloadSessions]);

  return { launch, stop, busy };
}
