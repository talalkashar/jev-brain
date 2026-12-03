"""Client maps /decide JSON onto .answers and .model, and surfaces server errors."""

import socket
import unittest

import srcpath  # side effect: put src/ on sys.path
from jev_brain.client import JevBrainClient, JevBrainError
from jev_brain.engine import MockEngine
from jev_brain.server import DecisionServer


class JevBrainClientTests(unittest.TestCase):
    def setUp(self):
        self.server = DecisionServer(MockEngine(), host="127.0.0.1", port=0)
        self.server.start()
        self.addCleanup(self.server.close)
        self.client = JevBrainClient(self.server.url, timeout=2)

    def test_legacy_mock_imports_share_the_current_implementations(self):
        from systemone.client import SystemOneClient
        from systemone.engine import MockEngine as LegacyEngine
        from systemone.server import DecisionServer as LegacyServer
        from systemone.questions import validate_questions, validate_state
        from systemone.cli import run
        from jev_brain import cli, questions

        self.assertIs(SystemOneClient, JevBrainClient)
        self.assertIs(LegacyEngine, MockEngine)
        self.assertIs(LegacyServer, DecisionServer)
        self.assertIs(validate_questions, questions.validate_questions)
        self.assertIs(validate_state, questions.validate_state)
        self.assertIs(run, cli.run)

    def test_system_one_returns_answers_and_model(self):
        decision = self.client.system_one(
            "hello",
            {"ok": {"type": "noul", "instructions": "Is this a test?", "criteria": None}},
        )
        self.assertEqual(decision.answers, {"ok": {"p": 0.5}})
        self.assertEqual(decision.model, "mock")
        self.assertIsInstance(decision.latency_s, (int, float))
        health = self.client.health()
        self.assertEqual(health["status"], "ok")
        self.assertTrue(health["mock"])

    def test_http_error_includes_the_server_string(self):
        with self.assertRaises(JevBrainError) as caught:
            self.client.system_one("x", ["not", "an", "object"])
        self.assertEqual(str(caught.exception), "questions must be an object")

    def test_connection_failure_raises(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        client = JevBrainClient(f"http://127.0.0.1:{port}", timeout=1)
        with self.assertRaises(JevBrainError) as caught:
            client.health()
        self.assertIn(str(port), str(caught.exception))


if __name__ == "__main__":
    unittest.main()
