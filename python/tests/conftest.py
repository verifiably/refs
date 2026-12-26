from __future__ import annotations

from pathlib import Path

import pytest

from tests._front_door import FrontDoor


@pytest.fixture
def front_door(tmp_path: Path) -> FrontDoor:
    return FrontDoor(tmp_path)
