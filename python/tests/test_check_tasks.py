from __future__ import annotations

import subprocess

import pytest

from tests._front_door import REPO, FrontDoor


def run_check_tasks(
    front_door: FrontDoor, *, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    # PATH is the fixture's bin directory alone: the script needs only shell builtins, and a
    # host directory could hold the real tasks CLI.
    return front_door.run(
        ["/bin/sh", str(REPO / "scripts" / "check-tasks")],
        extra_env={"PATH": str(front_door.bin_dir), **(extra_env or {})},
    )


def test_hygiene_runs_the_tasks_check_through_its_script() -> None:
    text = (REPO / "justfile").read_text(encoding="utf-8")
    hygiene = next(line for line in text.splitlines() if line.startswith("check_hygiene_cmd :="))
    assert hygiene.endswith('" && sh scripts/check-tasks"')


@pytest.mark.parametrize("status", [0, 7])
def test_check_tasks_runs_the_installed_cli_and_keeps_its_status(front_door: FrontDoor, status: int) -> None:
    stub = front_door.bin_dir / "tasks"
    stub.write_text(f'#!/bin/sh\necho "stub $*"\nexit {status}\n', encoding="utf-8")
    stub.chmod(0o755)
    result = run_check_tasks(front_door)
    assert result.returncode == status
    assert result.stdout == "stub check\n"
    assert result.stderr == ""


def test_check_tasks_skips_with_a_notice_on_an_outside_clone(front_door: FrontDoor) -> None:
    result = run_check_tasks(front_door)
    assert result.returncode == 0, result.stderr
    assert "skipping tasks check" in result.stderr


def test_check_tasks_skips_when_home_and_xdg_are_unset(front_door: FrontDoor) -> None:
    result = front_door.run(
        ["/usr/bin/env", "-u", "HOME", "-u", "XDG_CONFIG_HOME", "/bin/sh", str(REPO / "scripts" / "check-tasks")],
        extra_env={"PATH": str(front_door.bin_dir)},
    )
    assert result.returncode == 0, result.stderr
    assert "skipping tasks check" in result.stderr


def test_check_tasks_counts_a_dangling_configuration_link_as_present(front_door: FrontDoor) -> None:
    path = front_door.config / "tasks" / "projects.toml"
    path.parent.mkdir(parents=True)
    path.symlink_to(front_door.tmp / "missing.toml")
    result = run_check_tasks(front_door)
    assert result.returncode == 1
    assert "tasks is not on PATH" in result.stderr


@pytest.mark.parametrize("marker", ["repo", "xdg", "home"])
def test_check_tasks_fails_when_tasks_is_configured_but_missing(front_door: FrontDoor, marker: str) -> None:
    extra_env: dict[str, str] = {}
    if marker == "repo":
        path = front_door.repo / "tasks" / ".config.toml"
    elif marker == "xdg":
        path = front_door.config / "tasks" / "projects.toml"
    else:
        path = front_door.home / ".config" / "tasks" / "projects.toml"
        extra_env["XDG_CONFIG_HOME"] = ""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('prefix = "fixture"\n', encoding="utf-8")
    result = run_check_tasks(front_door, extra_env=extra_env)
    assert result.returncode == 1
    assert "tasks is not on PATH" in result.stderr
