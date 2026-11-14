"""Identifiers as CURIEs: `prefix:local` with the registry's canonical prefix (docs/STANDARD.md §3)."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import cache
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
GRAMMARS: Mapping[str, tuple[int, Callable[[str], None]]] = {UCUM_NAME: (UCUM_REVISION, check_ucum)}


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

    def check(self, local: str) -> None:
        """Raise the grammar's `RefsError` when the scheme names one and `local` breaks it; otherwise do nothing."""
        if self.grammar is not None:
            GRAMMARS[self.grammar.name][1](local)

    def matches(self, local: str) -> bool:
        """Full match of the whole local id; a scheme with a grammar asks it, a scheme without a pattern
        accepts any id, a refused one none."""
        if self.refused is not None:
            raise RefsError("unsupported_pattern", f"{self.prefix}: {self.refused}")
        if self.grammar is not None:
            try:
                self.check(local)
            except RefsError:
                return False
            return True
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
        try:
            scheme.check(local)
        except RefsError as e:
            if e.position is None:
                raise
            detail = f"{local!r} breaks {canonical}'s grammar: {e.detail}"
            raise RefsError(e.kind, detail, len(prefix) + 1 + e.position) from e
    elif not scheme.matches(local):
        raise RefsError("malformed", f"{local!r} does not match {canonical}'s pattern {scheme.pattern}")
    return Curie(canonical, local)
