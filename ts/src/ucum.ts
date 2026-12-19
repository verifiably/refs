/** The UCUM grammar, unit tables, and symbol resolution (docs/STANDARD.md section 8).
 *
 * Imports nothing from nodes. `walk` is the single pass over a code: `checkUcum` checks syntax
 * without a table, and `resolveUnits` reuses the same pass via the symbol callback. */
import { RefsError } from "./errors.js";

export const NAME = "ucum";
export const REVISION = 1;

const MAX_DEPTH = 32;
const NOT_SYMBOL = new Set('"()+-./=[]{}');

export type SymbolCallback = (symbol: string, start: number) => void;

function refuse(detail: string, position: number): RefsError {
  return new RefsError("malformed", detail, position);
}

// Every character outside ASCII 33 to 126 is refused where it stands, so every index
// below a refusal is an ASCII character and a UTF-16 index equals the code-point index.
function isInner(char: string): boolean {
  const c = char.charCodeAt(0);
  return c >= 33 && c <= 126;
}

function isSymbol(char: string): boolean {
  return isInner(char) && !NOT_SYMBOL.has(char);
}

function isDigit(char: string): boolean {
  return char >= "0" && char <= "9";
}

/** The index after the bracket group opening at `start`. */
function skipBracketGroup(code: string, start: number): number {
  const n = code.length;
  for (let p = start + 1; ; p++) {
    if (p >= n) throw refuse("unclosed bracket group", n);
    const char = code[p];
    if (char === "]") {
      if (p === start + 1) throw refuse("empty bracket group", p);
      return p + 1;
    }
    if (char === "[" || !isInner(char)) throw refuse("character not allowed in a bracket group", p);
  }
}

/** The index after the annotation opening at `start`. */
function skipAnnotation(code: string, start: number): number {
  const n = code.length;
  for (let p = start + 1; ; p++) {
    if (p >= n) throw refuse("unclosed annotation", n);
    const char = code[p];
    if (char === "}") return p + 1;
    if (char === "{" || !isInner(char)) throw refuse("character not allowed in an annotation", p);
  }
}

/** Read the run of symbol characters and bracket groups beginning at `start`.
 *
 * Returns the index after the run and the index where its trailing ASCII digits outside any
 * bracket group begin (the end when there are none). A run whose digits begin at `start`
 * is a factor. */
function readRun(code: string, start: number): { end: number; digitsFrom: number } {
  const n = code.length;
  let p = start;
  let digitsFrom = start;
  while (p < n) {
    const char = code[p];
    if (char === "[") {
      p = skipBracketGroup(code, p);
      digitsFrom = p;
    } else if (isSymbol(char)) {
      p += 1;
      if (!isDigit(char)) digitsFrom = p;
    } else {
      break;
    }
  }
  return { end: p, digitsFrom };
}

/** Check `code` against the UCUM syntax, calling `onSymbol(symbol, start)` per simple unit. */
export function walk(code: string, onSymbol?: SymbolCallback): void {
  const n = code.length;
  if (n === 0) throw refuse("empty code", 0);

  function component(start: number, depth: number): number {
    let p = start;
    if (p >= n) throw refuse("expected a component", n);
    const char = code[p];
    if (char === "(") {
      if (depth >= MAX_DEPTH) throw refuse(`groups nest at most ${MAX_DEPTH} deep`, p);
      p = term(p + 1, depth + 1);
      if (p >= n) throw refuse("unclosed group", n);
      if (code[p] !== ")") throw refuse("expected )", p);
      return p + 1;
    }
    if (char === "{") return skipAnnotation(code, p);
    if (char === "[" || isSymbol(char)) {
      const run = readRun(code, p);
      const digitsFrom = run.digitsFrom;
      let end = run.end;
      if (digitsFrom === p) return end;
      onSymbol?.(code.slice(p, digitsFrom), p);
      if (digitsFrom === end && end < n && (code[end] === "+" || code[end] === "-")) {
        end += 1;
        if (end >= n) throw refuse("expected digits after the sign", n);
        if (!isDigit(code[end])) throw refuse("expected digits after the sign", end);
        while (end < n && isDigit(code[end])) end += 1;
      }
      if (end < n && code[end] === "{") return skipAnnotation(code, end);
      return end;
    }
    throw refuse("expected a component", p);
  }

  function term(start: number, depth: number): number {
    let p = component(start, depth);
    while (p < n && (code[p] === "." || code[p] === "/")) p = component(p + 1, depth);
    return p;
  }

  const end = term(code[0] === "/" ? 1 : 0, 0);
  if (end < n) throw refuse("unexpected character", end);
}

/** Refuse `code` with a `malformed` RefsError and position unless it is UCUM syntax. */
export function checkUcum(code: string): void {
  walk(code);
}

// --- Tables (docs/STANDARD.md section 8.4) ---

function refuseTable(detail: string): RefsError {
  return new RefsError("invalid_table", detail);
}

interface TableSets {
  readonly prefixes: ReadonlySet<string>;
  readonly atoms: ReadonlySet<string>;
  readonly metric: ReadonlySet<string>;
}

// The sets of each table, held here so no property or method exposes them. `resolveUnits`
// in this module reads it without copying.
const TABLE_SETS = new WeakMap<UcumTable, TableSets>();
let constructing = false;
let buildTable: (version: string, sets: TableSets) => UcumTable;

function setsOf(table: UcumTable): TableSets {
  const sets = TABLE_SETS.get(table);
  if (sets === undefined) throw new TypeError("expected a UcumTable");
  return sets;
}

/** The release a table speaks for and its codes. Built only by `parseUcumTable`; each getter
 * returns a fresh copy, so nothing a caller does changes the table. */
export class UcumTable {
  readonly version: string;

  private constructor(version: string, sets: TableSets) {
    if (!constructing) throw new TypeError("a UcumTable is built by parseUcumTable only");
    this.version = version;
    TABLE_SETS.set(this, sets);
    Object.freeze(this);
  }

  static {
    buildTable = (version, sets) => {
      constructing = true;
      try {
        return new UcumTable(version, sets);
      } finally {
        constructing = false;
      }
    };
  }

  get prefixes(): ReadonlySet<string> {
    return new Set(setsOf(this).prefixes);
  }

  get atoms(): ReadonlySet<string> {
    return new Set(setsOf(this).atoms);
  }

  get metric(): ReadonlySet<string> {
    return new Set(setsOf(this).metric);
  }
}

let readCollection: (value: unknown) => ReadonlyMap<string, UcumTable> | undefined;

/** Internal: true only for a `UcumTables` built by its constructor. Exported for `reference.ts`
 * only and not re-exported from the package root; it reads the private map, so no property a
 * caller adds or replaces can satisfy it. */
export function isUcumTables(value: unknown): value is UcumTables {
  return readCollection(value) !== undefined;
}

/** Internal: the table of `tables` for `version`, read from the private map, not the public `get`. */
export function tableFor(tables: UcumTables, version: string): UcumTable | undefined {
  return readCollection(tables)?.get(version);
}

/** A table collection: at most one table per version, immutable once built. */
export class UcumTables {
  readonly #tables = new Map<string, UcumTable>();

  constructor(tables: Iterable<UcumTable>) {
    for (const table of tables) {
      if (!TABLE_SETS.has(table)) throw refuseTable("a collection holds UcumTable values only");
      if (this.#tables.has(table.version)) throw refuseTable(`version ${JSON.stringify(table.version)} appears twice`);
      this.#tables.set(table.version, table);
    }
    Object.freeze(this);
  }

  static {
    readCollection = (value) =>
      typeof value === "object" && value !== null && #tables in value ? value.#tables : undefined;
  }

  get(version: string): UcumTable | undefined {
    return this.#tables.get(version);
  }
}

function checkCode(code: string, what: string): void {
  let run: { end: number; digitsFrom: number };
  try {
    run = readRun(code, 0);
  } catch (error) {
    if (error instanceof RefsError) throw refuseTable(`${what} ${JSON.stringify(code)} is not a unit code`);
    throw error;
  }
  if (code.length === 0 || run.end !== code.length || run.digitsFrom !== run.end) {
    throw refuseTable(`${what} ${JSON.stringify(code)} is not a unit code`);
  }
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  if (typeof value !== "object" || value === null) return false;
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

/** Build a table from a plain document, or raise `invalid_table` (docs/STANDARD.md section 8.4). */
export function parseUcumTable(document: unknown): UcumTable {
  if (!isPlainObject(document)) throw refuseTable("the table document must be an object");
  const keys = Object.keys(document).sort();
  if (keys.length !== 3 || keys[0] !== "atoms" || keys[1] !== "prefixes" || keys[2] !== "version") {
    throw refuseTable("the table document needs exactly the keys version, prefixes and atoms");
  }
  const { version, prefixes: rawPrefixes, atoms: rawAtoms } = document;
  if (typeof version !== "string" || version === "") throw refuseTable("version must be a non-empty string");
  if (!Array.isArray(rawPrefixes)) throw refuseTable("prefixes must be an array");
  if (!isPlainObject(rawAtoms)) throw refuseTable("atoms must be an object");
  const entries = Object.entries(rawAtoms);
  if (entries.length === 0) throw refuseTable("atoms must be non-empty");
  const prefixes = new Set<string>();
  for (const prefix of rawPrefixes as unknown[]) {
    if (typeof prefix !== "string") throw refuseTable("a prefix must be a string");
    checkCode(prefix, "prefix");
    if (prefixes.has(prefix)) throw refuseTable(`prefix ${JSON.stringify(prefix)} repeats`);
    prefixes.add(prefix);
  }
  const atoms = new Set<string>();
  const metric = new Set<string>();
  for (const [code, isMetric] of entries) {
    if (typeof isMetric !== "boolean") throw refuseTable(`atom ${JSON.stringify(code)} must map to a boolean`);
    checkCode(code, "atom");
    atoms.add(code);
    if (isMetric) metric.add(code);
  }
  return buildTable(version, { prefixes, atoms, metric });
}

/** Raise `unknown_unit` at the first symbol of `code` that `table` does not resolve (section 8.5).
 *
 * Internal: exported for `reference.ts` only and not re-exported from the package root, so a table
 * is never applied without its release. A symbol resolves as an atom, or as a prefix immediately
 * followed by a metric atom. `code` has already passed the syntax check; positions index `code`. */
export function resolveUnits(code: string, table: UcumTable): void {
  const sets = TABLE_SETS.get(table);
  if (sets === undefined) throw new TypeError("resolveUnits takes a UcumTable");
  walk(code, (symbol, start) => {
    if (sets.atoms.has(symbol)) return;
    for (const prefix of sets.prefixes) {
      if (symbol.startsWith(prefix) && sets.metric.has(symbol.slice(prefix.length))) return;
    }
    throw new RefsError(
      "unknown_unit",
      `${JSON.stringify(symbol)} is not a unit of table ${JSON.stringify(table.version)}`,
      start,
    );
  });
}
