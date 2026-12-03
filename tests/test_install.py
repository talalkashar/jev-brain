"""Drive the real `jev-brain install` command against a temporary HOME.

The test process keeps the real HOME. Only the child process sees the temp one.
"""

import json
import os
import tempfile
import tomllib
import unittest
from pathlib import Path

import srcpath  # side effect: put src/ on sys.path
from test_cli import _env, _run
from jev_brain import install

class InstallCommandTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.home = Path(self._temp.name)
        self.addCleanup(self._temp.cleanup)

    def _child_env(self, **extra):
        # Path.home() reads USERPROFILE on Windows and HOME elsewhere.
        env = _env(HOME=str(self.home), USERPROFILE=str(self.home),
                   PATH=str(self.home) + os.pathsep + os.environ.get("PATH", ""))
        env.pop("CLAUDE_CONFIG_DIR", None)
        env.pop("CODEX_HOME", None)
        env.update(extra)
        return env

    def _assert_targeted_temp_home(self, stdout: str):
        home_line = stdout.splitlines()[0]
        self.assertTrue(home_line.startswith("home: "))
        reported = Path(home_line.removeprefix("home: "))
        self.assertEqual(reported.resolve(), self.home.resolve())
        self.assertNotEqual(reported.resolve(), Path.home().resolve())

    def _assert_reviewed_path(self, stderr: str, expected: Path, *, prefix: str = "Review "):
        message = stderr.strip()
        self.assertTrue(message.startswith(prefix), message)
        path, marker, _ = message.removeprefix(prefix).partition(" before installing.")
        self.assertTrue(marker, message)
        reported = Path(path)
        self.assertTrue(reported.is_absolute() and reported.is_file(), message)
        self.assertTrue(reported.samefile(expected), f"Expected a diagnostic for {expected}\n{message}")

    def test_without_yes_prints_the_change_and_writes_nothing(self):
        self._seed_existing()
        before = self._seed_bytes()
        result = _run(["install"], env=self._child_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        self._assert_targeted_temp_home(result.stdout)
        self.assertIn("dry run: no files written. Pass --yes to write them.", result.stdout)
        self.assertIn("jev-brain-mcp", result.stdout)
        self.assertIn(".claude.json", result.stdout)
        self.assertIn(".cursor/mcp.json", result.stdout)
        self.assertIn(".codex/config.toml", result.stdout)
        self.assertEqual(self._seed_bytes(), before)
        self.assertEqual(list(self.home.rglob("*.jev-brain-tmp")), [])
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
        self.assertEqual(claude["mcpServers"]["jev-brain"]["command"], install.server_command())
        self.assertEqual(claude["mcpServers"]["jev-brain"]["args"], [])
        self.assertEqual(claude["mcpServers"]["jev-brain"]["type"], "stdio")

        cursor = json.loads((self.home / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
        self.assertEqual(cursor["mcpServers"]["other"]["url"], "http://127.0.0.1:9")
        self.assertEqual(cursor["mcpServers"]["jev-brain"]["command"], install.server_command())

        codex = (self.home / ".codex" / "config.toml").read_text(encoding="utf-8")
        self.assertIn('[mcp_servers.other]\ncommand = "keep"', codex)
        self.assertIn("[mcp_servers.other.env]", codex)
        self.assertEqual(codex.count("[mcp_servers.jev-brain]"), 1)
        self.assertIn('command = "old"', codex)
        self.assertIn('args = ["stale"]', codex)

        for path in (
            self.home / ".claude.json",
            self.home / ".cursor" / "mcp.json",
            self.home / ".codex" / "config.toml",
        ):
            self.assertTrue(path.resolve().is_relative_to(self.home.resolve()))
            self.assertFalse(path.is_symlink())
        self.assertEqual(list(self.home.rglob("*.jev-brain-tmp")), [])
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
        self.assertEqual(data["mcpServers"]["jev-brain"]["command"], install.server_command())

    def test_claude_checks_project_registration_and_settings_before_any_write(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)
            nested = project / "src"
            nested.mkdir()
            (project / ".git").mkdir()
            fixtures = [
                (project / ".mcp.json", {"mcpServers": {"desk": {"command": "systemone-mcp"}}}),
                (project / ".claude/settings.json", {"disabledMcpjsonServers": ["systemone"]}),
                (project / ".claude/settings.local.json", {"permissions": {"deny": ["mcp__systemone__use"]}}),
                (self.home / ".claude/settings.json", {"permissions": {"ask": ["mcp__jev-brain__use"]}}),
            ]
            for path, config in fixtures:
                path.parent.mkdir(parents=True, exist_ok=True)
                original = json.dumps(config).encode()
                path.write_bytes(original)
                for flags in ([], ["--yes"]):
                    with self.subTest(path=path, flags=flags):
                        result = _run(["install", "--agent", "cursor", "--agent", "claude-code", *flags],
                                      cwd=nested, env=self._child_env())
                        self.assertEqual(result.returncode, 2, result.stdout)
                        self._assert_reviewed_path(result.stderr, path)
                        self.assertNotIn("add jev-brain", result.stdout)
                        self.assertEqual(path.read_bytes(), original)
                        self.assertFalse((self.home / ".claude.json").exists())
                        self.assertFalse((self.home / ".cursor").exists())
                path.unlink()

            (project / ".mcp.json").write_text(json.dumps({"mcpServers": {"other": {"url": "https://example.org"}}}))
            result = _run(["install", "--agent", "claude-code", "--yes"], cwd=nested, env=self._child_env())
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("jev-brain", json.loads((self.home / ".claude.json").read_text())["mcpServers"])

    def test_custom_claude_settings_control_install(self):
        profile = self.home / "work profile"
        project = self.home / "project"
        profile.mkdir()
        project.mkdir()
        settings = profile / "settings.json"
        inactive_settings = self.home / ".claude/settings.json"
        inactive_settings.parent.mkdir()
        policy = '{"permissions":{"deny":["mcp__jev-brain__use"]}}'
        settings.write_text(policy)
        inactive_settings.write_text(policy)
        env = self._child_env(CLAUDE_CONFIG_DIR=os.path.relpath(profile, project))
        args = ["install", "--agent", "cursor", "--agent", "claude-code"]
        for flags in ([], ["--yes"]):
            result = _run([*args, *flags], cwd=project, env=env)
            self.assertEqual(result.returncode, 2, result.stdout)
            self._assert_reviewed_path(result.stderr, settings)
            self.assertIn("permissions.deny", result.stderr)
            self.assertFalse((self.home / ".cursor").exists())
            self.assertFalse((profile / ".claude.json").exists())
            self.assertFalse((self.home / ".claude.json").exists())
            self.assertEqual(settings.read_text(), policy)

        settings.write_text("{}")
        result = _run([*args, "--yes"], cwd=project, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("jev-brain", json.loads((profile / ".claude.json").read_text())["mcpServers"])
        self.assertFalse((self.home / ".claude.json").exists())
        self.assertEqual(inactive_settings.read_text(), policy)

    def test_unsupported_claude_profile_stops_all_selected_agents(self):
        with tempfile.TemporaryDirectory() as outside:
            for profile in (Path(outside), self.home / "missing"):
                for flags in ([], ["--yes"]):
                    with self.subTest(profile=profile, flags=flags):
                        result = _run(["install", "--agent", "cursor", "--agent", "claude-code", *flags],
                                      env=self._child_env(CLAUDE_CONFIG_DIR=str(profile)))
                        self.assertEqual(result.returncode, 2, result.stdout)
                        self.assertIn(str(profile / ".claude.json"), result.stderr)
                        self.assertIn("manual", result.stderr.lower())
                        self.assertFalse((profile / ".claude.json").exists())
                        self.assertEqual(list(self.home.iterdir()), [])

    def test_project_server_blocks_user_install_for_cursor_and_codex(self):
        command = json.dumps(str(self.home / "systemone-mcp"))
        for agent, relative, registration, unrelated in (
            ("cursor", ".cursor/mcp.json",
             '{"mcpServers":{"desk":{"command":' + command + ',"disabled":true}}}',
             '{"mcpServers":{"docs":{"url":"https://example.org"}}}'),
            ("codex", ".codex/config.toml",
             '[mcp_servers.desk]\ncommand = ' + command + '\nenabled_tools = ["health"]',
             '[mcp_servers.docs]\nurl = "https://example.org"'),
        ):
            with self.subTest(agent=agent), tempfile.TemporaryDirectory() as temp:
                project = Path(temp)
                nested = project / "src" / "pkg"
                nested.mkdir(parents=True)
                (project / ".git").write_text("gitdir: elsewhere")
                path = project / relative
                path.parent.mkdir()
                original = registration.encode()
                path.write_bytes(original)
                for flags in ([], ["--yes"]):
                    result = _run(["install", "--agent", "claude-code", "--agent", agent, *flags],
                                  cwd=nested, env=self._child_env())
                    self.assertEqual(result.returncode, 2, result.stdout)
                    self._assert_reviewed_path(result.stderr, path)
                    self.assertNotIn("add jev-brain", result.stdout)
                    self.assertEqual(path.read_bytes(), original)
                    self.assertFalse((self.home / relative).exists())
                    self.assertFalse((self.home / ".claude.json").exists())

                path.write_text(unrelated)
                for flags in ([], ["--yes"]):
                    result = _run(["install", "--agent", agent, *flags], cwd=nested, env=self._child_env())
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn("add jev-brain", result.stdout)
                    self.assertEqual((self.home / relative).is_file(), bool(flags))
                    self.assertEqual(path.read_text(), unrelated)

    def test_codex_project_layers_follow_user_root_markers(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            middle = root / "src"
            nested = middle / "pkg"
            nested.mkdir(parents=True)
            (root / ".hg").mkdir()
            (middle / ".git").mkdir()
            config = self.home / ".codex/config.toml"
            config.parent.mkdir()
            config.write_text('project_root_markers = [".hg"]')
            root_config = root / ".codex/config.toml"
            root_config.parent.mkdir()
            root_config.write_text('[mcp_servers.systemone]\nenabled = false')
            layer = middle / ".codex/config.toml"
            layer.parent.mkdir()
            layer.write_text('[mcp_servers.docs]\nurl = "https://example.org"')
            for conflict in (root_config, layer):
                if conflict == layer:
                    root_config.write_text("")
                    layer.write_text("[malformed")
                result = _run(["install", "--agent", "codex", "--yes"], cwd=nested, env=self._child_env())
                self.assertEqual(result.returncode, 2, result.stdout)
                self._assert_reviewed_path(result.stderr, conflict)
                self.assertEqual(config.read_text(), 'project_root_markers = [".hg"]')
            config.write_text("project_root_markers = []")
            result = _run(["install", "--agent", "codex", "--yes"], cwd=nested, env=self._child_env())
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("jev-brain", tomllib.loads(config.read_text())["mcp_servers"])

    def test_custom_codex_profile_controls_project_discovery(self):
        profile = self.home / "profile"
        profile.mkdir()
        nested = self.home / "src"
        nested.mkdir()
        (self.home / ".project").touch()
        # With a custom profile, ~/.codex can itself be a project layer.
        project_config = self.home / ".codex/config.toml"
        project_config.parent.mkdir()
        project_config.write_text('[mcp_servers.systemone]\nenabled = false')
        config = profile / "config.toml"
        env = self._child_env(CODEX_HOME=os.path.relpath(profile, nested))
        for markers, diagnostic in (('[".project"]', project_config), ('false', config)):
            config.write_text("project_root_markers = " + markers)
            for flags in ([], ["--yes"]):
                result = _run(["install", "--agent", "cursor", "--agent", "codex", *flags],
                              cwd=nested, env=env)
                self.assertEqual(result.returncode, 2, result.stdout)
                prefix = "Review project_root_markers in " if diagnostic == config else "Review "
                self._assert_reviewed_path(result.stderr, diagnostic, prefix=prefix)
                self.assertFalse((self.home / ".cursor").exists())
                self.assertEqual(config.read_text(), "project_root_markers = " + markers)
                self.assertEqual(project_config.read_text(), '[mcp_servers.systemone]\nenabled = false')

    def test_unsupported_codex_profile_stops_all_selected_agents(self):
        with tempfile.TemporaryDirectory() as outside:
            plain_file = self.home / "file"
            plain_file.touch()
            for profile in (Path(outside), plain_file, self.home / "missing"):
                for flags in ([], ["--yes"]):
                    with self.subTest(profile=profile, flags=flags):
                        result = _run(["install", *flags], env=self._child_env(CODEX_HOME=str(profile)))
                        self.assertEqual(result.returncode, 2, result.stdout)
                        self.assertIn(str(profile / "config.toml"), result.stderr)
                        self.assertIn("manual", result.stderr.lower())
                        self.assertFalse((profile / "config.toml").exists())
                        self.assertEqual(list(self.home.iterdir()), [plain_file])

    def test_codex_preserves_similarly_named_servers_and_their_nested_tables(self):
        path = self.home / ".codex" / "config.toml"
        path.parent.mkdir()
        before = '[mcp_servers.systemone2]\nurl = "https://example.org/two"\n'
        before += '[mcp_servers.systemone2.headers]\nLabel = "two"\n'
        after = '[mcp_servers.systemone-dev]\nurl = "https://example.org/dev"\n'
        after += '[mcp_servers.systemone-dev.headers]\nLabel = "dev"\n'
        legacy = '[mcp_servers.systemone]\ncommand = "systemone-mcp"\nargs = []\n'
        legacy += '[mcp_servers.systemone.env]\nSETTING = "keep"\n'
        for middle in ("", legacy):
            with self.subTest(legacy=bool(middle)):
                original = before + middle + after
                path.write_text(original, encoding="utf-8")
                result = _run(["install", "--agent", "codex", "--yes"], env=self._child_env())
                self.assertEqual(result.returncode, 0, result.stderr)
                text = path.read_text(encoding="utf-8")
                expected = tomllib.loads(original)
                if middle:
                    self.assertEqual(text, original)
                else:
                    expected["mcp_servers"]["jev-brain"] = {"command": install.server_command(), "args": []}
                    self.assertTrue(text.startswith(original))
                self.assertEqual(tomllib.loads(text), expected)
                result = _run(["install", "--agent", "codex", "--yes"], env=self._child_env())
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(path.read_text(encoding="utf-8"), text)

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
        original = path.read_bytes()
        command = ["install", "--agent", "codex", "--yes"]
        result = _run(command, env=self._child_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        first = path.read_bytes()
        self.assertEqual(first, original)
        self.assertEqual(tomllib.loads(first.decode("utf-8"))["mcp_servers"], {
            "calendar": {"command": "keep"},
            "systemone": {"command": "old", "env": {"CONFIG": "[mcp_servers.systemone-dev]\n"}},
        })
        result = _run(command, env=self._child_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(path.read_bytes(), first)

    def test_codex_conflicting_inline_table_leaves_files_untouched(self):
        path = self.home / ".codex" / "config.toml"
        path.parent.mkdir()
        original = b'mcp_servers = { calendar = { url = "https://example.org/calendar" } }\r\n'
        path.write_bytes(original)
        result = _run(["install", "--yes"], env=self._child_env())
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("Cannot add the MCP server safely to this TOML configuration.", result.stderr)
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
            link = self.home / ".claude.json.jev-brain-tmp"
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
            print("pre-existing *.jev-brain-tmp symlink left the outside file unchanged")

    def test_preserves_legacy_server_identity_and_other_servers(self):
        cursor = self.home / ".cursor"
        cursor.mkdir()
        (cursor / "mcp.json").write_text(json.dumps({"mcpServers": {
            "systemone": {"type": "stdio", "command": "systemone-mcp", "args": []},
            "other": {"command": "unrelated"}}}))
        codex = self.home / ".codex"
        codex.mkdir()
        path = codex / "config.toml"
        path.write_text('[mcp_servers.systemone]\ncommand = "systemone-mcp"\nargs = []\n'
                        '[mcp_servers.jev-brain-extra]\ncommand = "keep"\n')
        result = _run(["install", "--yes"], env=self._child_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(set(json.loads((cursor / "mcp.json").read_text())["mcpServers"]),
                         {"other", "systemone"})
        self.assertNotIn("[mcp_servers.jev-brain]", path.read_text())
        self.assertIn('[mcp_servers.jev-brain-extra]\ncommand = "keep"', path.read_text())

    def _seed_existing(self):
        (self.home / ("keep.exe" if os.name == "nt" else "keep")).touch(mode=0o755)
        (self.home / ".claude.json").write_text(
            json.dumps(
                {
                    "userID": "kept",
                    "mcpServers": {"other": {"type": "stdio", "command": "keep", "cwd": str(self.home), "args": ["--a"]}},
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
            '[mcp_servers.jev-brain]\ncommand = "old"\nargs = ["stale"]\n\n'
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
