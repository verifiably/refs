import { describe, expect, test } from "vitest";
import * as root from "../src/index.js";
import { RefsError, type UcumTable, UcumTables, checkUcum, parseUcumTable } from "../src/index.js";
import * as ucum from "../src/ucum.js";
import { label, loadFixture } from "./fixtures.js";

interface SyntaxCase {
  code: string;
  verdict: "ok" | "malformed";
  position?: number;
  note: string;
}

interface TableCase {
  document: unknown;
  note: string;
}

const DOC = loadFixture<{
  grammar: string;
  revision: number;
  syntax: SyntaxCase[];
  tables: Record<string, unknown>;
  tables_accepted: TableCase[];
  tables_refused: TableCase[];
  collections_refused: { tables: (string | unknown)[]; note: string }[];
}>("ucum.json");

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

const T1 = parseUcumTable(DOC.tables.t1);

function same(a: UcumTable, b: UcumTable): boolean {
  const eq = (x: ReadonlySet<string>, y: ReadonlySet<string>) => x.size === y.size && [...x].every((v) => y.has(v));
  return a.version === b.version && eq(a.prefixes, b.prefixes) && eq(a.atoms, b.atoms) && eq(a.metric, b.metric);
}

describe("ucum tables oracle", () => {
  test.each(DOC.tables_accepted.map((c) => [c.note, c] as const))("accepted: %s", (_n, c) => {
    parseUcumTable(c.document);
  });

  test.each(DOC.tables_refused.map((c) => [c.note, c] as const))("refused: %s", (_n, c) => {
    const e = refusal(() => parseUcumTable(c.document));
    expect([e.kind, e.position]).toEqual(["invalid_table", undefined]);
  });

  test.each(DOC.collections_refused.map((c) => [c.note, c] as const))("collection refused: %s", (_n, c) => {
    const tables = c.tables.map((entry) => parseUcumTable(typeof entry === "string" ? DOC.tables[entry] : entry));
    const e = refusal(() => new UcumTables(tables));
    expect([e.kind, e.position]).toEqual(["invalid_table", undefined]);
  });
});

describe("ucum tables unit tests", () => {
  test("table fields", () => {
    expect(T1.version).toBe("t1");
    expect(T1.prefixes.has("da")).toBe(true);
    expect(T1.metric.has("m")).toBe(true);
    expect(T1.metric.has("h")).toBe(false);
    expect(T1.metric.size).toBeLessThan(T1.atoms.size);
    expect([...T1.metric].every((c) => T1.atoms.has(c))).toBe(true);
  });

  test("collection lookup is exact", () => {
    const tables = new UcumTables([T1]);
    expect(tables.get("t1")).toBe(T1);
    expect(tables.get("T1")).toBeUndefined();
    expect(tables.get("__proto__")).toBeUndefined();
    expect(new UcumTables([]).get("t1")).toBeUndefined();
  });

  test("__proto__ and constructor keys are ordinary codes", () => {
    const table = parseUcumTable(JSON.parse('{"version":"p","prefixes":[],"atoms":{"__proto__":false}}'));
    expect([...table.atoms]).toEqual(["__proto__"]);
    const other = parseUcumTable(DOC.tables_accepted[2].document);
    expect([...other.atoms].sort()).toEqual(["__proto__", "constructor"]);
    expect([...other.metric]).toEqual(["constructor"]);
  });

  test("a table does not follow later changes to its document", () => {
    const doc = structuredClone(DOC.tables.t1) as { prefixes: string[]; atoms: Record<string, boolean> };
    const table = parseUcumTable(doc);
    doc.atoms.zz = false;
    doc.atoms.q = true;
    doc.prefixes.push("z");
    expect(table.atoms.has("zz")).toBe(false);
    expect(table.metric.has("q")).toBe(false);
    expect(table.prefixes.has("z")).toBe(false);
    expect(same(table, parseUcumTable(DOC.tables.t1))).toBe(true);
  });

  test("values a table returns cannot change it", () => {
    for (const name of ["prefixes", "atoms", "metric"] as const) {
      (T1[name] as Set<string>).add("zz");
      expect(T1[name].has("zz")).toBe(false);
    }
    expect(() => {
      (T1 as { version: string }).version = "x";
    }).toThrow(TypeError);
    expect(T1.version).toBe("t1");
    expect(Object.isFrozen(T1)).toBe(true);
  });

  test("a table exposes no resolution operation", () => {
    const names = new Set([
      ...Object.getOwnPropertyNames(T1),
      ...Object.getOwnPropertyNames(Object.getPrototypeOf(T1)),
    ]);
    names.delete("constructor");
    expect([...names].sort()).toEqual(["atoms", "metric", "prefixes", "version"]);
    expect(Object.keys(root).filter((n) => n.toLowerCase().includes("resolve"))).toEqual([]);
    // The one internal resolution function, exported for reference.ts and absent from the root above.
    expect(Object.keys(ucum).filter((n) => n.toLowerCase().includes("resolve"))).toEqual(["resolveUnits"]);
  });

  test("a table cannot be constructed directly", () => {
    const Ctor = root.UcumTable as unknown as new (...args: unknown[]) => unknown;
    expect(() => new Ctor("v", new Set(), new Set(), new Set())).toThrow();
    const standard = new Set(Object.getOwnPropertyNames(class {}));
    const extras = Object.getOwnPropertyNames(root.UcumTable).filter((name) => !standard.has(name));
    expect(extras).toEqual([]);
    expect(Object.getOwnPropertySymbols(root.UcumTable)).toEqual([]);
  });

  test("table getters throw TypeError on a non-table receiver", () => {
    for (const name of ["prefixes", "atoms", "metric"] as const) {
      const getter = Object.getOwnPropertyDescriptor(root.UcumTable.prototype, name)?.get;
      expect(getter).toBeTypeOf("function");
      expect(() => getter?.call({})).toThrow(TypeError);
      expect(() => getter?.call(Object.create(root.UcumTable.prototype))).toThrow(TypeError);
    }
  });

  test("parseUcumTable refuses non-plain objects and accepts null-prototype objects", () => {
    class FakeDoc {
      version = "v";
      prefixes: string[] = [];
      atoms = { m: true };
    }
    class FakeAtoms {
      m = true;
    }
    for (const bad of [
      new Map(),
      new Date(),
      new FakeDoc(),
      Object.assign(new Date(), { version: "v", prefixes: [], atoms: { m: true } }),
      { version: "v", prefixes: [], atoms: new FakeAtoms() },
      { version: "v", prefixes: [], atoms: Object.assign(new Date(), { m: true }) },
    ]) {
      const e = refusal(() => parseUcumTable(bad));
      expect([e.kind, e.position]).toEqual(["invalid_table", undefined]);
    }
    const nullProtoAtoms = Object.assign(Object.create(null), { m: true });
    const nullProtoDoc = Object.assign(Object.create(null), {
      version: "v",
      prefixes: [],
      atoms: nullProtoAtoms,
    });
    const table = parseUcumTable(nullProtoDoc);
    expect([...table.atoms]).toEqual(["m"]);
  });

  test("a collection does not follow later changes to its sequence", () => {
    const sequence = [T1];
    const tables = new UcumTables(sequence);
    sequence.length = 0;
    sequence.push(parseUcumTable({ version: "t1", prefixes: [], atoms: { zz: false } }));
    expect(tables.get("t1")).toBe(T1);
  });

  test("a collection cannot be changed after it is built", () => {
    const tables = new UcumTables([T1]);
    const other = parseUcumTable(DOC.tables.t2);
    expect(Object.isFrozen(tables)).toBe(true);
    expect(() => {
      (tables as { get: unknown }).get = () => other;
    }).toThrow(TypeError);
    expect(() => {
      (tables as unknown as { extra: unknown }).extra = 1;
    }).toThrow(TypeError);
    expect(tables.get("t1")).toBe(T1);
    expect(tables.get("t2")).toBeUndefined();
  });

  test("a collection refuses a non-table", () => {
    const e = refusal(() => new UcumTables([DOC.tables.t1 as UcumTable]));
    expect(e.kind).toBe("invalid_table");
  });
});
