from __future__ import annotations

import importlib.metadata
import importlib.util
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "vendor_registry.py"


@pytest.fixture
def tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location("vendor_registry", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@dataclass
class Resource:
    """The part of `bioregistry.Resource` the reduction reads."""

    name: str
    pattern: str | None = None
    uri_format: str | None = None
    synonyms: set[str] = field(default_factory=set)
    deprecated: bool = False

    def is_deprecated(self) -> bool:
        return self.deprecated

    def get_name(self) -> str:
        return self.name

    def get_pattern(self) -> str | None:
        return self.pattern

    def get_synonyms(self) -> set[str]:
        return self.synonyms

    def get_uri_format(self) -> str | None:
        return self.uri_format


def test_reduce_keeps_four_fields_of_each_live_resource(tool):
    resources = {
        "b": Resource("B", r"^\d+$", "https://b/$1", {"z", "Y", "a"}),
        "a": Resource("A"),
        "gone": Resource("Gone", deprecated=True),
    }
    assert tool.reduce("1.2.3", resources) == {
        "source": "bioregistry",
        "version": "1.2.3",
        "prefixes": {
            "a": {"name": "A", "pattern": None, "synonyms": [], "uri_format": None},
            "b": {"name": "B", "pattern": r"^\d+$", "synonyms": ["Y", "a", "z"], "uri_format": "https://b/$1"},
        },
    }


def test_an_installed_release_other_than_the_one_named_is_refused(tool, monkeypatch, tmp_path):
    monkeypatch.setattr(importlib.metadata, "version", lambda name: "0.16.1")
    monkeypatch.setattr(tool, "REGISTRY", tmp_path / "registry")
    with pytest.raises(SystemExit, match=r"bioregistry 0\.16\.1 is installed, expected 0\.16\.2"):
        tool.main(["0.16.2"])
    assert not (tmp_path / "registry").exists()
