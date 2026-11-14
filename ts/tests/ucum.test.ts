import { describe, expect, test } from "vitest";
import { RefsError, checkUcum } from "../src/index.js";
import * as ucum from "../src/ucum.js";
import { label, loadFixture } from "./fixtures.js";

interface SyntaxCase {
  code: string;
  verdict: "ok" | "malformed";
  position?: number;
  note: string;
}

const DOC = loadFixture<{ grammar: string; revision: number; syntax: SyntaxCase[] }>("ucum.json");

function refusal(run: () => unknown): RefsError {
  try {
    run();
  } catch (e) {
    expect(e).toBeInstanceOf(RefsError);
    return e as RefsError;
  }
  throw new Error("expected a RefsError");
}

describe("ucum syntax oracle", () => {
  test.each(DOC.syntax.map((c) => [label(c.code), c] as const))("%s", (_name, c) => {
    if (c.verdict === "ok") {
      checkUcum(c.code);
    } else {
      const e = refusal(() => checkUcum(c.code));
      expect([e.kind, e.position]).toEqual(["malformed", c.position]);
    }
  });
});

describe("ucum syntax unit tests", () => {
  test("the fixture names the implemented grammar", () => {
    expect([DOC.grammar, DOC.revision]).toEqual([ucum.NAME, ucum.REVISION]);
    expect([ucum.NAME, ucum.REVISION]).toEqual(["ucum", 1]);
  });

  test("deep nesting is refused without a recursion error", () => {
    const e = refusal(() => checkUcum(`${"(".repeat(5000)}m`));
    expect([e.kind, e.position]).toEqual(["malformed", 32]);
  });

  test("a long flat code is accepted", () => {
    checkUcum(Array(20000).fill("m").join("."));
  });
});
