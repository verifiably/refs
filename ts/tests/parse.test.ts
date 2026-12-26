import { describe, expect, test } from "vitest";
import { Curie, GRAMMARS, Grammar, LocalScheme, RefsError, Registry, Scheme, parseCurie } from "../src/index.js";
import { loadFixture } from "./fixtures.js";

interface ParseCase {
  text: string;
  canonical?: string;
  error?: string;
  position?: number;
}

const registry = Registry.default();

function refusal(run: () => unknown): RefsError {
  try {
    run();
  } catch (e) {
    expect(e).toBeInstanceOf(RefsError);
    return e as RefsError;
  }
  throw new Error("expected a RefsError");
}

describe("parse oracle", () => {
  test.each(loadFixture<ParseCase[]>("parse.json").map((c) => [JSON.stringify(c.text), c] as const))(
    "%s",
    (_name, c) => {
      if (c.error !== undefined) {
        const e = refusal(() => parseCurie(c.text, registry));
        expect(e.kind).toBe(c.error);
        if (c.position !== undefined) expect(e.position).toBe(c.position);
      } else {
        expect(String(parseCurie(c.text, registry))).toBe(c.canonical);
      }
    },
  );
});

describe("Curie and Scheme", () => {
  test("text form, equality of parts, immutability", () => {
    const curie = new Curie("geo", "GSE1");
    expect(String(curie)).toBe("geo:GSE1");
    expect(curie).toEqual(new Curie("geo", "GSE1"));
    expect(() => {
      (curie as { local: string }).local = "x";
    }).toThrow(TypeError);
  });

  test("the local id is kept as given", () => {
    expect(parseCurie("figshare:0012", registry)).toEqual(new Curie("figshare", "0012"));
  });

  test("local schemes parse after withLocal", () => {
    const reg = registry.withLocal([
      new LocalScheme({
        prefix: "lit.x",
        name: "x",
        pattern: "^[0-9]+$",
        uriFormat: null,
        why: "test",
        issuedBy: "lit",
      }),
    ]);
    expect(parseCurie("LIT.X:12", reg)).toEqual(new Curie("lit.x", "12"));
    expect(refusal(() => parseCurie("lit.x:abc", reg)).kind).toBe("malformed");
  });

  test("a scheme without a pattern accepts any local id", () => {
    const scheme = registry.scheme("aaindex");
    expect(scheme.pattern).toBeNull();
    expect(scheme.matches("whatever: this is")).toBe(true);
  });

  test("a scheme match is a full match of the whole local id", () => {
    const scheme = registry.scheme("hgnc");
    expect(scheme.matches("6390")).toBe(true);
    expect(scheme.matches("6390\n")).toBe(false);
    expect(scheme.matches("١٢٣")).toBe(false);
    expect(scheme.matches("")).toBe(false);
  });

  test("a refused scheme refuses every local id", () => {
    const scheme = registry.scheme("vegbank");
    expect(scheme.refused).not.toBeNull();
    expect(scheme.pattern).toBeNull();
    expect(refusal(() => scheme.matches("anything")).kind).toBe("unsupported_pattern");
  });

  test("a scheme is frozen data", () => {
    const scheme = new Scheme({
      prefix: "p",
      name: "P",
      pattern: null,
      uriFormat: null,
      synonyms: [],
      issuedBy: null,
      refused: null,
    });
    expect(() => {
      (scheme as { name: string }).name = "x";
    }).toThrow(TypeError);
  });
});

describe("named grammars", () => {
  test("a grammar is frozen data", () => {
    expect(() => {
      (new Grammar("ucum", 1) as { revision: number }).revision = 2;
    }).toThrow(TypeError);
  });

  test("GRAMMARS is immutable at runtime", () => {
    expect(Object.isFrozen(GRAMMARS)).toBe(true);
    expect(GRAMMARS.size).toBe(1);
    expect(GRAMMARS.has("ucum")).toBe(true);
    expect([...GRAMMARS.keys()]).toEqual(["ucum"]);
    const seen: string[] = [];
    GRAMMARS.forEach((_value, key) => seen.push(key));
    expect(seen).toEqual(["ucum"]);
    const ucum = GRAMMARS.get("ucum");
    expect(ucum).toBeDefined();
    expect(Object.isFrozen(ucum)).toBe(true);
    expect((GRAMMARS as unknown as { set?: unknown }).set).toBeUndefined();
    expect(() => {
      Map.prototype.set.call(GRAMMARS, "ucum", { revision: 1, check: () => {} });
    }).toThrow(TypeError);
    expect(() => {
      (ucum as { revision: number }).revision = 99;
    }).toThrow(TypeError);
    expect(refusal(() => parseCurie("ucum:not a unit", registry)).kind).toBe("malformed");
  });

  test("Scheme refuses grammar with pattern or refused, and unimplemented grammar or revision", () => {
    const base = {
      prefix: "u",
      name: "U",
      pattern: null as string | null,
      uriFormat: null,
      synonyms: [],
      issuedBy: null,
      refused: null as string | null,
    };
    expect(() => new Scheme({ ...base, pattern: "^[a-z]+$", grammar: new Grammar("ucum", 1) })).toThrow(/pattern/);
    expect(() => new Scheme({ ...base, refused: "bad", grammar: new Grammar("ucum", 1) })).toThrow(/refused/);
    expect(() => new Scheme({ ...base, grammar: new Grammar("ucum", 99) })).toThrow(/revision/);
    expect(() => new Scheme({ ...base, grammar: new Grammar("nope", 1) })).toThrow(/implements no grammar/);
  });

  test("Scheme does not expose a public check method", () => {
    expect("check" in Scheme.prototype).toBe(false);
    expect("check" in registry.scheme("ucum")).toBe(false);
  });

  test("the position counts code points before the local id", () => {
    const e = refusal(() => parseCurie("UCUM:\u{1F600}", registry));
    expect([e.kind, e.position]).toEqual(["malformed", 5]);
    const reg = Registry.fromDocument({
      version: "v",
      prefixes: { ucum: { name: "U", pattern: null, uri_format: null, synonyms: ["\u{1F600}"] } },
    }).withGrammars(new Map([["ucum", new Grammar("ucum", 1)]]));
    const astral = refusal(() => parseCurie("\u{1F600}:m s", reg));
    expect([astral.kind, astral.position]).toEqual(["malformed", 3]);
  });
});
