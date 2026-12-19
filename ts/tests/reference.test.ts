import { describe, expect, test } from "vitest";
import * as root from "../src/index.js";
import {
  Grammar,
  RefsError,
  Registry,
  UcumTables,
  parseCurie,
  parseUcumTable,
  parseVocabularies,
} from "../src/index.js";
import { checkReference, checkRelease } from "../src/reference.js";
import { loadFixture } from "./fixtures.js";

interface Case {
  text: string;
  release: string | null;
  context: string;
  tables: string[] | null;
  canonical?: string;
  error?: string;
  position?: number;
}

interface ResolutionRow {
  code: string;
  table: string;
  verdict: string;
  position?: number;
}

const DOC = loadFixture<{
  tables: string[];
  contexts: Record<string, { vocabularies: Record<string, unknown> }>;
  cases: Case[];
}>("reference.json");
const UCUM = loadFixture<{ tables: Record<string, unknown>; resolution: ResolutionRow[] }>("ucum.json");
const REG = Registry.default();
const CONTEXTS = Object.fromEntries(
  Object.entries(DOC.contexts).map(([name, body]) => [name, parseVocabularies(body.vocabularies, REG)]),
);
const TABLES = Object.fromEntries(DOC.tables.map((name) => [name, parseUcumTable(UCUM.tables[name])]));
const POSITIONLESS = new Set(["release_forbidden", "release_required", "unknown_release", "no_table"]);

function collection(names: string[] | null): UcumTables | null {
  return names === null ? null : new UcumTables(names.map((name) => TABLES[name]));
}

function refusal(run: () => unknown): RefsError {
  try {
    run();
  } catch (e) {
    expect(e).toBeInstanceOf(RefsError);
    return e as RefsError;
  }
  throw new Error("expected a RefsError");
}

describe("the reference oracle", () => {
  test.each(DOC.cases.map((c) => [`${c.text}|${c.release}|${c.context}|${JSON.stringify(c.tables)}`, c] as const))(
    "%s",
    (_name, c) => {
      const vocabularies = CONTEXTS[c.context];
      const tables = collection(c.tables);
      if (c.canonical !== undefined) {
        expect(String(checkReference(c.text, c.release, REG, vocabularies, tables))).toBe(c.canonical);
        return;
      }
      const e = refusal(() => checkReference(c.text, c.release, REG, vocabularies, tables));
      expect(e.kind).toBe(c.error);
      if (c.position !== undefined) expect(e.position).toBe(c.position);
      else if (POSITIONLESS.has(c.error as string)) expect(e.position).toBeUndefined();
    },
  );
});

describe("the resolution oracle", () => {
  test.each(UCUM.resolution.map((r) => [JSON.stringify(r.code), r] as const))("%s", (_name, row) => {
    const table = TABLES[row.table];
    const vocabularies = parseVocabularies({ ucum: { issuer: "external", release: table.version } }, REG);
    const tables = new UcumTables([table]);
    const text = `ucum:${row.code}`;
    if (row.verdict === "ok") {
      expect(String(checkReference(text, table.version, REG, vocabularies, tables))).toBe(text);
      return;
    }
    const e = refusal(() => checkReference(text, table.version, REG, vocabularies, tables));
    expect([e.kind, e.position]).toEqual([row.verdict, row.position]);
  });
});

describe("reference unit tests", () => {
  test("checkRelease alone", () => {
    const vocabularies = CONTEXTS.declared;
    checkRelease(parseCurie("ucum:m", REG), "t1", vocabularies);
    checkRelease(parseCurie("ucum:m", REG), "t0", vocabularies);
    checkRelease(parseCurie("mesh:D009101", REG), null, vocabularies);
    const req = refusal(() => checkRelease(parseCurie("ucum:m", REG), null, vocabularies));
    expect([req.kind, req.position]).toEqual(["release_required", undefined]);
    const unk = refusal(() => checkRelease(parseCurie("ucum:m", REG), "t9", vocabularies));
    expect([unk.kind, unk.position]).toEqual(["unknown_release", undefined]);
    const forb = refusal(() => checkRelease(parseCurie("mesh:D009101", REG), "2026", vocabularies));
    expect([forb.kind, forb.position]).toEqual(["release_forbidden", undefined]);
  });

  test("undefined release is treated as null in checkRelease and checkReference", () => {
    const vocabularies = CONTEXTS.declared;
    const req = refusal(() => checkRelease(parseCurie("ucum:m", REG), undefined as unknown as null, vocabularies));
    expect([req.kind, req.position]).toEqual(["release_required", undefined]);
    checkRelease(parseCurie("mesh:D009101", REG), undefined as unknown as null, vocabularies);
    expect(String(checkReference("mesh:D009101", undefined as unknown as null, REG, vocabularies, null))).toBe(
      "mesh:D009101",
    );
    const undeclared = refusal(() =>
      checkReference("ucum:m", undefined as unknown as null, REG, CONTEXTS.undeclared, collection(["t1"])),
    );
    expect([undeclared.kind, undeclared.position]).toEqual(["release_required", undefined]);
  });

  test("unknown_unit position counts code points before the local id", () => {
    const reg = Registry.fromDocument({
      version: "v",
      prefixes: { ucum: { name: "U", pattern: null, uri_format: null, synonyms: ["\u{1F600}"] } },
    }).withGrammars(new Map([["ucum", new Grammar("ucum", 1)]]));
    const vocab = parseVocabularies({ ucum: { issuer: "external", release: "t1" } }, reg);
    const e = refusal(() => checkReference("\u{1F600}:hz", "t1", reg, vocab, new UcumTables([TABLES.t1])));
    expect([e.kind, e.position]).toEqual(["unknown_unit", 2]);
  });

  test("an undeclared ucum with tables says to declare the vocabulary", () => {
    const e = refusal(() => checkReference("ucum:m", null, REG, CONTEXTS.undeclared, collection(["t1"])));
    expect(e.kind).toBe("release_required");
    expect(e.detail).toMatch(/declare/);
  });

  test("the resolution function is not exported from the package root", () => {
    expect(Object.keys(root).filter((name) => /resolve/i.test(name))).toEqual([]);
  });

  test("collections do not follow later changes to what built them", () => {
    const document = structuredClone(UCUM.tables.t1) as { atoms: Record<string, boolean> };
    const table = parseUcumTable(document);
    const sequence = [table];
    const tables = new UcumTables(sequence);
    document.atoms.zz = false;
    (table.atoms as Set<string>).add("zz");
    (table.prefixes as Set<string>).add("zz");
    (table.metric as Set<string>).add("zz");
    expect(table.atoms.has("zz")).toBe(false);
    const other = structuredClone(UCUM.tables.t1) as { atoms: Record<string, boolean> };
    other.atoms.zz = false;
    sequence.splice(0, sequence.length, parseUcumTable(other));
    const vocabularies = CONTEXTS.declared;
    const e = refusal(() => checkReference("ucum:zz", "t1", REG, vocabularies, tables));
    expect([e.kind, e.position]).toEqual(["unknown_unit", 5]);
    checkReference("ucum:km/s", "t1", REG, vocabularies, tables);
  });

  test("a forbidden release says to declare the vocabulary", () => {
    const e = refusal(() => checkReference("ucum:km/s", "t1", REG, CONTEXTS.undeclared, collection(["t1"])));
    expect(e.kind).toBe("release_forbidden");
    expect(e.detail).toMatch(/declare it/);
  });

  test.each([
    ["Map", () => new Map([["t1", TABLES.t1]])],
    ["array", () => [TABLES.t1]],
  ])("a %s as tables is a TypeError", (_name, make) => {
    for (const [text, release] of [
      ["ucum:km/s", "t1"],
      ["ncbitaxon:9606", null],
    ] as const) {
      expect(() => checkReference(text, release, REG, CONTEXTS.declared, make() as unknown as UcumTables)).toThrow(
        TypeError,
      );
    }
  });

  test("an object with its own get is a TypeError", () => {
    const fake = { get: () => TABLES.t1 } as unknown as UcumTables;
    expect(() => checkReference("ucum:km/s", "t1", REG, CONTEXTS.declared, fake)).toThrow(TypeError);
  });
});
