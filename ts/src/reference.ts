/** The release check and the reference check (docs/STANDARD.md section 9).
 *
 * Imports nothing from nodes. The facet applies `checkRelease` itself and never `checkReference`. */

import { RefsError } from "./errors.js";
import { type Curie, localOffset, parseCurie } from "./ids.js";
import type { Registry } from "./registry.js";
import { NAME as UCUM_NAME, type UcumTables, isUcumTables, resolveUnits, tableFor } from "./ucum.js";
import { type Vocabulary, releases } from "./vocab.js";

/** Throws `release_forbidden`, `release_required` or `unknown_release` unless `release` suits the prefix. */
export function checkRelease(
  curie: Curie,
  release: string | null,
  vocabularies: ReadonlyMap<string, Vocabulary>,
): void {
  const pinned = release ?? null;
  const vocabulary = vocabularies.get(curie.prefix);
  if (vocabulary === undefined) {
    if (pinned !== null)
      throw new RefsError(
        "release_forbidden",
        `${curie.prefix} is not a declared vocabulary: declare it to pin a release, or drop the release`,
      );
  } else if (pinned === null) {
    throw new RefsError("release_required", `${curie.prefix} is a vocabulary, so a release is required`);
  } else if (!releases(vocabulary).has(pinned)) {
    throw new RefsError(
      "unknown_release",
      `release ${JSON.stringify(pinned)} is not the current release ${JSON.stringify(vocabulary.release)} or one of ${JSON.stringify(vocabulary.accepted)}`,
    );
  }
}

/** Parse, check the release, then, when `tables` is given and the grammar is `ucum`, resolve the code. */
export function checkReference(
  text: string,
  release: string | null,
  registry: Registry,
  vocabularies: ReadonlyMap<string, Vocabulary>,
  tables: UcumTables | null = null,
): Curie {
  if (tables !== null && !isUcumTables(tables)) throw new TypeError("tables must be a UcumTables or null");
  const pinned = release ?? null;
  const curie = parseCurie(text, registry);
  checkRelease(curie, pinned, vocabularies);
  const grammar = registry.scheme(curie.prefix).grammar;
  if (tables === null || grammar === null || grammar.name !== UCUM_NAME) return curie;
  if (pinned === null) {
    throw new RefsError(
      "release_required",
      `${curie.prefix} is checked against tables, so a release is required; declare the vocabulary`,
    );
  }
  const table = tableFor(tables, pinned);
  if (table === undefined)
    throw new RefsError("no_table", `the collection has no table for release ${JSON.stringify(pinned)}`);
  try {
    resolveUnits(curie.local, table);
  } catch (error) {
    if (!(error instanceof RefsError) || error.position === undefined) throw error;
    throw new RefsError(error.kind, error.detail, localOffset(text) + error.position);
  }
  return curie;
}
