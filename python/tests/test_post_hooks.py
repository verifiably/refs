from __future__ import annotations

import json
import shutil

import pytest

from tests._front_door import REPO, FrontDoor


def test_setup_builds_typescript_package() -> None:
    text = (REPO / "justfile").read_text(encoding="utf-8")
    ts_setup = next(line for line in text.splitlines() if line.startswith("ts_setup_cmd :="))
    assert "npm ci" in ts_setup
    assert "npm run build" in ts_setup
    pkg = json.loads((REPO / "ts" / "package.json").read_text(encoding="utf-8"))
    build_script = pkg["scripts"]["build"]
    assert "dist" in build_script
    assert "tsc -p tsconfig.build.json" in build_script


def _prepare_post_hooks(front_door: FrontDoor, *, with_tsc: bool) -> None:
    for hook in ("post-merge", "post-checkout"):
        dst = front_door.repo / ".githooks" / hook
        shutil.copy2(REPO / ".githooks" / hook, dst)
        dst.chmod(0o755)
    front_door.install_justfile(
        extra_replacements={"registry_sync_cmd": '"python3 marker.py registry-sync"'}
    )
    (front_door.repo / "ts").mkdir(exist_ok=True)
    npm_stub = front_door.bin_dir / "npm"
    npm_stub.write_text(
        "#!/bin/sh\n"
        'python3 -c \'import json, os, pathlib, sys; '
        'root = pathlib.Path(os.environ["MARKER_ROOT"]); '
        'handle = (root / "markers.jsonl").open("a", encoding="utf-8"); '
        'handle.write(json.dumps(["npm", pathlib.Path.cwd().name, *sys.argv[1:]]) + "\\n"); '
        "handle.close()' \"$@\"\n",
        encoding="utf-8",
    )
    npm_stub.chmod(0o755)
    if with_tsc:
        tsc = front_door.repo / "ts" / "node_modules" / ".bin" / "tsc"
        tsc.parent.mkdir(parents=True, exist_ok=True)
        tsc.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        tsc.chmod(0o755)


@pytest.mark.parametrize("with_tsc", [False, True])
def test_post_merge_refreshes_registry_and_dist_when_installed(
    front_door: FrontDoor, with_tsc: bool
) -> None:
    _prepare_post_hooks(front_door, with_tsc=with_tsc)
    res = front_door.run(
        [str(front_door.repo / ".githooks" / "post-merge")],
        extra_env={"MARKER_ROOT": str(front_door.repo)},
    )
    assert res.returncode == 0, res.stderr
    expected = [["registry-sync"]]
    if with_tsc:
        expected.append(["npm", "ts", "run", "--silent", "build"])
    assert front_door.markers() == expected


def test_post_merge_stops_when_registry_sync_fails(front_door: FrontDoor) -> None:
    _prepare_post_hooks(front_door, with_tsc=True)
    res = front_door.run(
        [str(front_door.repo / ".githooks" / "post-merge")],
        extra_env={"MARKER_ROOT": str(front_door.repo), "FAIL_TARGET": "registry-sync"},
    )
    assert res.returncode != 0
    assert front_door.markers() == [["registry-sync"]]


@pytest.mark.parametrize(
    ("flag", "with_tsc", "expected"),
    [
        ("0", True, []),
        ("1", False, [["registry-sync"]]),
        ("1", True, [["registry-sync"], ["npm", "ts", "run", "--silent", "build"]]),
    ],
)
def test_post_checkout_refreshes_only_on_branch_checkout(
    front_door: FrontDoor, flag: str, with_tsc: bool, expected: list[list[str]]
) -> None:
    _prepare_post_hooks(front_door, with_tsc=with_tsc)
    res = front_door.run(
        [str(front_door.repo / ".githooks" / "post-checkout"), "0" * 40, "1" * 40, flag],
        extra_env={"MARKER_ROOT": str(front_door.repo)},
    )
    assert res.returncode == 0, res.stderr
    assert front_door.markers() == expected
