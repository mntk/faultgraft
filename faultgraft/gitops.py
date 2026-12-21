# SPDX-License-Identifier: Apache-2.0
"""Bounded Git and Python subprocesses for the built-in synthetic repositories."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys


class ExperimentError(RuntimeError):
    """The experiment could not produce trustworthy evidence."""


class Runner:
    """Worktree separation only; this is NOT an untrusted-code sandbox."""

    def __init__(self, hooks: Path) -> None:
        hooks.mkdir(parents=True, exist_ok=True)
        self.hooks = hooks.resolve()
        self.env = {
            k: v for k, v in os.environ.items()
            if not k.startswith(("GIT_", "PYTHON", "FAULTGRAFT_"))
        }
        self.env.update(
            GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
            GIT_TERMINAL_PROMPT="0", GIT_MERGE_AUTOEDIT="no",
            GIT_AUTHOR_DATE="2020-01-01T00:00:00+00:00",
            GIT_COMMITTER_DATE="2020-01-01T00:00:00+00:00",
        )

    def run(self, cwd: Path, *args: str, input_text: str | None = None) -> str:
        try:
            proc = subprocess.run(
                args, cwd=cwd, env=self.env,
                input=input_text.encode("utf-8") if input_text is not None else None,
                capture_output=True, timeout=30, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ExperimentError(f"{Path(args[0]).name} could not complete") from exc
        if proc.returncode:
            # Do not publish host paths or unchecked subprocess output.
            raise ExperimentError(
                f"{Path(args[0]).name} exited with code {proc.returncode}"
            )
        return proc.stdout.decode("utf-8", errors="replace").replace("\r\n", "\n")

    def git(self, cwd: Path, *args: str, input_text: str | None = None) -> str:
        return self.run(
            cwd, "git",
            "-c", "user.name=FaultGraft Fixture",
            "-c", "user.email=fixture@example.invalid",
            "-c", f"core.hooksPath={self.hooks.as_posix()}",
            "-c", "core.autocrlf=false",
            "-c", "commit.gpgsign=false",
            "-c", "core.fsmonitor=false",
            *args, input_text=input_text,
        )

    def python(self, cwd: Path, program: str) -> str:
        return self.run(cwd, sys.executable, "-I", "-B", "-c", program).strip()

    def commit(self, cwd: Path, message: str, *files: str) -> str:
        self.git(cwd, "add", "--", *files)
        self.git(cwd, "commit", "-qm", message)
        return self.git(cwd, "rev-parse", "HEAD").strip()
