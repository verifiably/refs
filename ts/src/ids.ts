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

/** The grammars this refs implements: name to the one revision implemented and its table-free check. */
export const GRAMMARS: ReadonlyMap<string, { revision: number; check: (local: string) => void }> = new Map([
  [UCUM_NAME, { revision: UCUM_REVISION, check: checkUcum }],
]);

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
    this.prefix = fields.prefix;
    this.name = fields.name;
    this.pattern = fields.pattern;
    this.uriFormat = fields.uriFormat;
    this.synonyms = Object.freeze([...fields.synonyms]);
    this.issuedBy = fields.issuedBy;
    this.refused = fields.refused;
    this.grammar = fields.grammar ?? null;
    Object.freeze(this);
  }

  /** Throws the grammar's `RefsError` when the scheme names one and `local` breaks it; otherwise does nothing. */
  check(local: string): void {
    if (this.grammar === null) return;
    const implemented = GRAMMARS.get(this.grammar.name);
    if (implemented === undefined) throw new Error(`refs implements no grammar ${JSON.stringify(this.grammar.name)}`);
    implemented.check(local);
  }

  /** Full match of the whole local id; a scheme with a grammar asks it, a scheme without a pattern
   * accepts any id, a refused one none. */
  matches(local: string): boolean {
    if (this.refused !== null) throw new RefsError("unsupported_pattern", `${this.prefix}: ${this.refused}`);
    if (this.grammar !== null) {
      try {
        this.check(local);
      } catch (e) {
        if (e instanceof RefsError) return false;
        throw e;
      }
      return true;
    }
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
    try {
      scheme.check(local);
    } catch (e) {
      if (!(e instanceof RefsError) || e.position === undefined) throw e;
      throw new RefsError(
        e.kind,
        `${JSON.stringify(local)} breaks ${canonical}'s grammar: ${e.detail}`,
        [...prefix].length + 1 + e.position,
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
