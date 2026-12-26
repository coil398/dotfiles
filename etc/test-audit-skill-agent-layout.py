#!/usr/bin/env python3
"""Focused tests for the live Cursor agents directory audit."""

from __future__ import annotations

import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path


MODULE_PATH = Path(__file__).with_name("audit-skill-agent-layout.py")
SPEC = importlib.util.spec_from_file_location("audit_skill_agent_layout", MODULE_PATH)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError(f"cannot load {MODULE_PATH}")
AUDIT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(AUDIT)


def make_directory_link(link: Path, target: Path) -> None:
    if os.name != "nt":
        link.symlink_to(target, target_is_directory=True)
        return

    def quote_ps(value: Path) -> str:
        return str(value).replace("'", "''")

    command = (
        f"New-Item -ItemType Junction -Path '{quote_ps(link)}' "
        f"-Target '{quote_ps(target)}' | Out-Null"
    )
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
        check=True,
        capture_output=True,
        text=True,
    )


class CursorHomeAuditTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="audit-cursor-home-")
        root = Path(self.temp.name)
        self.dotfiles = root / "dotfiles"
        self.home = root / "home"
        (self.dotfiles / ".cursor" / "agents").mkdir(parents=True)
        (self.home / ".cursor").mkdir(parents=True)

    def tearDown(self) -> None:
        self.temp.cleanup()

    @property
    def source_agents(self) -> Path:
        return self.dotfiles / ".cursor" / "agents"

    @property
    def home_agents(self) -> Path:
        return self.home / ".cursor" / "agents"

    def run_audit(self) -> tuple[int, str]:
        output = io.StringIO()
        with redirect_stdout(output):
            result = AUDIT.audit_live_cursor_home(self.dotfiles, self.home)
        return result, output.getvalue()

    def test_canonical_directory_link_passes(self) -> None:
        make_directory_link(self.home_agents, self.source_agents)

        result, output = self.run_audit()

        self.assertEqual(result, 0, output)
        self.assertIn("cursor-home", output)
        self.assertIn("-> dotfiles", output)
        if os.name == "nt":
            self.assertFalse(self.home_agents.is_symlink())

    def test_real_directory_fails(self) -> None:
        self.home_agents.mkdir()

        result, output = self.run_audit()

        self.assertGreater(result, 0, output)
        self.assertIn("real directory", output)

    def test_wrong_target_link_fails(self) -> None:
        wrong_target = self.home / "wrong-target"
        wrong_target.mkdir()
        make_directory_link(self.home_agents, wrong_target)

        result, output = self.run_audit()

        self.assertGreater(result, 0, output)
        self.assertIn("want", output)

    def test_broken_target_fails(self) -> None:
        broken_target = self.home / "broken-target"
        broken_target.mkdir()
        make_directory_link(self.home_agents, broken_target)
        shutil.rmtree(broken_target)

        result, output = self.run_audit()

        self.assertGreater(result, 0, output)
        self.assertIn("want", output)

    def test_legacy_cursor_prefix_skill_fails(self) -> None:
        make_directory_link(self.home_agents, self.source_agents)
        (self.home / ".cursor" / "skills" / "cursor-old").mkdir(parents=True)

        result, output = self.run_audit()

        self.assertEqual(result, 1, output)
        self.assertIn("legacy cursor-* directory", output)
        self.assertIn("cursor-old", output)

    def test_stale_shared_skill_without_overlay_fails(self) -> None:
        make_directory_link(self.home_agents, self.source_agents)
        (self.dotfiles / ".agents" / "skills" / "shared-only").mkdir(parents=True)
        (self.home / ".cursor" / "skills" / "shared-only").mkdir(parents=True)

        result, output = self.run_audit()

        self.assertEqual(result, 1, output)
        self.assertIn("stale shared skill materialize", output)
        self.assertIn("shared-only", output)

    def test_shared_skill_with_matching_overlay_passes(self) -> None:
        make_directory_link(self.home_agents, self.source_agents)
        (self.dotfiles / ".agents" / "skills" / "with-overlay").mkdir(parents=True)
        src_md = self.dotfiles / ".cursor" / "skills" / "with-overlay" / "SKILL.md"
        home_md = self.home / ".cursor" / "skills" / "with-overlay" / "SKILL.md"
        src_md.parent.mkdir(parents=True)
        home_md.parent.mkdir(parents=True)
        src_md.write_text("---\nname: with-overlay\n---\nbody\n", encoding="utf-8")
        home_md.write_text("---\nname: with-overlay\n---\nbody\n", encoding="utf-8")

        result, output = self.run_audit()

        self.assertEqual(result, 0, output)
        self.assertNotIn("FAIL", output)

    def test_private_and_personal_skills_do_not_fail(self) -> None:
        make_directory_link(self.home_agents, self.source_agents)
        (self.dotfiles / ".agents" / "skills" / "private-shadow").mkdir(parents=True)
        (self.home / ".cursor" / "skills" / "private-shadow").mkdir(parents=True)
        (self.home / ".cursor" / "skills" / "private-custom").mkdir(parents=True)
        (self.home / ".cursor" / "skills" / "my-personal-skill").mkdir(parents=True)

        result, output = self.run_audit()

        self.assertEqual(result, 0, output)
        self.assertNotIn("FAIL", output)


class AgentLayoutAuditTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="audit-agent-layout-")
        root = Path(self.temp.name)
        self.claude = root / ".claude" / "agents"
        self.cursor = root / ".cursor" / "agents"
        self.claude.mkdir(parents=True)
        self.cursor.mkdir(parents=True)

    def tearDown(self) -> None:
        self.temp.cleanup()

    @staticmethod
    def write_agent(
        path: Path,
        model: str | None = None,
        name: str | None = None,
        readonly: bool = False,
    ) -> None:
        lines = ["---", f"name: {name or path.stem}", "description: fixture agent"]
        if model is not None:
            lines.append(f"model: {model}")
        if readonly:
            lines.append("readonly: true")
        lines.extend(["---", "", "fixture body"])
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def run_audit(self) -> tuple[int, str]:
        output = io.StringIO()
        with redirect_stdout(output):
            result = AUDIT.audit_agents(self.claude.parent.parent, "fixture")
        return result, output.getvalue()

    def test_claude_only_agent_is_runtime_specific_info(self) -> None:
        self.write_agent(self.claude / "example.md")

        result, output = self.run_audit()

        self.assertEqual(result, 0, output)
        self.assertIn("cursor omits Claude-only example.md", output)
        self.assertNotIn("FAIL", output)

    def test_cursor_inherit_does_not_require_role(self) -> None:
        self.write_agent(self.claude / "example.md")
        self.write_agent(self.cursor / "example.md", model="inherit")

        result, output = self.run_audit()

        self.assertEqual(result, 0, output)
        self.assertIn("cursor model=inherit", output)
        self.assertNotIn("requires role", output)

    def test_cursor_only_readonly_explorer_passes(self) -> None:
        self.claude.rmdir()
        self.write_agent(self.cursor / "explorer.md", model="composer-2.5[]", readonly=True)

        result, output = self.run_audit()

        self.assertEqual(result, 0, output)
        self.assertIn("explorer cursor model=composer-2.5[]", output)
        self.assertNotIn("FAIL", output)

    def test_cursor_only_contract_failures(self) -> None:
        self.claude.rmdir()
        cases = {
            "name": ({"model": "inherit", "name": "other"}, "!= filename"),
            "missing-model": ({}, "model missing"),
            "role-as-model": ({"model": "coding"}, "is a job class"),
        }
        for label, (kwargs, needle) in cases.items():
            with self.subTest(label):
                path = self.cursor / "example.md"
                self.write_agent(path, **kwargs)
                result, output = self.run_audit()
                self.assertGreater(result, 0, output)
                self.assertIn(needle, output)
                path.unlink()

    def test_explorer_requires_readonly(self) -> None:
        self.write_agent(self.cursor / "explorer.md", model="composer-2.5[]")

        result, output = self.run_audit()

        self.assertGreater(result, 0, output)
        self.assertIn("must set readonly: true", output)

    def test_main_audits_cursor_agents_of_cwd_repo(self) -> None:
        self.write_agent(self.cursor / "explorer.md", model="coding", readonly=True)

        proc = subprocess.run(
            [sys.executable, str(MODULE_PATH), "--cwd", str(self.cursor.parent.parent), "--skip-dotfiles"],
            check=False,
            capture_output=True,
            text=True,
            env={**os.environ, "HOME": self.temp.name, "DOTFILES_ROOT": ""},
        )

        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("FAIL\tcwd\tagents\texplorer cursor model=coding is a job class", proc.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
