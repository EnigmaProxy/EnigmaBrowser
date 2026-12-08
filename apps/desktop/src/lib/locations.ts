// EnigmaProxy location targeting. Only Residential and Budget Residential packages can choose a location;
// every other product ignores country/state/city, so the UI never offers it for them.
// The mapping mirrors spec/enigmaproxy/gateways.json (api.locations); test/locations.test.mjs keeps them in sync.
import { useEffect, useState } from "react";
import { run } from "./ipc";
import type { Location } from "./types";

export type LocationProduct = "residential" | "budget_residential";
export type LocationKind = "countries" | "states" | "cities";
export interface LocationTargeting { country: boolean; state: boolean; city: boolean }

/** Customer API package product -> product of the locations endpoints. */
export const PACKAGE_LOCATION_PRODUCTS: Readonly<Record<string, LocationProduct>> = {
  residential_new: "residential",
  budget_residential: "budget_residential",
};

export const TARGETING: Readonly<Record<LocationProduct, LocationTargeting>> = {
  residential: { country: true, state: true, city: true },
  budget_residential: { country: true, state: false, city: true },
};

const NONE: LocationTargeting = { country: false, state: false, city: false };

export function locationProductFor(packageProduct: string | null | undefined): LocationProduct | null {
  return (packageProduct && PACKAGE_LOCATION_PRODUCTS[packageProduct]) || null;
}

export function targetingFor(product: LocationProduct | null): LocationTargeting {
  return product ? TARGETING[product] : NONE;
}

export function describeTargeting(t: LocationTargeting): string {
  const parts = (["country", "state", "city"] as const).filter((k) => t[k]);
  return parts.length ? parts.map((p, i) => (i === 0 ? p.charAt(0).toUpperCase() + p.slice(1) : p)).join(", ") : "";
}

/** Same charset as the codes the locations endpoints return ("new+york", "brake+(unterweser)"). */
export const LOCATION_RE = /^[A-Za-z0-9][A-Za-z0-9_.+(),/-]{0,63}$/;
export const COUNTRY_RE = /^[A-Za-z]{2}$/;

// Each CLI call is a new process, so lists are cached here for the app session (they change rarely; 15 minutes).
const TTL_MS = 15 * 60 * 1000;
const cache = new Map<string, { at: number; value: Promise<Location[]> }>();

export function fetchLocations(kind: LocationKind, product: LocationProduct, country?: string, state?: string): Promise<Location[]> {
  const key = [kind, product, country?.toUpperCase() ?? "", state ?? ""].join("|");
  const hit = cache.get(key);
  if (hit && Date.now() - hit.at < TTL_MS) return hit.value;
  const value = run("enigmaproxy.locations", { kind, product, country: country || undefined, state: state || undefined });
  cache.set(key, { at: Date.now(), value });
  value.catch(() => cache.delete(key)); // do not cache failures
  return value;
}

export interface LocationList {
  items: Location[] | null;
  loading: boolean;
  error: string | null;
  retry: () => void;
}

/** Loads a list when `enabled`; `items` is null until loaded (or while disabled). */
export function useLocations(enabled: boolean, kind: LocationKind, product: LocationProduct | null, country?: string, state?: string): LocationList {
  const [items, setItems] = useState<Location[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const ready = enabled && product !== null && (kind === "countries" || COUNTRY_RE.test(country ?? ""));
  useEffect(() => {
    setItems(null);
    setError(null);
    if (!ready || !product) {
      setLoading(false);
      return;
    }
    let live = true;
    setLoading(true);
    fetchLocations(kind, product, country, state).then(
      (value) => { if (live) setItems(value); },
      (err: unknown) => { if (live) setError((err as Error).message); },
    ).finally(() => { if (live) setLoading(false); });
    return () => {
      live = false;
    };
  }, [ready, kind, product, country, state, attempt]);
  return { items, loading, error, retry: () => setAttempt((n) => n + 1) };
}

const norm = (text: string) => text.replace(/[\s+_-]+/g, " ").trim().toLowerCase();

/** Entries matching a search, best first: exact, then prefix, then substring (code or label). */
export function filterLocations(items: Location[], query: string, limit = 100): { matches: Location[]; total: number } {
  const q = norm(query);
  if (!q) return { matches: items.slice(0, limit), total: items.length };
  const exact: Location[] = [];
  const prefix: Location[] = [];
  const rest: Location[] = [];
  for (const item of items) {
    const code = norm(item.code);
    const label = norm(item.label);
    if (code === q || label === q) exact.push(item);
    else if (code.startsWith(q) || label.startsWith(q) || label.split(" ").some((w) => w.startsWith(q))) prefix.push(item);
    else if (code.includes(q) || label.includes(q)) rest.push(item);
  }
  const all = [...exact, ...prefix, ...rest];
  return { matches: all.slice(0, limit), total: all.length };
}
