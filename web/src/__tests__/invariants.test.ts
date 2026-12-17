import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * The properties the whole front end must have, asserted over its source.
 *
 * These are not style checks. Each one is a rule the backend enforces
 * structurally, and the UI is the surface where it would most plausibly be
 * undone by somebody adding a convenience.
 */

const SRC = join(import.meta.dirname, "..");

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((entry) => {
    const path = join(dir, entry);
    if (statSync(path).isDirectory()) return sources(path);
    return /\.tsx?$/.test(entry) ? [path] : [];
  });
}

const FILES = sources(SRC).filter((f) => !f.includes("__tests__"));

describe("the read side cannot write, except a draft and who to notify", () => {
  // "A dashboard that can place an order is a trading system with a chart
  // attached." Until 2026-12-04 this asserted no mutating request at all.
  // ADR-0041 decision 5 made exactly one exception: the strategy builder saves
  // draft definition files (and checks one without saving). The invariant
  // underneath is unchanged -- nothing here can place an order or touch what
  // trades -- so the test now pins the exception to those two paths, in one
  // file, rather than dropping the rule. ADR-0043 added the nightly
  // notification's switch, which stores a browser's address and nothing else.
  const WRITES = [
    "/strategies/check",
    "/strategies/drafts",
    "/notifications/on",
    "/notifications/off",
  ];

  it("makes mutating requests only from the API client", () => {
    const offenders: string[] = [];
    for (const file of FILES) {
      if (file.endsWith(join("lib", "api.ts"))) continue;
      const text = readFileSync(file, "utf8");
      if (
        /method:\s*["'`](POST|PUT|PATCH|DELETE)/i.test(text) ||
        /\.(post|put|patch|delete)\s*\(/.test(text) ||
        /\bpost\s*</.test(text)
      ) {
        offenders.push(file);
      }
    }
    expect(offenders).toEqual([]);
  });

  it("sends a write to the four decided paths and nowhere else", () => {
    const api = readFileSync(join(SRC, "lib", "api.ts"), "utf8");
    expect(api.match(/method:\s*["'`](POST|PUT|PATCH|DELETE)/gi)).toHaveLength(1);
    const targets = [...api.matchAll(/\bpost<[^>]*>\(\s*["'`]([^"'`]+)/g)].map((m) => m[1]);
    expect(targets.sort()).toEqual([...WRITES].sort());
  });
});

describe("no verdict is rendered", () => {
  it("never labels a security undervalued or overvalued", () => {
    // ADR-0036. A multiple has no absolute meaning without growth and risk,
    // valuation is horizon-dependent, and no fundamental signal has passed on
    // this corpus. If a label reappears, this fails.
    const offenders: string[] = [];
    for (const file of FILES) {
      const text = readFileSync(file, "utf8");
      // Only flag the words used as a rendered label, not the ADR's own
      // explanation of why there isn't one.
      const stripped = text.replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, "");
      if (/\b(undervalued|overvalued|fairly[ _]valued)\b/i.test(stripped)) {
        offenders.push(file);
      }
    }
    expect(offenders).toEqual([]);
  });
});

describe("tokens are the only source of colour", () => {
  it("uses no raw hex in a component or view", () => {
    // A hex in a component is a value that cannot follow the theme, and the
    // dark mode is selected rather than flipped — so a stray hex is a bug
    // that only shows up in one theme.
    const offenders: string[] = [];
    for (const file of FILES) {
      if (file.includes("tokens")) continue;
      const text = readFileSync(file, "utf8").replace(
        /\/\*[\s\S]*?\*\/|\/\/.*$/gm,
        "",
      );
      const hits = text.match(/#[0-9a-fA-F]{6}\b/g);
      if (hits) offenders.push(`${file}: ${hits.join(", ")}`);
    }
    expect(offenders).toEqual([]);
  });
});
