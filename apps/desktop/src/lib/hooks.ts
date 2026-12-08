import { useCallback, useEffect, useRef, useState } from "react";
import { run, type CommandName, type CommandResults, type Params } from "./ipc";

export interface Query<T> {
  data: T | undefined;
  error: string | undefined;
  loading: boolean;
  reload: () => Promise<void>;
}

/** Run a command on mount (and every `interval` ms when given); exposes reload(). */
export function useCommand<K extends CommandName>(name: K, params: Params = {}, interval?: number): Query<CommandResults[K]> {
  const [data, setData] = useState<CommandResults[K]>();
  const [error, setError] = useState<string>();
  const [loading, setLoading] = useState(true);
  const key = JSON.stringify(params);
  const alive = useRef(true);

  const reload = useCallback(async () => {
    try {
      const result = await run(name, JSON.parse(key) as Params);
      if (alive.current) {
        setData(result);
        setError(undefined);
      }
    } catch (err) {
      if (alive.current) setError((err as Error).message);
    } finally {
      if (alive.current) setLoading(false);
    }
  }, [name, key]);

  useEffect(() => {
    alive.current = true;
    void reload();
    if (!interval) return () => { alive.current = false; };
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void reload();
    }, interval);
    return () => {
      alive.current = false;
      window.clearInterval(timer);
    };
  }, [reload, interval]);

  return { data, error, loading, reload };
}

/** Wrap an async action with a pending flag. */
export function useAction() {
  const [pending, setPending] = useState<string | null>(null);
  const runAction = useCallback(async <T,>(key: string, fn: () => Promise<T>): Promise<T | undefined> => {
    setPending(key);
    try {
      return await fn();
    } finally {
      setPending(null);
    }
  }, []);
  return { pending, runAction };
}
