"""The pinned Bioregistry snapshot plus refs' shared local schemes and a profile's self-issued
ones, with a fingerprint over the effective grammar (docs/STANDARD.md §4)."""

from __future__ import annotations

import hashlib
import json
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, replace
from functools import cache
from importlib import resources
from typing import Any, Literal

import rfc8785

from refs.dialect import check_pattern
from refs.errors import RefsError
from refs.ids import GRAMMARS, Grammar, Scheme


@dataclass(frozen=True)
class LocalScheme:
    """A scheme Bioregistry lacks. A self-issued one names its issuing project in `issued_by`
    and its prefix begins with that name and a dot."""

    prefix: str
    name: str
    pattern: str | None
    uri_format: str | None
    why: str
    issued_by: str | None = None

    def __post_init__(self) -> None:
        if self.issued_by is not None and not self.prefix.startswith(self.issued_by + "."):
            raise RefsError(
                "local_collision",
                f"{self.prefix!r} is issued by {self.issued_by!r}, so it must begin with {self.issued_by + '.'!r}",
            )


@dataclass(frozen=True)
class Collision:
    prefix: str
    kind: Literal["shadows_registry", "repeated"]
    detail: str


@dataclass(frozen=True)
class Amendment:
    """A replacement pattern for an upstream scheme, and the stored pattern it replaces."""

    pattern: str
    amends: str
    why: str


def _data(name: str) -> bytes:
    path = resources.files("refs") / "data" / name
    try:
        return path.read_bytes()
    except FileNotFoundError as e:
        # The data directory is a gitignored copy of registry/, so a fresh checkout lacks it.
        raise FileNotFoundError(f"refs registry data {name!r} is missing; run `just registry-sync`") from e


class Registry:
    """Immutable: `with_local` returns a new registry."""

    def __init__(self, version: str, schemes: dict[str, Scheme], lookup: dict[str, str], local: frozenset[str]) -> None:
        self.version = version
        self._schemes = schemes
        self._lookup = lookup  # lower-cased canonical prefix or synonym -> canonical prefix; upstream only
        self._local = local
        self._fingerprint: str | None = None

    @classmethod
    def from_document(cls, doc: dict[str, Any]) -> Registry:
        """A registry of the upstream prefixes in `doc` (the shape of registry/bioregistry.json) alone."""
        schemes: dict[str, Scheme] = {}
        lookup: dict[str, str] = {}
        for prefix, body in doc["prefixes"].items():
            schemes[prefix] = Scheme(
                prefix,
                body["name"],
                body["pattern"],
                body["uri_format"],
                tuple(body["synonyms"]),
                None,
                body.get("refused"),
            )
            lookup[prefix.lower()] = prefix
        for prefix, body in doc["prefixes"].items():
            for synonym in body["synonyms"]:
                lookup.setdefault(synonym.lower(), prefix)  # a canonical prefix always wins
        return cls(doc["version"], schemes, lookup, frozenset())

    @classmethod
    def default(cls) -> Registry:
        """The bundled snapshot, refs' shared local schemes, the amendments, then the named grammars."""
        return _default()

    @property
    def fingerprint(self) -> str:
        """SHA-256 hex of the RFC 8785 canonical JSON of every scheme, local ones included."""
        if self._fingerprint is None:
            effective = {
                "version": self.version,
                "schemes": {
                    prefix: {
                        "name": s.name,
                        "pattern": s.pattern,
                        "uri_format": s.uri_format,
                        "synonyms": list(s.synonyms),
                        "issued_by": s.issued_by,
                        "refused": s.refused,
                        "grammar": None if s.grammar is None else asdict(s.grammar),
                    }
                    for prefix, s in self._schemes.items()
                },
            }
            self._fingerprint = hashlib.sha256(rfc8785.dumps(effective)).hexdigest()
        return self._fingerprint

    def canonical(self, prefix: str) -> str | None:
        """The canonical prefix for `prefix` in any case, or a synonym of it; None when unknown."""
        key = prefix.lower()
        return key if key in self._local else self._lookup.get(key)

    def scheme(self, prefix: str) -> Scheme:
        """The scheme under the canonical `prefix`."""
        try:
            return self._schemes[prefix]
        except KeyError:
            raise RefsError("unknown_prefix", f"{prefix!r} is not a canonical prefix") from None

    def is_upstream(self, prefix: str) -> bool:
        return prefix in self._schemes and prefix not in self._local

    def is_local(self, prefix: str) -> bool:
        return prefix.lower() in self._local

    def collisions(self, schemes: Iterable[LocalScheme]) -> list[Collision]:
        """The conflicts `with_local` would refuse, in declaration order, without raising. A pattern
        outside the dialect, which `with_local` also refuses, is not a collision and is not listed."""
        seen = set(self._local)
        found: list[Collision] = []
        for scheme in schemes:
            key = scheme.prefix.lower()
            if key in seen:
                found.append(Collision(scheme.prefix, "repeated", f"{scheme.prefix!r} is already a local prefix"))
            elif key in self._lookup:
                found.append(
                    Collision(
                        scheme.prefix,
                        "shadows_registry",
                        f"{scheme.prefix!r} is Bioregistry's prefix or synonym {self._lookup[key]!r}",
                    )
                )
            seen.add(key)
        return found

    def with_grammars(self, grammars: Mapping[str, Grammar]) -> Registry:
        """A registry whose schemes named in `grammars` declare them (docs/STANDARD.md section 8.6). Each key
        is a canonical prefix of this registry whose scheme has no pattern and is not refused, and each grammar is
        one this refs implements, at the revision it implements; anything else is a data bug (`ValueError`)."""
        schemes = dict(self._schemes)
        for prefix, grammar in grammars.items():
            scheme = schemes.get(prefix)
            if scheme is None:
                raise ValueError(f"grammar for {prefix!r}: not a canonical prefix of the registry")
            if scheme.pattern is not None:
                raise ValueError(f"grammar for {prefix!r}: the scheme has a pattern")
            if scheme.refused is not None:
                raise ValueError(f"grammar for {prefix!r}: the scheme is refused")
            implemented = GRAMMARS.get(grammar.name)
            if implemented is None:
                raise ValueError(f"grammar for {prefix!r}: refs implements no grammar {grammar.name!r}")
            if (
                isinstance(grammar.revision, bool)
                or not isinstance(grammar.revision, int)
                or implemented[0] != grammar.revision
            ):
                raise ValueError(
                    f"grammar for {prefix!r}: {grammar.name!r} revision {grammar.revision}, "
                    f"but this refs implements revision {implemented[0]}"
                )
            schemes[prefix] = replace(scheme, grammar=grammar)
        return Registry(self.version, schemes, self._lookup, self._local)

    def with_amendments(self, amendments: Mapping[str, Amendment]) -> Registry:
        """A registry whose upstream schemes named in `amendments` carry the replacement pattern (docs/STANDARD.md
        section 4.4a). Each key is a canonical upstream prefix whose stored pattern is neither null nor refused and
        equals `amends`; anything else is a data bug (`ValueError`). A replacement outside the dialect is refused."""
        schemes = dict(self._schemes)
        for prefix, amendment in amendments.items():
            scheme = schemes.get(prefix)
            if scheme is None or prefix in self._local:
                raise ValueError(f"amendment for {prefix!r}: not a canonical upstream prefix of the registry")
            if scheme.pattern is None or scheme.refused is not None:
                raise ValueError(f"amendment for {prefix!r}: the scheme has no stored pattern")
            if scheme.pattern != amendment.amends:
                raise ValueError(
                    f"amendment for {prefix!r}: the stored pattern is {scheme.pattern!r}, not {amendment.amends!r}"
                )
            check_pattern(amendment.pattern)
            schemes[prefix] = replace(scheme, pattern=amendment.pattern)
        return Registry(self.version, schemes, self._lookup, self._local)

    def with_local(self, schemes: Iterable[LocalScheme]) -> Registry:
        """A registry that adds `schemes`; local prefixes are stored lower-cased, like lookups."""
        declared = list(schemes)
        found = self.collisions(declared)
        if found:
            raise RefsError("local_collision", "; ".join(c.detail for c in found))
        for scheme in declared:
            if scheme.pattern is not None:
                check_pattern(scheme.pattern)
        added = {
            s.prefix.lower(): Scheme(s.prefix.lower(), s.name, s.pattern, s.uri_format, (), s.issued_by, None)
            for s in declared
        }
        return Registry(self.version, {**self._schemes, **added}, self._lookup, self._local | added.keys())


_SHARED_KEYS = ("name", "pattern", "uri_format", "why")


def local_schemes_from_table(table: Mapping[str, Any]) -> list[LocalScheme]:
    """The schemes of `local-schemes.toml`'s `schemes` table. Each entry holds exactly the four
    string keys `name`, `pattern`, `uri_format` and `why`; anything else is a data bug, refused
    here rather than left to change the fingerprint."""
    if not isinstance(table, Mapping):
        raise ValueError("local-schemes.toml: 'schemes' must be a table")  # noqa: TRY004
    schemes: list[LocalScheme] = []
    for prefix, body in table.items():
        if not isinstance(body, Mapping):
            raise ValueError(f"local scheme {prefix!r} must be a table")  # noqa: TRY004 - one error type for a bad data file
        for key in body:
            if key not in _SHARED_KEYS:
                raise ValueError(f"local scheme {prefix!r} has an unknown key {key!r}")
        for key in _SHARED_KEYS:
            if key not in body:
                raise ValueError(f"local scheme {prefix!r} is missing {key!r}")
            if not isinstance(body[key], str):
                raise ValueError(f"local scheme {prefix!r}: {key!r} must be a string")  # noqa: TRY004
        schemes.append(LocalScheme(prefix, body["name"], body["pattern"], body["uri_format"], body["why"]))
    return schemes


_AMENDMENT_KEYS = ("pattern", "amends", "why")


def amendments_from_table(table: Mapping[str, Any]) -> dict[str, Amendment]:
    """The amendments of `amendments.toml`'s `amendments` table. Each entry holds exactly the string keys
    `pattern`, `amends` and `why`; anything else is a data bug."""
    if not isinstance(table, Mapping):
        raise ValueError("amendments.toml: 'amendments' must be a table")  # noqa: TRY004
    amendments: dict[str, Amendment] = {}
    for prefix, body in table.items():
        if not isinstance(body, Mapping):
            raise ValueError(f"amendment {prefix!r} must be a table")  # noqa: TRY004 - one error type for a bad data file
        for key in body:
            if key not in _AMENDMENT_KEYS:
                raise ValueError(f"amendment {prefix!r} has an unknown key {key!r}")
        for key in _AMENDMENT_KEYS:
            if key not in body:
                raise ValueError(f"amendment {prefix!r} is missing {key!r}")
            if not isinstance(body[key], str):
                raise ValueError(f"amendment {prefix!r}: {key!r} must be a string")  # noqa: TRY004
        amendments[prefix] = Amendment(body["pattern"], body["amends"], body["why"])
    return amendments


_GRAMMAR_KEYS = ("grammar", "revision", "why")


def grammars_from_table(table: Mapping[str, Any]) -> dict[str, Grammar]:
    """The grammars of `grammars.toml`'s `grammars` table. Each entry holds exactly the keys `grammar` (a string),
    `revision` (a positive integer, not a boolean) and `why` (a string); anything else is a data bug."""
    if not isinstance(table, Mapping):
        raise ValueError("grammars.toml: 'grammars' must be a table")  # noqa: TRY004
    grammars: dict[str, Grammar] = {}
    for prefix, body in table.items():
        if not isinstance(body, Mapping):
            raise ValueError(f"grammar {prefix!r} must be a table")  # noqa: TRY004 - one error type for a bad data file
        for key in body:
            if key not in _GRAMMAR_KEYS:
                raise ValueError(f"grammar {prefix!r} has an unknown key {key!r}")
        for key in _GRAMMAR_KEYS:
            if key not in body:
                raise ValueError(f"grammar {prefix!r} is missing {key!r}")
        for key in ("grammar", "why"):
            if not isinstance(body[key], str):
                raise ValueError(f"grammar {prefix!r}: {key!r} must be a string")  # noqa: TRY004
        revision = body["revision"]
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
            raise ValueError(f"grammar {prefix!r}: 'revision' must be a positive integer")
        grammars[prefix] = Grammar(body["grammar"], revision)
    return grammars


@cache
def _default() -> Registry:
    upstream = Registry.from_document(json.loads(_data("bioregistry.json")))
    shared = tomllib.loads(_data("local-schemes.toml").decode("utf-8"))["schemes"]
    with_shared = upstream.with_local(local_schemes_from_table(shared))
    amended = tomllib.loads(_data("amendments.toml").decode("utf-8"))
    if set(amended) != {"amendments"}:
        raise ValueError(f"amendments.toml must have exactly one top-level key, 'amendments'; found {sorted(amended)}")
    with_shared = with_shared.with_amendments(amendments_from_table(amended["amendments"]))
    declared = tomllib.loads(_data("grammars.toml").decode("utf-8"))
    if set(declared) != {"grammars"}:
        raise ValueError(f"grammars.toml must have exactly one top-level key, 'grammars'; found {sorted(declared)}")
    return with_shared.with_grammars(grammars_from_table(declared["grammars"]))
