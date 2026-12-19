"""Identifiers as CURIEs: `prefix:local` with the registry's canonical prefix (docs/STANDARD.md §3)."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import cache
from types import MappingProxyType
from typing import TYPE_CHECKING

from refs.dialect import compile_pattern
from refs.errors import RefsError
from refs.ucum import NAME as UCUM_NAME
from refs.ucum import REVISION as UCUM_REVISION
from refs.ucum import check_ucum

if TYPE_CHECKING:
    from refs.registry import Registry


@dataclass(frozen=True)
class Curie:
    prefix: str
    local: str

    def __str__(self) -> str:
        return f"{self.prefix}:{self.local}"


@dataclass(frozen=True)
class Grammar:
    """A named grammar a scheme declares in place of a pattern (docs/STANDARD.md section 8.6): its
    identity is its name and revision."""

    name: str
    revision: int


# The grammars this refs implements: name -> (the one revision implemented, the table-free check).
GRAMMARS: Mapping[str, tuple[int, Callable[[str], None]]] = MappingProxyType(
    {UCUM_NAME: (UCUM_REVISION, check_ucum)}
)


def _lookup_grammar(grammar: Grammar) -> Callable[[str], None]:
    implemented = GRAMMARS.get(grammar.name)
    if implemented is None:
        raise ValueError(f"refs implements no grammar {grammar.name!r}")
    if isinstance(grammar.revision, bool) or not isinstance(grammar.revision, int) or implemented[0] != grammar.revision:
        raise ValueError(
            f"{grammar.name!r} revision {grammar.revision}, but this refs implements revision {implemented[0]}"
        )
    return implemented[1]


def _local_offset(text: str) -> int:
    """Code-point index where the local id begins in `prefix:local` (the typed prefix plus its colon)."""
    return text.index(":") + 1


@cache
def _compiled(pattern: str) -> re.Pattern[str]:
    return compile_pattern(pattern)


@dataclass(frozen=True)
class Scheme:
    """One prefix's grammar. `pattern` is in the pattern dialect, None when the registry states none
    (or when `refused` says the upstream pattern has no dialect form). `uri_format` is data for
    resolvers; refs never dereferences it."""

    prefix: str
    name: str
    pattern: str | None
    uri_format: str | None
    synonyms: tuple[str, ...]
    issued_by: str | None
    refused: str | None
    grammar: Grammar | None = None

    def __post_init__(self) -> None:
        if self.grammar is not None:
            if self.pattern is not None:
                raise ValueError(f"scheme {self.prefix!r} cannot carry both a pattern and a grammar")
            if self.refused is not None:
                raise ValueError(f"scheme {self.prefix!r} cannot be both refused and carry a grammar")
            _lookup_grammar(self.grammar)

    def check(self, local: str) -> None:
        """Raise the grammar's `RefsError` when the scheme names one and `local` breaks it; otherwise do nothing."""
        if self.grammar is not None:
            _lookup_grammar(self.grammar)(local)

    def _grammar_error(self, local: str) -> RefsError | None:
        """Run this scheme's named grammar on `local`, returning its `RefsError` or None."""
        try:
            self.check(local)
        except RefsError as e:
            return e
        return None

    def matches(self, local: str) -> bool:
        """Boolean-only full match of the whole local id; for a scheme with a named grammar any grammar
        `RefsError` returns False (call `check` or `parse` for kind and position); a scheme without a
        pattern accepts any id, a refused one raises `unsupported_pattern`."""
        if self.refused is not None:
            raise RefsError("unsupported_pattern", f"{self.prefix}: {self.refused}")
        if self.grammar is not None:
            return self._grammar_error(local) is None
        return self.pattern is None or _compiled(self.pattern).fullmatch(local) is not None


def parse(text: str, registry: Registry) -> Curie:
    """Parse `prefix:local` into a Curie with the canonical prefix and the local id as given."""
    prefix, separator, local = text.partition(":")
    if not separator:
        raise RefsError("ambiguous_id", f"{text!r} needs a prefix: write <prefix>:{text}")
    if not prefix or not local:
        raise RefsError("not_a_curie", f"{text!r} is not <prefix>:<id>")
    canonical = registry.canonical(prefix)
    if canonical is None:
        raise RefsError("unknown_prefix", f"{prefix!r} is not a known prefix")
    scheme = registry.scheme(canonical)
    if scheme.grammar is not None:  # a scheme with a grammar has no pattern and is not refused
        error = scheme._grammar_error(local)
        if error is not None:
            if error.position is None:
                raise error
            detail = f"{local!r} breaks {canonical}'s grammar: {error.detail}"
            raise RefsError(error.kind, detail, _local_offset(text) + error.position) from error
    elif not scheme.matches(local):
        raise RefsError("malformed", f"{local!r} does not match {canonical}'s pattern {scheme.pattern}")
    return Curie(canonical, local)
