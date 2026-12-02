"""Drive the real `systemone install` command against a temporary HOME.

The test process keeps the real HOME. Only the child process sees the temp one.
"""

import hashlib
import json
import os
import tempfile
import tomllib
import unittest
from pathlib import Path

import srcpath  # side effect: put src/ on sys.path
from test_cli import _env, _run

_REAL_CONFIGS = (
    Path.home() / ".claude.json",
    Path.home() / ".cursor" / "mcp.json",
    Path.home() / ".codex" / "config.toml",
)


def _fingerprint(path: Path) -> tuple:
    if path.is_symlink():
        return ("symlink", os.readlink(path))
    if not path.exists():
        return ("missing",)
    if not path.is_file():
        return ("other", path.stat().st_mode)
    data = path.read_bytes()
    return ("file", hashlib.sha256(data).hexdigest(), len(data))


class InstallCommandTests(unittest.TestCase):
    def setUp(self):
        self.real_before = {path: _fingerprint(path) for path in _REAL_CONFIGS}
        self._temp = tempfile.TemporaryDirectory()
        self.home = Path(self._temp.name)
        self.addCleanup(self._temp.cleanup)
        self.addCleanup(self._assert_real_home_unchanged)

    def _assert_real_home_unchanged(self):
        for path, before in self.real_before.items():
            after = _fingerprint(path)
            self.assertEqual(after, before, f"real home config changed: {path.name}")

    def _child_env(self):
        # Path.home() reads USERPROFILE on Windows and HOME elsewhere.
        return _env(HOME=str(self.home), USERPROFILE=str(self.home))

    def _assert_targeted_temp_home(self, stdout: str):
        home_line = stdout.splitlines()[0]
        self.assertTrue(home_line.startswith("home: "))
        reported = Path(home_line.removeprefix("home: "))
        self.assertEqual(reported.resolve(), self.home.resolve())
        self.assertNotEqual(reported.resolve(), Path.home().resolve())

    def test_without_yes_prints_the_change_and_writes_nothing(self):
        self._seed_existing()
        before = self._seed_bytes()
        result = _run(["install"], env=self._child_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        self._assert_targeted_temp_home(result.stdout)
        self.assertIn("dry run: no files written. Pass --yes to write them.", result.stdout)
        self.assertIn("systemone-mcp", result.stdout)
        self.assertIn(".claude.json", result.stdout)
        self.assertIn(".cursor/mcp.json", result.stdout)
        self.assertIn(".codex/config.toml", result.stdout)
        self.assertEqual(self._seed_bytes(), before)
        self.assertEqual(list(self.home.rglob("*.systemone-tmp")), [])
        print(result.stdout, end="" if result.stdout.endswith("\n") else "\n")
        print("install without --yes: Claude Code, Cursor, and Codex config printed; nothing written")

    def test_yes_writes_only_inside_the_temp_home(self):
        self._seed_existing()
        result = _run(["install", "--yes"], env=self._child_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        self._assert_targeted_temp_home(result.stdout)
        self.assertIn("wrote the files above.", result.stdout)
        self.assertNotIn("Pass --yes", result.stdout)

        claude = json.loads((self.home / ".claude.json").read_text(encoding="utf-8"))
        self.assertEqual(claude["userID"], "kept")
        self.assertEqual(claude["mcpServers"]["other"]["command"], "keep")
        self.assertEqual(claude["mcpServers"]["systemone"]["command"], "systemone-mcp")
        self.assertEqual(claude["mcpServers"]["systemone"]["args"], [])
        self.assertEqual(claude["mcpServers"]["systemone"]["type"], "stdio")

        cursor = json.loads((self.home / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
        self.assertEqual(cursor["mcpServers"]["other"]["url"], "http://127.0.0.1:9")
        self.assertEqual(cursor["mcpServers"]["systemone"]["command"], "systemone-mcp")

        codex = (self.home / ".codex" / "config.toml").read_text(encoding="utf-8")
        self.assertIn('[mcp_servers.other]\ncommand = "keep"', codex)
        self.assertIn("[mcp_servers.other.env]", codex)
        self.assertEqual(codex.count("[mcp_servers.systemone]"), 1)
        self.assertIn('command = "systemone-mcp"', codex)
        self.assertNotIn("stale", codex)

        for path in (
            self.home / ".claude.json",
            self.home / ".cursor" / "mcp.json",
            self.home / ".codex" / "config.toml",
        ):
            self.assertTrue(path.resolve().is_relative_to(self.home.resolve()))
            self.assertFalse(path.is_symlink())
        self.assertEqual(list(self.home.rglob("*.systemone-tmp")), [])
        print("install --yes: writes stayed inside the temp home")

    def test_yes_one_agent_does_not_write_the_others(self):
        result = _run(["install", "--agent", "cursor", "--yes"], env=self._child_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        written = self.home / ".cursor" / "mcp.json"
        self.assertTrue(written.is_file())
        self.assertTrue(written.resolve().is_relative_to(self.home.resolve()))
        self.assertFalse((self.home / ".claude.json").exists())
        self.assertFalse((self.home / ".codex" / "config.toml").exists())
        data = json.loads(written.read_text(encoding="utf-8"))
        self.assertEqual(data["mcpServers"]["systemone"]["command"], "systemone-mcp")

    def test_codex_preserves_similarly_named_servers_and_replaces_only_systemone(self):
        siblings = {
            "systemone2": '[mcp_servers.systemone2]\ncommand = "keep-two"\n\n'
            '[mcp_servers.systemone2.env]\nVALUE = "two"\n\n',
            "systemone-dev": '[mcp_servers.systemone-dev]\ncommand = "keep-dev"\n\n'
            '[mcp_servers.systemone-dev.env]\nVALUE = "dev"\n\n',
        }
        old = '[mcp_servers.systemone]\ncommand = "stale"\nargs = ["stale"]\n\n'
        old += '[mcp_servers.systemone.env]\nVALUE = "stale"\n\n'
        path = self.home / ".codex" / "config.toml"
        path.parent.mkdir()
        for before, after in (("systemone2", "systemone-dev"), ("systemone-dev", "systemone2")):
            with self.subTest(before=before, after=after):
                original = 'model = "kept"\n\n' + siblings[before] + old + siblings[after]
                path.write_text(original, encoding="utf-8")
                result = _run(["install", "--agent", "codex", "--yes"], env=self._child_env())
                self.assertEqual(result.returncode, 0, result.stderr)
                self._assert_targeted_temp_home(result.stdout)
                text = path.read_text(encoding="utf-8")
                updated = tomllib.loads(text)
                seeded = tomllib.loads(original)
                self.assertEqual(updated["model"], "kept")
                for name, block in siblings.items():
                    self.assertIn(block.rstrip(), text)
                    self.assertEqual(updated["mcp_servers"][name], seeded["mcp_servers"][name])
                self.assertEqual(updated["mcp_servers"]["systemone"], {"command": "systemone-mcp", "args": []})
                self.assertEqual(text.count("[mcp_servers.systemone]"), 1)
                self.assertNotIn("stale", text)

                first = path.read_bytes()
                result = _run(["install", "--agent", "codex", "--yes"], env=self._child_env())
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(path.read_bytes(), first)

    def test_codex_ignores_table_header_inside_multiline_string(self):
        path = self.home / ".codex" / "config.toml"
        path.parent.mkdir()
        path.write_text(
            "[mcp_servers.systemone]\n"
            'command = "old"\n'
            "[mcp_servers.systemone.env]\n"
            "CONFIG = '''\n"
            "[mcp_servers.systemone-dev]\n"
            "'''\n"
            "[mcp_servers.calendar]\n"
            'command = "keep"\n',
            encoding="utf-8",
        )
        command = ["install", "--agent", "codex", "--yes"]
        result = _run(command, env=self._child_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        first = path.read_bytes()
        self.assertEqual(tomllib.loads(first.decode("utf-8"))["mcp_servers"], {
            "calendar": {"command": "keep"},
            "systemone": {"command": "systemone-mcp", "args": []},
        })
        result = _run(command, env=self._child_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(path.read_bytes(), first)

    def test_codex_conflicting_inline_table_leaves_files_untouched(self):
        path = self.home / ".codex" / "config.toml"
        path.parent.mkdir()
        original = b'mcp_servers = { calendar = { command = "keep" } }\r\n'
        path.write_bytes(original)
        result = _run(["install", "--yes"], env=self._child_env())
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("not valid TOML", result.stderr)
        self.assertEqual(path.read_bytes(), original)
        self.assertFalse((self.home / ".claude.json").exists())
        self.assertFalse((self.home / ".cursor").exists())

    def test_invalid_json_exits_2_and_leaves_bytes_unchanged(self):
        path = self.home / ".claude.json"
        path.write_text("{", encoding="utf-8")
        before = path.read_bytes()
        result = _run(["install", "--yes"], env=self._child_env())
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("not valid JSON", result.stderr)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse((self.home / ".cursor").exists())
        self.assertFalse((self.home / ".codex").exists())

    def test_symlink_outside_the_temp_home_is_refused(self):
        with tempfile.TemporaryDirectory() as outside_dir:
            outside = Path(outside_dir) / "claude.json"
            outside.write_text('{"keep": true}\n', encoding="utf-8")
            before = outside.read_bytes()
            (self.home / ".claude.json").symlink_to(outside)
            result = _run(["install", "--yes"], env=self._child_env())
            self.assertEqual(result.returncode, 2, result.stdout)
            self.assertIn("outside home", result.stderr)
            self.assertEqual(outside.read_bytes(), before)
            self.assertFalse((self.home / ".cursor").exists())
            self.assertFalse((self.home / ".codex").exists())
            self.assertFalse((Path(outside_dir) / ".cursor").exists())

    def test_yes_does_not_follow_a_temp_symlink_outside_home(self):
        with tempfile.TemporaryDirectory() as outside_dir:
            outside = Path(outside_dir) / "payload"
            outside.write_bytes(b"OUTSIDE-SENTINEL")
            before = outside.read_bytes()
            link = self.home / ".claude.json.systemone-tmp"
            link.symlink_to(outside)
            result = _run(["install", "--yes"], env=self._child_env())
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn("refusing to replace", result.stderr)
            self.assertEqual(outside.read_bytes(), before)
            self.assertTrue(link.is_symlink())
            self.assertEqual(os.readlink(link).removeprefix("\\\\?\\"), str(outside))  # Windows adds \\?\
            self.assertFalse((self.home / ".claude.json").exists())
            self.assertFalse((self.home / ".cursor" / "mcp.json").exists())
            self.assertFalse((self.home / ".codex" / "config.toml").exists())
            self.assertEqual(list(Path(outside_dir).iterdir()), [outside])
            print("pre-existing *.systemone-tmp symlink left the outside file unchanged")

    def _seed_existing(self):
        (self.home / ".claude.json").write_text(
            json.dumps(
                {
                    "userID": "kept",
                    "mcpServers": {"other": {"type": "stdio", "command": "keep", "args": ["--a"]}},
                }
            )
            + "\n",
            encoding="utf-8",
        )
        cursor = self.home / ".cursor"
        cursor.mkdir()
        (cursor / "mcp.json").write_text(
            json.dumps({"mcpServers": {"other": {"url": "http://127.0.0.1:9"}}}) + "\n",
            encoding="utf-8",
        )
        codex = self.home / ".codex"
        codex.mkdir()
        (codex / "config.toml").write_text(
            '[mcp_servers.other]\ncommand = "keep"\n\n'
            '[mcp_servers.systemone]\ncommand = "old"\nargs = ["stale"]\n\n'
            "[mcp_servers.other.env]\nVALUE = \"kept\"\n",
            encoding="utf-8",
        )

    def _seed_bytes(self):
        return {
            path: path.read_bytes()
            for path in (
                self.home / ".claude.json",
                self.home / ".cursor" / "mcp.json",
                self.home / ".codex" / "config.toml",
            )
        }
