// Contract tests for commands.json: the argv builder's validation rules, and that
// every command produces an argv the real Python CLI parser accepts.
import { spawnSync } from "node:child_process";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { buildArgv, CommandError } from "../shared/argv.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const spec = JSON.parse(readFileSync(join(here, "..", "commands.json"), "utf8"));
const repo = resolve(here, "..", "..", "..");
const python = process.env.EB_PYTHON
  ?? [join(repo, "packages/python/.venv/Scripts/python.exe"), join(repo, "packages/python/.venv/bin/python")].find(existsSync);

const SAMPLES = {
  string: (name, s) => (s.pattern?.includes("[0-9]{3,5}x") ? "1366x768" : s.pattern?.startsWith("^(https") || s.pattern === "^https?://" ? "https://example.com"
    : s.pattern === "^[A-Za-z]{2}$" ? "US" : s.pattern?.startsWith("^(auto") ? "auto" : s.pattern?.startsWith("^[0-9]") ? "158.0.1.2" : s.pattern?.startsWith("^[a-z]") || s.pattern?.startsWith("^([a-z]") ? "edge" : `sample_${name}`),
  "string[]": () => ["one", "two"],
  int: (_n, s) => s.min ?? 1,
  bool: () => true,
  enum: (_n, s) => s.values[0],
  secret: () => "s3cret",
  text: () => '{"format":"enigmabrowser.profile"}',
  path: () => "C:/tmp/profile.json",
};

function sampleParams(command) {
  return Object.fromEntries(Object.entries(command.params ?? {}).map(([n, s]) => [n, SAMPLES[s.type](n, s)]));
}

describe("argv builder", () => {
  const create = spec.commands["profiles.create"];
  it("maps flags, repeats, switches and bools", () => {
    const { argv } = buildArgv(create, { name: "A", tags: ["x", "y"], headless: false, viewport: "1280x800" });
    expect(argv).toEqual(["profiles", "create", "A", "--json", "--tag", "x", "--tag", "y", "--viewport", "1280x800", "--headed"]);
  });
  it("rejects option injection, unknown params and bad formats", () => {
    expect(() => buildArgv(create, { name: "--help" })).toThrow(CommandError);
    expect(() => buildArgv(create, { name: "A", evil: "x" })).toThrow(/unknown parameter/);
    expect(() => buildArgv(create, { name: "A", viewport: "big" })).toThrow(/invalid format/);
    expect(() => buildArgv(create, { name: "A", tags: ["-x"] })).toThrow(CommandError);
    expect(() => buildArgv(create, {})).toThrow(/required/);
    expect(() => buildArgv(spec.commands["activity.list"], { limit: 5000 })).toThrow(/range/);
  });
  it("sends secrets on stdin, never in argv", () => {
    const { argv, stdin } = buildArgv(spec.commands["enigmaproxy.set_api_key"], { api_key: "k-123" });
    expect(argv.join(" ")).not.toContain("k-123");
    expect(stdin).toBe("k-123\n");
    expect(() => buildArgv(spec.commands["enigmaproxy.set_api_key"], { api_key: "a\nb" })).toThrow(CommandError);
  });
  it("every argv template references a declared parameter", () => {
    for (const [name, command] of [...Object.entries(spec.commands), ...Object.entries(spec.spawn)]) {
      for (const part of command.argv) {
        if (typeof part !== "string") expect(command.params?.[part.param], `${name}: ${part.param}`).toBeDefined();
      }
      if (command.stdin) expect(command.params?.[command.stdin], `${name} stdin`).toBeDefined();
    }
  });
});

// Shared contract cases: the Rust core (src-tauri/src/commands.rs) must build the same argv/stdin and
// reject the same inputs. Regenerate with UPDATE_CONTRACT_CASES=1 after changing commands.json or argv.mjs.
const CASES_FILE = join(here, "contract-cases.json");

function invalidValues(name, s) {
  const tooLong = (unit) => (s.max ? unit.repeat(Math.ceil((s.max + 1) / unit.length)) : null);
  switch (s.type) {
    case "string": case "path": case "secret": case "text":
      return ["-x", "a\u0001b", "a\nb", 123, null, tooLong("a"), tooLong("\u{1F600}"), ""].filter((v) => v !== null || s.type === "string");
    case "int": return [(s.min ?? 0) - 1, (s.max ?? 1e9) + 1, "5", 1.5, true];
    case "bool": return ["true", 1, null];
    case "enum": return ["not-a-value", 1, ""];
    case "string[]": return [["-x"], "one", [1], ["a\u0001"], []];
    default: throw new Error(`no invalid samples for ${name}: ${s.type}`);
  }
}

function contractCases() {
  const cases = [];
  const add = (command, params) => {
    let expect;
    try {
      const { argv, stdin } = buildArgv(group(command)[command], params);
      expect = { ok: true, argv, stdin: stdin ?? null };
    } catch (err) {
      if (!(err instanceof CommandError)) throw err;
      expect = { ok: false };
    }
    cases.push({ command, params, expect });
  };
  for (const [name, command] of [...Object.entries(spec.commands), ...Object.entries(spec.spawn)]) {
    const full = sampleParams(command);
    add(name, full);
    add(name, Object.fromEntries(Object.entries(full).filter(([n]) => command.params[n].required)));
    add(name, { ...full, evil: "x" });
    for (const [param, s] of Object.entries(command.params ?? {})) {
      for (const bad of invalidValues(param, s)) add(name, { ...full, [param]: bad });
    }
  }
  // Location codes exactly as the EnigmaProxy locations endpoints return them, and values that would break a username.
  const generate = sampleParams(spec.commands["enigmaproxy.generate"]);
  const locations = sampleParams(spec.commands["enigmaproxy.locations"]);
  for (const code of ["new+york", "brake+(unterweser)", "burgdorf,+hanover", "ft.+pierce", "reichenbach/vogtland", "BeverlyHills", "a:b", "u@h", "a b", "+x"]) {
    add("enigmaproxy.generate", { ...generate, state: code, city: code });
    add("enigmaproxy.locations", { ...locations, kind: "cities", state: code });
  }
  return cases;
}

function group(name) {
  return name in spec.commands ? spec.commands : spec.spawn;
}

describe("contract cases shared with the Rust core", () => {
  it("contract-cases.json matches the JavaScript builder", () => {
    const cases = contractCases();
    const text = JSON.stringify({ note: "Generated by test/commands.test.mjs (UPDATE_CONTRACT_CASES=1). Checked by cargo test.", cases }, null, 1) + "\n";
    if (process.env.UPDATE_CONTRACT_CASES === "1") writeFileSync(CASES_FILE, text);
    expect(existsSync(CASES_FILE), "run with UPDATE_CONTRACT_CASES=1").toBe(true);
    expect(readFileSync(CASES_FILE, "utf8")).toBe(text);
    expect(cases.filter((c) => c.expect.ok).length).toBeGreaterThan(50);
    expect(cases.filter((c) => !c.expect.ok).length).toBeGreaterThan(200);
  });
});

describe.skipIf(!python)("Python CLI accepts every command", () => {
  it("parses all generated argv lists", () => {
    const cases = [...Object.entries(spec.commands), ...Object.entries(spec.spawn)].map(([name, command]) => {
      const minimal = Object.fromEntries(Object.entries(command.params ?? {}).filter(([, s]) => s.required)
        .map(([n, s]) => [n, SAMPLES[s.type](n, s)]));
      return [[name, buildArgv(command, sampleParams(command)).argv], [`${name} (minimal)`, buildArgv(command, minimal).argv]];
    }).flat();
    const script = [
      "import json, sys",
      "from enigmabrowser.cli import build_parser",
      "bad = []",
      "for name, argv in json.load(sys.stdin):",
      "    try:",
      "        build_parser().parse_args(argv)",
      "    except SystemExit:",
      "        bad.append([name, argv])",
      "print(json.dumps(bad))",
    ].join("\n");
    const result = spawnSync(python, ["-c", script], { input: JSON.stringify(cases), encoding: "utf8" });
    expect(result.status, result.stderr).toBe(0);
    expect(JSON.parse(result.stdout)).toEqual([]);
  });
});
