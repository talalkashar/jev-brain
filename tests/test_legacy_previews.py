"""Consumers of the original SystemOne Python preview interfaces."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


class LegacyPreviewTests(unittest.TestCase):
    def test_computer_use_plan_and_dry_run(self):
        from systemone.computer_use import UsePlan, UseRefused, hands_argv, payload, perform, plan_use

        plan = plan_use(" Notes ", " Count windows ", armed=False)
        self.assertEqual(plan, UsePlan(mode="dry-run", target="Notes", request="Count windows"))
        self.assertEqual(plan_use(plan.target, plan.request, armed=True).mode, "armed")
        self.assertEqual(hands_argv("jev-run", plan), [
            "jev-run", "--expect", "Notes", "--target", "Notes", "--text", "Count windows",
        ])
        expected = dict(mode="dry-run", decision_maker="caller", hands="jev",
                        target="Notes", request="Count windows", started=False)
        self.assertEqual(payload(plan, started=False), expected)
        self.assertEqual(perform(" Notes ", " Count windows ", False), (0, expected))
        for target, request in ((None, "Count windows"), ("Notes", None), ("Mail", "Count windows")):
            with self.subTest(target=target, request=request), self.assertRaises(UseRefused):
                perform(target, request, False)
        with self.assertRaises(UseRefused):
            hands_argv("--act", plan)

    def test_read_only_install(self):
        from systemone.install import AGENTS, InstallError, PlannedWrite, apply_install, plan_install

        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            self.assertIn("cursor", AGENTS)
            with self.assertRaises(InstallError):
                plan_install(home, ["unknown"])
            item, = plan_install(home, ["cursor"])
            self.assertIsInstance(item, PlannedWrite)
            preview = apply_install(home, [PlannedWrite(item.path, item.content)], yes=False)
            self.assertIn(item.path.relative_to(home).as_posix(), preview)
            self.assertEqual(list(home.iterdir()), [])

    def test_mcp_tools_list(self):
        from systemone.mcp_server import (
            DEFAULT_PROTOCOL, DEFAULT_URL, INSTRUCTIONS, MAX_LINE_CHARS,
            SUPPORTED_PROTOCOLS, TOOLS, handle, serve_stdio,
        )

        self.assertIn(DEFAULT_PROTOCOL, SUPPORTED_PROTOCOLS)
        self.assertTrue(DEFAULT_URL and INSTRUCTIONS and MAX_LINE_CHARS > 0)
        message = dict(jsonrpc="2.0", id=3, method="tools/list")
        response = handle(message)
        self.assertEqual(response["result"]["tools"], TOOLS)
        self.assertTrue({"health", "decide"} <= {tool["name"] for tool in TOOLS})
        request = io.BytesIO((json.dumps(message) + "\n").encode())
        output = io.StringIO()
        with io.TextIOWrapper(request) as stream, patch("sys.stdin", stream), redirect_stdout(output):
            self.assertEqual(serve_stdio(), 0)
        self.assertEqual(json.loads(output.getvalue()), response)


    def test_mcp_stdio_preserves_embedded_text_streams(self):
        from systemone.mcp_server import serve_stdio

        request = '{"jsonrpc":"2.0","id":19,"method":"ping"}\n'
        expected = {"jsonrpc": "2.0", "id": 19, "result": {}}
        for read_ahead in (False, True):
            with self.subTest(read_ahead=read_ahead):
                stream = (io.TextIOWrapper(io.BytesIO(("ready\n" + request).encode()), encoding="utf-8")
                          if read_ahead else io.StringIO(request))
                output = io.StringIO()
                with stream, patch("sys.stdin", stream), redirect_stdout(output):
                    if read_ahead:
                        self.assertEqual(stream.readline(), "ready\n")
                    self.assertEqual(serve_stdio(), 0)
                self.assertEqual(json.loads(output.getvalue()), expected)


class SurfaceListTests(unittest.TestCase):
    """Names ported from the jev fork's sensitive-surface gate, and ordinary targets that stay allowed."""

    def test_named_apps_sites_and_codes_are_refused(self):
        from systemone.computer_use import sensitive_surface

        cases = {
            "banking": ("PayPal", "open Venmo", "Coinbase", "Wallet", "Wells Fargo"),
            "messages": ("Signal", "WhatsApp", "Telegram"),
            "password managers": ("Passwords",),
            "Mason or student records": ("ssbstudent.gmu.edu", "financial aid", "tuition", "degree evaluation"),
            "admin consoles": ("https://admin.google.com", "console.cloud.google.com", "platform.openai.com"),
            "login or MFA": ("type the verification code", "Duo Security", "two-factor", "accounts.google.com"),
        }
        for name, phrases in cases.items():
            for phrase in phrases:
                with self.subTest(phrase=phrase):
                    self.assertEqual(sensitive_surface("Safari", phrase), name)

    def test_ordinary_targets_are_allowed(self):
        from systemone.computer_use import sensitive_surface

        for target, request in (("Notes", "count the windows"), ("Finder", "open the Downloads folder"),
                                ("Calendar", "show next week"), ("System Settings", "turn on dark mode")):
            with self.subTest(target=target):
                self.assertIsNone(sensitive_surface(target, request))

    def test_common_names_inside_longer_words_are_refused(self):
        from systemone.computer_use import sensitive_surface

        cases = {
            "banking": ("bankofamerica.com", "BofA", "Amex", "American Express", "americanexpress.com"),
            "mail": ("Gmail", "hotmail.com", "ProtonMail"),
            "messages": ("Messages", "Messenger", "send a message"),
            "password managers": ("passwords", "type the password", "Password field"),
            "login or MFA": ("Google Authenticator", "authenticator", "Okta"),
        }
        for name, phrases in cases.items():
            for phrase in phrases:
                with self.subTest(phrase=phrase):
                    self.assertEqual(sensitive_surface("Safari", phrase), name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
