from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
from decimal import Decimal
from pathlib import Path

import pytest

from refs import GRAMMARS, Curie, Grammar, LocalScheme, RefsError, Registry, Scheme, parse

FIXTURES = Path(__file__).parents[2] / "fixtures"


def load(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def registry() -> Registry:
    return Registry.default()


@pytest.mark.parametrize("case", load("parse.json"), ids=lambda c: repr(c["text"]))
def test_parse_oracle(case, registry):
    if "error" in case:
        with pytest.raises(RefsError) as e:
            parse(case["text"], registry)
        assert e.value.kind == case["error"]
        if "position" in case:
            assert e.value.position == case["position"]
    else:
        assert str(parse(case["text"], registry)) == case["canonical"]


def test_curie_text_form_and_equality():
    assert str(Curie("geo", "GSE1")) == "geo:GSE1"
    assert Curie("geo", "GSE1") == Curie("geo", "GSE1")
    with pytest.raises(AttributeError):
        Curie("geo", "GSE1").local = "x"  # type: ignore[misc]


def test_the_local_id_is_kept_as_given(registry):
    assert parse("figshare:0012", registry) == Curie("figshare", "0012")


def test_local_schemes_parse_after_with_local():
    reg = Registry.default().with_local([LocalScheme("lit.x", "x", "^[0-9]+$", None, "test", "lit")])
    assert parse("LIT.X:12", reg) == Curie("lit.x", "12")
    with pytest.raises(RefsError) as e:
        parse("lit.x:abc", reg)
    assert e.value.kind == "malformed"


def test_scheme_without_a_pattern_accepts_any_local_id(registry):
    scheme = registry.scheme("aaindex")
    assert scheme.pattern is None and scheme.matches("whatever: this is")


def test_scheme_matches_is_a_full_match(registry):
    scheme = registry.scheme("hgnc")
    assert scheme.matches("6390")
    assert not scheme.matches("6390\n")
    assert not scheme.matches("١٢٣")
    assert not scheme.matches("")


def test_refused_scheme_refuses_every_local_id(registry):
    scheme = registry.scheme("vegbank")
    assert scheme.refused is not None and scheme.pattern is None
    with pytest.raises(RefsError) as e:
        scheme.matches("anything")
    assert e.value.kind == "unsupported_pattern"


def test_scheme_is_frozen_data():
    scheme = Scheme("p", "P", None, None, (), None, None)
    with pytest.raises(AttributeError):
        scheme.name = "x"  # type: ignore[misc]


def test_identifier_modules_do_not_import_nodes(tmp_path):
    code = (
        "import refs.ids, refs.registry, refs.dialect, refs.vocab, refs.ucum, refs.reference, sys; "
        "assert not any(m == 'nodes' or m.startswith('nodes.') for m in sys.modules), 'nodes imported'"
    )
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    done = subprocess.run(
        [sys.executable, "-I", "-c", code], check=False, env=env, capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr


def test_every_shared_local_scheme_is_in_the_default_registry(registry):
    shared = tomllib.loads((FIXTURES.parent / "registry" / "local-schemes.toml").read_text(encoding="utf-8"))["schemes"]
    assert set(shared) == {
        "openalex.topic", "figshare", "europepmc",
        "jsoc", "vso.file", "cdaweb", "soar", "soho", "stereo-ssc", "helioviewer",
        "goes", "silso", "omni", "hek", "donki", "noaa-ar", "swpc-events", "cdaw-cme",
        "spase", "spase.measurement", "spase.region", "goes-class", "bibcode",
    }
    for prefix, body in shared.items():
        scheme = registry.scheme(prefix)
        assert (scheme.name, scheme.pattern, scheme.uri_format) == (body["name"], body["pattern"], body["uri_format"])
        assert scheme.issued_by is None and scheme.synonyms == () and scheme.refused is None
        assert registry.is_local(prefix) and not registry.is_upstream(prefix)


def test_grammar_is_frozen_data():
    with pytest.raises(AttributeError):
        Grammar("ucum", 1).revision = 2  # type: ignore[misc]


def test_grammars_mapping_is_immutable():
    with pytest.raises(TypeError):
        GRAMMARS["ucum"] = (1, lambda _local: None)  # type: ignore[index]


def test_scheme_refuses_grammar_with_pattern_or_refused():
    with pytest.raises(ValueError, match="pattern"):
        Scheme("ucum", "U", "^[a-z]+$", None, (), None, None, Grammar("ucum", 1))
    with pytest.raises(ValueError, match="refused"):
        Scheme("ucum", "U", None, None, (), None, "bad", Grammar("ucum", 1))


def test_scheme_refuses_unimplemented_grammar_or_revision():
    for bad in (Grammar("ucum", 99), Grammar("ucum", True), Grammar("ucum", 1.0), Grammar("ucum", Decimal(1))):  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="revision"):
            Scheme("ucum", "U", None, None, (), None, None, bad)
    with pytest.raises(ValueError, match="implements no grammar"):
        Scheme("ucum", "U", None, None, (), None, None, Grammar("nope", 1))


def test_scheme_does_not_expose_public_check():
    assert not hasattr(Scheme, "check")
    assert not hasattr(Registry.default().scheme("ucum"), "check")


def test_scheme_matches_raises_value_error_for_unimplemented_grammar():
    for bad in (
        Grammar("nope", 1),
        Grammar("ucum", 99),
        Grammar("ucum", True),  # type: ignore[arg-type]
        Grammar("ucum", 1.0),  # type: ignore[arg-type]
        Grammar("ucum", Decimal(1)),  # type: ignore[arg-type]
    ):
        scheme = object.__new__(Scheme)
        for name, value in (
            ("prefix", "u"),
            ("name", "U"),
            ("pattern", None),
            ("uri_format", None),
            ("synonyms", ()),
            ("issued_by", None),
            ("refused", None),
            ("grammar", bad),
        ):
            object.__setattr__(scheme, name, value)
        with pytest.raises(ValueError):
            scheme.matches("m")


def test_parse_counts_code_points_before_local_id():
    doc = {
        "version": "v",
        "prefixes": {"ucum": {"name": "U", "pattern": None, "uri_format": None, "synonyms": ["😀"]}},
    }
    reg = Registry.from_document(doc).with_grammars({"ucum": Grammar("ucum", 1)})
    with pytest.raises(RefsError) as e:
        parse("😀:m s", reg)
    assert (e.value.kind, e.value.position) == ("malformed", 3)


def test_parse_reraises_positionless_grammar_error_unchanged(monkeypatch, registry):
    from types import MappingProxyType

    import refs.ids

    def refuse_without_position(_local: str) -> None:
        raise RefsError("malformed", "positionless")

    monkeypatch.setattr(refs.ids, "GRAMMARS", MappingProxyType({"ucum": (1, refuse_without_position)}))
    with pytest.raises(RefsError) as e:
        parse("ucum:m", registry)
    assert (e.value.kind, e.value.detail, e.value.position) == ("malformed", "positionless", None)
