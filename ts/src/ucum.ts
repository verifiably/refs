/** The UCUM grammar's table-free syntax check (docs/STANDARD.md section 8).
 *
 * Imports nothing from nodes. `walk` is the one reader of a code; `checkUcum` is its
 * syntax-only use, and resolution against a table reuses it through the symbol callback. */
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
