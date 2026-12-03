"""Round-six reproductions. All desktop reads and mutations in these tests are synthetic."""

import io
import json
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import tomllib
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_review4 import fake_adapter
import test_review5
from test_runner import jev_run
from jev_brain import cli, computer_use as gate, foreground, install, local


class LauncherTests(unittest.TestCase):
    check_entry = test_review5.InstallerTests.check_entry

    @unittest.skipUnless(os.name == "posix", "POSIX command launchers")
    def test_command_launchers_resolve_the_program_they_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            bindir = cwd / "bin"
            bindir.mkdir()
            console = bindir / "jev-brain-mcp"
            console.touch(mode=0o755)
            (bindir / "indexer").touch(mode=0o755)
            alias = bindir / "librarian"
            os.link(console, alias)
            (bindir / "sym-librarian").symlink_to(console)
            for launcher in ("nice", "nohup", "time", "timeout", "caffeinate", "stdbuf", "setsid", "runner"):
                (bindir / launcher).touch(mode=0o755)
            search = str(bindir)
            lead = {"timeout": ["5"]}
            for launcher in ("nice", "nohup", "time", "timeout", "caffeinate", "stdbuf", "setsid"):
                prefix = lead.get(launcher, [])
                # Delegation to an ordinary resolved program is unrelated.
                self.check_entry(launcher, search, cwd, "add", prefix + ["indexer", "--flag"])
                # A known alias of the server keeps its restricted entry.
                for spelling in ("librarian", "sym-librarian", str(alias)):
                    self.check_entry(launcher, search, cwd, "preserve", prefix + [spelling])
                # An operand that cannot be resolved needs manual review.
                self.check_entry(launcher, search, cwd, "refuse", prefix + ["missing"])
                self.check_entry(launcher, search, cwd, "refuse", prefix)
            self.check_entry("nice", search, cwd, "preserve", ["-n", "5", "librarian"])
            self.check_entry("nice", search, cwd, "preserve", ["-n5", "--", "librarian"])
            self.check_entry("nice", search, cwd, "preserve", ["-10", "librarian"])
            self.check_entry("timeout", search, cwd, "preserve", ["-k", "3", "--signal=TERM", "5", "librarian"])
            self.check_entry("nice", search, cwd, "refuse", ["--unknown-option", "indexer"])
            self.check_entry("nohup", search, cwd, "preserve", ["nice", "librarian"])
            # An unrecognised program whose operand names a runnable program may delegate to it.
            self.check_entry("runner", search, cwd, "refuse", ["indexer"])
            self.check_entry("runner", search, cwd, "refuse", ["librarian"])
            self.check_entry("runner", search, cwd, "add", ["--port", "8080", "notes.txt"])
            for opaque in ("sudo", "xargs", "arch"):
                (bindir / opaque).touch(mode=0o755)
                self.check_entry(opaque, search, cwd, "refuse", ["indexer"])

    @unittest.skipUnless(sys.platform == "darwin" and Path("/usr/bin/nice").is_file(), "macOS system nice")
    def test_review_trace_nice_true_resolves_the_delegated_program(self):
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            alias = cwd / "true"
            console = cwd / "jev-brain-mcp"
            console.touch(mode=0o755)
            os.link(console, alias)
            # Before this change the planner returned "unrelated" here without resolving the operand.
            self.check_entry("/usr/bin/nice", "/usr/bin:/bin", cwd, "preserve", [str(alias)])
            self.check_entry("/usr/bin/nice", "/usr/bin:/bin", cwd, "refuse", [str(cwd / "missing")])


class QuickStartTests(unittest.TestCase):
    @patch.dict(os.environ, CODEX_HOME="")
    def test_new_entries_name_the_installed_server_by_absolute_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            scripts, home = Path(tmp) / "venv-🚀", Path(tmp) / "home"
            scripts.mkdir()
            home.mkdir()
            server = scripts / ("jev-brain-mcp.exe" if os.name == "nt" else "jev-brain-mcp")
            server.touch(mode=0o755)
            real = sysconfig.get_path
            with patch.object(sysconfig, "get_path", lambda name, *a, **k: str(scripts) if name == "scripts"
                              else real(name, *a, **k)):
                planned = {item.path.name: item.content for item in install.plan_install(home)}
                summary = install.apply_install(home, install.plan_install(home), yes=False)
            self.assertEqual(json.loads(planned["mcp.json"])["mcpServers"]["jev-brain"]["command"], str(server))
            self.assertEqual(json.loads(planned[".claude.json"])["mcpServers"]["jev-brain"]["command"], str(server))
            self.assertEqual(tomllib.loads(planned["config.toml"])["mcp_servers"]["jev-brain"]["command"], str(server))
            self.assertIn(str(server), summary)
            # A client PATH without the venv still reaches the generated command.
            self.assertTrue(Path(json.loads(planned["mcp.json"])["mcpServers"]["jev-brain"]["command"]).is_absolute())

    @unittest.skipUnless(os.name == "posix", "POSIX console script")
    def test_generated_entry_answers_tools_list_outside_the_activated_venv(self):
        command = install.server_command()
        if not Path(command).is_absolute():
            self.skipTest("jev-brain is not installed in this interpreter")
        env = {"PATH": "/usr/bin:/bin", "HOME": tempfile.gettempdir()}
        requests = "".join(json.dumps(message) + "\n" for message in (
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ))
        run = subprocess.run([command], input=requests, env=env, cwd="/", capture_output=True, text=True, timeout=20)
        replies = [json.loads(line) for line in run.stdout.splitlines() if line.strip()]
        listed = next(reply for reply in replies if reply.get("id") == 2)
        self.assertEqual([tool["name"] for tool in listed["result"]["tools"]], ["health", "decide", "use"])

    def test_runner_discovery_falls_back_to_the_servers_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            scripts = Path(tmp)
            bundled = scripts / ("jev-run.exe" if os.name == "nt" else "jev-run")
            bundled.touch(mode=0o755)
            real = sysconfig.get_path
            spec = SimpleNamespace(name="jev_run")
            with patch.object(sysconfig, "get_path", lambda name, *a, **k: str(scripts) if name == "scripts"
                              else real(name, *a, **k)), \
                    patch.object(gate.importlib.util, "find_spec", return_value=spec):
                with patch.dict(os.environ, PATH=""), patch.object(sys, "platform", "darwin"), \
                        patch.object(foreground, "permissions", return_value=(True, False)), \
                        patch.object(local, "consented", return_value=False), redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(gate._executor(), gate.backend_command())
                    self.assertEqual(cli.run(["doctor"]), 0)
                self.assertIn(f"jev-run: {bundled}", output.getvalue())
                self.assertIn("typesafe-computer-use: installed", output.getvalue())
                # A deliberate external runner on the client PATH still wins.
                external = Path(tmp) / "elsewhere" / "jev-run"
                external.parent.mkdir()
                external.touch(mode=0o755)
                with patch.object(shutil, "which", return_value=str(external)):
                    self.assertEqual(gate._executor(), [str(external)])
            with patch.object(shutil, "which", return_value=None), \
                    patch.object(gate.importlib.util, "find_spec", return_value=None):
                with self.assertRaises(gate.UseRefused):
                    gate._executor()


def _abort_type():
    try:
        from typesafe_computer_use.models import Abort
        return Abort
    except ImportError:  # Core-only checkout: same shape as the pinned upstream class.
        return type("Abort", (Exception,), {})


class StopTests(unittest.TestCase):
    def test_abort_corner_is_a_stop_at_adapter_supervisor_and_audit(self):
        abort = _abort_type()
        for mutation in ("press", "write"):
            for check in (0, 1):
                with self.subTest(mutation=mutation, check=check), fake_adapter() as f:
                    f.args.target, f.args.text = ("New", None) if mutation == "press" else (None, "Hello")
                    f.mac.ax_value.return_value = ""
                    f.mac.Abort = abort
                    calls = []

                    def stop():
                        calls.append(1)
                        if len(calls) > check:
                            raise abort("mouse in top-left corner")
                    f.mac.check_abort.side_effect = stop
                    self.assertEqual(f.run_step(), "stopped")
                    f.press.assert_not_called()
                    f.write.assert_not_called()
                    self.assertEqual(f.result["steps_taken"], 0)

    def test_installed_response_boundary_reports_stop_not_runner_error(self):
        abort = _abort_type()
        with fake_adapter() as f:
            f.mac.Abort = abort
            f.mac.check_abort.side_effect = abort("mouse in top-left corner")
            package = types.ModuleType("typesafe_computer_use")
            package.macos = f.mac
            approval = jev_run.fingerprint(f.front) + ":" + jev_run.fingerprint(("AXButton", "", "New", "", ""))
            out = io.StringIO()
            with patch.dict(sys.modules, {"typesafe_computer_use": package, "typesafe_computer_use.macos": f.mac}), \
                    patch.dict(os.environ, {"JEV_BRAIN_APPROVAL": approval}), \
                    patch.object(jev_run, "_arguments", return_value=SimpleNamespace(
                        goal="Press New", expect="TextEdit", target="New", text=None, act=True)), \
                    redirect_stdout(out):
                status = jev_run._backend()
            data = json.loads(out.getvalue())
            self.assertEqual((data["outcome"], data["steps_taken"]), ("stopped", 0))
            f.press.assert_not_called()
        body = {"mode": "act", "target": "New", "started": True, "steps": 0}
        approval = gate._Approval("TextEdit", "New", f.front, ("AXButton", "", "New", "", ""))
        with patch.object(gate, "_capture", return_value=(status, data)):
            code = gate._run(["jev-run"], body, 0, None, approval)
        self.assertEqual((code, body["outcome"], body["steps"]), (2, "stopped", 0))
        self.assertNotIn("jev-run", body["error"])
        self.assertIn("stopped", gate.OUTCOMES)


class SignerTests(unittest.TestCase):
    def test_requirement_names_apple_anchor_and_expected_identifier(self):
        for bundle in foreground.NATIVE:
            self.assertEqual(foreground.signing_requirement(bundle), f'anchor apple and identifier "{bundle}"')
        with self.assertRaises(ValueError):
            foreground.signing_requirement('com.apple.TextEdit" or anchor trusted')

    def test_allowlisted_bundle_needs_a_matching_signature(self):
        with patch.object(foreground, "_bundle_id", return_value="com.apple.Notes"):
            with patch.object(foreground, "code_signed", return_value=True) as verify:
                self.assertEqual(foreground._identify(12), "com.apple.Notes")
                verify.assert_called_once_with(12, "com.apple.Notes")
            for failure in (lambda *_: False, OSError("unavailable")):
                with patch.object(foreground, "code_signed", side_effect=failure):
                    with self.assertRaises(OSError):
                        foreground._identify(12)
        with patch.object(foreground, "_bundle_id", return_value="com.apple.mail"), \
                patch.object(foreground, "code_signed") as verify:
            self.assertEqual(foreground._identify(12), "com.apple.mail")
            verify.assert_not_called()

    def test_every_browser_has_a_pinned_signer_or_is_refused(self):
        for bundle in ("com.apple.Safari", "com.apple.SafariTechnologyPreview"):
            self.assertEqual(foreground.signing_requirement(bundle), f'anchor apple and identifier "{bundle}"')
        self.assertEqual(foreground.signing_requirement("com.google.Chrome"),
                         'anchor apple generic and identifier "com.google.Chrome" '
                         'and certificate leaf[subject.OU] = "EQHXZ8M8AV"')
        for bundle in foreground.BROWSERS - foreground.APPLE_BROWSERS - {"org.chromium.Chromium"}:
            requirement = foreground.signing_requirement(bundle)
            self.assertTrue(requirement.startswith(f'anchor apple generic and identifier "{bundle}" and '))
            self.assertRegex(requirement, r'certificate leaf\[subject\.OU\] = "[0-9A-Z]{10}"$')
        with self.assertRaises(ValueError):
            foreground.signing_requirement("org.chromium.Chromium")

    def test_browser_bundle_name_alone_is_refused(self):
        for bundle in foreground.BROWSERS:
            with self.subTest(bundle=bundle), patch.object(foreground, "_bundle_id", return_value=bundle):
                with patch.object(foreground, "satisfies", return_value=False) as verify:
                    with self.assertRaises(OSError):
                        foreground._identify(12)
                with patch.object(foreground, "satisfies", return_value=True) as verify:
                    if bundle == "org.chromium.Chromium":
                        with self.assertRaises(OSError):
                            foreground._identify(12)
                        verify.assert_not_called()
                    else:
                        self.assertEqual(foreground._identify(12), bundle)
                        verify.assert_called_once_with(12, foreground.signing_requirement(bundle))

    @unittest.skipUnless(sys.platform == "darwin", "macOS code signing")
    def test_impostor_with_browser_bundle_fails_real_verifier(self):
        # This interpreter is not Google-signed, so it must not pass as Chrome.
        self.assertFalse(foreground.code_signed(os.getpid(), "com.google.Chrome"))
        self.assertFalse(foreground.code_signed(os.getpid(), "com.apple.Safari"))

    @unittest.skipUnless(sys.platform == "darwin", "macOS code signing")
    def test_in_process_verifier_positive_and_negative(self):
        # Read-only Security framework checks. No window, input or screen access.
        self.assertTrue(foreground.satisfies(1, 'anchor apple and identifier "com.apple.xpc.launchd"'))
        self.assertFalse(foreground.satisfies(1, 'anchor apple and identifier "com.apple.TextEdit"'))
        self.assertFalse(foreground.code_signed(os.getpid(), "com.apple.TextEdit"))
        self.assertFalse(foreground.code_signed(2 ** 30, "com.apple.Notes"))

    @unittest.skipUnless(os.name == "posix", "POSIX helper")
    def test_impersonating_bundle_refused_before_helper_construction(self):
        def front():
            return foreground.Window("Notes", "Note", "", "AXTextArea", foreground._identify(12), 12)
        for signed, constructed in ((False, False), (True, True)):
            with self.subTest(signed=signed), \
                    patch.object(foreground, "_bundle_id", return_value="com.apple.Notes"), \
                    patch.object(foreground, "code_signed", return_value=signed), \
                    patch.object(foreground, "current", side_effect=front), \
                    patch.object(sys, "platform", "darwin"), \
                    patch.object(gate, "_executor", return_value=[sys.executable]), \
                    patch.object(subprocess, "Popen", side_effect=OSError) as constructor:
                try:
                    gate.perform("Notes", "Count", armed=True)
                except gate.UseRefused as refusal:
                    if not signed:
                        self.assertEqual(refusal.outcome, "wrong window")
                self.assertEqual(constructor.called, constructed)


if __name__ == "__main__":
    unittest.main()
