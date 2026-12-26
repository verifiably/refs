from __future__ import annotations

import hashlib
import json
import tomllib
from decimal import Decimal
from pathlib import Path

import pytest
import rfc8785

from refs import Amendment, Collision, Grammar, LocalScheme, RefsError, Registry
from refs.registry import amendments_from_table, grammars_from_table, local_schemes_from_table

FIXTURES = Path(__file__).parents[2] / "fixtures"
ORACLE = json.loads((FIXTURES / "registry.json").read_text(encoding="utf-8"))
DEFAULT = Registry.default()


def _scheme(spec: dict) -> LocalScheme:
    return LocalScheme(spec["prefix"], "x", None, None, "test", spec.get("issued_by"))


def test_version_is_the_upstream_snapshot_version():
    assert DEFAULT.version == ORACLE["version"]


def test_lookup_oracle():
    for text, canonical in ORACLE["lookups"]:
        assert DEFAULT.canonical(text) == canonical, text


def test_fingerprint_is_pinned():
    assert DEFAULT.fingerprint == ORACLE["fingerprint"]


def test_fingerprint_is_stable_across_loads():
    assert Registry.default().fingerprint == DEFAULT.fingerprint


def test_fingerprint_changes_with_local_schemes():
    reg = DEFAULT.with_local([LocalScheme("lit.x", "x", "^[0-9]+$", None, "test", "lit")])
    assert reg.fingerprint != DEFAULT.fingerprint


def test_fingerprint_depends_on_the_scheme_fields():
    a = DEFAULT.with_local([LocalScheme("lit.x", "x", "^[0-9]+$", None, "test", "lit")])
    assert a.fingerprint != DEFAULT.with_local([LocalScheme("lit.x", "x", "^[0-9]*$", None, "test", "lit")]).fingerprint
    assert a.fingerprint != DEFAULT.with_local([LocalScheme("lit.x", "y", "^[0-9]+$", None, "test", "lit")]).fingerprint


def test_why_is_not_part_of_the_fingerprint():
    a = DEFAULT.with_local([LocalScheme("lit.x", "x", None, None, "one", "lit")])
    b = DEFAULT.with_local([LocalScheme("lit.x", "x", None, None, "two", "lit")])
    assert a.fingerprint == b.fingerprint


def test_with_local_does_not_change_the_receiver():
    DEFAULT.with_local([LocalScheme("lit.x", "x", None, None, "test", "lit")])
    assert DEFAULT.canonical("lit.x") is None and not DEFAULT.is_local("lit.x")


@pytest.mark.parametrize(
    "case", ORACLE["collisions"], ids=lambda c: ",".join(s["prefix"] for s in c["schemes"]) or "none"
)
def test_collisions_oracle(case):
    found = DEFAULT.collisions([_scheme(s) for s in case["schemes"]])
    assert [(c.prefix, c.kind) for c in found] == [tuple(e) for e in case["expected"]]
    assert all(isinstance(c, Collision) and c.detail for c in found)
    if found:
        with pytest.raises(RefsError) as e:
            DEFAULT.with_local([_scheme(s) for s in case["schemes"]])
        assert e.value.kind == "local_collision"
    else:
        DEFAULT.with_local([_scheme(s) for s in case["schemes"]])


def test_with_local_raises_on_collision():
    with pytest.raises(RefsError) as e:
        DEFAULT.with_local([LocalScheme("geo", "g", None, None, "x")])
    assert e.value.kind == "local_collision"


def test_with_local_twice_repeats_a_prefix():
    reg = DEFAULT.with_local([LocalScheme("lit.x", "x", None, None, "x", "lit")])
    assert [c.kind for c in reg.collisions([LocalScheme("lit.x", "x", None, None, "x", "lit")])] == ["repeated"]


def test_issued_by_requires_its_prefix():
    with pytest.raises(RefsError) as e:
        LocalScheme("topics.x", "x", None, None, "x", issued_by="lit")
    assert e.value.kind == "local_collision"
    with pytest.raises(RefsError):
        LocalScheme("lit", "x", None, None, "x", issued_by="lit")
    with pytest.raises(RefsError):
        LocalScheme("litter.x", "x", None, None, "x", issued_by="lit")
    with pytest.raises(RefsError):  # compared case-sensitively, before lower-casing
        LocalScheme("LIT.x", "x", None, None, "x", issued_by="lit")


def test_local_pattern_outside_dialect_is_refused():
    with pytest.raises(RefsError) as e:
        DEFAULT.with_local([LocalScheme("lit.x", "x", r"^\d+$", None, "x", "lit")])
    assert e.value.kind == "unsupported_pattern"


def test_local_prefix_is_canonicalized_without_replacing_an_alias():
    reg = DEFAULT.with_local([LocalScheme("Lit.X", "x", None, None, "x", "Lit")])
    assert reg.is_local("Lit.X") and reg.is_local("lit.x")
    assert reg.scheme("lit.x").prefix == "lit.x"
    assert reg.canonical("LIT.X") == "lit.x"
    assert reg.scheme("lit.x").issued_by == "Lit"  # stored as declared


def test_upstream_and_local_membership():
    assert DEFAULT.is_upstream("geo") and not DEFAULT.is_local("geo")
    assert DEFAULT.is_local("figshare") and not DEFAULT.is_upstream("figshare")
    assert DEFAULT.is_local("FigShare")
    assert not DEFAULT.is_upstream("nope") and not DEFAULT.is_local("nope")
    reg = DEFAULT.with_local([LocalScheme("lit.x", "x", None, None, "x", "lit")])
    assert reg.is_local("lit.x") and not reg.is_upstream("lit.x")
    assert reg.scheme("lit.x").issued_by == "lit"


def test_scheme_of_an_unknown_prefix_is_refused():
    with pytest.raises(RefsError) as e:
        DEFAULT.scheme("nope")
    assert e.value.kind == "unknown_prefix"


def test_canonical_prefix_wins_over_a_synonym():
    doc = {
        "version": "t",
        "prefixes": {
            "first": {"name": "First", "pattern": None, "uri_format": None, "synonyms": ["SECOND"]},
            "second": {"name": "Second", "pattern": None, "uri_format": None, "synonyms": []},
        },
    }
    reg = Registry.from_document(doc)
    assert reg.canonical("second") == "second" and reg.canonical("SECOND") == "second"
    assert reg.canonical("first") == "first"


def test_every_shared_local_scheme_is_in_the_default_registry():
    shared = tomllib.loads((FIXTURES.parent / "registry" / "local-schemes.toml").read_text(encoding="utf-8"))["schemes"]
    assert shared
    for prefix, body in shared.items():
        scheme = DEFAULT.scheme(prefix)
        assert (scheme.name, scheme.pattern, scheme.uri_format) == (body["name"], body["pattern"], body["uri_format"])
        assert scheme.issued_by is None and scheme.synonyms == () and scheme.refused is None
        assert DEFAULT.is_local(prefix) and not DEFAULT.is_upstream(prefix)


GOOD_TABLE = {"name": "N", "pattern": "^[0-9]+$", "uri_format": "https://x/$1", "why": "w"}


def test_shared_local_schemes_table_is_read_into_local_schemes():
    [scheme] = local_schemes_from_table({"x.y": GOOD_TABLE})
    assert scheme == LocalScheme("x.y", "N", "^[0-9]+$", "https://x/$1", "w")


@pytest.mark.parametrize("key", ["name", "pattern", "uri_format", "why"])
def test_shared_local_scheme_refuses_a_missing_key(key):
    body = {k: v for k, v in GOOD_TABLE.items() if k != key}
    with pytest.raises(ValueError, match=f"x.y.*{key}"):
        local_schemes_from_table({"x.y": body})


@pytest.mark.parametrize("key", ["name", "pattern", "uri_format", "why"])
@pytest.mark.parametrize("value", [1, None, ["a"]])
def test_shared_local_scheme_refuses_a_non_string_value(key, value):
    with pytest.raises(ValueError, match=f"x.y.*{key}"):
        local_schemes_from_table({"x.y": {**GOOD_TABLE, key: value}})


def test_shared_local_scheme_refuses_an_unknown_key():
    with pytest.raises(ValueError, match="x.y.*extra"):
        local_schemes_from_table({"x.y": {**GOOD_TABLE, "extra": "1"}})


def test_shared_local_scheme_refuses_a_non_table():
    with pytest.raises(ValueError, match="x.y"):
        local_schemes_from_table({"x.y": "text"})


@pytest.mark.parametrize("bad", [3, ["x.y"], "text", None])
def test_table_loaders_refuse_a_non_mapping_top_level(bad):
    with pytest.raises(ValueError):
        local_schemes_from_table(bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        amendments_from_table(bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        grammars_from_table(bad)  # type: ignore[arg-type]


def test_missing_data_names_the_sync_recipe(monkeypatch, tmp_path):
    # The data copy is gitignored; a fresh checkout that skipped `just registry-sync` lacks it.
    import refs.registry

    monkeypatch.setattr(refs.registry.resources, "files", lambda _package: tmp_path)
    with pytest.raises(FileNotFoundError, match="just registry-sync"):
        refs.registry._data("bioregistry.json")


def test_europepmc_scheme_preserves_provider_identity():
    scheme = DEFAULT.scheme("europepmc")
    assert (scheme.prefix, scheme.name, scheme.pattern, scheme.uri_format) == (
        "europepmc", "Europe PMC record", r"^[A-Z]+/[A-Za-z0-9][A-Za-z0-9._\-]*$",
        "https://europepmc.org/article/$1",
    )
    assert scheme.synonyms == () and scheme.issued_by is None


def test_heliophysics_shared_schemes_match_pinned_grammars():
    vso = DEFAULT.scheme("vso.file")
    assert vso.matches("JSOC/~YWlhX19sZXYxOjE5MzoxNTM4MzUyMDQz")
    assert not vso.matches("JSOC/aia__lev1")
    goes = DEFAULT.scheme("goes")
    assert goes.matches("goes18/l2/data/xrsf-l2-avg1m_science/2025/10/sci_xrsf-l2-avg1m_g18_d20251001_v2-2-1.nc")
    assert not goes.matches("goes18/xrsf-l2-avg1m_science/2025/10/sci_xrsf-l2-avg1m_g18_d20251001_v2-2-1.nc")
    omni = DEFAULT.scheme("omni")
    assert omni.matches("omni_min202510.asc") and omni.uri_format == "https://spdf.gsfc.nasa.gov/pub/data/omni/"
    assert not omni.matches("omni_1hr202510.asc")
    spase = DEFAULT.scheme("spase")
    for resource_type in (
        "Annotation", "Catalog", "Collection", "DisplayData", "DisplayOutput", "Document", "Granule",
        "Instrument", "Model", "ModelRun", "NumericalData", "NumericalOutput", "Observatory", "Person",
        "Registry", "Repository", "Service", "Software",
    ):
        assert spase.matches(f"NASA/{resource_type}/OMNI/PT1M"), resource_type
    assert not spase.matches("spase://NASA/NumericalData/OMNI/PT1M")
    meas = DEFAULT.scheme("spase.measurement")
    assert meas.matches("MagneticField") and meas.matches("Waves.Active") and meas.matches("Waves.Passive")
    assert not meas.matches("Waves.")


def test_ucum_scheme_declares_its_grammar():
    scheme = DEFAULT.scheme("ucum")
    assert scheme.grammar == Grammar("ucum", 1) and scheme.pattern is None
    assert scheme.matches("km/s") and not scheme.matches("m s")
    assert DEFAULT.scheme("hgnc").grammar is None


def test_grammar_survives_with_local():
    reg = DEFAULT.with_local([LocalScheme("lit.x", "x", "^[0-9]+$", None, "test", "lit")])
    assert reg.scheme("ucum").grammar == Grammar("ucum", 1)


def test_fingerprint_payload_carries_the_grammar_name_and_revision():
    doc = {"version": "v", "prefixes": {"ucum": {"name": "U", "pattern": None, "uri_format": None, "synonyms": []}}}
    plain = Registry.from_document(doc)
    named = plain.with_grammars({"ucum": Grammar("ucum", 1)})
    scheme = {"name": "U", "pattern": None, "uri_format": None, "synonyms": [], "issued_by": None, "refused": None}

    def digest(grammar):
        payload = {"version": "v", "schemes": {"ucum": {**scheme, "grammar": grammar}}}
        return hashlib.sha256(rfc8785.dumps(payload)).hexdigest()

    assert plain.fingerprint == digest(None)
    assert named.fingerprint == digest({"name": "ucum", "revision": 1})
    assert plain.scheme("ucum").grammar is None  # the receiver is unchanged


@pytest.mark.parametrize(
    "table",
    [
        {"ucum": "ucum"},  # not a table
        {"ucum": {"grammar": "ucum", "revision": 1}},  # why missing
        {"ucum": {"grammar": "ucum", "revision": 1, "why": "w", "x": 1}},  # unknown key
        {"ucum": {"grammar": "ucum", "revision": "1", "why": "w"}},  # revision not an integer
        {"ucum": {"grammar": "ucum", "revision": True, "why": "w"}},  # a boolean is not an integer
        {"ucum": {"grammar": "ucum", "revision": 0, "why": "w"}},  # not positive
        {"ucum": {"grammar": "ucum", "revision": 2, "why": "w"}},  # a revision refs does not implement
        {"ucum": {"grammar": "regex2", "revision": 1, "why": "w"}},  # a grammar refs does not implement
        {"ucum": {"grammar": 1, "revision": 1, "why": "w"}},  # grammar not a string
        {"ucum": {"grammar": "ucum", "revision": 1, "why": 1}},  # why not a string
        {"UCUM": {"grammar": "ucum", "revision": 1, "why": "w"}},  # not the canonical prefix
        {"nope": {"grammar": "ucum", "revision": 1, "why": "w"}},  # unknown prefix
        {"hgnc": {"grammar": "ucum", "revision": 1, "why": "w"}},  # the scheme has a pattern
        {"vegbank": {"grammar": "ucum", "revision": 1, "why": "w"}},  # the scheme is refused
    ],
)
def test_grammars_table_refuses(table):
    with pytest.raises(ValueError):
        DEFAULT.with_grammars(grammars_from_table(table))


def test_grammars_table_is_read_into_grammars():
    assert grammars_from_table({"ucum": {"grammar": "ucum", "revision": 1, "why": "w"}}) == {"ucum": Grammar("ucum", 1)}


def test_with_grammars_returns_a_new_registry():
    named = DEFAULT.with_grammars({})
    assert named is not DEFAULT and named.fingerprint == DEFAULT.fingerprint


@pytest.mark.parametrize("bad_revision", [True, 1.0, Decimal(1)])
def test_with_grammars_refuses_non_int_revision_equal_to_one(bad_revision):
    doc = {"version": "v", "prefixes": {"ucum": {"name": "U", "pattern": None, "uri_format": None, "synonyms": []}}}
    plain = Registry.from_document(doc)
    with pytest.raises(ValueError, match="revision"):
        plain.with_grammars({"ucum": Grammar("ucum", bad_revision)})


@pytest.mark.parametrize("bad_grammar", [None, "ucum", {"name": "ucum", "revision": 1}, 1])
def test_with_grammars_refuses_non_grammar_values(bad_grammar):
    with pytest.raises(ValueError, match="expected a Grammar"):
        DEFAULT.with_grammars({"ucum": bad_grammar})  # type: ignore[dict-item]
    assert DEFAULT.scheme("ucum").grammar == Grammar("ucum", 1)


@pytest.mark.parametrize(
    ("raw", "match"),
    [
        (b"[schemes]\n[other]\n", "exactly one top-level key"),
        (b"[other]\n", "exactly one top-level key"),
        (b"schemes = 3\n", "must be a table"),
    ],
    ids=["extra-top-level-key", "missing-schemes-key", "non-table-schemes"],
)
def test_default_loading_refuses_malformed_local_schemes_file(monkeypatch, raw, match):
    import refs.registry

    real = refs.registry._data
    monkeypatch.setattr(refs.registry, "_data", lambda name: raw if name == "local-schemes.toml" else real(name))
    with pytest.raises(ValueError, match=match):
        refs.registry._default.__wrapped__()


@pytest.mark.parametrize(
    ("raw", "match"),
    [
        (b"[amendments]\n[other]\n", "exactly one top-level key"),
        (b"[other]\n", "exactly one top-level key"),
        (b"amendments = 3\n", "must be a table"),
    ],
    ids=["extra-top-level-key", "missing-amendments-key", "non-table-amendments"],
)
def test_default_loading_refuses_malformed_amendments_file(monkeypatch, raw, match):
    import refs.registry

    real = refs.registry._data
    monkeypatch.setattr(refs.registry, "_data", lambda name: raw if name == "amendments.toml" else real(name))
    with pytest.raises(ValueError, match=match):
        refs.registry._default.__wrapped__()


def test_missing_grammars_data_names_the_sync_recipe(monkeypatch, tmp_path):
    import refs.registry

    monkeypatch.setattr(refs.registry.resources, "files", lambda _package: tmp_path)
    with pytest.raises(FileNotFoundError, match="just registry-sync"):
        refs.registry._data("grammars.toml")


@pytest.mark.parametrize(
    "raw",
    [
        b"[grammars]\n[other]\n",
        b"grammars = 3\n",
        b'[grammars.ucum]\ngrammar = "ucum"\nrevision = 1.0\nwhy = "w"\n',
    ],
    ids=["extra-top-level-key", "non-table-grammars", "float-revision"],
)
def test_default_loading_refuses_malformed_grammars_file(monkeypatch, raw):
    import refs.registry

    real = refs.registry._data
    monkeypatch.setattr(refs.registry, "_data", lambda name: raw if name == "grammars.toml" else real(name))
    with pytest.raises(ValueError):
        refs.registry._default.__wrapped__()


_STORED = r"^10[^\n][0-9]{2,9}/[^\n]*$"
_AMENDMENT = {"pattern": r"^10\.[0-9]{2,9}(\.[0-9]+)*/[^\n]*$", "amends": _STORED, "why": "w"}


def test_doi_accepts_a_dotted_registrant_and_keeps_suffix_punctuation():
    doi = DEFAULT.scheme("doi")
    for text in ["10.1000/182", "10.1000.10/test", "10.1000.10.2/a(b)<c>;d:e/f"]:
        assert doi.matches(text), text
    for text in ["10.1000./x", "10.1000..1/x", "10.1/x", "10U1000/x", "10.1000.10"]:
        assert not doi.matches(text), text


def test_uniprot_isoform_accepts_isoforms_and_refuses_bare_accessions_and_noise():
    isoform = DEFAULT.scheme("uniprot.isoform")
    for text in [
        "P04217-2", "Q9Y6K9-1", "A6NFY7-2", "B0YJ81-1", "A8K830-4",
        "A0A024RBG1-2", "A0A0K2S4Q6-2", "A6NFY7-12",
    ]:
        assert isoform.matches(text), text
    for text in [
        "A6NFY7", "P04217", "A0A024RBG1", "P0, ,1-2", ",0A, ,0",
        "P0A024RBG1-2", "A6NFY7-", "P04217-1-2", "P04217-٢", "A6NFY7-2\n",
    ]:
        assert not isoform.matches(text), text


def test_amendments_table_is_read_into_amendments():
    assert amendments_from_table({"doi": _AMENDMENT}) == {"doi": Amendment(**_AMENDMENT)}


@pytest.mark.parametrize(
    "table",
    [
        {"doi": "x"},  # not a table
        {"doi": {"pattern": "^a$", "amends": "^b$"}},  # why missing
        {"doi": {**_AMENDMENT, "x": 1}},  # unknown key
        {"doi": {**_AMENDMENT, "why": 1}},  # not a string
    ],
)
def test_amendments_table_refuses(table):
    with pytest.raises(ValueError):
        amendments_from_table(table)


@pytest.mark.parametrize(
    "table",
    [
        {"nope": _AMENDMENT},  # unknown prefix
        {"figshare": _AMENDMENT},  # a shared scheme
        {"vegbank": _AMENDMENT},  # a refused scheme
        {"hgnc": _AMENDMENT},  # the stored pattern differs
        {"doi": {**_AMENDMENT, "pattern": "(?i)x"}},  # outside the dialect
    ],
)
def test_with_amendments_refuses(table):
    with pytest.raises((ValueError, RefsError)):
        DEFAULT.with_amendments(amendments_from_table(table))


def test_with_amendments_returns_a_new_registry_and_changes_the_fingerprint():
    assert DEFAULT.with_amendments({}).fingerprint == DEFAULT.fingerprint
    doc = {"version": "v", "prefixes": {"doi": {"name": "D", "pattern": _STORED, "uri_format": None, "synonyms": []}}}
    plain = Registry.from_document(doc)
    amended = plain.with_amendments({"doi": Amendment(**_AMENDMENT)})
    assert amended.fingerprint != plain.fingerprint
    assert plain.scheme("doi").pattern == _STORED


def test_missing_amendments_data_names_the_sync_recipe(monkeypatch, tmp_path):
    import refs.registry

    monkeypatch.setattr(refs.registry.resources, "files", lambda _package: tmp_path)
    with pytest.raises(FileNotFoundError, match="just registry-sync"):
        refs.registry._data("amendments.toml")
