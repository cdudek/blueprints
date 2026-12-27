#!/usr/bin/env python3
"""Exercise the installed auditor's configuration guards in disposable repositories."""

from __future__ import annotations

import argparse
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


def run(root: Path, argv: list[str], payload: object = None) -> subprocess.CompletedProcess[str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("GIT_", "CI_LOCAL_", "HARNESS_AUDIT_"))
    }
    env["CLAUDE_PROJECT_DIR"] = str(root)
    return subprocess.run(
        argv,
        cwd=root,
        env=env,
        text=True,
        capture_output=True,
        input=json.dumps(payload) if payload is not None else None,
        check=False,
    )


def git(root: Path, *args: str) -> str:
    result = run(
        root,
        ["git", "-c", "user.name=Guard Fixture", "-c", "user.email=fixture@example.invalid", *args],
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def write(root: Path, name: str, data: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data)
    return path


def source_text(root: Path, name: str) -> str:
    path = root / name
    assert not path.is_symlink() and path.resolve().is_relative_to(root.resolve()), (
        "Linked guard source refused"
    )
    assert not any(
        part.startswith(".env") or part in {"secrets", ".secrets"}
        for part in path.resolve().relative_to(root.resolve()).parts
    ), "Credential source refused"
    return path.read_text()


def load_auditor(path: Path) -> Any:
    loader = importlib.machinery.SourceFileLoader("fixture_harness_audit", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


def config_cases(source: Path) -> list[str]:
    module = load_auditor(source / "scripts/harness-audit")
    with tempfile.TemporaryDirectory(prefix="audit-config-") as directory:
        root = Path(directory)
        for name in ("harness-audit", "legacy-guards-test.py"):
            write(root, "scripts/" + name, source_text(source, "scripts/" + name))
        gate = "#!/bin/bash\nCHECK_NAMES=(fixture)\nCHECK_COMMANDS=('true')\n# END REPO CONFIG\n"
        write(root, "scripts/ci-local", gate)
        write(root, "fixture.json", "{}\n")
        config = {
            "version": 1,
            "owner": "example-owner",
            "default_branch": "main",
            "legacy": [],
            "checks": [
                {
                    "id": "fixture",
                    "owner": "example-owner",
                    "kind": "execution",
                    "tools": [[sys.executable, "--version"]],
                    "configs": ["fixture.json"],
                    "rules": ["fixture execution"],
                    "reason": "Controlled test fixture",
                }
            ],
        }
        write(root, ".harness-audit.json", json.dumps(config))
        files = {
            "scripts/" + name: hashlib.sha256((root / "scripts" / name).read_bytes()).hexdigest()
            for name in ("harness-audit", "legacy-guards-test.py")
        }
        write(
            root,
            ".harness-audit.lock",
            json.dumps(
                {
                    "version": 1,
                    "repository": module.SOURCE_REPOSITORY,
                    "source": module.SOURCE_DIRECTORY,
                    "pin": "0" * 40,
                    "files": files,
                }
            ),
        )
        git(root, "init", "-q", "-b", "main")
        git(root, "add", ".")
        assert module.configuration(root)[2] == [], "Valid configuration was refused"
        write(
            root,
            "scripts/ci-local",
            gate.replace("(fixture)", "(fixture omitted)").replace("('true')", "('true' 'true')"),
        )
        assert any(gap.check == "omitted" for gap in module.configuration(root)[2])
        write(root, "scripts/ci-local", gate)
        with (root / "scripts/harness-audit").open("a") as destination:
            destination.write("\n# drift\n")
        assert any(gap.check == "scripts/harness-audit" for gap in module.configuration(root)[2])
    return ["config/allowed", "config/missing-check", "config/stale-lock"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=("all", "config"), default="all")
    parser.parse_args()
    passed = config_cases(Path.cwd())
    for name in passed:
        print("PASS " + name)
    print(f"PASS legacy guards: {len(passed)} real refusal/allowed fixtures")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (AssertionError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(f"FAIL legacy guard fixture: {error}", file=sys.stderr)
        sys.exit(1)
