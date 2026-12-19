"""The UCUM grammar, unit tables, and symbol resolution (docs/STANDARD.md section 8).

Imports nothing from nodes. `_walk` is the single pass over a code: `check_ucum` checks syntax
without a table, and `_resolve_units` reuses the same pass via the symbol callback.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any
from xml.parsers import expat

from refs.errors import RefsError

NAME = "ucum"
REVISION = 1

_MAX_DEPTH = 32
_NOT_SYMBOL = frozenset('"()+-./=[]{}')

SymbolCallback = Callable[[str, int], None]


def _refuse(detail: str, position: int) -> RefsError:
    return RefsError("malformed", detail, position)


def _is_inner(char: str) -> bool:
    return 33 <= ord(char) <= 126


def _is_symbol(char: str) -> bool:
    return _is_inner(char) and char not in _NOT_SYMBOL


def _is_digit(char: str) -> bool:
    return "0" <= char <= "9"


def _skip_bracket_group(code: str, start: int) -> int:
    """The index after the bracket group opening at `start`."""
    n = len(code)
    p = start + 1
    while True:
        if p >= n:
            raise _refuse("unclosed bracket group", n)
        char = code[p]
        if char == "]":
            if p == start + 1:
                raise _refuse("empty bracket group", p)
            return p + 1
        if char == "[" or not _is_inner(char):
            raise _refuse("character not allowed in a bracket group", p)
        p += 1


def _skip_annotation(code: str, start: int) -> int:
    """The index after the annotation opening at `start`."""
    n = len(code)
    p = start + 1
    while True:
        if p >= n:
            raise _refuse("unclosed annotation", n)
        char = code[p]
        if char == "}":
            return p + 1
        if char == "{" or not _is_inner(char):
            raise _refuse("character not allowed in an annotation", p)
        p += 1


def _read_run(code: str, start: int) -> tuple[int, int]:
    """Read the run of symbol characters and bracket groups beginning at `start`.

    Returns `(end, digits_from)`: the index after the run, and the index where its trailing
    ASCII digits outside any bracket group begin (`end` when there are none). A run whose
    `digits_from` is `start` is a factor.
    """
    n = len(code)
    p = start
    digits_from = start
    while p < n:
        char = code[p]
        if char == "[":
            p = _skip_bracket_group(code, p)
            digits_from = p
        elif _is_symbol(char):
            p += 1
            if not _is_digit(char):
                digits_from = p
        else:
            break
    return p, digits_from


def _walk(code: str, on_symbol: SymbolCallback | None) -> None:
    """Check `code` against the UCUM syntax, calling `on_symbol(symbol, start)` per simple unit."""
    n = len(code)
    if n == 0:
        raise _refuse("empty code", 0)

    def component(p: int, depth: int) -> int:
        if p >= n:
            raise _refuse("expected a component", n)
        char = code[p]
        if char == "(":
            if depth >= _MAX_DEPTH:
                raise _refuse(f"groups nest at most {_MAX_DEPTH} deep", p)
            p = term(p + 1, depth + 1)
            if p >= n:
                raise _refuse("unclosed group", n)
            if code[p] != ")":
                raise _refuse("expected )", p)
            return p + 1
        if char == "{":
            return _skip_annotation(code, p)
        if char == "[" or _is_symbol(char):
            end, digits_from = _read_run(code, p)
            if digits_from == p:
                return end
            if on_symbol is not None:
                on_symbol(code[p:digits_from], p)
            if digits_from == end and end < n and code[end] in "+-":
                end += 1
                if end >= n:
                    raise _refuse("expected digits after the sign", n)
                if not _is_digit(code[end]):
                    raise _refuse("expected digits after the sign", end)
                while end < n and _is_digit(code[end]):
                    end += 1
            if end < n and code[end] == "{":
                return _skip_annotation(code, end)
            return end
        raise _refuse("expected a component", p)

    def term(p: int, depth: int) -> int:
        p = component(p, depth)
        while p < n and code[p] in "./":
            p = component(p + 1, depth)
        return p

    start = 1 if code[0] == "/" else 0
    end = term(start, 0)
    if end < n:
        raise _refuse("unexpected character", end)


def check_ucum(code: str) -> None:
    """Refuse `code` with `RefsError("malformed", ..., position)` unless it is UCUM syntax."""
    _walk(code, None)


# --- Tables (docs/STANDARD.md section 8.4) ---


def _refuse_table(detail: str) -> RefsError:
    return RefsError("invalid_table", detail)


@dataclass(frozen=True, slots=True)
class UcumTable:
    """The release a table speaks for and its codes. `metric` is a subset of `atoms`.

    Construction applies the rules of docs/STANDARD.md section 8.4 and copies each set into a new
    `frozenset`, so no caller's mutable set is kept. The instance has no `__dict__`.
    """

    version: str
    prefixes: frozenset[str]
    atoms: frozenset[str]
    metric: frozenset[str]

    def __post_init__(self) -> None:
        if not isinstance(self.version, str) or self.version == "":
            raise _refuse_table("version must be a non-empty string")
        for name in ("prefixes", "atoms", "metric"):
            value = getattr(self, name)
            if not isinstance(value, (set, frozenset, list, tuple)):
                raise _refuse_table(f"{name} must be a set, list or tuple of strings")
            if not all(isinstance(item, str) for item in value):
                raise _refuse_table(f"{name} must hold strings only")
            object.__setattr__(self, name, frozenset(value))
        if not self.atoms:
            raise _refuse_table("atoms must be non-empty")
        for code in self.prefixes:
            _check_code(code, "prefix")
        for code in self.atoms:
            _check_code(code, "atom")
        if not self.metric <= self.atoms:
            raise _refuse_table("metric must be a subset of atoms")


class UcumTables:
    """A table collection: at most one table per version, immutable once built."""

    __slots__ = ("_tables",)
    _tables: Mapping[str, UcumTable]

    def __init__(self, tables: Iterable[UcumTable]) -> None:
        by_version: dict[str, UcumTable] = {}
        for table in tables:
            if not isinstance(table, UcumTable):
                raise _refuse_table("a collection holds UcumTable values only")
            if table.version in by_version:
                raise _refuse_table(f"version {table.version!r} appears twice")
            by_version[table.version] = table
        object.__setattr__(self, "_tables", MappingProxyType(by_version))

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("a UcumTables is immutable")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("a UcumTables is immutable")

    def get(self, version: str) -> UcumTable | None:
        return self._tables.get(version)


_TABLES_SLOT: Any = UcumTables.__dict__["_tables"]


def _collection_tables(tables: object) -> Mapping[str, UcumTable] | None:
    """Internal: read `UcumTables`'s private slot directly, ignoring any subclass override of `get`."""
    if not isinstance(tables, UcumTables):
        return None
    try:
        return _TABLES_SLOT.__get__(tables, UcumTables)
    except AttributeError:
        return None


def _check_code(code: str, what: str) -> None:
    try:
        end, digits_from = _read_run(code, 0)
    except RefsError:
        raise _refuse_table(f"{what} {code!r} is not a unit code") from None
    if len(code) == 0 or end != len(code) or digits_from != end:
        raise _refuse_table(f"{what} {code!r} is not a unit code")


_TABLE_KEYS = frozenset({"version", "prefixes", "atoms"})


def parse_ucum_table(document: object) -> UcumTable:
    """Build a table from a plain document, or raise `invalid_table` (docs/STANDARD.md section 8.4)."""
    if not isinstance(document, Mapping):
        raise _refuse_table("the table document must be an object")
    body: Mapping[Any, Any] = document
    if set(body) != _TABLE_KEYS:
        raise _refuse_table("the table document needs exactly the keys version, prefixes and atoms")
    version = body["version"]
    if not isinstance(version, str) or version == "":
        raise _refuse_table("version must be a non-empty string")
    raw_prefixes = body["prefixes"]
    if not isinstance(raw_prefixes, (list, tuple)):
        raise _refuse_table("prefixes must be an array")
    raw_atoms = body["atoms"]
    if not isinstance(raw_atoms, Mapping) or len(raw_atoms) == 0:
        raise _refuse_table("atoms must be a non-empty object")
    prefixes: set[str] = set()
    for prefix in raw_prefixes:
        if not isinstance(prefix, str):
            raise _refuse_table("a prefix must be a string")
        _check_code(prefix, "prefix")
        if prefix in prefixes:
            raise _refuse_table(f"prefix {prefix!r} repeats")
        prefixes.add(prefix)
    atoms: set[str] = set()
    metric: set[str] = set()
    for code, is_metric in raw_atoms.items():
        if not isinstance(code, str):
            raise _refuse_table("an atom code must be a string")
        if not isinstance(is_metric, bool):
            raise _refuse_table(f"atom {code!r} must map to a boolean")
        _check_code(code, "atom")
        atoms.add(code)
        if is_metric:
            metric.add(code)
    return UcumTable(version, frozenset(prefixes), frozenset(atoms), frozenset(metric))


_ESSENCE_NS = "http://unitsofmeasure.org/ucum-essence"


def load_ucum_essence(path: Path) -> UcumTable:
    """Read an unmodified `ucum-essence.xml` into a table (tier 3, docs/STANDARD.md section 8.4)."""
    data = path.read_bytes()
    prefixes: list[str] = []
    atoms: dict[str, bool] = {}
    state: dict[str, Any] = {"depth": 0, "version": None}

    def code_of(attrs: dict[str, str], element: str) -> str:
        if "Code" not in attrs:
            raise _refuse_table(f"a {element} element has no Code")
        return attrs["Code"]

    def start_doctype(*_: object) -> None:
        raise _refuse_table("a document type declaration is not accepted")

    def start(name: str, attrs: dict[str, str]) -> None:
        depth = state["depth"]
        state["depth"] = depth + 1
        if depth == 0:
            if name != f"{_ESSENCE_NS} root":
                raise _refuse_table("the root must be {" + _ESSENCE_NS + "}root")
            if "version" not in attrs:
                raise _refuse_table("the root has no version")
            state["version"] = attrs["version"]
        elif depth == 1:
            namespace, _, local = name.rpartition(" ")
            if namespace != _ESSENCE_NS or local not in ("prefix", "base-unit", "unit"):
                raise _refuse_table(f"unexpected element {name!r} under the root")
            code = code_of(attrs, local)
            if local == "prefix":
                prefixes.append(code)
                return
            if local == "base-unit":
                is_metric = True
            else:
                flag = attrs.get("isMetric")
                if flag not in ("yes", "no"):
                    raise _refuse_table(f"unit {code!r} needs isMetric yes or no")
                is_metric = flag == "yes"
            if code in atoms:
                raise _refuse_table(f"atom {code!r} appears twice")
            atoms[code] = is_metric

    def end(_name: str) -> None:
        state["depth"] -= 1

    parser = expat.ParserCreate(namespace_separator=" ")
    parser.StartDoctypeDeclHandler = start_doctype
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    try:
        parser.Parse(data, True)
    except expat.ExpatError as error:
        raise _refuse_table(f"not an XML document: {error}") from error
    return parse_ucum_table({"version": state["version"], "prefixes": prefixes, "atoms": atoms})


def _resolve_units(code: str, table: UcumTable) -> None:
    """Raise `unknown_unit` at the first symbol of `code` that `table` does not resolve (section 8.5).

    Internal: only the reference check calls it, so a table is never applied without its release.
    A symbol resolves as an atom, or as a prefix immediately followed by a metric atom. `code` has
    already passed the syntax check; positions index `code`.
    """

    def on_symbol(symbol: str, start: int) -> None:
        if symbol in table.atoms:
            return
        for prefix in table.prefixes:
            if symbol.startswith(prefix) and symbol[len(prefix) :] in table.metric:
                return
        raise RefsError("unknown_unit", f"{symbol!r} is not a unit of table {table.version!r}", start)

    _walk(code, on_symbol)
