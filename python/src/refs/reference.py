"""The release check and the reference check (docs/STANDARD.md section 9).

Imports nothing from nodes. The facet applies `check_release` itself and never `check_reference`.
"""

from __future__ import annotations

from collections.abc import Mapping

from refs.errors import RefsError
from refs.ids import Curie, _local_offset, parse
from refs.registry import Registry
from refs.ucum import NAME as UCUM_NAME
from refs.ucum import UcumTables, _collection_tables, _resolve_units
from refs.vocab import Vocabulary


def check_release(curie: Curie, release: str | None, vocabularies: Mapping[str, Vocabulary]) -> None:
    """Raise `release_forbidden`, `release_required` or `unknown_release` unless `release` suits the prefix."""
    vocabulary = vocabularies.get(curie.prefix)
    if vocabulary is None:
        if release is not None:
            raise RefsError(
                "release_forbidden",
                f"{curie.prefix} is not a declared vocabulary: declare it to pin a release, or drop the release",
            )
    elif release is None:
        raise RefsError("release_required", f"{curie.prefix} is a vocabulary, so a release is required")
    elif release not in vocabulary.releases:
        raise RefsError(
            "unknown_release",
            f"release {release!r} is not the current release {vocabulary.release!r} "
            f"or one of {list(vocabulary.accepted)}",
        )


def check_reference(
    text: str,
    release: str | None,
    registry: Registry,
    vocabularies: Mapping[str, Vocabulary],
    tables: UcumTables | None = None,
) -> Curie:
    """Parse, check the release, then, when `tables` is given and the grammar is `ucum`, resolve the code."""
    by_version = None if tables is None else _collection_tables(tables)
    if tables is not None and by_version is None:
        raise TypeError(f"tables must be a UcumTables or None, not {type(tables).__name__}")
    curie = parse(text, registry)
    check_release(curie, release, vocabularies)
    grammar = registry.scheme(curie.prefix).grammar
    if by_version is None or grammar is None or grammar.name != UCUM_NAME:
        return curie
    if release is None:
        raise RefsError(
            "release_required",
            f"{curie.prefix} is checked against tables, so a release is required; declare the vocabulary",
        )
    table = by_version.get(release)
    if table is None:
        raise RefsError("no_table", f"the collection has no table for release {release!r}")
    try:
        _resolve_units(curie.local, table)
    except RefsError as error:
        if error.position is None:
            raise
        raise RefsError(error.kind, error.detail, _local_offset(text) + error.position) from error
    return curie
