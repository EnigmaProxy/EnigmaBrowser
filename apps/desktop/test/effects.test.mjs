// React calls whatever an effect returns as its cleanup. An expression-bodied effect such as
// `useEffect(() => el.scrollIntoView(...), [])` returns that call's value, which in current Chromium can be a
// Promise, and crashes the UI with "destroy is not a function". Effects must use a block body.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

function sources(dir) {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? sources(path) : /\.(tsx?|jsx?)$/.test(name) ? [path] : [];
  });
}

const EXPRESSION_EFFECT = /use(Layout)?Effect\(\s*(async\s*)?\([^)]*\)\s*=>\s*[^{\s]/;

describe("React effects", () => {
  it("the check recognises an expression-bodied effect", () => {
    expect(EXPRESSION_EFFECT.test('useEffect(() => ref.current?.scrollIntoView({ behavior: "smooth" }), [x]);')).toBe(true);
    expect(EXPRESSION_EFFECT.test("useEffect(() => void load(), [load]);")).toBe(true);
    expect(EXPRESSION_EFFECT.test("useEffect(() => {")).toBe(false);
  });

  it("use a block body, so they never return a non-function", () => {
    const offenders = [];
    for (const file of sources(resolve(dirname(fileURLToPath(import.meta.url)), "..", "src"))) {
      readFileSync(file, "utf8").split("\n").forEach((line, i) => {
        if (EXPRESSION_EFFECT.test(line)) offenders.push(`${file}:${i + 1}`);
      });
    }
    expect(offenders).toEqual([]);
  });
});
