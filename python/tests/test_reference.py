from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

import refs
from refs import Grammar, RefsError, Registry, UcumTables, parse_ucum_table
from refs.ids import parse
from refs.reference import check_reference, check_release
from refs.vocab import parse_vocabularies

FIXTURES = Path(__file__).parents[2] / "fixtures"
DOC = json.loads((FIXTURES / "reference.json").read_text(encoding="utf-8"))
UCUM = json.loads((FIXTURES / "ucum.json").read_text(encoding="utf-8"))
REG = Registry.default()
CONTEXTS = {name: parse_vocabularies(body["vocabularies"], REG) for name, body in DOC["contexts"].items()}
TABLES = {name: parse_ucum_table(UCUM["tables"][name]) for name in DOC["tables"]}
T1 = TABLES["t1"]
POSITIONLESS = {"release_forbidden", "release_required", "unknown_release", "no_table"}


def collection(names):
    return None if names is None else UcumTables([TABLES[name] for name in names])


@pytest.mark.parametrize("case", DOC["cases"], ids=lambda c: f"{c['text']}|{c['release']}|{c['context']}|{c['tables']}")
def test_reference_oracle(case):
    vocabularies = CONTEXTS[case["context"]]
    tables = collection(case["tables"])
    if "canonical" in case:
        assert str(check_reference(case["text"], case["release"], REG, vocabularies, tables)) == case["canonical"]
        return
    with pytest.raises(RefsError) as e:
        check_reference(case["text"], case["release"], REG, vocabularies, tables)
    assert e.value.kind == case["error"]
    if "position" in case:
        assert e.value.position == case["position"]
    elif case["error"] in POSITIONLESS:
        assert e.value.position is None


@pytest.mark.parametrize("row", UCUM["resolution"], ids=lambda r: repr(r["code"]))
def test_resolution_oracle(row):
    table = TABLES[row["table"]]
    vocabularies = parse_vocabularies({"ucum": {"issuer": "external", "release": table.version}}, REG)
    tables = UcumTables([table])
    text = "ucum:" + row["code"]
    if row["verdict"] == "ok":
        assert str(check_reference(text, table.version, REG, vocabularies, tables)) == text
        return
    with pytest.raises(RefsError) as e:
        check_reference(text, table.version, REG, vocabularies, tables)
    assert (e.value.kind, e.value.position) == (row["verdict"], row["position"])


def test_check_release_alone():
    vocabularies = CONTEXTS["declared"]
    check_release(parse("ucum:m", REG), "t1", vocabularies)
    check_release(parse("ucum:m", REG), "t0", vocabularies)
    check_release(parse("mesh:D009101", REG), None, vocabularies)
    with pytest.raises(RefsError) as e:
        check_release(parse("ucum:m", REG), None, vocabularies)
    assert (e.value.kind, e.value.position) == ("release_required", None)
    with pytest.raises(RefsError) as e:
        check_release(parse("ucum:m", REG), "t9", vocabularies)
    assert (e.value.kind, e.value.position) == ("unknown_release", None)
    with pytest.raises(RefsError) as e:
        check_release(parse("mesh:D009101", REG), "2026", vocabularies)
    assert (e.value.kind, e.value.position) == ("release_forbidden", None)


def test_undeclared_ucum_with_tables_says_to_declare_the_vocabulary():
    with pytest.raises(RefsError) as e:
        check_reference("ucum:m", None, REG, CONTEXTS["undeclared"], collection(["t1"]))
    assert e.value.kind == "release_required" and "declare" in e.value.detail


def test_the_resolution_function_is_not_exported():
    assert not [name for name in dir(refs) if "resolve" in name.lower()]
    assert not [name for name in refs.__all__ if "resolve" in name.lower()]


def test_collections_do_not_follow_later_changes_to_what_built_them():
    document = copy.deepcopy(UCUM["tables"]["t1"])
    table = parse_ucum_table(document)
    sequence = [table]
    tables = UcumTables(sequence)
    document["atoms"]["zz"] = False
    for name in ("prefixes", "atoms", "metric"):
        with pytest.raises(AttributeError):
            getattr(table, name).add("zz")
    sequence[:] = [parse_ucum_table({**UCUM["tables"]["t1"], "atoms": {**UCUM["tables"]["t1"]["atoms"], "zz": False}})]
    vocabularies = CONTEXTS["declared"]
    with pytest.raises(RefsError) as e:
        check_reference("ucum:zz", "t1", REG, vocabularies, tables)
    assert (e.value.kind, e.value.position) == ("unknown_unit", 5)
    check_reference("ucum:km/s", "t1", REG, vocabularies, tables)


def test_a_forbidden_release_says_to_declare_the_vocabulary():
    with pytest.raises(RefsError) as e:
        check_reference("ucum:km/s", "t1", REG, CONTEXTS["undeclared"], collection(["t1"]))
    assert e.value.kind == "release_forbidden" and "declare it" in e.value.detail


@pytest.mark.parametrize("bad", [{"t1": TABLES["t1"]}, [TABLES["t1"]]], ids=["dict", "list"])
@pytest.mark.parametrize("text", ["ucum:km/s", "ncbitaxon:9606"])
def test_tables_that_are_not_a_collection_are_a_type_error(bad, text):
    release = "t1" if text.startswith("ucum") else None
    with pytest.raises(TypeError, match="tables must be a UcumTables"):
        check_reference(text, release, REG, CONTEXTS["declared"], bad)  # pyright: ignore[reportArgumentType]


def test_a_table_cannot_be_changed_through_its_instance_dict():
    with pytest.raises(TypeError):
        vars(T1)["atoms"] = frozenset({"hz"})  # pyright: ignore[reportIndexIssue]
    with pytest.raises(RefsError) as e:
        check_reference("ucum:hz", "t1", REG, CONTEXTS["declared"], UcumTables([T1]))
    assert e.value.kind == "unknown_unit"


def test_check_reference_ignores_a_subclass_get_override():
    class SpoofTables(UcumTables):
        def get(self, version: str):
            return T1

    spoof = SpoofTables([TABLES["t2"]])
    with pytest.raises(RefsError) as e:
        check_reference("ucum:m", "t1", REG, CONTEXTS["declared"], spoof)
    assert (e.value.kind, e.value.position) == ("no_table", None)
    with pytest.raises(RefsError) as e:
        check_reference("ucum:m", "t2", REG, CONTEXTS["two_releases"], spoof)
    assert (e.value.kind, e.value.position) == ("unknown_unit", 5)


def test_check_reference_refuses_an_uninitialized_collection_subclass():
    class UninitializedTables(UcumTables):
        def __init__(self) -> None:
            pass

    with pytest.raises(TypeError):
        check_reference("ucum:m", "t1", REG, CONTEXTS["declared"], UninitializedTables())


def test_unknown_unit_position_counts_code_points_before_local_id():
    doc = {
        "version": "v",
        "prefixes": {"ucum": {"name": "U", "pattern": None, "uri_format": None, "synonyms": ["😀"]}},
    }
    reg = Registry.from_document(doc).with_grammars({"ucum": Grammar("ucum", 1)})
    vocab = parse_vocabularies({"ucum": {"issuer": "external", "release": "t1"}}, reg)
    with pytest.raises(RefsError) as e:
        check_reference("😀:hz", "t1", reg, vocab, UcumTables([T1]))
    assert (e.value.kind, e.value.position) == ("unknown_unit", 2)
