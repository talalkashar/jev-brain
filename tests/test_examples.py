"""Keep the published sample inputs in sync with the actual CLI and mock."""

import json
import re
import shlex
import subprocess
import sys
import tempfile
import tomllib
import unittest
import venv
from pathlib import Path

from test_cli import ROOT, _run
from jev_brain.engine import MockEngine


class ExampleTests(unittest.TestCase):
    def test_first_readme_command_previews_notes_without_installing(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        snippet = re.search(r"```sh\n(.*?)\n```", readme, re.DOTALL)
        self.assertIsNotNone(snippet)
        argv = shlex.split(snippet[1].replace("\\\n", " "))
        self.assertEqual(argv[:4], ["uvx", "--from", "git+https://github.com/talalkashar/jev-brain", "jev-brain"])
        self.assertEqual(argv[4:7], ["use", "--target", "Notes"])
        result = _run(argv[4:])
        self.assertEqual(result.returncode, 0, result.stderr)
        body = json.loads(result.stdout)
        self.assertEqual(body["mode"], "dry-run")
        self.assertIs(body["started"], False)
        before_install = readme[snippet.end():readme.index("git clone")]
        for key in ("mode", "started"):
            self.assertIn(json.dumps(key) + ": " + json.dumps(body[key]), before_install)

    @unittest.skipUnless(sys.platform == "win32", "requires Windows PowerShell")
    def test_windows_client_config_examples(self):
        guide = (ROOT / "docs" / "clients.md").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory(prefix="client setup ") as directory:
            checkout = Path(directory).resolve()
            venv.EnvBuilder().create(checkout / ".venv")
            exe = str(checkout / ".venv" / "Scripts" / "jev-brain-mcp.exe")
            examples = [
                ("Claude Code and Cursor", json.loads, {"mcpServers": {
                    "jev-brain": {"type": "stdio", "command": exe, "args": []},
                }}),
                ("Codex", tomllib.loads, {"mcp_servers": {
                    "jev-brain": {"command": exe, "args": []},
                }}),
            ]
            for heading, parse, expected in examples:
                with self.subTest(client=heading):
                    section = guide.split(f"### {heading}\n", 1)[1].split("\n### ", 1)[0]
                    snippet = re.search(r"```powershell\n(.*?)\n```", section, re.DOTALL)
                    self.assertIsNotNone(snippet, "missing Windows PowerShell example")
                    script = checkout / "example.ps1"
                    script.write_text(snippet[1], encoding="utf-8-sig")
                    result = subprocess.run(
                        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                         "RemoteSigned", "-File", str(script)],
                        cwd=checkout, capture_output=True, text=True, timeout=30,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(parse(result.stdout), expected)

    def test_preview_reports_both_outcomes(self):
        demo = subprocess.run(
            [sys.executable, str(ROOT / "examples" / "preview.py")],
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(demo.returncode, 0, demo.stderr)
        self.assertEqual(demo.stdout.splitlines(), [
            "Notes: dry-run, started=false", "exit 0",
            "Mail: refusing a sensitive surface: mail", "exit 2",
        ])

    def test_queue_sample_matches_documented_answer(self):
        fixture = json.loads((ROOT / "examples" / "queue.json").read_text())
        answers = MockEngine().decide(fixture["state"], fixture["questions"])
        self.assertEqual(answers, {"route": {"label": "ci"}})
