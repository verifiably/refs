from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from refs import RefsError, UcumTable, UcumTables, check_ucum, load_ucum_essence, parse_ucum_table, ucum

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


T1 = parse_ucum_table(DOC["tables"]["t1"])


def _document(entry):
    return DOC["tables"][entry] if isinstance(entry, str) else entry


@pytest.mark.parametrize("case", DOC["tables_accepted"], ids=lambda c: c["note"])
def test_tables_accepted_oracle(case):
    parse_ucum_table(case["document"])


@pytest.mark.parametrize("case", DOC["tables_refused"], ids=lambda c: c["note"])
def test_tables_refused_oracle(case):
    with pytest.raises(RefsError) as e:
        parse_ucum_table(case["document"])
    assert (e.value.kind, e.value.position) == ("invalid_table", None)


@pytest.mark.parametrize("case", DOC["collections_refused"], ids=lambda c: c["note"])
def test_collections_refused_oracle(case):
    tables = [parse_ucum_table(_document(entry)) for entry in case["tables"]]
    with pytest.raises(RefsError) as e:
        UcumTables(tables)
    assert (e.value.kind, e.value.position) == ("invalid_table", None)


def test_table_fields():
    assert T1.version == "t1" and "da" in T1.prefixes and T1.metric < T1.atoms and "h" not in T1.metric


def test_collection_lookup_is_exact():
    tables = UcumTables([T1])
    assert tables.get("t1") is T1 and tables.get("T1") is None and UcumTables([]).get("t1") is None


def test_python_bool_is_exact():  # Python only: True == 1
    with pytest.raises(RefsError):
        parse_ucum_table({"version": "v", "prefixes": [], "atoms": {"x": 1}})


def test_prototype_names_are_ordinary_codes():
    table = parse_ucum_table(DOC["tables_accepted"][2]["document"])
    assert table.atoms == {"__proto__", "constructor"} and table.metric == {"constructor"}


def test_a_table_does_not_follow_later_changes_to_its_document():
    doc = copy.deepcopy(DOC["tables"]["t1"])
    table = parse_ucum_table(doc)
    doc["atoms"]["zz"] = False
    doc["atoms"]["q"] = True
    doc["prefixes"].append("z")
    assert "zz" not in table.atoms and "q" not in table.metric and "z" not in table.prefixes
    assert table == parse_ucum_table(DOC["tables"]["t1"])


def test_values_a_table_returns_cannot_change_it():
    for name in ("prefixes", "atoms", "metric"):
        with pytest.raises(AttributeError):
            getattr(T1, name).add("zz")
    with pytest.raises(AttributeError):
        T1.version = "x"  # pyright: ignore[reportAttributeAccessIssue]
    assert "zz" not in T1.atoms | T1.prefixes | T1.metric


def test_a_table_exposes_no_resolution_operation():  # spec 6.3: resolution only through the reference check
    public = {name for name in dir(T1) if not name.startswith("_")}
    assert public == {"version", "prefixes", "atoms", "metric"}


def test_direct_construction_copies_its_sets():  # Python only
    atoms = {"m"}
    table = UcumTable("v", frozenset(), atoms, set())  # pyright: ignore[reportArgumentType]
    atoms.add("zz")
    assert "zz" not in table.atoms and isinstance(table.atoms, frozenset)


def test_direct_construction_refuses_metric_outside_atoms():
    with pytest.raises(RefsError) as e:
        UcumTable("v", frozenset(), frozenset({"m"}), frozenset({"s"}))
    assert (e.value.kind, e.value.position) == ("invalid_table", None)


def test_a_collection_does_not_follow_later_changes_to_its_sequence():
    sequence = [T1]
    tables = UcumTables(sequence)
    sequence.clear()
    sequence.append(parse_ucum_table({"version": "t1", "prefixes": [], "atoms": {"zz": False}}))
    assert tables.get("t1") is T1


def test_a_collection_refuses_a_non_table():
    with pytest.raises(RefsError) as e:
        UcumTables([DOC["tables"]["t1"]])  # pyright: ignore[reportArgumentType]
    assert e.value.kind == "invalid_table"


NS = "http://unitsofmeasure.org/ucum-essence"
ESSENCE = f"""<?xml version="1.0" encoding="UTF-8"?>
<root xmlns="{NS}" version="t1" revision="x" revision-date="2020-01-01">
  <prefix Code="k"><name>kilo</name><value Unit="1" value="1000">10*3</value></prefix>
  <prefix Code="m"/><prefix Code="c"/><prefix Code="da"/><prefix Code="d"/>
  <base-unit Code="m" dim="L"><name>meter</name></base-unit>
  <base-unit Code="s" dim="T"/>
  <base-unit Code="g" dim="M"/>
  <unit Code="Hz" isMetric="yes"/>
  <unit Code="h" isMetric="no"/>
  <unit Code="d" isMetric="no"/>
  <unit Code="min" isMetric="no"/>
  <unit Code="[in_i]" isMetric="no"/>
  <unit Code="m[Hg]" isMetric="yes"/>
  <unit Code="10*" isMetric="no"/>
  <unit Code="%" isMetric="no"/>
  <unit Code="'" isMetric="no"/>
  <unit Code="cal_[15]" isMetric="yes"/>
  <unit Code="Cel" isMetric="yes"/>
  <unit Code="mol" isMetric="yes"/>
  <unit Code="L" isMetric="yes"/>
</root>
"""


def _load(tmp_path, text):
    path = tmp_path / "essence.xml"
    path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
    return load_ucum_essence(path)


def test_essence_loads_to_the_equivalent_table(tmp_path):
    assert _load(tmp_path, ESSENCE) == T1


def test_essence_follows_ismetric(tmp_path):
    table = _load(tmp_path, ESSENCE)
    assert "Hz" in table.metric and "h" not in table.metric and "m" in table.metric


@pytest.mark.parametrize(
    "text",
    [
        ESSENCE.replace("<root ", '<!DOCTYPE root [<!ENTITY e "x">]><root ', 1),
        ESSENCE.replace("<root", "<other").replace("</root>", "</other>"),
        ESSENCE.replace(NS, "http://example.org/other"),
        ESSENCE.replace(' version="t1"', ""),
        ESSENCE.replace('<prefix Code="m"/>', '<prefix Code="m"/><extra Code="q"/>'),
        ESSENCE.replace('<prefix Code="c"/>', "<prefix/>"),
        ESSENCE.replace('<unit Code="Hz" isMetric="yes"/>', '<unit Code="Hz" isMetric="maybe"/>'),
        ESSENCE.replace('<unit Code="Hz" isMetric="yes"/>', '<unit Code="Hz"/>'),
        ESSENCE.replace('<unit Code="Hz" isMetric="yes"/>', '<unit Code="m" isMetric="yes"/>'),
        b"\x00\x01 not xml",
        "",
    ],
    ids=[
        "doctype",
        "root-name",
        "namespace",
        "no-version",
        "other-child",
        "no-code",
        "bad-ismetric",
        "no-ismetric",
        "duplicate-code",
        "not-xml",
        "empty",
    ],
)
def test_essence_refusals(tmp_path, text):
    with pytest.raises(RefsError) as e:
        _load(tmp_path, text)
    assert (e.value.kind, e.value.position) == ("invalid_table", None)


def test_essence_unreadable_file_raises_oserror(tmp_path):
    with pytest.raises(OSError):
        load_ucum_essence(tmp_path / "missing.xml")


def test_a_collection_cannot_be_changed_after_it_is_built():
    tables = UcumTables([T1])
    other = parse_ucum_table(DOC["tables"]["t2"])
    with pytest.raises(AttributeError):
        tables._tables = {}  # pyright: ignore[reportAttributeAccessIssue]
    with pytest.raises(AttributeError):
        tables.get = lambda version: None  # pyright: ignore[reportAttributeAccessIssue]
    with pytest.raises(AttributeError):
        del tables._tables
    with pytest.raises(TypeError):
        tables._tables["t2"] = other  # pyright: ignore[reportIndexIssue]
    assert tables.get("t1") is T1 and tables.get("t2") is None


@pytest.mark.parametrize(
    "args",
    [
        ("2.2", "da", {"m"}, {"m"}),
        ("", [], {"m"}, set()),
        ("v", [], {"m"}, "m"),
        ("v", {"x": 1}, {"m"}, set()),
        ("v", [1], {"m"}, set()),
        ("v", [""], {"m"}, set()),
        ("v", [], {""}, set()),
        ("v", [], {"m2"}, set()),
        ("v", ["k1"], {"m"}, set()),
        ("v", [], {"m"}, {"s"}),
        ("v", [], set(), set()),
        (None, [], {"m"}, set()),
    ],
)
def test_direct_construction_applies_the_table_rules(args):  # Python only, section 8.4
    with pytest.raises(RefsError) as e:
        UcumTable(*args)  # pyright: ignore[reportArgumentType]
    assert (e.value.kind, e.value.position) == ("invalid_table", None)


def test_a_table_has_no_instance_dict():
    with pytest.raises(TypeError):
        vars(T1)
    assert not hasattr(T1, "__dict__")
