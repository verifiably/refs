/** The pinned Bioregistry snapshot plus refs' shared local schemes and a profile's self-issued
 * ones, with a fingerprint over the effective grammar (docs/STANDARD.md §4). */

import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import canonicalize from "canonicalize";
import { parse as parseToml } from "smol-toml";
import { checkPattern } from "./dialect.js";
import { RefsError } from "./errors.js";
import { GRAMMARS, Grammar, Scheme } from "./ids.js";

export interface LocalSchemeFields {
  prefix: string;
  name: string;
  pattern: string | null;
  uriFormat: string | null;
  why: string;
  issuedBy?: string | null;
}

/** A scheme Bioregistry lacks. A self-issued one names its issuing project in `issuedBy`
 * and its prefix begins with that name and a dot. */
export class LocalScheme {
  readonly prefix: string;
  readonly name: string;
  readonly pattern: string | null;
  readonly uriFormat: string | null;
  readonly why: string;
  readonly issuedBy: string | null;

  constructor(fields: LocalSchemeFields) {
    const issuedBy = fields.issuedBy ?? null;
    if (issuedBy !== null && !fields.prefix.startsWith(`${issuedBy}.`)) {
      throw new RefsError(
        "local_collision",
        `${JSON.stringify(fields.prefix)} is issued by ${JSON.stringify(issuedBy)}, so it must begin with ${JSON.stringify(`${issuedBy}.`)}`,
      );
    }
    this.prefix = fields.prefix;
    this.name = fields.name;
    this.pattern = fields.pattern;
    this.uriFormat = fields.uriFormat;
    this.why = fields.why;
    this.issuedBy = issuedBy;
    Object.freeze(this);
  }
}

export interface Collision {
  readonly prefix: string;
  readonly kind: "shadows_registry" | "repeated";
  readonly detail: string;
}

/** The shape of `registry/bioregistry.json`. */
export interface RegistryDocument {
  version: string;
  prefixes: Record<
    string,
    {
      name: string;
      pattern: string | null;
      uri_format: string | null;
      synonyms: string[];
      refused?: string;
    }
  >;
}

function resolveDataPath(name: string, directory: string | URL): string {
  if (typeof directory === "string") {
    if (directory.length === 0) throw new Error("registry data directory must not be empty");
    return join(directory, name);
  }
  return join(fileURLToPath(directory), name);
}

// The data directory sits beside src/ and dist/ in the package, so this resolves from both.
export function readData(name: string, directory: string | URL = new URL("../data/", import.meta.url)): string {
  const filePath = resolveDataPath(name, directory);
  try {
    return readFileSync(filePath, "utf-8");
  } catch (e) {
    // The data directory is a gitignored copy of registry/, so a fresh checkout lacks it.
    if ((e as NodeJS.ErrnoException).code === "ENOENT") {
      throw new Error(
        `refs registry data ${JSON.stringify(name)} is missing at ${JSON.stringify(filePath)}; run \`just registry-sync\``,
        { cause: e },
      );
    }
    throw e;
  }
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  if (typeof value !== "object" || value === null) return false;
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

const SHARED_KEYS = ["name", "pattern", "uri_format", "why"] as const;

/** The schemes of `local-schemes.toml`'s `schemes` table. Each entry holds exactly the four
 * string keys `name`, `pattern`, `uri_format` and `why`; anything else is a data bug, refused
 * here rather than left to change the fingerprint. */
export function localSchemesFromTable(table: Record<string, unknown>): LocalScheme[] {
  if (!isPlainObject(table)) throw new Error('local-schemes.toml: "schemes" must be a table');
  return Object.entries(table).map(([prefix, body]) => {
    const name = JSON.stringify(prefix);
    if (!isPlainObject(body)) {
      throw new Error(`local scheme ${name} must be a table`);
    }
    const fields = body;
    for (const key of Object.keys(fields)) {
      if (!(SHARED_KEYS as readonly string[]).includes(key)) {
        throw new Error(`local scheme ${name} has an unknown key ${JSON.stringify(key)}`);
      }
    }
    for (const key of SHARED_KEYS) {
      if (!(key in fields)) throw new Error(`local scheme ${name} is missing ${JSON.stringify(key)}`);
      if (typeof fields[key] !== "string") {
        throw new Error(`local scheme ${name}: ${JSON.stringify(key)} must be a string`);
      }
    }
    return new LocalScheme({
      prefix,
      name: fields.name as string,
      pattern: fields.pattern as string,
      uriFormat: fields.uri_format as string,
      why: fields.why as string,
    });
  });
}

/** A replacement pattern for an upstream scheme, and the stored pattern it replaces. */
export interface Amendment {
  readonly pattern: string;
  readonly amends: string;
  readonly why: string;
}

const AMENDMENT_KEYS = ["pattern", "amends", "why"] as const;

/** The amendments of `amendments.toml`'s `amendments` table. Each entry holds exactly the string keys
 * `pattern`, `amends` and `why`; anything else is a data bug. */
export function amendmentsFromTable(table: Record<string, unknown>): Map<string, Amendment> {
  if (!isPlainObject(table)) throw new Error('amendments.toml: "amendments" must be a table');
  const amendments = new Map<string, Amendment>();
  for (const [prefix, body] of Object.entries(table)) {
    const name = JSON.stringify(prefix);
    if (!isPlainObject(body)) {
      throw new Error(`amendment ${name} must be a table`);
    }
    const fields = body;
    for (const key of Object.keys(fields)) {
      if (!(AMENDMENT_KEYS as readonly string[]).includes(key)) {
        throw new Error(`amendment ${name} has an unknown key ${JSON.stringify(key)}`);
      }
    }
    for (const key of AMENDMENT_KEYS) {
      if (!(key in fields)) throw new Error(`amendment ${name} is missing ${JSON.stringify(key)}`);
      if (typeof fields[key] !== "string") {
        throw new Error(`amendment ${name}: ${JSON.stringify(key)} must be a string`);
      }
    }
    amendments.set(prefix, {
      pattern: fields.pattern as string,
      amends: fields.amends as string,
      why: fields.why as string,
    });
  }
  return amendments;
}

const GRAMMAR_KEYS = ["grammar", "revision", "why"] as const;

/** The grammars of `grammars.toml`'s `grammars` table. Each entry holds exactly the keys `grammar`
 * (a string), `revision` (a positive integer, not a boolean) and `why` (a string); anything else is
 * a data bug. */
export function grammarsFromTable(table: Record<string, unknown>): Map<string, Grammar> {
  if (!isPlainObject(table)) throw new Error('grammars.toml: "grammars" must be a table');
  const grammars = new Map<string, Grammar>();
  for (const [prefix, body] of Object.entries(table)) {
    const name = JSON.stringify(prefix);
    if (!isPlainObject(body)) {
      throw new Error(`grammar ${name} must be a table`);
    }
    const fields = body;
    for (const key of Object.keys(fields)) {
      if (!(GRAMMAR_KEYS as readonly string[]).includes(key)) {
        throw new Error(`grammar ${name} has an unknown key ${JSON.stringify(key)}`);
      }
    }
    for (const key of GRAMMAR_KEYS) {
      if (!(key in fields)) throw new Error(`grammar ${name} is missing ${JSON.stringify(key)}`);
    }
    for (const key of ["grammar", "why"] as const) {
      if (typeof fields[key] !== "string") throw new Error(`grammar ${name}: ${JSON.stringify(key)} must be a string`);
    }
    const revision = fields.revision;
    if (typeof revision !== "number" || !Number.isSafeInteger(revision) || revision < 1) {
      throw new Error(`grammar ${name}: "revision" must be a positive integer`);
    }
    grammars.set(prefix, new Grammar(fields.grammar as string, revision));
  }
  return grammars;
}

const MAX_SAFE_BIGINT = BigInt(Number.MAX_SAFE_INTEGER);

/** Parse `grammars.toml` text with strict TOML integer checking (refusing floats such as `1.0`). */
export function parseGrammarsToml(text: string): Map<string, Grammar> {
  const declared = parseToml(text, { integersAsBigInt: true }) as Record<string, unknown>;
  const keys = Object.keys(declared);
  if (keys.length !== 1 || keys[0] !== "grammars") {
    throw new Error(
      `grammars.toml must have exactly one top-level key, "grammars"; found ${JSON.stringify(keys.sort())}`,
    );
  }
  const table = declared.grammars;
  if (!isPlainObject(table)) throw new Error('grammars.toml: "grammars" must be a table');
  const normalized: Record<string, unknown> = Object.create(null);
  for (const [prefix, body] of Object.entries(table)) {
    const name = JSON.stringify(prefix);
    if (!isPlainObject(body)) throw new Error(`grammar ${name} must be a table`);
    const entry: Record<string, unknown> = Object.assign(Object.create(null), body);
    if (Object.hasOwn(entry, "revision")) {
      const revision = entry.revision;
      if (typeof revision !== "bigint" || revision < 1n || revision > MAX_SAFE_BIGINT) {
        throw new Error(`grammar ${name}: "revision" must be a positive integer`);
      }
      entry.revision = Number(revision);
    }
    normalized[prefix] = entry;
  }
  return grammarsFromTable(normalized);
}

let defaultRegistry: Registry | undefined;

/** Immutable: `withLocal` returns a new registry. */
export class Registry {
  readonly version: string;
  private readonly schemes: ReadonlyMap<string, Scheme>;
  private readonly lookup: ReadonlyMap<string, string>; // lower-cased canonical prefix or synonym -> canonical prefix; upstream only
  private readonly local: ReadonlySet<string>;
  private fingerprintCache: string | undefined;

  private constructor(
    version: string,
    schemes: ReadonlyMap<string, Scheme>,
    lookup: ReadonlyMap<string, string>,
    local: ReadonlySet<string>,
  ) {
    this.version = version;
    this.schemes = schemes;
    this.lookup = lookup;
    this.local = local;
  }

  /** A registry of the upstream prefixes in `doc` (the shape of registry/bioregistry.json) alone. */
  static fromDocument(doc: RegistryDocument): Registry {
    const schemes = new Map<string, Scheme>();
    const lookup = new Map<string, string>();
    for (const [prefix, body] of Object.entries(doc.prefixes)) {
      schemes.set(
        prefix,
        new Scheme({
          prefix,
          name: body.name,
          pattern: body.pattern,
          uriFormat: body.uri_format,
          synonyms: body.synonyms,
          issuedBy: null,
          refused: body.refused ?? null,
        }),
      );
      lookup.set(prefix.toLowerCase(), prefix);
    }
    for (const [prefix, body] of Object.entries(doc.prefixes)) {
      for (const synonym of body.synonyms) {
        const key = synonym.toLowerCase();
        if (!lookup.has(key)) lookup.set(key, prefix); // a canonical prefix always wins
      }
    }
    return new Registry(doc.version, schemes, lookup, new Set());
  }

  /** Load a full registry (upstream snapshot, shared local schemes, amendments and named grammars)
   * from `directory`, which holds the files synced from `registry/`. Intended for bundled
   * TypeScript consumers that place the package's `data/` files beside their own bundle. */
  static fromDirectory(directory: string | URL): Registry {
    const upstream = Registry.fromDocument(JSON.parse(readData("bioregistry.json", directory)) as RegistryDocument);
    const shared = parseToml(readData("local-schemes.toml", directory)) as Record<string, unknown>;
    const sharedKeys = Object.keys(shared);
    if (sharedKeys.length !== 1 || sharedKeys[0] !== "schemes") {
      throw new Error(
        `local-schemes.toml must have exactly one top-level key, "schemes"; found ${JSON.stringify(sharedKeys.sort())}`,
      );
    }
    const amended = parseToml(readData("amendments.toml", directory)) as Record<string, unknown>;
    const amendedKeys = Object.keys(amended);
    if (amendedKeys.length !== 1 || amendedKeys[0] !== "amendments") {
      throw new Error(
        `amendments.toml must have exactly one top-level key, "amendments"; found ${JSON.stringify(amendedKeys.sort())}`,
      );
    }
    return upstream
      .withLocal(localSchemesFromTable(shared.schemes as Record<string, unknown>))
      .withAmendments(amendmentsFromTable(amended.amendments as Record<string, unknown>))
      .withGrammars(parseGrammarsToml(readData("grammars.toml", directory)));
  }

  /** The bundled snapshot, refs' shared local schemes, the amendments, then the named grammars. */
  static default(): Registry {
    if (defaultRegistry === undefined) {
      defaultRegistry = Registry.fromDirectory(new URL("../data/", import.meta.url));
    }
    return defaultRegistry;
  }

  /** SHA-256 hex of the RFC 8785 canonical JSON of every scheme, local ones included. */
  get fingerprint(): string {
    if (this.fingerprintCache === undefined) {
      const effective = {
        version: this.version,
        schemes: Object.fromEntries(
          [...this.schemes].map(([prefix, s]) => [
            prefix,
            {
              name: s.name,
              pattern: s.pattern,
              uri_format: s.uriFormat,
              synonyms: [...s.synonyms],
              issued_by: s.issuedBy,
              refused: s.refused,
              grammar: s.grammar === null ? null : { name: s.grammar.name, revision: s.grammar.revision },
            },
          ]),
        ),
      };
      const text = canonicalize(effective);
      if (text === undefined) throw new Error("canonicalizer returned undefined");
      this.fingerprintCache = createHash("sha256").update(text, "utf-8").digest("hex");
    }
    return this.fingerprintCache;
  }

  /** The canonical prefix for `prefix` in any case, or a synonym of it; null when unknown. */
  canonical(prefix: string): string | null {
    const key = prefix.toLowerCase();
    return this.local.has(key) ? key : (this.lookup.get(key) ?? null);
  }

  /** The scheme under the canonical `prefix`. */
  scheme(prefix: string): Scheme {
    const found = this.schemes.get(prefix);
    if (found === undefined)
      throw new RefsError("unknown_prefix", `${JSON.stringify(prefix)} is not a canonical prefix`);
    return found;
  }

  isUpstream(prefix: string): boolean {
    return this.schemes.has(prefix) && !this.local.has(prefix);
  }

  isLocal(prefix: string): boolean {
    return this.local.has(prefix.toLowerCase());
  }

  /** The conflicts `withLocal` would refuse, in declaration order, without throwing. A pattern
   * outside the dialect, which `withLocal` also refuses, is not a collision and is not listed. */
  collisions(schemes: Iterable<LocalScheme>): Collision[] {
    const seen = new Set(this.local);
    const found: Collision[] = [];
    for (const scheme of schemes) {
      const key = scheme.prefix.toLowerCase();
      const shadowed = this.lookup.get(key);
      if (seen.has(key)) {
        found.push({
          prefix: scheme.prefix,
          kind: "repeated",
          detail: `${JSON.stringify(scheme.prefix)} is already a local prefix`,
        });
      } else if (shadowed !== undefined) {
        found.push({
          prefix: scheme.prefix,
          kind: "shadows_registry",
          detail: `${JSON.stringify(scheme.prefix)} is Bioregistry's prefix or synonym ${JSON.stringify(shadowed)}`,
        });
      }
      seen.add(key);
    }
    return found;
  }

  /** A registry whose schemes named in `grammars` declare them (docs/STANDARD.md section 8.6). Each key
   * is a canonical prefix of this registry whose scheme has no pattern and is not refused, and each
   * grammar is one this refs implements, at the revision it implements; anything else is a data bug. */
  withGrammars(grammars: ReadonlyMap<string, Grammar>): Registry {
    const all = new Map(this.schemes);
    for (const [prefix, grammar] of grammars) {
      const name = JSON.stringify(prefix);
      const scheme = all.get(prefix);
      if (scheme === undefined) throw new Error(`grammar for ${name}: not a canonical prefix of the registry`);
      if (scheme.pattern !== null) throw new Error(`grammar for ${name}: the scheme has a pattern`);
      if (scheme.refused !== null) throw new Error(`grammar for ${name}: the scheme is refused`);
      const implemented = GRAMMARS.get(grammar.name);
      if (implemented === undefined) {
        throw new Error(`grammar for ${name}: refs implements no grammar ${JSON.stringify(grammar.name)}`);
      }
      if (implemented.revision !== grammar.revision) {
        throw new Error(
          `grammar for ${name}: ${JSON.stringify(grammar.name)} revision ${grammar.revision}, but this refs implements revision ${implemented.revision}`,
        );
      }
      all.set(prefix, new Scheme({ ...scheme, grammar }));
    }
    return new Registry(this.version, all, this.lookup, this.local);
  }

  /** A registry whose upstream schemes named in `amendments` carry the replacement pattern (docs/STANDARD.md
   * section 4.4a). Each key is a canonical upstream prefix whose stored pattern is neither null nor refused
   * and equals `amends`; anything else is a data bug. A replacement outside the dialect is refused. */
  withAmendments(amendments: ReadonlyMap<string, Amendment>): Registry {
    const all = new Map(this.schemes);
    for (const [prefix, amendment] of amendments) {
      const name = JSON.stringify(prefix);
      const scheme = all.get(prefix);
      if (scheme === undefined || this.local.has(prefix)) {
        throw new Error(`amendment for ${name}: not a canonical upstream prefix of the registry`);
      }
      if (scheme.pattern === null || scheme.refused !== null) {
        throw new Error(`amendment for ${name}: the scheme has no stored pattern`);
      }
      if (scheme.pattern !== amendment.amends) {
        throw new Error(
          `amendment for ${name}: the stored pattern is ${JSON.stringify(scheme.pattern)}, not ${JSON.stringify(amendment.amends)}`,
        );
      }
      checkPattern(amendment.pattern);
      all.set(prefix, new Scheme({ ...scheme, pattern: amendment.pattern }));
    }
    return new Registry(this.version, all, this.lookup, this.local);
  }

  /** A registry that adds `schemes`; local prefixes are stored lower-cased, like lookups. */
  withLocal(schemes: Iterable<LocalScheme>): Registry {
    const declared = [...schemes];
    const found = this.collisions(declared);
    if (found.length > 0) throw new RefsError("local_collision", found.map((c) => c.detail).join("; "));
    for (const scheme of declared) {
      if (scheme.pattern !== null) checkPattern(scheme.pattern);
    }
    const all = new Map(this.schemes);
    const local = new Set(this.local);
    for (const s of declared) {
      const prefix = s.prefix.toLowerCase();
      all.set(
        prefix,
        new Scheme({
          prefix,
          name: s.name,
          pattern: s.pattern,
          uriFormat: s.uriFormat,
          synonyms: [],
          issuedBy: s.issuedBy,
          refused: null,
        }),
      );
      local.add(prefix);
    }
    return new Registry(this.version, all, this.lookup, local);
  }
}
