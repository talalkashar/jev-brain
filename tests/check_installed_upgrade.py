"""Run with Python 3.11+, the main wheel, the candidate wheel and the Codex executable."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import venv

CONSUMER = """
from systemone.client import SystemOneClient
from systemone.cli import main, questions_from_flags, run
from systemone.engine import MockEngine
from systemone.questions import validate_questions, validate_state
from systemone.server import DecisionServer

questions = validate_questions(questions_from_flags([("question", "ok:noul:Is this a test?")]))
with DecisionServer(MockEngine(), host="127.0.0.1", port=0) as server:
    client = SystemOneClient(server.url, timeout=2)
    assert client.health()["mock"]
    assert client.system_one(validate_state("hello"), questions).answers == {"ok": {"p": 0.5}}
    assert run(["health", "--url", server.url]) == 0
try:
    main(argv=["--version"])
except SystemExit as exc:
    assert exc.code == 0
else:
    raise AssertionError("main must exit")
"""


class InstalledUpgradeTests(unittest.TestCase):
    @classmethod
    def run_original_consumers(cls):
        for args in (["-c", CONSUMER], [Path(__file__).with_name("test_legacy_previews.py").resolve()]):
            subprocess.run([cls.python, "-I", *args], cwd=cls.root, check=True)

    @classmethod
    def setUpClass(cls):
        cls.root = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        envdir = cls.root / "venv"
        venv.EnvBuilder(with_pip=True).create(envdir)
        cls.bin = envdir / ("Scripts" if os.name == "nt" else "bin")
        cls.python = cls.bin / ("python.exe" if os.name == "nt" else "python")
        pip = [cls.python, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check"]
        install = [*pip, "install", "--no-index", "--no-deps"]
        subprocess.run([*install, old_wheel], cwd=cls.root, check=True)
        cls.run_original_consumers()
        subprocess.run([*pip, "uninstall", "-y", "systemone"], cwd=cls.root, check=True)
        subprocess.run([*install, new_wheel], cwd=cls.root, check=True)

    def test_original_consumer_after_upgrade(self):
        self.run_original_consumers()

    def test_installed_codex_lists_the_active_registration(self):
        cli = self.bin / ("jev-brain.exe" if os.name == "nt" else "jev-brain")
        for custom in (False, True):
            with self.subTest(custom=custom):
                home = self.root / ("custom" if custom else "default")
                profile = home / ("work profile" if custom else ".codex")
                profile.mkdir(parents=True)
                env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
                env.pop("CODEX_HOME", None)
                env.pop("PYTHONPATH", None)
                if custom:
                    env["CODEX_HOME"] = str(profile)

                def run(*args):
                    return subprocess.run(args, env=env, cwd=self.root, check=True,
                                          capture_output=True, text=True, timeout=20).stdout

                config = profile / "config.toml"
                self.assertEqual(json.loads(run(codex, "mcp", "list", "--json")), [])
                preview = run(cli, "install", "--agent", "codex")
                self.assertFalse(config.exists())
                run(cli, "install", "--agent", "codex", "--yes")
                servers = json.loads(run(codex, "mcp", "list", "--json"))
                self.assertEqual([server["name"] for server in servers], ["jev-brain"])
                self.assertIn(config.relative_to(home).as_posix(), preview)
                self.assertTrue(config.is_file())
                if custom:
                    self.assertFalse((home / ".codex/config.toml").exists())

    def test_installed_claude_reads_the_active_registration(self):
        cli = self.bin / ("jev-brain.exe" if os.name == "nt" else "jev-brain")
        legacy = self.bin / ("systemone-mcp.exe" if os.name == "nt" else "systemone-mcp")
        for mode in ("default", "custom", "custom-existing"):
            with self.subTest(mode=mode):
                home = self.root / f"claude-{mode}"
                project = home / "project"
                project.mkdir(parents=True)
                default = home / ".claude.json"
                config = default
                env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
                env.pop("CLAUDE_CONFIG_DIR", None)
                env.pop("PYTHONPATH", None)
                if mode != "default":
                    profile = home / "work profile"
                    profile.mkdir()
                    config = profile / ".claude.json"
                    env["CLAUDE_CONFIG_DIR"] = str(profile)
                if mode == "custom":
                    default.write_text('{"mcpServers":{}}\n', encoding="utf-8")
                is_legacy = mode == "custom-existing"
                servers = ({"systemone": {"type": "stdio", "command": str(legacy), "args": []}}
                           if is_legacy else {"fixture": {"type": "http", "url": "https://example.invalid/mcp"}})
                config.write_text(json.dumps({"mcpServers": servers}) + "\n", encoding="utf-8")
                before = config.read_bytes()
                default_before = default.read_bytes() if default.exists() else None

                def run(*args, input=None):
                    return subprocess.run(args, env=env, cwd=project, input=input, check=True,
                                          capture_output=True, text=True, timeout=20).stdout

                args = (cli, "install", "--agent", "claude-code")
                preview = run(*args)
                self.assertIn(f"file: {config.relative_to(home).as_posix()}", preview)
                self.assertEqual(config.read_bytes(), before)
                apply = run(*args, "--yes")
                if mode != "default":
                    self.assertEqual(default.read_bytes() if default.exists() else None, default_before)
                if is_legacy:
                    self.assertIn("keep existing MCP configuration", apply)
                    self.assertEqual(config.read_bytes(), before)
                else:
                    installed = json.loads(config.read_bytes())["mcpServers"]
                    self.assertEqual(installed["fixture"], servers["fixture"])
                    entry = installed["jev-brain"]
                    request = '{"jsonrpc":"2.0","id":19,"method":"ping"}\n'
                    reply = run(entry["command"], *entry["args"], input=request)
                    self.assertEqual(json.loads(reply), {"jsonrpc": "2.0", "id": 19, "result": {}})


if __name__ == "__main__":
    old_wheel, new_wheel, codex = (Path(arg).resolve(strict=True) for arg in sys.argv[1:])
    unittest.main(argv=sys.argv[:1], verbosity=2)
