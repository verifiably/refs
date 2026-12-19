/** Identifiers as CURIEs: `prefix:local` with the registry's canonical prefix (docs/STANDARD.md §3). */

import { compilePattern } from "./dialect.js";
import { RefsError } from "./errors.js";
import type { Registry } from "./registry.js";
import { NAME as UCUM_NAME, REVISION as UCUM_REVISION, checkUcum } from "./ucum.js";

export class Curie {
  readonly prefix: string;
  readonly local: string;

  constructor(prefix: string, local: string) {
    this.prefix = prefix;
    this.local = local;
    Object.freeze(this);
  }

  toString(): string {
    return `${this.prefix}:${this.local}`;
  }
}

const compiled = new Map<string, RegExp>();

function compiledPattern(pattern: string): RegExp {
  let re = compiled.get(pattern);
  if (re === undefined) {
    re = compilePattern(pattern);
    compiled.set(pattern, re);
  }
  return re;
}

/** A named grammar a scheme declares in place of a pattern (docs/STANDARD.md section 8.6): its
 * identity is its name and revision. */
export class Grammar {
  readonly name: string;
  readonly revision: number;

  constructor(name: string, revision: number) {
    this.name = name;
    this.revision = revision;
    Object.freeze(this);
  }
}

const IMPLEMENTED_GRAMMARS = new Map<string, { readonly revision: number; readonly check: (local: string) => void }>([
  [UCUM_NAME, Object.freeze({ revision: UCUM_REVISION, check: checkUcum })],
]);

/** The grammars this refs implements: name to the one revision implemented and its table-free check. */
export const GRAMMARS: ReadonlyMap<string, { readonly revision: number; readonly check: (local: string) => void }> =
  Object.freeze({
    get size(): number {
      return IMPLEMENTED_GRAMMARS.size;
    },
    get(name: string) {
      return IMPLEMENTED_GRAMMARS.get(name);
    },
    has(name: string): boolean {
      return IMPLEMENTED_GRAMMARS.has(name);
    },
    keys() {
      return IMPLEMENTED_GRAMMARS.keys();
    },
    values() {
      return IMPLEMENTED_GRAMMARS.values();
    },
    entries() {
      return IMPLEMENTED_GRAMMARS.entries();
    },
    forEach(
      callbackfn: (
        value: { readonly revision: number; readonly check: (local: string) => void },
        key: string,
        map: ReadonlyMap<string, { readonly revision: number; readonly check: (local: string) => void }>,
      ) => void,
      thisArg?: unknown,
    ): void {
      IMPLEMENTED_GRAMMARS.forEach((value, key) => {
        callbackfn.call(thisArg, value, key, GRAMMARS);
      });
    },
    [Symbol.iterator]() {
      return IMPLEMENTED_GRAMMARS[Symbol.iterator]();
    },
  });

function lookupGrammar(grammar: Grammar): (local: string) => void {
  const implemented = IMPLEMENTED_GRAMMARS.get(grammar.name);
  if (implemented === undefined) throw new Error(`refs implements no grammar ${JSON.stringify(grammar.name)}`);
  if (implemented.revision !== grammar.revision) {
    throw new Error(
      `${JSON.stringify(grammar.name)} revision ${grammar.revision}, but this refs implements revision ${implemented.revision}`,
    );
  }
  return implemented.check;
}

/** Internal: code-point index where the local id begins in `prefix:local` (the typed prefix plus its colon). */
export function localOffset(text: string): number {
  return [...text.slice(0, text.indexOf(":") + 1)].length;
}

function grammarError(scheme: Scheme, local: string): RefsError | null {
  try {
    scheme.check(local);
  } catch (e) {
    if (e instanceof RefsError) return e;
    throw e;
  }
  return null;
}

export interface SchemeFields {
  prefix: string;
  name: string;
  pattern: string | null;
  uriFormat: string | null;
  synonyms: readonly string[];
  issuedBy: string | null;
  refused: string | null;
  grammar?: Grammar | null;
}

/** One prefix's grammar. `pattern` is in the pattern dialect, null when the registry states
 * none (or when `refused` says the upstream pattern has no dialect form). `uriFormat` is
 * data for resolvers; refs never dereferences it. */
export class Scheme {
  readonly prefix: string;
  readonly name: string;
  readonly pattern: string | null;
  readonly uriFormat: string | null;
  readonly synonyms: readonly string[];
  readonly issuedBy: string | null;
  readonly refused: string | null;
  readonly grammar: Grammar | null;

  constructor(fields: SchemeFields) {
    const grammar = fields.grammar ?? null;
    if (grammar !== null) {
      if (fields.pattern !== null) {
        throw new Error(`scheme ${JSON.stringify(fields.prefix)} cannot carry both a pattern and a grammar`);
      }
      if (fields.refused !== null) {
        throw new Error(`scheme ${JSON.stringify(fields.prefix)} cannot be both refused and carry a grammar`);
      }
      lookupGrammar(grammar);
    }
    this.prefix = fields.prefix;
    this.name = fields.name;
    this.pattern = fields.pattern;
    this.uriFormat = fields.uriFormat;
    this.synonyms = Object.freeze([...fields.synonyms]);
    this.issuedBy = fields.issuedBy;
    this.refused = fields.refused;
    this.grammar = grammar;
    Object.freeze(this);
  }

  /** Throws the grammar's `RefsError` when the scheme names one and `local` breaks it; otherwise does nothing. */
  check(local: string): void {
    if (this.grammar === null) return;
    lookupGrammar(this.grammar)(local);
  }

  /** Boolean-only full match of the whole local id; for a scheme with a named grammar any grammar
   * `RefsError` returns false (call `check` or `parseCurie` for kind and position); a scheme without
   * a pattern accepts any id, a refused one throws `unsupported_pattern`. */
  matches(local: string): boolean {
    if (this.refused !== null) throw new RefsError("unsupported_pattern", `${this.prefix}: ${this.refused}`);
    if (this.grammar !== null) return grammarError(this, local) === null;
    return this.pattern === null || compiledPattern(this.pattern).test(local);
  }
}

/** Parse `prefix:local` into a Curie with the canonical prefix and the local id as given. */
export function parseCurie(text: string, registry: Registry): Curie {
  const colon = text.indexOf(":");
  if (colon < 0) throw new RefsError("ambiguous_id", `${JSON.stringify(text)} needs a prefix: write <prefix>:${text}`);
  const prefix = text.slice(0, colon);
  const local = text.slice(colon + 1);
  if (prefix === "" || local === "") throw new RefsError("not_a_curie", `${JSON.stringify(text)} is not <prefix>:<id>`);
  const canonical = registry.canonical(prefix);
  if (canonical === null) throw new RefsError("unknown_prefix", `${JSON.stringify(prefix)} is not a known prefix`);
  const scheme = registry.scheme(canonical);
  if (scheme.grammar !== null) {
    // A scheme with a grammar has no pattern and is not refused.
    const error = grammarError(scheme, local);
    if (error !== null) {
      if (error.position === undefined) throw error;
      throw new RefsError(
        error.kind,
        `${JSON.stringify(local)} breaks ${canonical}'s grammar: ${error.detail}`,
        localOffset(text) + error.position,
      );
    }
  } else if (!scheme.matches(local)) {
    throw new RefsError(
      "malformed",
      `${JSON.stringify(local)} does not match ${canonical}'s pattern ${scheme.pattern}`,
    );
  }
  return new Curie(canonical, local);
}
