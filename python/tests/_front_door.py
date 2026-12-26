from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import re
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def load_tt_module(tt_path: Path):
    loader = importlib.machinery.SourceFileLoader("refs_tt", str(tt_path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


MARKER_SCRIPT = """\
import json
import os
from pathlib import Path
import sys

args = sys.argv[1:]
root = Path.cwd()
with (root / "markers.jsonl").open("a", encoding="utf-8") as handle:
    handle.write(json.dumps(args) + "\\n")

stdin_data = sys.stdin.read()
if stdin_data:
    (root / "stdin.txt").write_text(stdin_data, encoding="utf-8")

allowed_git = {
    "GIT_CONFIG_GLOBAL",
    "GIT_CONFIG_NOSYSTEM",
    "GIT_AUTHOR_NAME",
    "GIT_AUTHOR_EMAIL",
    "GIT_COMMITTER_NAME",
    "GIT_COMMITTER_EMAIL",
}
leaked = sorted(k for k in os.environ if k.startswith("GIT_") and k not in allowed_git)
(root / "child_git_env.json").write_text(json.dumps(leaked), encoding="utf-8")

kind = args[0] if args else ""
if os.environ.get("FAIL_TARGET") == kind:
    sys.stderr.write(f"{kind} failed\\n")
    sys.exit(7)

junit_xml = (
    '<testsuite tests="1" skipped="0" failures="0" errors="0">'
    '<testcase classname="tests.test_sample" name="test_ok" time="0.01"/>'
    "</testsuite>\\n"
)

if kind in {"fast", "suite"}:
    junit_dir = os.environ.get("TT_JUNIT_DIR")
    if not junit_dir:
        sys.stderr.write("run through tt\\n")
        sys.exit(2)
    (Path(junit_dir) / "pytest.xml").write_text(junit_xml, encoding="utf-8")
    print("1 passed in 0.01s")
elif kind == "ci-pytest":
    ev_dir = os.environ.get("REFS_CI_EVIDENCE_DIR")
    if not ev_dir:
        sys.stderr.write("missing REFS_CI_EVIDENCE_DIR\\n")
        sys.exit(2)
    Path(ev_dir).mkdir(parents=True, exist_ok=True)
    (Path(ev_dir) / "pytest.xml").write_text(junit_xml, encoding="utf-8")
    print("1 passed in 0.01s")
elif kind == "ci-vitest":
    ev_dir = os.environ.get("REFS_CI_EVIDENCE_DIR")
    if not ev_dir:
        sys.stderr.write("missing REFS_CI_EVIDENCE_DIR\\n")
        sys.exit(2)
    Path(ev_dir).mkdir(parents=True, exist_ok=True)
    (Path(ev_dir) / "vitest.xml").write_text(junit_xml, encoding="utf-8")
    print("Tests  1 passed (1)")
elif kind in {"one-py", "one-ts"}:
    print("1 passed in 0.01s")
"""


class FrontDoor:
    def __init__(self, base: Path) -> None:
        self.base = base
        self.repo = base / "repo"
        self.bin_dir = base / "bin"
        self.home = base / "home"
        self.config = base / "config"
        self.data = base / "data"
        self.cache = base / "cache"
        self.state = base / "state"
        self.tmp = base / "tmp"
        for directory in (
            self.repo,
            self.bin_dir,
            self.home,
            self.config,
            self.data,
            self.cache,
            self.state,
            self.tmp,
        ):
            directory.mkdir(parents=True, exist_ok=True)

        ssh_stub = self.bin_dir / "ssh"
        ssh_stub.write_text(
            '#!/bin/sh\nprintf "serveraliveinterval %s\\n" "${SSH_INTERVAL:-60}"\n',
            encoding="utf-8",
        )
        ssh_stub.chmod(0o755)

        just_bin = shutil.which("just")
        assert just_bin is not None, "just binary is required on PATH"
        just_dir = str(Path(just_bin).resolve().parent)

        self.tt_log = self.data / "ops" / "runs.jsonl"
        self.env: dict[str, str] = {
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.config),
            "XDG_DATA_HOME": str(self.data),
            "XDG_CACHE_HOME": str(self.cache),
            "XDG_STATE_HOME": str(self.state),
            "TMPDIR": str(self.tmp),
            "PATH": f"{self.bin_dir}:{just_dir}:/usr/bin:/bin",
            "TT_LOG": str(self.tt_log),
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Test User",
            "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Test User",
            "GIT_COMMITTER_EMAIL": "test@example.invalid",
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "GH_TOKEN": "fake-gh-token-for-test",
            "GITHUB_TOKEN": "fake-github-token-for-test",
        }

        subprocess.run(
            ["git", "init", "-q", "-b", "main", str(self.repo)],
            env=self.env,
            check=True,
        )
        self.assert_git_isolated()

        (self.repo / "tools").mkdir(parents=True, exist_ok=True)
        (self.repo / ".githooks").mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / "tools" / "tt", self.repo / "tools" / "tt")
        shutil.copy2(
            REPO / ".githooks" / "pre-commit",
            self.repo / ".githooks" / "pre-commit",
        )
        shutil.copy2(
            REPO / ".githooks" / "pre-push",
            self.repo / ".githooks" / "pre-push",
        )
        (self.repo / ".githooks" / "pre-commit").chmod(0o755)
        (self.repo / ".githooks" / "pre-push").chmod(0o755)

        (self.repo / "marker.py").write_text(MARKER_SCRIPT, encoding="utf-8")
        self.install_justfile()
        subprocess.run(
            ["git", "-C", str(self.repo), "add", "."],
            env=self.env,
            check=True,
        )
        subprocess.run(
            ["git", "-C", str(self.repo), "commit", "-q", "-m", "init"],
            env=self.env,
            check=True,
        )

    def assert_git_isolated(self) -> None:
        repo_root = self.repo.resolve()
        top = subprocess.run(
            ["git", "-C", str(self.repo), "rev-parse", "--show-toplevel"],
            env=self.env,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        git_dir = Path(
            subprocess.run(
                ["git", "-C", str(self.repo), "rev-parse", "--absolute-git-dir"],
                env=self.env,
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
        ).resolve()
        git_index = Path(
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(self.repo),
                    "rev-parse",
                    "--path-format=absolute",
                    "--git-path",
                    "index",
                ],
                env=self.env,
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
        ).resolve()
        assert Path(top).resolve() == repo_root
        assert git_dir.is_relative_to(repo_root)
        assert git_index.is_relative_to(repo_root)

    def install_justfile(
        self,
        ci_suite_refs: str | None = None,
        *,
        extra_replacements: Mapping[str, str] | None = None,
    ) -> None:
        text = (REPO / "justfile").read_text(encoding="utf-8")
        replacements = {
            "fast_cmd": '"python3 marker.py fast"',
            "test_cmd": '"python3 marker.py suite"',
            "one_cmd": (
                '"if [ \\"$1\\" = ts ]; then shift; python3 marker.py one-ts \\"$@\\"; '
                'else python3 marker.py one-py \\"$@\\"; fi"'
            ),
            "check_hygiene_cmd": '"python3 marker.py hygiene"',
            "check_code_cmd": '"python3 marker.py code"',
            "docs_check_cmd": '"python3 marker.py docs-hygiene"',
            "ci_hygiene_cmd": '"python3 marker.py ci-hygiene"',
            "ci_py_test_cmd": '"python3 marker.py ci-pytest"',
            "ci_ts_test_cmd": '"python3 marker.py ci-vitest"',
            "py_check_cmd": '"python3 marker.py py-check"',
            "ts_check_cmd": '"python3 marker.py ts-check"',
        }
        if ci_suite_refs is not None:
            replacements["ci_suite_refs"] = json.dumps(ci_suite_refs)
        if extra_replacements is not None:
            replacements.update(extra_replacements)
        for name, value in replacements.items():
            text = re.sub(
                rf"(?m)^{re.escape(name)}\s*:=\s*.*$",
                lambda _m, n=name, v=value: f"{n} := {v}",
                text,
            )
        (self.repo / "justfile").write_text(text, encoding="utf-8")

    def write_policy(
        self,
        *,
        automatic_broad: object = False,
        broad_targets: list[str] | None = None,
    ) -> None:
        if broad_targets is None:
            broad_targets = [
                "test",
                "test-fast",
                "ci-python",
                "ci-typescript",
            ]
        raw_bool = (
            "false"
            if automatic_broad is False
            else "true"
            if automatic_broad is True
            else json.dumps(automatic_broad)
        )
        content = (
            f"automatic_broad = {raw_bool}\n"
            f"broad_targets = {json.dumps(broad_targets)}\n"
        )
        (self.repo / ".tt.toml").write_text(content, encoding="utf-8")

    def clear_logs(self) -> None:
        for path in (
            self.repo / "markers.jsonl",
            self.repo / "stdin.txt",
            self.repo / "child_git_env.json",
            self.tt_log,
        ):
            path.unlink(missing_ok=True)

    def run(
        self,
        cmd: list[str],
        *,
        extra_env: dict[str, str] | None = None,
        stdin: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        self.assert_git_isolated()
        env = dict(self.env)
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            cmd,
            cwd=self.repo,
            env=env,
            input=stdin,
            capture_output=True,
            text=True,
            check=False,
        )

    def markers(self) -> list[list[str]]:
        path = self.repo / "markers.jsonl"
        if not path.is_file():
            return []
        return [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def records(self) -> list[dict[str, object]]:
        if not self.tt_log.is_file():
            return []
        return [
            json.loads(line)
            for line in self.tt_log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
