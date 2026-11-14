"""The UCUM grammar's table-free syntax check (docs/STANDARD.md section 8).

Imports nothing from nodes. `_walk` is the one reader of a code; `check_ucum` is its
syntax-only use, and resolution against a table reuses it through the symbol callback.
"""

from __future__ import annotations

from collections.abc import Callable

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
