# The refs Standard

Type: standard; document types 1. This is version 5 of the portable `refs` standard
for the Python (`python/src/refs/`) and TypeScript (`ts/src/`) implementations; the
on-disk registry, vocabulary declaration and `refs/about` facet payload schemas it
defines are currently unversioned. It specifies the pattern dialect, CURIE parsing, the pinned prefix registry,
vocabulary declarations, the `refs/about` facet, named grammars and UCUM, the release and
reference checks, and the shared conformance fixtures. See [`README.md`](../README.md) for
an overview and runnable examples, and [`python/README.md`](../python/README.md) and
[`ts/README.md`](../ts/README.md) for the package guides.

The key words MUST, MUST NOT, SHOULD, SHOULD NOT, and MAY are to be interpreted as
described in RFC 2119. Where any other document disagrees with this standard, this
standard wins. Where this standard and a fixture disagree, one of them has a bug:
fix it in the same change.

## 1. Scope and conformance

`refs` is the reference layer above `nodes`: a Bioregistry-canonical identifier form (the
CURIE `prefix:local`), the pinned prefix registry that gives each prefix its grammar,
declarations that tie a prefix's identifiers to a released vocabulary, and one facet,
`refs/about`, with which a node says which references it carries. It is offline and
parses, validates and records identifiers; it never resolves one and never fetches anything.
It ships and holds no vocabulary's contents; it owns identifier grammars, including a grammar
whose terminals are a release's table, which the caller supplies. Whether an enumerated
identifier exists in a release remains the holder's check.

Guarantees fall into three conformance tiers:

- **Tier 1: portable contract.** The pattern dialect (§2), CURIE parsing and its errors
  (§3), the registry format, lookup, collisions and fingerprint (§4.1 to §4.6),
  vocabulary declarations (§5), the `refs/about` facet (§6), named grammars, the UCUM
  grammar, and the table document and collection (§8), and the release check and the
  reference check (§9). Both languages MUST
  agree exactly on every verdict, canonical output and refusal position the fixtures
  pin (§7). Refusal *messages* (`detail`) are not pinned.
- **Tier 2: none yet.** Every pinned behaviour is tier 1.
- **Tier 3: per-language and tooling surface.** No parity obligation: `load_ucum_essence`
  (Python reads a held `ucum-essence.xml` into a `UcumTable`; the TypeScript package takes a
  table document through `parseUcumTable`), `load_vocabularies`
  (Python reads a TOML file; the TypeScript package takes the parsed table through
  `parseVocabularies`), `refs.facet.build_about` / `buildAbout`, the Python AST (`parse_pattern`,
  `Ast`), `rewrite`, `samples`, and the vendoring tool (§4.7). They are tested by the
  suites' own unit tests, not by shared fixtures.

**Names.** The Python and TypeScript APIs differ only in spelling. The facet's names
(`FACET`, `about_facet`, `build_about`) live in `refs.facet`, the only Python module that
imports nodes, and are not exported from `refs`; every other name below is exported from
`refs`.

| Concept | Python (`refs`, except where a module is named) | TypeScript (`@verifiably/refs`) |
|---------|-----------------|---------------------------------|
| Parse a CURIE | `parse(text, registry)` | `parseCurie(text, registry)` |
| Check, compile a pattern | `check_pattern`, `compile_pattern` | `checkPattern`, `compilePattern` |
| Registry | `Registry.default()`, `.with_local()`, `.collisions()`, `.fingerprint`, `.canonical()`, `.scheme()`, `.is_local()`, `.is_upstream()` | `Registry.default()`, `.withLocal()`, `.collisions()`, `.fingerprint`, `.canonical()`, `.scheme()`, `.isLocal()`, `.isUpstream()` |
| Local scheme | `LocalScheme(..., issued_by=)` | `new LocalScheme({ ..., issuedBy })` |
| Vocabularies | `parse_vocabularies`, `Vocabulary` | `parseVocabularies`, `Vocabulary` |
| The facet | `refs.facet.FACET`, `refs.facet.about_facet(registry, vocabularies)` | `FACET`, `aboutFacet(registry, vocabularies)` |
| UCUM | `check_ucum`, `parse_ucum_table`, `UcumTable`, `UcumTables` | `checkUcum`, `parseUcumTable`, `UcumTable`, `UcumTables` |
| Checks | `check_release`, `check_reference` | `checkRelease`, `checkReference` |
| Named grammar | `Grammar` | `Grammar` |
| Errors | `RefsError(kind, detail, position)` | `RefsError` with the same fields |

**Errors.** A refusal is a `RefsError` carrying `kind` (§3.3), `detail` (human text) and
`position`, a 0-based code-point index into the offending text, or none when the refusal
has no single location. The facet's invariant raises nodes' `FacetError` instead (§6).

**Module boundary.** The identifier, dialect, registry, vocabulary, `ucum` and `reference`
modules import nothing from `nodes`; only the facet module does. An import test in each
language enforces it (`python/tests/test_ids.py`, `ts/tests/boundary.test.ts`). refs ships a
facet and an invariant, never a kind.

**Change policy.** A tier 1 change updates this document and the affected fixtures in
both languages in the same change. A tier 3 addition does not touch this document.
Refreshing the vendored registry (§4.7) changes data, not the contract, and rewrites the
fixtures it generates (`registry.verdicts.json`) and the pinned fingerprint
(`registry.json`) in the same change.

## 2. The pattern dialect

Python `re` and ECMAScript `RegExp` disagree on ordinary patterns and on syntax. So every
stored identifier pattern is written in a dialect defined by its own grammar, not by what
either engine compiles. Both languages parse a pattern against the grammar **before**
any engine compiles it, and refuse what it does not produce with the same error and the
same position. Fixtures: `dialect.syntax.json`, `dialect.match.json`.

### 2.1 Grammar

```
pattern     = alternation
alternation = sequence { "|" sequence }
sequence    = { item }
item        = "^" | "$" | atom [ quantifier ]
atom        = literal | escape | class | group
group       = "(" alternation ")" | "(?:" alternation ")"
quantifier  = ( "?" | "*" | "+" | "{" m "}" | "{" m "," "}" | "{" m "," n "}" ) [ "?" ]
class       = "[" [ "^" ] ( member | range ) { member | range } "]"
range       = member "-" member
```

- `^` is allowed only at index 0 of the pattern and `$` only as its last character
  (`a|^b` and `a$|b` are refused; `^a|b` and `a|b$` are accepted). An anchor takes no
  quantifier.
- The empty pattern, empty branches (`a|`, `(|a)`) and empty groups (`()`) are accepted.
- `{` appears unescaped only as the start of a well-formed quantifier. `m` and `n` are
  decimal bounds written with ASCII digits; `{,n}` is not in the grammar. `m` MUST NOT
  exceed `n`. A quantifier takes an optional trailing `?` (lazy) and nothing more: `a*??`
  and `a{2}{3}` are refused.
- A group is capturing `(...)` or non-capturing `(?:...)`. Any other `(?` is refused.
  Lookaround, named groups, inline flags, backreferences and conditionals are therefore
  all outside the dialect.

### 2.2 Characters and escapes, per context

- **Outside a class**, a literal is any code point except the syntax characters
  `\ ^ $ . | ? * + ( ) [ ] { }`. A syntax character is written escaped (`\.`, `\{`).
  A bare `-`, `/`, space, `#` or newline is a literal. The permitted escapes are the
  escaped syntax characters, `\/`, and the control escapes `\t \n \v \f \r`. `\-` outside
  a class is refused (JavaScript under `u` rejects it); write `-` bare.
- **Inside a class**, a member is any code point other than `\ ] [ ^ -`, one of those five
  escaped (`\\ \] \[ \^ \-`), or a control escape. So `.`, `{`, `*`, `$`, `|` and `(` are
  literal members. `^` unescaped is allowed only as the class's first character, where it
  negates. A class holds at least one member, so `[]` and `[^]` are refused, and `]` in a
  class is always escaped (`[\]]`). A `-` is a range operator only between two members; a
  leading, trailing or doubled unescaped `-` is refused. A range's two ends are members
  (escapes included: `[a\--z]`, `[\t-\r]`), and the first MUST NOT be above the second
  by code point.
- **Doubled reserved characters.** An unescaped `&&`, `~~` or `||` inside a class is
  refused, because Python reserves them for set operations. A single `&`, `~` or `|` is a
  literal member.
- **Every other escape is outside the dialect**: `\x41`, `\u0041`, `\0`, octal, `\b`,
  `\B`, `\A`, `\Z`, `\p{...}`, a backreference `\1`, the shorthand classes `\d \w \s`
  (and their negations), an unknown letter, and any escape inside a class not listed
  above. The shorthands and `.` are accepted only by the vendoring rewrite (§4.7), which
  expands them to explicit ASCII classes before the checker sees the pattern.

### 2.3 Limits

These bounds are part of the contract (they keep both engines and the recursive parser
inside defined behaviour):

- A quantifier bound above 65535 is refused, at the `{`.
- A quantifier bound written with more than five digits is refused, leading zeros
  included, at the `{`: `a{01}` is accepted (it reads as 1); `a{000001}` is refused. The
  digit count is checked before any integer conversion, so a 5000-digit bound is refused
  quickly rather than parsed.
- Groups nest at most 32 deep. The 33rd nested `(` (capturing or not) is refused, at that
  `(`; deeper input is refused there too and never reaches a recursion limit.

### 2.4 Refusal and positions

A pattern outside the grammar is refused with kind `unsupported_pattern` and a
**0-based code-point index** into the pattern (an astral character counts as one, not two
UTF-16 units). The position is that of the first character the grammar cannot accept; the
fixtures pin these refusal points:

| Construct | Position |
|-----------|----------|
| Unclosed group or class, or a pattern that ends inside one | the length of the pattern (end of input): `(a` is 2, `[a` is 2, `[^a` is 3 |
| `(?` followed by anything but `:`, including end of input | the `?`: `(?i)ab` is 1, `a(?` is 2 |
| Unmatched `)` | the `)` |
| A backslash with nothing after it | the backslash |
| An escape outside the dialect, in or out of a class | the backslash |
| An unescaped syntax character outside a class (`}`, `]`, `.`) | that character |
| A quantifier with nothing to quantify, a second quantifier, a lazy `?` followed by another `?` | the offending quantifier character; for `{...}`, its `{` |
| A brace quantifier that is not well-formed (unterminated, non-numeric, `{,n}`, `m` above `n`, a bound over 65535, a digit run over five) | the `{` that opens it |
| `^` not at index 0, `$` not last | that anchor |
| An empty class (`[]]`, `[]`, `[^]`) | the closing `]` that finds no member: `[]]` is 1, `[^]` is 2 |
| `[` or a non-leading `^` unescaped in a class | that character |
| A misplaced `-` in a class | `[-a]` the leading `-`; `[a-]` the trailing `-`; `[a-z-0]` the dash after a range; `[a--]` the second `-` |
| A reversed range (`[z-a]`, `[\n-\t]`) | the range's first member |
| A doubled reserved character in a class (`[&&]`, `[a&&b]`) | the second character |
| The 33rd nested group | its `(` |

### 2.5 Matching

A local id matches a pattern by **full match over the whole id, code point by code
point, with no flags**. Python compiles the stored pattern as is and calls `fullmatch`;
TypeScript compiles `^(?:pattern)$` with the `u` flag. The match fixtures pin the places
the engines differ without this: non-ASCII digits and letters (`١٢٣`, fullwidth `Ａ`, U+212A the Kelvin
sign) do not match ASCII classes; U+00A0 and U+2003 do not match `[\t\n\v\f\r ]`; a
trailing newline does not match `^...$`; `[^\n]` matches `\r`, U+2028 and an astral
code point as one character.

Compilation runs only on a pattern the grammar accepted. An engine error after that is a
refs bug and is raised as kind `invalid_pattern` (no position), never as a difference
between languages.

### 2.6 Where the dialect applies

Every stored pattern is in it: the vendored registry (§4.1), the shared local schemes
(§4.4), and self-issued schemes at `with_local` (§4.5). Each is run through the checker
before any use.

## 3. CURIEs and errors

### 3.1 The CURIE

`Curie(prefix, local)` has text form `prefix:local`: the prefix is the registry's
canonical prefix, the local id is kept exactly as given (no case folding, no trimming).

### 3.2 Parsing

`parse(text, registry)` splits `text` at the **first** `:` and decides, in this order:

1. no `:` at all: `ambiguous_id`;
2. an empty prefix or an empty local id (`geo:`, `:GSE1`, `:`): `not_a_curie`;
3. a prefix the registry's lookup (§4.5) does not know, including one with leading or
   trailing space (` hgnc:6390`): `unknown_prefix`;
4. a scheme whose upstream pattern had no dialect form (§4.1, `refused`): any local id is
   refused with `unsupported_pattern` (no position);
5. a scheme with a named grammar (§8.6) checks the local id against that grammar's
   table-free form, here UCUM syntax (§8.1 to 8.3); a failure is `malformed` with a
   position, the grammar's position plus the number of code points before the local id
   (the typed prefix and the colon): `ucum:m s` is `malformed` at 6, `UCUM:not a unit` at 8.
   A local id may contain `:` (`ucum:{a:b}`), since `parse` splits at the first one;
6. a local id that does not fully match the scheme's pattern (§2.5), including
   `hgnc:6390\n`, `hgnc:123456` and `hgnc:١٢٣`: `malformed`. A scheme with neither a
   pattern nor a grammar accepts any non-empty local id (`aaindex:anything at all`).

Otherwise the result is a `Curie` with the canonical prefix. Input accepts the canonical
prefix or any synonym in any case (`PMID:21885717`, `PubMed ID:21885717` both give
`pubmed:21885717`); output is canonical. The registry's grammar is the authority:
`hgnc:6390` parses and `hgnc.symbol:KIF14` parses, while `HGNC:KIF14` is `malformed`.
Fixture: `parse.json`.

### 3.3 Error kinds

| Kind | Raised when |
|------|-------------|
| `ambiguous_id` | text has no prefix (§3.2) |
| `not_a_curie` | empty prefix or empty local id |
| `unknown_prefix` | the prefix is not in the lookup; also `Registry.scheme` on a name that is not a canonical prefix |
| `malformed` | the local id does not fully match the prefix's pattern, or a named grammar refused it (§8); a position is carried when a named grammar raised it |
| `unsupported_pattern` | a pattern is outside the dialect (§2.4, with a position); a scheme was refused at vendoring (§3.2, no position) |
| `invalid_pattern` | the engine refused a pattern the grammar accepted (§2.5) |
| `local_collision` | a local scheme shadows the registry, repeats a prefix, or breaks the `issued_by` prefix rule (§4.5) |
| `invalid_vocabulary` | a vocabulary declaration is malformed (§5) |
| `invalid_table` | a UCUM table document or table collection is refused (§8.4); no position |
| `unknown_unit` | a UCUM symbol the table does not resolve (§8.5, §9); positioned at the symbol's first character |
| `release_forbidden` | a reference carries a release, but its prefix declares no vocabulary (§9); no position |
| `release_required` | a reference to a declared vocabulary, or checked against a table collection, carries no release (§9); no position |
| `unknown_release` | a release that is neither the declaration's current release nor accepted (§9); no position |
| `no_table` | a table collection has no table whose `version` equals the reference's release (§9); no position |

`refs/about` failures are not `RefsError`: the invariant raises nodes' `FacetError` (§6).

## 4. The registry

### 4.1 The snapshot file

`registry/bioregistry.json` is the pinned Bioregistry snapshot, in the dialect:

```
{ "source": "bioregistry", "version": "<upstream version>",
  "prefixes": { "<prefix>": { "name", "pattern", "upstream_pattern", "rules",
                               "synonyms", "uri_format", "refused"? } } }
```

`pattern` is the dialect form or null; `upstream_pattern` is Bioregistry's original or
null; `rules` lists the rewrite rules applied (§4.7); `synonyms` is a list in file order;
`uri_format` is carried as data for resolvers and never dereferenced. Invariants a suite
checks: every non-null `pattern` passes the dialect checker; `refused`, when present,
appears only where `pattern` is null and `upstream_pattern` is not, and holds the reason. A
refused scheme stays in the registry (its prefix is known) but every id under it fails
(§3.2). The refused prefixes of the current snapshot (10 as of Bioregistry 0.16.2) are
recorded in `registry/SOURCES.toml`.

### 4.2 `SOURCES.toml`

`registry/SOURCES.toml` records the snapshot:

| Field | Meaning |
|-------|---------|
| `[bioregistry] version` | the upstream Bioregistry version |
| `vendored` | the date vendoring ran |
| `file` | the written file's name, `bioregistry.json` |
| `sha256` | SHA-256 of the written (rewritten) file; checked by a suite against the file's bytes |
| `upstream_sha256` | SHA-256 of the reduced snapshot, before any rewrite (§4.7) |
| `[refused]` | prefix to reason (with the position of the refusal), equal to the `refused` fields of the file |

### 4.3 Copies

`registry/` is the one copy of the registry data (`bioregistry.json`, `SOURCES.toml`,
`local-schemes.toml`, `amendments.toml`, `grammars.toml`). Each package carries a gitignored copy (`python/src/refs/data/`,
`ts/data/`) written by `just registry-sync` and shipped in the built package. The gate's
`registry-check` compares each copy with `registry/` by SHA-256 and fails on a copy that
is missing, extra or different. Both packages therefore read the same bytes.
The copies go stale when a merge or checkout changes `registry/`, and an editable
consumer would then read the old grammar; the `post-merge` and `post-checkout` hooks in
`.githooks/` therefore run `just registry-sync` (post-checkout only on a branch
checkout).

### 4.4 Shared local schemes

`registry/local-schemes.toml` holds shared external schemes for prefixes Bioregistry
lacks, each a table `[schemes.<prefix>]` with `name`, `pattern` (in the dialect),
`uri_format` and `why` (why Bioregistry does not cover it). Each key is required and a
string, and no other key is allowed; the file has exactly one top-level key, `schemes`. A
file or table that breaks this is a data bug, refused when the default registry loads
(`ValueError` / `Error`, not a `RefsError`), so it cannot quietly change the fingerprint. Today `openalex.topic`, `figshare`, `europepmc` and
the twenty heliophysics schemes (`jsoc`, `vso.file`, `cdaweb`, `soar`, `soho`,
`stereo-ssc`, `helioviewer`, `goes`, `silso`, `omni`, `hek`, `donki`, `noaa-ar`,
`swpc-events`, `cdaw-cme`, `spase`, `spase.measurement`, `spase.region`, `goes-class`,
`bibcode`).
`europepmc` identifies a Europe PMC source/id pair (for example
`europepmc:MED/22253597`), with pattern `^[A-Z]+/[A-Za-z0-9][A-Za-z0-9._\-]*$`
and resolver `https://europepmc.org/article/$1`; it preserves provider identity
without replacing the canonical per-source schemes. A shared prefix MUST be new: neither a Bioregistry prefix nor a synonym of
one (case-insensitively). The default registry (`Registry.default()`) is the snapshot
plus these schemes, added as local schemes with no `issued_by`, plus the named grammars
(§8.6).

A refresh (§4.7) that brings in a shared prefix therefore removes its entry here, and the
scheme takes Bioregistry's definition. `qudt.unit` left this way at 0.16.2. Bioregistry gives
it no pattern, so any non-empty local id under it parses (§3.2, `qudt.unit:M PER SEC`
included), and whether a name exists in a QUDT release is the holder's check.

### 4.4a Amendments

`registry/amendments.toml` replaces the stored pattern of a Bioregistry prefix whose upstream
pattern contradicts the specification it names. It is a bridge: the
snapshot refresh removes an entry once upstream agrees. Each entry is a table
`[amendments.<prefix>]` with `pattern` (the replacement, in the dialect), `amends` (the stored
pattern it replaces, exactly as `registry/bioregistry.json` holds it) and `why`. All three keys
are required strings and no other key is allowed; the file has exactly one top-level key,
`amendments`. Rules, checked when the default registry loads (a violation is a data bug, raised
as `ValueError` / `Error`, not a `RefsError`): the key is a canonical upstream prefix of the
snapshot, not a shared scheme; its stored pattern is not null and not refused; and it equals
`amends`, so a refresh that changes the upstream pattern fails loudly and forces a decision.
The replacement is then checked by the dialect checker (`unsupported_pattern` if refused).
`with_amendments` / `withAmendments` returns a new registry; `upstream_pattern` and `rules`
stay as vendored. The amended pattern enters the fingerprint (§4.6) as the scheme's `pattern`,
and the default registry applies amendments after the shared schemes and before the grammars.
`registry.verdicts.json` still records the vendored pattern's verdicts, not the amendment's;
the amendment's cases are pinned by `parse.json`.

Today the entries are `doi` and `uniprot.isoform`:

- **`doi`.** Bioregistry's `^10.\d{2,9}/.*$` allows one registrant code of
  2 to 9 digits, after an unescaped `.`, and refuses a registrant code of several digit groups
  separated by dots, which the DOI Handbook permits (`10.1000.10/test`). The amendment is
  `^10\.[0-9]{2,9}(\.[0-9]+)*/[^\n]*$`: the literal `10.`, a first group of 2 to 9 digits, any
  number of further dot-separated digit groups, then `/` and a suffix of any characters but a
  newline, so suffix punctuation is kept as written. It checks grammar only: it does not say
  whether a DOI under any registrant is registered.
- **`uniprot.isoform`.** Bioregistry inherits MIRIAM/n2t's
  `^([A-N,R-Z][0-9][A-Z][A-Z, 0-9][A-Z, 0-9][0-9])|([O,P,Q][0-9][A-Z, 0-9][A-Z, 0-9][A-Z, 0-9][0-9])(\-\d+)$`
  (biopragmatics/bioregistry#1532), whose top-level alternation leaves the `[A-NR-Z]` branch
  without an isoform suffix (accepting bare accessions such as `A6NFY7` and refusing
  `A6NFY7-2`), omits 10-character `[A-NR-Z]` accessions (`A0A024RBG1-2`), and includes literal
  commas and spaces inside character classes (`P0, ,1-2`). The amendment is
  `^([OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9]([A-Z][A-Z0-9]{2}[0-9]){1,2})-[0-9]+$`:
  UniProt's official 6- and 10-character accession grammar (matching `uniprot`) followed by a
  required `-` and one or more ASCII digits. It checks grammar only: whether an isoform exists
  in a UniProt release remains the holder's check.

### 4.5 Lookup, local schemes and collisions

- **Lookup.** `canonical(text)` is case-insensitive: it lower-cases the text and returns
  the canonical prefix, or none when unknown. A canonical prefix wins over a synonym of
  another prefix. There is no trimming (`" geo"` is unknown). Lower-casing is each
  language's full-Unicode one (`str.lower`, `toLowerCase`); the fixtures pin ASCII case
  only, and how non-ASCII text lower-cases is not pinned. Fixture: `registry.json` `lookups`.
- **Local prefixes are lower-cased.** `with_local` stores a declared prefix lower-cased,
  and `canonical` returns the lower-cased form; the declared spelling is not kept as a
  separate form. (`LIT.X` declared gives canonical `lit.x`, and a vocabulary declaration then
  names `lit.x`.)
- **Self-issued schemes.** A `LocalScheme` may carry `issued_by`, the issuing project's
  prefix; its own prefix MUST begin with `issued_by` and a dot (`lit.topic-c` issued by
  `lit`). The check compares the declared prefix with `issued_by` case-sensitively, before
  any lower-casing (`LIT.x` by `lit` is a violation). `issued_by` is stored as declared, not
  lower-cased, and enters the fingerprint (§4.6). A violation (`topics.x` by `lit`, bare
  `lit`, `litter.x`) is `local_collision`, raised at construction.
- **Collisions.** `collisions(schemes)` returns, in declaration order and without raising,
  one entry per conflict: kind `shadows_registry` when the prefix (case-insensitively)
  equals a Bioregistry prefix or synonym, kind `repeated` when it equals an already local
  prefix, a shared one included, or one declared earlier in the same call.
  `with_local(schemes)` raises `local_collision` (the details joined) if any exist,
  runs the dialect checker over each declared pattern (`unsupported_pattern` if
  refused), and returns a **new** registry; the receiver is unchanged. Fixture:
  `registry.json` `collisions`. The `issued_by` prefix rule and the pattern check are
  pinned by each suite's unit tests.
- `is_local` / `is_upstream` answer membership (a local scheme is not upstream).

### 4.6 The fingerprint

`registry.version` is the upstream snapshot version. `registry.fingerprint` is the
lower-case hex SHA-256 of the UTF-8 RFC 8785 canonical JSON of the effective registry:

```
{ "version": <registry.version>,
  "schemes": { "<canonical prefix>": { "name", "pattern", "uri_format",
                                       "synonyms", "issued_by", "refused",
                                       "grammar" } } }
```

over **every** scheme: Bioregistry's (refused ones included) after the dialect rewrite,
the shared local schemes, the named grammars, and any added by `with_local`. Absent values are JSON `null`
(`pattern`, `uri_format`, `issued_by`, `refused`, `grammar`); `grammar` is
`{"name", "revision"}` or `null` (§8.6); `synonyms` is an array in file order
(empty for a local scheme). `why`, `upstream_pattern` and `rules` are not in the payload,
so a rationale edit does not change the fingerprint but a grammar change does. Object key
order does not matter (RFC 8785 sorts it). The default registry's value is pinned by
`registry.json` `fingerprint`, so both languages must compute the same one.

### 4.7 Vendoring (tier 3)

The tooling that writes the registry is outside the parity contract, but its rules are
recorded here because the dialect's meaning depends on them.
`just registry-vendor <version>` installs exactly that release of the `bioregistry` package
for the one run and runs `scripts/vendor_registry.py`, which refuses any other installed
version. It reduces the release to the snapshot
`{source: "bioregistry", version, prefixes: {name, pattern, synonyms, uri_format}}`, leaving
out resources Bioregistry marks deprecated and sorting each prefix's synonyms; rewrites every
pattern with `refs.rewrite`; writes `registry/bioregistry.json`, `registry/SOURCES.toml` and
`fixtures/registry.verdicts.json`; then syncs the copies (§4.3). `upstream_sha256` (§4.2) is
taken over the snapshot's JSON with sorted keys, one-space indent, non-ASCII characters
escaped as `\uXXXX` and a final newline, so vendoring a release again gives the same value.
A pattern already in the dialect passes unchanged with no rules.

`rewrite(pattern)` reads Python's regex syntax permissively, limited to what Bioregistry
uses, and emits the dialect. Each rule keeps Python's meaning under full match, except
the recorded ASCII narrowing of `\d`, `\w`, `\s` (a non-ASCII digit no longer matches;
`hgnc:١٢٣` is `malformed`). The rules, by the name recorded in `rules`:

| Rule | Rewrite |
|------|---------|
| `digit-class` | `\d` to `[0-9]` |
| `word-class` | `\w` to `[A-Za-z0-9_]` |
| `space-class` | `\s` to `[\t\n\v\f\r ]`. This drops Python's `\x1c` to `\x1f`; no vendored pattern uses `\s`. Inside a class the shorthand expands to its members (`[\w.]` to `[A-Za-z0-9_.]`) |
| `dot` | `.` to `[^\n]` (Python's meaning) |
| `identity-escape` | an escaped non-syntax character outside a class becomes the bare character (`\-` to `-`, `\_` to `_`) |
| `class-escape` | inside a class, an escaped member other than `\ ] [ ^ -` becomes bare (`[\.\_]` to `[._]`) |
| `class-dash` | a `-` that is not a range operator becomes `\-` (`[-A-Z]` to `[\-A-Z]`) |
| `class-literal` | an unescaped `]`, `[` or non-leading `^` that Python reads as a member is escaped (`[]a]` to `[\]a]`) |
| `syntax-literal` | an unescaped `{` that starts no quantifier, a `}`, or a `]` outside a class is escaped |
| `anchored-alternation` | a top-level `^a$\|^b$` becomes `^(?:a\|b)$` |
| `edge-anchor` | an anchor inside an unquantified group at the pattern's start or end edge is dropped, since under full match it always holds there (sgd: `^((S\d+$)\|(Y...))$` loses the inner `$`) |

**Refused at vendoring** (`unsupported_pattern`; the prefix is stored with a null
`pattern` and a `refused` reason): a negated shorthand `\D \S \W` (its ASCII complement
would accept characters Python refuses); a shorthand inside a negated class (`[^\w]`,
same reason); a shorthand as a range bound; lookaround, named groups, inline flags,
comments, conditionals and atomic groups; backreferences and octal escapes; letter
escapes outside the dialect; a quantified anchor, a possessive quantifier, a repeated
quantifier, `{,n}`; and any rewrite the strict checker still refuses. The current
snapshot (Bioregistry 0.16.2) refuses 10 prefixes: `biolink`, `ccf`, `d1id`, `gtdb`,
`mavedb`, `sphn`, `swh`, `vectorbase` and `wikipedia.en` (negated shorthand) and `vegbank`
(inline flag). No prefix
quarry owns is refused (a suite checks `geo`, `pubmed`, `zenodo.record`, `biostudies`,
`arrayexpress`, `bioproject`, `insdc.sra` and `hgnc`).

`samples(pattern, count, seed)` draws strings a dialect pattern matches, reproducibly
from a seed (a fixed `{m}` repeats exactly m times, an unbounded repeat draws `m` to
`m + 3`, a negated class draws printable ASCII). The vendoring tool uses it, with an
adversarial alphabet (the empty id, `١٢٣`, `Ａ`, a space, `a\rb`, `123\n`, an astral
digit, `-`), to record per-prefix verdicts in `registry.verdicts.json` (§7).

## 5. Vocabularies

A **vocabulary declaration** says a prefix's ids are drawn from a released vocabulary.
Declarations are data a profile holds; refs ships none. The table is
`[vocabularies.<prefix>]` with keys:

| Key | Contract |
|-----|----------|
| `issuer` | `external` or `self`. Required. |
| `release` | the current release: a non-empty string, stamped on newly added references. Required. |
| `accepted` | earlier releases existing references may still carry: a list of non-empty strings, in the order given, default empty. It MUST NOT repeat a release or contain the current release. |

A release is an opaque string compared for equality only (a non-ASCII release is fine).
`parse_vocabularies(table, registry)` returns one `Vocabulary(prefix, issuer, release,
accepted)` per key, in table order; the releases it admits are the current one and the
accepted ones.

Every shape error is kind `invalid_vocabulary`, and parsing stops at the first bad
declaration in table order (a good declaration before a bad one yields no result):

- the prefix MUST be a **canonical** prefix of the supplied registry: an unknown prefix, a
  synonym (`PMID`) and a different case (`HGNC.SYMBOL`) are refused;
- the declaration MUST be a table (a string or a list is refused) with no key outside
  `issuer`, `release`, `accepted`;
- `issuer` and `release` are required; a non-string or empty release, a numeric issuer,
  an issuer other than `external` or `self`, and a non-list or non-string `accepted`
  entry are refused;
- `self` requires an **issued** local scheme (one with `issued_by`): `self` on an
  upstream scheme or on a shared local scheme (`openalex.topic`) is refused, and so is
  `external` on a self-issued scheme.

The Python `load_vocabularies(path, registry)` (tier 3) reads a TOML file that holds a
`[vocabularies]` table and nothing else; invalid TOML or any other top-level key is
`invalid_vocabulary`. Fixture: `vocabularies.json`.

## 6. The `refs/about` facet

The facet name is `refs/about`. A kind composes it by listing it among its facets and
adding the invariant returned by `about_facet(registry, vocabularies)` /
`aboutFacet(registry, vocabularies)`, built from the registry the profile supplies and
its parsed declarations (§5).

**Payload.** `{ "entries": [ {"id": <string>, "release": <string>?}, ... ] }`.

- Unknown keys are refused, at the top level and in each entry. Types are strict: `id` and
  `release` are strings; `release` is never `null` (leave it out for none); `entries` is a
  list; an entry without `id` is refused.
- `entries` MUST be non-empty.
- Each `id` MUST parse (§3.2) against the registry and MUST equal its canonical text:
  `HGNC.SYMBOL:KIF14` parses but is refused, write `hgnc.symbol:KIF14`; so are a case form
  (`HGNC:6390`, write `hgnc:6390`) and a synonym (`PMID:1`, write `pubmed:1`).
- **Release.** The release check of §9 (`check_release`): if the id's prefix has a declaration,
  `release` is required and MUST be the declaration's `release` or one of its `accepted`; if
  it has none, `release` is refused.
  A release belongs to the reference, not the prefix: one prefix may appear at different
  releases in one payload, and the same id may appear at two releases.
  A release is a string wherever it is stored. The nodes writers quote a date-shaped
  release in YAML (`release: "2026-06-26"`), as required by nodes STANDARD §4.2.
  Both nodes readers read a bare date as the same string (nodes STANDARD 5.0), so either
  stored spelling validates. Both cases are covered by `python/tests/test_facet.py`.
- **Order.** Entries are unique by `(id, release)` and strictly sorted by `id`, then
  `release` (absent first), both compared by **Unicode code point**, never UTF-16 code
  unit or locale. A duplicate and a misordered pair are both refused. The fixture pins
  the difference: U+FF21 sorts before U+1D7D9, though a UTF-16 sort puts the astral
  character first.

**Invariant behaviour.** The invariant is a no-op for a node without the facet. Otherwise
it checks the payload shape first, then the entries in order (id, canonical text, release,
then order against the previous entry), and raises nodes' `FacetError` naming the node
and the facet and the **first** violation: `"<node id>: refs/about: <problem>"`. Any
refs refusal while checking an entry (an unparseable id) surfaces as that `FacetError`,
not as a `RefsError`. The invariant applies §9's release check after the canonical-text rule
and does not call the reference check (a `ucum` id in a payload is checked for syntax by `parse`
and for its release, never against a table; the facet takes no table argument). A non-canonical
id whose release is also wrong is reported as non-canonical. Only the verdict and the node id plus facet name in the message are
pinned. Fixture: `facet.json`.

**`refs.facet.build_about(entries, registry)` / `buildAbout` (tier 3).** A convenience that returns a
payload from `(id, release-or-none)` pairs: ids canonicalised (an unparseable id raises
its `RefsError`), duplicates dropped, entries sorted as above. It does not check releases
against declarations; the invariant does.

## 7. Conformance fixtures

The shared oracles under `fixtures/` are the conformance suite. Both languages MUST
assert against them, and a tier 1 change lands with its fixtures first.

| Fixture | Pins | Read by |
|---------|------|---------|
| `parse.json` | CURIE parsing over the default registry: cases of `{text, canonical}` or `{text, error}`: case and synonym canonicalisation, `ambiguous_id`, `not_a_curie`, `unknown_prefix`, `malformed` (`HGNC:KIF14`, `hgnc:١٢٣`, a trailing newline), a refused scheme (`vegbank`, `unsupported_pattern`), a scheme with no pattern | `python/tests/test_ids.py`, `ts/tests/parse.test.ts` |
| `dialect.syntax.json` | the dialect grammar: cases of `{pattern, verdict, position?, note}`, each refusal with its code-point position (§2.4), including the quantifier and nesting limits, the reserved class doubles, astral-character positions, and the accepted forms beside them | `python/tests/test_dialect.py`, `ts/tests/dialect.test.ts` |
| `dialect.match.json` | dialect matching: cases of `{pattern, input, match}` over the adversarial alphabet (non-ASCII digits and letters, fullwidth and Kelvin forms, Unicode whitespace, `\r`, trailing `\n`, astral characters, the empty id) | `test_dialect.py`, `dialect.test.ts` |
| `registry.json` | the default registry's `version`, its pinned `fingerprint` (§4.6), `lookups` of `[text, canonical-or-null]`, and `collisions` cases `{schemes, expected}` (§4.5) | `python/tests/test_registry.py`, `ts/tests/registry.test.ts` |
| `registry.verdicts.json` | for every vendored prefix with a pattern (an amended prefix keeps its vendored pattern's verdicts, §4.4a), `[input, matched]` pairs over the adversarial alphabet plus samples drawn from the pattern; verdicts recorded from Python and asserted in both, so the two engines agree on every stored pattern. Generated by the vendoring tool, never edited by hand | `python/tests/test_vendored.py`, `ts/tests/verdicts.test.ts` |
| `vocabularies.json` | declaration parsing (§5): `local_schemes` used by the cases, `accepted` tables with their expected result, and `refused` tables (each `invalid_vocabulary`) | `python/tests/test_vocab.py`, `ts/tests/vocab.test.ts` |
| `facet.json` | the facet (§6): the `local_schemes` and `vocabularies` the cases run under, and payloads with verdict `ok` or `refused`: mixed releases under one prefix, the same id at two releases, accepted and unknown releases, a missing or forbidden release, a non-canonical id (a prefix's case form, a synonym), ordering and duplicates, malformed shapes, unknown keys, the code-point ordering pair of releases, and a non-canonical id whose release is also wrong | `python/tests/test_facet.py`, `ts/tests/facet.test.ts` |
| `reference.json` | the reference check (§9): `tables` (names of `ucum.json` tables), `contexts` (named vocabulary declarations), and `cases` of `{text, release, context, tables, canonical or error, position?}`, where `tables` is none, an empty collection or table names in collection order: step order, the omitted and given collections, an undeclared `ucum`, a prefix without the `ucum` grammar, and two releases resolved whichever table comes first | `python/tests/test_reference.py`, `ts/tests/reference.test.ts` |
| `ucum.json` | the UCUM syntax check, tables and resolution (§8): `grammar` and `revision`, `tables` (two hand-written test tables), `tables_accepted`, `tables_refused` and `collections_refused` (each refusal `invalid_table`, no position, §8.4), `resolution` rows of `{code, table, verdict, position?}` run through the reference check against `t1` (§8.5), and `syntax` cases of `{code, verdict, position?, note}`, each refusal with its code-point position (§8.3): whitespace and non-ASCII characters, empty components, groups, bracket groups and annotations, signed and trailing-digit exponents, factors, the 32-deep nesting limit, and the accepted forms beside them | `python/tests/test_ucum.py`, `ts/tests/ucum.test.ts`, `python/tests/test_reference.py`, `ts/tests/reference.test.ts` (resolution rows) |

Beyond the fixtures, the suites pin tier 1 rules with unit tests where a fixture row
would not fit (the `issued_by` rule, `with_local` immutability and pattern check, the
`SOURCES.toml` digests, the module boundary, a canonical prefix winning over a synonym).

## 8. Named grammars and UCUM

A scheme may name a grammar instead of carrying a pattern. This section defines the UCUM
grammar's table-free syntax check, `check_ucum` / `checkUcum` (tier 1), which takes a code and
no table. The grammar is `ucum`, revision 1 (`NAME` and `REVISION` in each module); it follows
UCUM 2.2 sections 3, 5, 6, 8 and 9.

### 8.1 Lexical rules

- A code is a non-empty string of ASCII 33 to 126. Whitespace and every non-ASCII character
  are refused.
- A **symbol character** is ASCII 33 to 126 other than `" ( ) + - . / = [ ] { }`.
- A **bracket group** is `[`, one or more characters of ASCII 33 to 126 other than `[` and
  `]`, then `]`. Brackets do not nest.
- An **annotation** is `{`, zero or more characters of ASCII 33 to 126 other than `{` and
  `}`, then `}` (the specification gives the character range and no minimum length, so `{}`
  is accepted).
- A **run** is a maximal sequence of symbol characters and bracket groups. A run of digits
  only is a **factor**. Any other run splits in exactly one way into a **simple unit** and
  **trailing digits**: the trailing digits are the longest sequence of digits at the end of
  the run, outside any bracket group (possibly empty), and the simple unit is everything
  before them, which is never empty. The simple unit is the symbol alone and carries no
  exponent (`cm3` is the simple unit `cm` and trailing digits `3`; `10*3` is `10*` and `3`;
  `12a` is the simple unit `12a` with no trailing digits).
- An **exponent** is written in one of two ways, and an annotatable takes at most one: the
  run's trailing digits, when there are any (`cm3`); or, only when there are none, a sign
  immediately after the run followed by one or more digits (`s-1`, `m+2`). A sign after a
  run that already has trailing digits is refused at the sign (`m2+3`, `m2-3`), and so is a
  second signed exponent (`m+2+3`, at the second sign) and a sign with no digits after it
  (`m-`, at the end of input or the next character).
- A digit is ASCII `0` to `9` only: `m²` and `m١` are refused at the non-ASCII character.

### 8.2 Syntax

Syntax is Exhibit 1 of the UCUM specification, exactly:

```
main-term   = [ "/" ] term
term        = component { ( "." | "/" ) component }
component   = annotatable [ annotation ] | annotation | factor | "(" term ")"
annotatable = simple-unit [ exponent ]
simple-unit = the symbol of a run, as defined above
exponent    = trailing digits | sign digits
```

- A parenthesised term takes no exponent and no prefix. A factor takes no exponent and no
  annotation: the specification's prose example `2+10` is outside Exhibit 1 and is refused.
  A factor is any digit string; `0` and leading zeros are accepted, since refs does not
  evaluate.
- Parentheses nest at most 32 deep, as groups do in the pattern dialect (§2.3), so both
  recursive parsers stay inside defined behaviour. Terms are read iteratively, so a code of
  any number of components is accepted without deep recursion.
- A code outside the syntax is refused with kind `malformed` (§3.3) and a position (§8.3).

### 8.3 Refusal positions

Positions are 0-based indices into the code. Every character outside ASCII 33 to 126 is
refused where it stands, so all characters before a refusal are ASCII and the code-point
index equals the UTF-16 index. Both implementations follow this single pass:

```
check(code):    empty -> refuse at 0. If code[0] is "/", skip it. p = term(depth 0). If p < len -> refuse at p.
term:           component; while the next char is "." or "/": skip it; component.
component at p: end of input -> refuse at len.
  "(":          if this would be the 33rd open group -> refuse at this "(". term(depth+1).
                Then end of input -> refuse at len; a char other than ")" -> refuse at it; skip ")".
  "{":          annotation.
  "[" or SYM:   read a run: repeat { "[" starts a bracket group; a SYM char is consumed; anything else ends the run }.
                A run of ASCII digits only is a factor: done.
                Otherwise the trailing ASCII digits outside any bracket group are the exponent and the rest is
                the symbol. If there were no trailing digits and the next
                char is "+" or "-": skip it; end of input -> refuse at len; a non-digit -> refuse at it; consume digits.
                If the next char is "{": annotation.
  anything else -> refuse at p.
bracket group at b: scan from b+1: end of input -> refuse at len; "]" at b+1 (empty) -> refuse at that "]";
                "]" otherwise closes it; "[" or a char outside INNER -> refuse at it.
annotation at a: scan from a+1: end of input -> refuse at len; "}" closes it (zero characters allowed);
                "{" or a char outside INNER -> refuse at it.
```

`SYM` is the symbol characters of §8.1 and `INNER` is ASCII 33 to 126. Resolution (§8.5)
reuses the same single pass, inspecting each simple unit's symbol at its starting index `p`.
The fixtures pin these refusal points:

| Construct | Position |
|-----------|----------|
| Empty code | 0 |
| A character outside ASCII 33 to 126 (whitespace, non-ASCII letters, digits and astral characters) | that character: `m s` is 1, `m²` is 1, `µm` is 0 |
| Input that ends where a component, a closing `)`, `]` or `}`, or the digits of a signed exponent are due | the length of the code: `m/` is 2, `(m` is 2, `[in_i` is 5, `m-` is 2 |
| A `)` with no open group, or any character left after the main term | that character: `m)` is 1, `m{a}2` is 4 |
| A character that cannot start a component (`)`, `.`, `/`, `+`, `-`, `=`, `"`, `]`, `}`) | that character: `.m` is 0, `m..s` is 2, `-1` is 0 |
| A second solidus at the start | the second `/`: `//m` is 1 |
| A group closed by anything but `)`, an exponent, prefix or annotation after a group or factor | the first character the grammar cannot accept: `(m/s)2` is 5, `k(m)` is 1, `2{a}` is 1 |
| A sign after trailing digits, a second signed exponent, or a sign not followed by a digit | the sign (`m2+3` is 2, `m+2+3` is 3), or the non-digit (`m-a` is 2) |
| An empty bracket group | its closing `]`: `[]` is 1, `m[]` is 2 |
| `[` inside a bracket group, or `{` inside an annotation | that character: `[a[b]]` is 2, `{a{b}}` is 2 |
| The 33rd nested group | its `(`: 33 groups is 32 |

### 8.4 Tables

A **table** is data the caller supplies: the release it speaks for and the codes of that
release. `parse_ucum_table` / `parseUcumTable` (tier 1) builds a `UcumTable` from a plain
document:

```
{ "version": "<release>", "prefixes": ["k", "m", ...], "atoms": { "m": true, "h": false, ... } }
```

`atoms` maps each unit atom's code to whether it is metric. The accepted shapes: the document
is an object with exactly the keys `version`, `prefixes` and `atoms`; `version` is a non-empty
string; `prefixes` is an array of strings, possibly empty, with no repeats; `atoms` is a
non-empty object whose values are booleans. Every prefix and atom code is non-empty, is built
from symbol characters and bracket groups only, is not all ASCII digits, and does not end in
an ASCII digit outside a bracket group (it would be read as an exponent): the §8.3 run reader
consumes all of it as one run and finds no trailing digits.

Anything else is refused as `invalid_table` with no position: a document that is not an
object (an array, a string, a number, a boolean, null); an unknown or missing key; `prefixes`
that is not an array (the string `"km"` is refused as a whole, never read character by
character); `atoms` that is not an object; a non-string prefix; a value in `atoms` that is
not a boolean (`1`, `"yes"` and null are refused); and any code that breaks the rules above.
Each language checks the container's type before reading into it (Python: a `Mapping`, a
`list` or `tuple`, and `bool` exactly, since `True == 1`; TypeScript: a plain non-null object
whose prototype is `Object.prototype` or `null`, `Array.isArray`, and `typeof` `"boolean"`). Because every table refusal has the same kind and
no position, the order of these checks is not observable. A key such as `__proto__` or
`constructor` is an ordinary code. A table exposes its `version` and three sets, `prefixes`,
`atoms` and `metric` (the atoms whose value is true); it offers no operation that says whether
a symbol or a code resolves (that is the reference check's alone).

A **table collection**, `UcumTables`, is built from a sequence of `UcumTable` values and
holds at most one table per version: two tables with the same `version` are `invalid_table`,
raised when the collection is built, whether or not they are equal. An empty collection is
allowed. A collection is looked up by exact version string (`get`), which gives the table or
none.

A table and a collection are immutable once built, and no later change to the document or
sequence they were built from, or to a value they return, changes what they hold or any
verdict.

`load_ucum_essence(path)` (Python, tier 3, like `load_vocabularies`) reads an unmodified
`ucum-essence.xml` with the standard library: the root's `version`, each `prefix` `Code`, each
`base-unit` `Code` as metric, and each `unit` `Code` with its `isMetric` (`yes` or `no`). A
document type declaration, a wrong root name or namespace, a missing `version` or `Code`, an
element under the root other than those three, an `isMetric` other than `yes` or `no`, a
`Code` repeated among `base-unit` and `unit`, or bytes that are not XML is `invalid_table`; a
file that cannot be read raises its `OSError`. The TypeScript package takes the parsed
document, as it does for vocabularies. Fixture: `ucum.json`.

### 8.5 Resolution

Resolution applies a table to a code that already passed the syntax check. Each simple unit's
symbol (§8.1) MUST be an atom of the table, or a prefix of the table immediately followed by a
metric atom of the table. Validity does not depend on which reading wins, so refs reports no
parse. A symbol that is neither is `unknown_unit`, positioned at the symbol's first character
in the code; the first such symbol in reading order is the one reported. Factors, annotations
and exponents are not symbols and are not resolved. A symbol is looked up as data: `toString`,
`constructor` and `__proto__` are unknown units, whichever language reads them.

Resolution is applied only by the reference check of §9, which supplies the table whose
`version` equals the reference's release. No public operation takes a bare code and a table, so
a table is never applied without the release it speaks for. Fixture: `ucum.json` `resolution`
rows, each run as `check_reference("ucum:" + code, <the table's version>, ...)` against `t1`,
with positions indexing `ucum:<code>`.

### 8.6 Declaring a grammar

`registry/grammars.toml` declares which prefixes use a named grammar, one table per prefix,
`[grammars.<prefix>]`, with `grammar` (the grammar's name, a string), `revision` (a positive
integer, not a boolean) and `why` (a string). All three keys are required and no other key is
allowed. Today the one entry is `ucum` with `grammar = "ucum"` and `revision = 1`. The file has
exactly one top-level key, `grammars`.

A grammar's identity is its name and revision. The revision increases by one whenever any
accept-or-refuse verdict of the grammar changes for some input: a code's syntax, a code's
resolution against some table, or a table document's validity. A change to a refusal's position
or kind alone changes the standard's version but not the revision. Each release of refs
implements exactly one revision of each grammar, stated in this section (`ucum`, revision 1),
and `fixtures/ucum.json` carries the name and revision its cases were written for, which both
suites compare with the implemented one.

Rules, checked when the default registry loads (a violation is a data bug, raised as
`ValueError` / `Error` like a bad shared scheme, not a `RefsError`): the key is a canonical
prefix of the snapshot or a shared scheme (the registry's `with_grammars` / `withGrammars`
checks it against the receiver); its scheme has no pattern and is not refused; and the grammar
name and revision are the ones this refs implements. So a refresh that brings an upstream `ucum`
pattern, or data naming a revision the code does not implement, fails loudly and forces a
decision.

A scheme then carries `grammar`, its name and revision, or none; `Scheme` refuses a grammar
paired with a pattern or `refused`, or a grammar name or revision this refs does not
implement (`ValueError` / `Error`). `Scheme.matches` asks the grammar (boolean-only: any
grammar `RefsError` returns false), and §3.2 step 5 reports a refusal. A named grammar's
table-free check refuses with a `RefsError` carrying a 0-based code-point position into the
local id, which `parse` shifts by the code points before the local id; if a grammar ever
raises a positionless `RefsError`, `parse` re-raises it unchanged. Only `Registry.default()`
carries the named grammars; a registry built another way (such as `Registry.from_document` /
`fromDocument`) has none until `with_grammars` / `withGrammars` is applied. `with_grammars`
returns a new registry. The grammar is part of the fingerprint (§4.6), so a change to what it
accepts changes the fingerprint through its revision. A `LocalScheme` cannot declare a
grammar.

## 9. The release check and the reference check

Two functions, both raising `RefsError`.

`check_release(curie, release, vocabularies)` / `checkRelease(...)` is the release rule alone,
the rule of §6 moved out of the facet. `release` is a string or none. An undeclared prefix with
a release is `release_forbidden`; a declared prefix with none is `release_required`; a release
that is neither current nor accepted is `unknown_release`. None of the three has a position.

`check_reference(text, release, registry, vocabularies, tables=None)` /
`checkReference(...)` returns the `Curie`. `tables` is a `UcumTables` or none; any other value
(a dict or `Map`, a list or array, an object that merely has a `get`) raises `TypeError`, a
programming error and not a `RefsError`, before anything else runs and whatever the prefix. The steps run in this order and the first failure
is the one raised:

1. `parse(text, registry)`; its refusals pass through. For a prefix with the `ucum` grammar
   this includes the syntax check (§3.2).
2. `check_release`.
3. Only when `tables` is given and the prefix's grammar is `ucum`: a reference without a
   release is `release_required`; a collection with no table whose `version` equals the
   release is `no_table`; otherwise the code is resolved against that table (`unknown_unit`,
   §8.5).

So a code with bad syntax and a missing release is `malformed`; an unknown release and an
unknown unit together are `unknown_release`; and a duplicate version can never surface here,
because the collection refused it when built. Step 3 can only pass for a declared `ucum`
vocabulary: an undeclared one forbids the release that step 3 requires.

With `tables` omitted (none), a `ucum` reference is checked for syntax and release only. That
is a stated depth the caller chooses, not a fallback. **Any collection counts as given, an
empty one included**: once a collection is passed, a `ucum` reference at a release it has no
table for is `no_table`, so a consumer whose held file failed to load cannot drop to
syntax-only by accident. With a collection passed and `ucum` not declared as a vocabulary,
every `ucum` reference is refused: `release_forbidden` when it carries a release (step 2),
`release_required` when it does not (step 3). The fix in both cases is to declare the
vocabulary, and the refusal's detail says so. For a prefix without the `ucum` grammar, `tables`
is not consulted.

`unknown_unit` from `check_reference` is positioned at the symbol's first character in `text`:
the resolution position (§8.5) plus the number of code points before the local id (the typed
prefix and the colon), as for `malformed` in §3.2.

`check_reference` does not require canonical text. The facet keeps its documented order (§6):
its invariant calls `parse`, compares the canonical text, then calls `check_release`, and does
not call `check_reference`. Fixture: `reference.json`.

## Versions

- **5 — 2026-12-19:** No existing fixture verdict changed, nor did the default registry
  fingerprint. In both languages `Scheme` refuses a grammar paired with a pattern or `refused`,
  and a grammar name or revision this refs does not implement (§8.6). In Python, a `UcumTable`
  built directly with no atoms is `invalid_table`. In TypeScript, a table document and its
  `atoms` must be plain objects (§8.4), so a class instance or a `Date` with the right keys,
  accepted before, is `invalid_table`; an `undefined` release is read as none (§9);
  `grammars.toml` with `revision = 1.0` is refused, as in Python (§8.6); and the facet's
  invariant (§6), on zod 4, accepts a `Date` or `Map` object that carries valid keys, which zod 3
  refused. The `ucum` grammar stays at revision 1: the §8.4 change is a conformance fix, since a table
  document is plain data and only objects without the plain prototype §8.4 names changed verdict.
  Since 2026-12-18 a date-shaped `release` stored unquoted also validates (§6), because nodes
  5.0 reads it as the string written; the facet's own rule is unchanged.

- **4 — 2026-12-16:** The Bioregistry 0.16.2 snapshot (§4.1), vendored from the package release
  (§4.7). `qudt.unit` is now Bioregistry's, without a pattern, so its shared scheme is gone and
  refs no longer checks the shape of its local ids (§4.4); `cmpo`, deprecated upstream, is now
  `unknown_prefix`; the patterns of `cls`, `docid`, `idpo` and `vmh.gene` changed. Also the
  `uniprot.isoform` amendment (§4.4a), which requires the isoform suffix and accepts it on every
  UniProt accession: `uniprot.isoform:A6NFY7-2` now parses and bare `uniprot.isoform:A6NFY7` is
  `malformed`. Each of the two changed the default registry fingerprint (the pinned value is in
  `fixtures/registry.json`).

- **3 — 2026-12-02:** Amendments (§4.4a, `registry/amendments.toml`) and the `doi` amendment that accepts
  a dotted registrant code (`10.1000.10/test`). The `doi` pattern is part of the fingerprint payload (§4.6), so
  the default registry fingerprint changed (the pinned value is in `fixtures/registry.json`).

- **2 — 2026-11-14:** Named grammars and their revisions (§8.6, `registry/grammars.toml`);
  the UCUM grammar with `check_ucum`, the table document and collection, and resolution
  (§8); the release check `check_release` and the reference check `check_reference` (§9),
  with the facet using the release check; the `qudt.unit` bridge scheme; six error kinds
  (`unknown_unit`, `invalid_table`, `release_required`, `release_forbidden`,
  `unknown_release`, `no_table`) and a position on `malformed` from a named grammar (§3.3);
  and the scope sentence of §1, which now says refs holds no vocabulary's contents. The
  fingerprint payload gained `grammar` per scheme (§4.6), so the default registry
  fingerprint changed to `3aab9f1cae566545dd0f9b1bdab82b2fdbfd5aede77977ef2cd21c1d0963f01a`.
  The twenty heliophysics shared local schemes (§4.4), added 2026-11-22, changed it again, to
  `20e7a4e1e5ed9ef617a95dbbcd2d150a4c3d6d320e80a973bd77a079a6615ec5`.

- **1 — 2026-10-29:** Initial portable standard across Python and TypeScript: the
  pattern dialect (§2), CURIE parsing and canonicalisation (§3), the pinned
  Bioregistry 0.15.3 snapshot and shared local schemes (`openalex.topic` and
  `figshare`, plus `europepmc` added 2026-10-30) (§4), vocabulary declarations (§5),
  the `refs/about` facet and invariant (§6), and the seven conformance fixtures (§7).
