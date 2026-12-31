"""Tests for developer tools, PathGuard, CommandGuard, ApprovalPolicy, RepoMap, and Undo."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from codingagent.tools.filesystem import (
    EditFileTool,
    ListFilesTool,
    ReadFileTool,
    SearchCodeTool,
    WriteFileTool,
)
from codingagent.tools.repo_map import RepoMapTool
from codingagent.tools.safety import (
    ApprovalPolicy,
    CommandGuard,
    PathGuard,
    SecurityViolationError,
)
from codingagent.tools.shell import RunCommandTool
from codingagent.tools.undo import FileSnapshotJournal
from codingagent.types import ApprovalMode, ToolRiskLevel


class TestToolsAndSafety(unittest.TestCase):
    def test_path_guard_blocks_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            guard = PathGuard(Path(tmp))
            safe = guard.resolve_safe_path("src/app.py")
            self.assertTrue(str(safe).startswith(str(Path(tmp).resolve())))

            with self.assertRaises(SecurityViolationError):
                guard.resolve_safe_path("../outside_secret.txt")

    def test_command_guard_blocks_and_flags(self) -> None:
        self.assertIsNotNone(CommandGuard.check_blocked("rm -rf /"))
        self.assertIsNotNone(CommandGuard.check_blocked("mkfs.ext4 /dev/sda1"))
        self.assertIsNone(CommandGuard.check_blocked("pytest -q"))

        self.assertIsNotNone(CommandGuard.detect_high_risk("git push --force origin main"))
        self.assertIsNotNone(CommandGuard.detect_high_risk("sudo apt install foo"))
        self.assertIsNone(CommandGuard.detect_high_risk("python3 -m unittest"))

    def test_approval_policy_modes(self) -> None:
        ro = ApprovalPolicy(mode=ApprovalMode.READONLY)
        self.assertTrue(ro.authorize("read_file", ToolRiskLevel.READ, "read")[0])
        self.assertFalse(ro.authorize("edit_file", ToolRiskLevel.WRITE, "edit")[0])

        yolo = ApprovalPolicy(mode=ApprovalMode.YOLO)
        self.assertTrue(yolo.authorize("run_command", ToolRiskLevel.EXECUTE, "echo hi")[0])

        safe_deny = ApprovalPolicy(mode=ApprovalMode.SAFE, confirm_callback=lambda *_: False)
        self.assertFalse(safe_deny.authorize("write_file", ToolRiskLevel.WRITE, "write")[0])

        safe_allow = ApprovalPolicy(mode=ApprovalMode.SAFE, confirm_callback=lambda *_: True)
        self.assertTrue(safe_allow.authorize("write_file", ToolRiskLevel.WRITE, "write")[0])

    def test_filesystem_tools_and_undo_journal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            guard = PathGuard(ws)
            journal = FileSnapshotJournal()

            writer = WriteFileTool(guard, journal)
            editor = EditFileTool(guard, journal)
            reader = ReadFileTool(guard)
            searcher = SearchCodeTool(guard)
            lister = ListFilesTool(guard)
            mapper = RepoMapTool(guard)

            # 1. Create file
            out = writer.execute(
                path="pkg/calc.py",
                content="class Calculator:\n    def add(self, a, b):\n        return a - b\n",
            )
            self.assertIn("Created pkg/calc.py", out)
            self.assertTrue((ws / "pkg" / "calc.py").is_file())

            # 2. RepoMap AST extraction
            repo_map = mapper.execute()
            self.assertIn("class Calculator", repo_map)
            self.assertIn("def add(a, b)", repo_map)

            # 3. Search & list
            search_res = searcher.execute(query="return a - b", file_glob="*.py")
            self.assertIn("pkg/calc.py:3", search_res)
            tree = lister.execute(max_depth=3)
            self.assertIn("calc.py", tree)

            # 4. Edit file
            edit_out = editor.execute(
                path="pkg/calc.py",
                old_text="return a - b",
                new_text="return a + b",
            )
            self.assertIn("+        return a + b", edit_out)

            read_out = reader.execute(path="pkg/calc.py")
            self.assertIn("return a + b", read_out)

            # 5. Undo edit -> reverts content
            rec1 = journal.undo_last()
            self.assertIsNotNone(rec1)
            self.assertIn("return a - b", (ws / "pkg" / "calc.py").read_text(encoding="utf-8"))

            # 6. Undo creation -> deletes newly created file
            rec2 = journal.undo_last()
            self.assertIsNotNone(rec2)
            self.assertFalse((ws / "pkg" / "calc.py").exists())

    def test_run_command_tool(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runner = RunCommandTool(Path(tmp), default_timeout=15)
            res = runner.execute(command="python3 -c \"print('hello_codingagent')\"")
            self.assertIn("Exit code: 0", res)
            self.assertIn("hello_codingagent", res)

            with self.assertRaises(SecurityViolationError):
                runner.execute(command="rm -rf /")


if __name__ == "__main__":
    unittest.main()
