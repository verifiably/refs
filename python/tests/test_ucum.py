from __future__ import annotations

import json
from pathlib import Path

import pytest

from refs import RefsError, check_ucum, ucum

FIXTURES = Path(__file__).parents[2] / "fixtures"
DOC = json.loads((FIXTURES / "ucum.json").read_text(encoding="utf-8"))
SYNTAX = DOC["syntax"]


@pytest.mark.parametrize("case", SYNTAX, ids=lambda c: repr(c["code"])[:40])
def test_syntax_oracle(case):
    if case["verdict"] == "ok":
        check_ucum(case["code"])
    else:
        with pytest.raises(RefsError) as e:
            check_ucum(case["code"])
        assert (e.value.kind, e.value.position) == ("malformed", case["position"])


def test_fixture_names_the_implemented_grammar():
    assert (DOC["grammar"], DOC["revision"]) == (ucum.NAME, ucum.REVISION) == ("ucum", 1)


def test_deep_nesting_is_refused_without_recursion_error():
    with pytest.raises(RefsError) as e:
        check_ucum("(" * 5000 + "m")
    assert (e.value.kind, e.value.position) == ("malformed", 32)


def test_a_long_flat_code_is_accepted():
    check_ucum(".".join(["m"] * 20000))
