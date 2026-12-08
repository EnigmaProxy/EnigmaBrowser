// The UI's location rules must match the shared EnigmaProxy spec: only Residential and Budget Residential
// packages can choose a location (spec/enigmaproxy/gateways.json, api.locations).
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  filterLocations, LOCATION_RE, locationProductFor, PACKAGE_LOCATION_PRODUCTS, TARGETING, targetingFor,
} from "../src/lib/locations.ts";

const here = dirname(fileURLToPath(import.meta.url));
const spec = JSON.parse(readFileSync(join(here, "..", "..", "..", "spec", "enigmaproxy", "gateways.json"), "utf8"));
const commands = JSON.parse(readFileSync(join(here, "..", "commands.json"), "utf8")).commands;

describe("location rules", () => {
  it("match the shared spec", () => {
    expect(PACKAGE_LOCATION_PRODUCTS).toEqual(spec.api.locations.package_products);
    expect(TARGETING).toEqual(spec.api.locations.targeting);
    expect(commands["enigmaproxy.locations"].params.product.values).toEqual(spec.api.locations.products);
  });

  it("only Residential and Budget Residential packages can choose a location", () => {
    expect(locationProductFor("residential_new")).toBe("residential");
    expect(locationProductFor("budget_residential")).toBe("budget_residential");
    for (const p of ["residential", "premium_residential", "enterprise_residential", "isp", "datacenter", "", null, undefined]) {
      expect(locationProductFor(p), String(p)).toBeNull();
    }
    expect(targetingFor(null)).toEqual({ country: false, state: false, city: false });
    expect(targetingFor("budget_residential").state).toBe(false);
  });

  it("uses the same code pattern as the IPC contract", () => {
    for (const name of ["enigmaproxy.generate", "enigmaproxy.locations"]) {
      expect(commands[name].params.state.pattern).toBe(LOCATION_RE.source);
    }
    for (const code of ["new+york", "brake+(unterweser)", "burgdorf,+hanover", "ft.+pierce", "reichenbach/vogtland", "BeverlyHills"]) {
      expect(LOCATION_RE.test(code), code).toBe(true);
    }
    for (const bad of ["a b", "a:b", "u@h", "+x", "-x", ""]) expect(LOCATION_RE.test(bad), bad).toBe(false);
  });

  it("ranks search results: exact, prefix, word prefix, substring", () => {
    const items = ["york", "new+york", "yorktown", "west+new+york", "newark"].map((code) => ({ code, name: code, label: code.replace(/\+/g, " ") }));
    expect(filterLocations(items, "york").matches.map((l) => l.code)).toEqual(["york", "new+york", "yorktown", "west+new+york"]);
    expect(filterLocations(items, "New York").matches.map((l) => l.code)).toEqual(["new+york", "west+new+york"]);
    expect(filterLocations(items, "new_york").matches[0].code).toBe("new+york");
    expect(filterLocations(items, "").total).toBe(5);
    expect(filterLocations(items, "", 2)).toEqual({ matches: items.slice(0, 2), total: 5 });
    expect(filterLocations(items, "zzz").total).toBe(0);
  });
});
