import json
import subprocess
import sys
import tomllib
import unittest

from test_cli import ROOT, _env


class AliasTests(unittest.TestCase):
    def test_console_aliases_and_old_module_commands(self):
        entries = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["scripts"]
        for name, module, args in (("systemone", "cli", ["--version"]),
                                   ("systemone-mcp", "mcp_server", [])):
            target, function = entries[name].split(":")
            new_name = name.replace("systemone", "jev-brain")
            for invocation in (["-c", f"from {target} import {function}; {function}()"],
                               ["-m", "systemone." + module]):
                with self.subTest(alias=name, invocation=invocation):
                    proc = subprocess.run([sys.executable, *invocation, *args], env=_env(),
                                          input='{"jsonrpc":"2.0","id":1,"method":"ping"}\n',
                                          text=True, capture_output=True, check=True)
                    self.assertEqual(proc.stderr.splitlines(), [f"{name} is deprecated. Use {new_name}."])
                    if args:
                        self.assertTrue(proc.stdout.startswith("jev-brain "))
                    else:
                        self.assertEqual(json.loads(proc.stdout)["result"], {})

    def test_legacy_armed_preview_checks_foreground_before_launch(self):
        from unittest.mock import patch

        from jev_brain import computer_use, foreground
        from systemone.computer_use import UseRefused, perform

        window = foreground.Window("Mail", "Inbox", "", "AXWindow", "com.apple.mail", 123)
        with (
            patch.object(computer_use.sys, "platform", "darwin"),
            patch.object(foreground, "current", return_value=window) as observe,
            patch.object(subprocess, "Popen", side_effect=AssertionError("unexpected process launch")),
            patch.object(computer_use, "_executor") as executor,
        ):
            with self.assertRaises(UseRefused) as refusal:
                perform("Notes", "Count windows", armed=True)
            self.assertEqual(refusal.exception.outcome, "sensitive")
            observe.assert_called_once_with()
            executor.assert_not_called()
