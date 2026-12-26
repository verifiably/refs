import { createHash } from "node:crypto";
import { cpSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import canonicalize from "canonicalize";
import { describe, expect, test } from "vitest";
import { Grammar, LocalScheme, RefsError, Registry, parseCurie } from "../src/index.js";
import {
  amendmentsFromTable,
  grammarsFromTable,
  localSchemesFromTable,
  parseGrammarsToml,
  readData,
} from "../src/registry.js";
import { loadFixture } from "./fixtures.js";

interface Oracle {
  version: string;
  fingerprint: string;
  lookups: [string, string | null][];
  collisions: { schemes: { prefix: string; issued_by?: string }[]; expected: [string, string][] }[];
}

const ORACLE = loadFixture<Oracle>("registry.json");
const DEFAULT = Registry.default();

function local(
  prefix: string,
  issuedBy: string | null = "lit",
  pattern: string | null = null,
  name = "x",
  why = "test",
) {
  return new LocalScheme({ prefix, name, pattern, uriFormat: null, why, issuedBy });
}

function fromSpec(spec: { prefix: string; issued_by?: string }): LocalScheme {
  return new LocalScheme({
    prefix: spec.prefix,
    name: "x",
    pattern: null,
    uriFormat: null,
    why: "test",
    issuedBy: spec.issued_by ?? null,
  });
}

describe("registry oracle", () => {
  test("version is the upstream snapshot version", () => {
    expect(DEFAULT.version).toBe(ORACLE.version);
  });

  test("lookups", () => {
    for (const [text, canonical] of ORACLE.lookups) {
      expect(DEFAULT.canonical(text), text).toBe(canonical);
    }
  });

  test("the fingerprint equals the value pinned in the fixture", () => {
    expect(DEFAULT.fingerprint).toBe(ORACLE.fingerprint);
  });

  test.each(ORACLE.collisions.map((c) => [c.schemes.map((s) => s.prefix).join(",") || "none", c] as const))(
    "collisions: %s",
    (_name, c) => {
      const schemes = c.schemes.map(fromSpec);
      const found = DEFAULT.collisions(schemes);
      expect(found.map((x) => [x.prefix, x.kind])).toEqual(c.expected);
      for (const x of found) expect(x.detail).not.toBe("");
      if (found.length > 0) {
        try {
          DEFAULT.withLocal(schemes);
          throw new Error("expected local_collision");
        } catch (e) {
          expect(e).toBeInstanceOf(RefsError);
          expect((e as RefsError).kind).toBe("local_collision");
        }
      } else {
        DEFAULT.withLocal(schemes);
      }
    },
  );
});

describe("fingerprint", () => {
  test("is stable across loads and cached", () => {
    expect(Registry.default().fingerprint).toBe(DEFAULT.fingerprint);
  });

  test("changes with local schemes", () => {
    expect(DEFAULT.withLocal([local("lit.x", "lit", "^[0-9]+$")]).fingerprint).not.toBe(DEFAULT.fingerprint);
  });

  test("depends on the scheme fields", () => {
    const a = DEFAULT.withLocal([local("lit.x", "lit", "^[0-9]+$")]).fingerprint;
    expect(a).not.toBe(DEFAULT.withLocal([local("lit.x", "lit", "^[0-9]*$")]).fingerprint);
    expect(a).not.toBe(DEFAULT.withLocal([local("lit.x", "lit", "^[0-9]+$", "y")]).fingerprint);
  });

  test("why is not part of it", () => {
    const a = DEFAULT.withLocal([local("lit.x", "lit", null, "x", "one")]);
    const b = DEFAULT.withLocal([local("lit.x", "lit", null, "x", "two")]);
    expect(a.fingerprint).toBe(b.fingerprint);
  });
});

describe("withLocal", () => {
  test("does not change the receiver", () => {
    DEFAULT.withLocal([local("lit.x")]);
    expect(DEFAULT.canonical("lit.x")).toBeNull();
    expect(DEFAULT.isLocal("lit.x")).toBe(false);
  });

  test("raises on a collision", () => {
    expect(() => DEFAULT.withLocal([local("geo", null)])).toThrow(RefsError);
  });

  test("a second withLocal repeats a prefix", () => {
    const reg = DEFAULT.withLocal([local("lit.x")]);
    expect(reg.collisions([local("lit.x")]).map((c) => c.kind)).toEqual(["repeated"]);
  });

  test("issuedBy requires its prefix and a dot", () => {
    // compared case-sensitively, before lower-casing: LIT.x is not issued by lit
    for (const prefix of ["topics.x", "lit", "litter.x", "LIT.x"]) {
      try {
        local(prefix, "lit");
        throw new Error("expected local_collision");
      } catch (e) {
        expect(e).toBeInstanceOf(RefsError);
        expect((e as RefsError).kind).toBe("local_collision");
      }
    }
  });

  test("a local pattern outside the dialect is refused", () => {
    try {
      DEFAULT.withLocal([local("lit.x", "lit", "^\\d+$")]);
      throw new Error("expected unsupported_pattern");
    } catch (e) {
      expect((e as RefsError).kind).toBe("unsupported_pattern");
    }
  });

  test("a local prefix is lower-cased without replacing an alias", () => {
    const reg = DEFAULT.withLocal([local("Lit.X", "Lit")]);
    expect(reg.isLocal("Lit.X")).toBe(true);
    expect(reg.isLocal("lit.x")).toBe(true);
    expect(reg.scheme("lit.x").prefix).toBe("lit.x");
    expect(reg.canonical("LIT.X")).toBe("lit.x");
    expect(reg.scheme("lit.x").issuedBy).toBe("Lit"); // stored as declared
  });
});

describe("membership and lookup", () => {
  test("upstream and local", () => {
    expect(DEFAULT.isUpstream("geo") && !DEFAULT.isLocal("geo")).toBe(true);
    expect(DEFAULT.isLocal("figshare") && !DEFAULT.isUpstream("figshare")).toBe(true);
    expect(DEFAULT.isLocal("FigShare")).toBe(true);
    expect(DEFAULT.isUpstream("nope") || DEFAULT.isLocal("nope")).toBe(false);
    const reg = DEFAULT.withLocal([local("lit.x")]);
    expect(reg.isLocal("lit.x") && !reg.isUpstream("lit.x")).toBe(true);
    expect(reg.scheme("lit.x").issuedBy).toBe("lit");
  });

  test("the scheme of an unknown prefix is refused", () => {
    try {
      DEFAULT.scheme("nope");
      throw new Error("expected unknown_prefix");
    } catch (e) {
      expect((e as RefsError).kind).toBe("unknown_prefix");
    }
  });

  test("a canonical prefix wins over a synonym", () => {
    const reg = Registry.fromDocument({
      version: "t",
      prefixes: {
        first: { name: "First", pattern: null, uri_format: null, synonyms: ["SECOND"] },
        second: { name: "Second", pattern: null, uri_format: null, synonyms: [] },
      },
    });
    expect(reg.canonical("second")).toBe("second");
    expect(reg.canonical("SECOND")).toBe("second");
    expect(reg.canonical("first")).toBe("first");
  });

  test("every shared local scheme is in the default registry", () => {
    const text = readFileSync(new URL("../../registry/local-schemes.toml", import.meta.url), "utf-8");
    const prefixes = [...text.matchAll(/^\[schemes\.("?)([^\]"]+)\1\]$/gm)].map((m) => m[2]);
    expect(prefixes.sort()).toEqual([
      "bibcode",
      "cdaw-cme",
      "cdaweb",
      "donki",
      "europepmc",
      "figshare",
      "goes",
      "goes-class",
      "hek",
      "helioviewer",
      "jsoc",
      "noaa-ar",
      "omni",
      "openalex.topic",
      "silso",
      "soar",
      "soho",
      "spase",
      "spase.measurement",
      "spase.region",
      "stereo-ssc",
      "swpc-events",
      "vso.file",
    ]);
    for (const prefix of prefixes) {
      const scheme = DEFAULT.scheme(prefix);
      expect(DEFAULT.isLocal(prefix) && !DEFAULT.isUpstream(prefix)).toBe(true);
      expect([scheme.issuedBy, scheme.synonyms.length, scheme.refused]).toEqual([null, 0, null]);
    }
  });
});

describe("the shared local schemes table", () => {
  const good = { name: "N", pattern: "^[0-9]+$", uri_format: "https://x/$1", why: "w" };

  test("is read into local schemes", () => {
    const [scheme] = localSchemesFromTable({ "x.y": good });
    expect([scheme?.prefix, scheme?.name, scheme?.pattern, scheme?.uriFormat, scheme?.why, scheme?.issuedBy]).toEqual([
      "x.y",
      "N",
      "^[0-9]+$",
      "https://x/$1",
      "w",
      null,
    ]);
  });

  test.each(["name", "pattern", "uri_format", "why"])("refuses a missing %s", (key) => {
    const { [key as keyof typeof good]: _omitted, ...body } = good;
    expect(() => localSchemesFromTable({ "x.y": body })).toThrow(new RegExp(`x\\.y.*${key}`));
  });

  test.each(["name", "pattern", "uri_format", "why"])("refuses a non-string %s", (key) => {
    for (const value of [1, null, ["a"]]) {
      expect(() => localSchemesFromTable({ "x.y": { ...good, [key]: value } })).toThrow(new RegExp(`x\\.y.*${key}`));
    }
  });

  test("refuses an unknown key", () => {
    expect(() => localSchemesFromTable({ "x.y": { ...good, extra: "1" } })).toThrow(/x\.y.*extra/);
  });

  test("refuses a non-table entry", () => {
    expect(() => localSchemesFromTable({ "x.y": "text" })).toThrow(/x\.y/);
  });

  test.each([3, null, ["x.y"], "text"])("table loaders refuse a non-table top-level value (%j)", (bad) => {
    expect(() => localSchemesFromTable(bad as unknown as Record<string, unknown>)).toThrow(Error);
    expect(() => amendmentsFromTable(bad as unknown as Record<string, unknown>)).toThrow(Error);
    expect(() => grammarsFromTable(bad as unknown as Record<string, unknown>)).toThrow(Error);
  });
});

test("Europe PMC preserves provider source/id identity", () => {
  const scheme = DEFAULT.scheme("europepmc");
  expect([scheme.prefix, scheme.name, scheme.pattern, scheme.uriFormat, scheme.synonyms, scheme.issuedBy]).toEqual([
    "europepmc",
    "Europe PMC record",
    "^[A-Z]+/[A-Za-z0-9][A-Za-z0-9._\\-]*$",
    "https://europepmc.org/article/$1",
    [],
    null,
  ]);
});

test("heliophysics shared schemes match pinned grammars", () => {
  const vso = DEFAULT.scheme("vso.file");
  expect(vso.matches("JSOC/~YWlhX19sZXYxOjE5MzoxNTM4MzUyMDQz")).toBe(true);
  expect(vso.matches("JSOC/aia__lev1")).toBe(false);
  const goes = DEFAULT.scheme("goes");
  expect(goes.matches("goes18/l2/data/xrsf-l2-avg1m_science/2025/10/sci_xrsf-l2-avg1m_g18_d20251001_v2-2-1.nc")).toBe(
    true,
  );
  expect(goes.matches("goes18/xrsf-l2-avg1m_science/2025/10/sci_xrsf-l2-avg1m_g18_d20251001_v2-2-1.nc")).toBe(false);
  const omni = DEFAULT.scheme("omni");
  expect(omni.matches("omni_min202510.asc")).toBe(true);
  expect(omni.uriFormat).toBe("https://spdf.gsfc.nasa.gov/pub/data/omni/");
  expect(omni.matches("omni_1hr202510.asc")).toBe(false);
  const spase = DEFAULT.scheme("spase");
  for (const resourceType of [
    "Annotation",
    "Catalog",
    "Collection",
    "DisplayData",
    "DisplayOutput",
    "Document",
    "Granule",
    "Instrument",
    "Model",
    "ModelRun",
    "NumericalData",
    "NumericalOutput",
    "Observatory",
    "Person",
    "Registry",
    "Repository",
    "Service",
    "Software",
  ]) {
    expect(spase.matches(`NASA/${resourceType}/OMNI/PT1M`), resourceType).toBe(true);
  }
  expect(spase.matches("spase://NASA/NumericalData/OMNI/PT1M")).toBe(false);
  const meas = DEFAULT.scheme("spase.measurement");
  expect(meas.matches("MagneticField")).toBe(true);
  expect(meas.matches("Waves.Active")).toBe(true);
  expect(meas.matches("Waves.Passive")).toBe(true);
  expect(meas.matches("Waves.")).toBe(false);
});

describe("named grammars", () => {
  const ucum = { grammar: "ucum", revision: 1, why: "w" };

  test("the ucum scheme declares its grammar", () => {
    const scheme = DEFAULT.scheme("ucum");
    expect(scheme.grammar).toEqual(new Grammar("ucum", 1));
    expect(scheme.pattern).toBeNull();
    expect(scheme.matches("km/s")).toBe(true);
    expect(scheme.matches("m s")).toBe(false);
    expect(DEFAULT.scheme("hgnc").grammar).toBeNull();
  });

  test("the grammar survives withLocal", () => {
    const reg = DEFAULT.withLocal([local("lit.x", "lit", "^[0-9]+$")]);
    expect(reg.scheme("ucum").grammar).toEqual(new Grammar("ucum", 1));
  });

  test("the fingerprint payload carries the grammar name and revision", () => {
    const doc = { version: "v", prefixes: { ucum: { name: "U", pattern: null, uri_format: null, synonyms: [] } } };
    const plain = Registry.fromDocument(doc);
    const named = plain.withGrammars(new Map([["ucum", new Grammar("ucum", 1)]]));
    const scheme = { name: "U", pattern: null, uri_format: null, synonyms: [], issued_by: null, refused: null };
    const digest = (grammar: unknown) =>
      createHash("sha256")
        .update(canonicalize({ version: "v", schemes: { ucum: { ...scheme, grammar } } }) as string, "utf-8")
        .digest("hex");
    expect(plain.fingerprint).toBe(digest(null));
    expect(named.fingerprint).toBe(digest({ name: "ucum", revision: 1 }));
    expect(plain.scheme("ucum").grammar).toBeNull(); // the receiver is unchanged
  });

  test("the table is read into grammars", () => {
    expect(grammarsFromTable({ ucum })).toEqual(new Map([["ucum", new Grammar("ucum", 1)]]));
  });

  test.each([
    ["not a table", { ucum: "ucum" }],
    ["why missing", { ucum: { grammar: "ucum", revision: 1 } }],
    ["unknown key", { ucum: { ...ucum, x: 1 } }],
    ["revision not an integer", { ucum: { ...ucum, revision: "1" } }],
    ["a boolean is not an integer", { ucum: { ...ucum, revision: true } }],
    ["revision not positive", { ucum: { ...ucum, revision: 0 } }],
    ["a revision refs does not implement", { ucum: { ...ucum, revision: 2 } }],
    ["a grammar refs does not implement", { ucum: { ...ucum, grammar: "regex2" } }],
    ["grammar not a string", { ucum: { ...ucum, grammar: 1 } }],
    ["why not a string", { ucum: { ...ucum, why: 1 } }],
    ["not the canonical prefix", { UCUM: ucum }],
    ["unknown prefix", { nope: ucum }],
    ["the scheme has a pattern", { hgnc: ucum }],
    ["the scheme is refused", { vegbank: ucum }],
  ])("the table refuses: %s", (_name, table) => {
    expect(() => DEFAULT.withGrammars(grammarsFromTable(table))).toThrow(Error);
  });

  test("withGrammars returns a new registry", () => {
    const same = DEFAULT.withGrammars(new Map());
    expect(same).not.toBe(DEFAULT);
    expect(same.fingerprint).toBe(DEFAULT.fingerprint);
  });

  test.each([
    ["null", null],
    ["undefined", undefined],
    ["string", "ucum"],
    ["plain object", { name: "ucum", revision: 1 }],
  ])("withGrammars refuses non-Grammar value (%s)", (_label, bad) => {
    expect(() => DEFAULT.withGrammars(new Map([["ucum", bad as unknown as Grammar]]))).toThrow(/expected a Grammar/);
    expect(DEFAULT.scheme("ucum").grammar).toEqual(new Grammar("ucum", 1));
  });

  test("missing grammars data names the sync recipe", () => {
    const empty = pathToFileURL(`${mkdtempSync(join(tmpdir(), "refs-data-"))}/`);
    expect(() => readData("grammars.toml", empty)).toThrow(/just registry-sync/);
  });

  test("parseGrammarsToml reads a valid grammars.toml", () => {
    expect(parseGrammarsToml('[grammars.ucum]\ngrammar = "ucum"\nrevision = 1\nwhy = "w"\n')).toEqual(
      new Map([["ucum", new Grammar("ucum", 1)]]),
    );
  });

  test("parseGrammarsToml treats __proto__ prefix and key as ordinary data", () => {
    const parsed = parseGrammarsToml('[grammars.__proto__]\ngrammar = "ucum"\nrevision = 1\nwhy = "w"\n');
    expect(parsed).toEqual(new Map([["__proto__", new Grammar("ucum", 1)]]));
    expect(() => DEFAULT.withGrammars(parsed)).toThrow(/not a canonical prefix/);
    expect(() =>
      parseGrammarsToml('[grammars.ucum]\ngrammar = "ucum"\nrevision = 1\nwhy = "w"\n__proto__ = "x"\n'),
    ).toThrow(/unknown key "__proto__"/);
  });

  test.each([
    ["extra top-level key", "[grammars]\n[other]\n", /exactly one top-level key/],
    ["missing grammars key", "[other]\n", /exactly one top-level key/],
    ["non-table grammars", "grammars = 3\n", /must be a table/],
    ["array grammars", "grammars = []\n", /must be a table/],
    ["float revision", '[grammars.ucum]\ngrammar = "ucum"\nrevision = 1.0\nwhy = "w"\n', /positive integer/],
    ["zero revision", '[grammars.ucum]\ngrammar = "ucum"\nrevision = 0\nwhy = "w"\n', /positive integer/],
    ["boolean revision", '[grammars.ucum]\ngrammar = "ucum"\nrevision = true\nwhy = "w"\n', /positive integer/],
  ])("parseGrammarsToml refuses: %s", (_name, raw, pattern) => {
    expect(() => parseGrammarsToml(raw)).toThrow(pattern);
  });
});

describe("amendments", () => {
  const stored = String.raw`^10[^\n][0-9]{2,9}/[^\n]*$`;
  const ok = { pattern: String.raw`^10\.[0-9]{2,9}(\.[0-9]+)*/[^\n]*$`, amends: stored, why: "w" };

  test("doi accepts a dotted registrant and keeps suffix punctuation", () => {
    const doi = DEFAULT.scheme("doi");
    for (const id of ["10.1000/182", "10.1000.10/test", "10.1000.10.2/a(b)<c>;d:e/f"])
      expect(doi.matches(id)).toBe(true);
    for (const id of ["10.1000./x", "10.1000..1/x", "10.1/x", "10U1000/x", "10.1000.10"])
      expect(doi.matches(id)).toBe(false);
  });

  test("uniprot.isoform accepts 6/10-char isoforms and refuses bare accessions and noise", () => {
    const isoform = DEFAULT.scheme("uniprot.isoform");
    for (const id of [
      "P04217-2",
      "Q9Y6K9-1",
      "A6NFY7-2",
      "B0YJ81-1",
      "A8K830-4",
      "A0A024RBG1-2",
      "A0A0K2S4Q6-2",
      "A6NFY7-12",
    ])
      expect(isoform.matches(id)).toBe(true);
    for (const id of [
      "A6NFY7",
      "P04217",
      "A0A024RBG1",
      "P0, ,1-2",
      ",0A, ,0",
      "P0A024RBG1-2",
      "A6NFY7-",
      "P04217-1-2",
      "P04217-٢",
      "A6NFY7-2\n",
    ])
      expect(isoform.matches(id)).toBe(false);
  });

  test("the table is read into amendments", () => {
    expect(amendmentsFromTable({ doi: ok })).toEqual(new Map([["doi", ok]]));
  });

  test.each([
    ["not a table", { doi: "x" }],
    ["missing why", { doi: { pattern: ok.pattern, amends: ok.amends } }],
    ["unknown key", { doi: { ...ok, x: 1 } }],
    ["non-string", { doi: { ...ok, why: 1 } }],
  ])("the table refuses %s", (_name, table) => {
    expect(() => amendmentsFromTable(table as Record<string, unknown>)).toThrow(Error);
  });

  test.each([
    ["an unknown prefix", { nope: ok }],
    ["a shared scheme", { figshare: ok }],
    ["a refused scheme", { vegbank: ok }],
    ["a stored pattern that differs", { hgnc: ok }],
    ["a pattern outside the dialect", { doi: { ...ok, pattern: "(?i)x" } }],
  ])("withAmendments refuses %s", (_name, table) => {
    expect(() => DEFAULT.withAmendments(amendmentsFromTable(table))).toThrow(Error);
  });

  test("withAmendments returns a new registry and changes the fingerprint", () => {
    expect(DEFAULT.withAmendments(new Map()).fingerprint).toBe(DEFAULT.fingerprint);
    const doc = { version: "v", prefixes: { doi: { name: "D", pattern: stored, uri_format: null, synonyms: [] } } };
    const plain = Registry.fromDocument(doc);
    const amended = plain.withAmendments(new Map([["doi", ok]]));
    expect(amended.fingerprint).not.toBe(plain.fingerprint);
    expect(plain.scheme("doi").pattern).toBe(stored);
  });

  test("missing amendments data names the sync recipe", () => {
    expect(() => readData("amendments.toml", pathToFileURL(`${mkdtempSync(join(tmpdir(), "refs-"))}/`))).toThrow(
      /just registry-sync/,
    );
  });
});

describe("fromDirectory", () => {
  const SOURCE_DATA = new URL("../data/", import.meta.url);

  function copyDataDir(subpath = "refs-data"): { root: string; dir: string } {
    const root = mkdtempSync(join(tmpdir(), "refs-dir-"));
    const dir = join(root, subpath);
    cpSync(SOURCE_DATA, dir, { recursive: true });
    return { root, dir };
  }

  test("loads the full default registry from a path string with spaces and #", () => {
    const { root, dir } = copyDataDir("bundle #1/refs data");
    try {
      const reg = Registry.fromDirectory(dir);
      expect(reg.fingerprint).toBe(ORACLE.fingerprint);
      expect(String(parseCurie("hgnc:6390", reg))).toBe("hgnc:6390");
      expect(reg.isLocal("figshare")).toBe(true);
      expect(reg.scheme("doi").matches("10.1000.10/test")).toBe(true);
      expect(reg.scheme("ucum").matches("km/s")).toBe(true);
    } finally {
      rmSync(root, { recursive: true, force: true });
    }
  });

  test("accepts a file URL with or without a trailing slash", () => {
    const { root, dir } = copyDataDir("refs-data");
    try {
      const withoutSlash = pathToFileURL(dir);
      const withSlash = pathToFileURL(`${dir}/`);
      expect(Registry.fromDirectory(withoutSlash).fingerprint).toBe(ORACLE.fingerprint);
      expect(Registry.fromDirectory(withSlash).fingerprint).toBe(ORACLE.fingerprint);
    } finally {
      rmSync(root, { recursive: true, force: true });
    }
  });

  test("returns a fresh instance independent of Registry.default()", () => {
    const { root, dir } = copyDataDir("refs-data");
    try {
      const custom = `${readFileSync(join(dir, "local-schemes.toml"), "utf-8")}
[schemes."custom.example"]
name = "Custom"
pattern = "^[0-9]+$"
uri_format = "https://example.invalid/$1"
why = "test"
`;
      writeFileSync(join(dir, "local-schemes.toml"), custom, "utf-8");
      const reg = Registry.fromDirectory(dir);
      expect(reg.isLocal("custom.example")).toBe(true);
      expect(reg.fingerprint).not.toBe(DEFAULT.fingerprint);
      expect(Registry.default().isLocal("custom.example")).toBe(false);
    } finally {
      rmSync(root, { recursive: true, force: true });
    }
  });

  test.each(["bioregistry.json", "local-schemes.toml", "amendments.toml", "grammars.toml"])(
    "refuses when %s is missing and names the resolved path",
    (file) => {
      const { root, dir } = copyDataDir("refs-data");
      try {
        rmSync(join(dir, file));
        expect(() => Registry.fromDirectory(dir)).toThrow(
          new RegExp(`${file.replace(".", "\\.")}.*${dir.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}.*just registry-sync`),
        );
      } finally {
        rmSync(root, { recursive: true, force: true });
      }
    },
  );

  test.each([
    ["extra top-level key", "[schemes]\n[other]\n", /exactly one top-level key/],
    ["missing schemes key", "[other]\n", /exactly one top-level key/],
    ["non-table schemes", "schemes = 3\n", /must be a table/],
  ])("refuses malformed local-schemes.toml: %s", (_name, raw, pattern) => {
    const { root, dir } = copyDataDir("refs-data");
    try {
      writeFileSync(join(dir, "local-schemes.toml"), raw, "utf-8");
      expect(() => Registry.fromDirectory(dir)).toThrow(pattern);
    } finally {
      rmSync(root, { recursive: true, force: true });
    }
  });

  test.each([
    ["extra top-level key", "[amendments]\n[other]\n", /exactly one top-level key/],
    ["missing amendments key", "[other]\n", /exactly one top-level key/],
    ["non-table amendments", "amendments = 3\n", /must be a table/],
  ])("refuses malformed amendments.toml: %s", (_name, raw, pattern) => {
    const { root, dir } = copyDataDir("refs-data");
    try {
      writeFileSync(join(dir, "amendments.toml"), raw, "utf-8");
      expect(() => Registry.fromDirectory(dir)).toThrow(pattern);
    } finally {
      rmSync(root, { recursive: true, force: true });
    }
  });

  test("refuses an empty path string and a non-file URL", () => {
    expect(() => Registry.fromDirectory("")).toThrow(/empty/i);
    expect(() => Registry.fromDirectory(new URL("https://example.invalid/data/"))).toThrow(TypeError);
  });
});
