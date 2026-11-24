from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from evald.errors import ErrorPolicy


class ErrorPolicyTests(unittest.TestCase):
    def test_quota(self) -> None:
        info = ErrorPolicy().classify("service_error", "You've reached your 5-hour usage limit")
        self.assertEqual(info.code, "quota")
        self.assertEqual(info.state, "blocked")
        self.assertEqual(info.error_class, "blocked_quota")
        self.assertTrue(info.retryable)
        self.assertEqual(info.cooldown_seconds, 18000)

    def test_auth(self) -> None:
        info = ErrorPolicy().classify("service_error", "Stored token was rejected; re-login required")
        self.assertEqual(info.code, "auth")
        self.assertEqual(info.error_class, "blocked_auth")
        self.assertTrue(info.requires_action)
        self.assertFalse(info.retryable)

    def test_network(self) -> None:
        info = ErrorPolicy().classify("agent_error", "connection reset by peer")
        self.assertEqual(info.code, "network")
        self.assertEqual(info.error_class, "blocked_network")

    def test_timeout_is_scored(self) -> None:
        info = ErrorPolicy().classify("timeout", "")
        self.assertEqual(info.code, "timeout")
        self.assertEqual(info.state, "scored")
        self.assertIsNone(info.error_class)
        self.assertFalse(info.retryable)

    def test_invalid_evaluator(self) -> None:
        info = ErrorPolicy().classify("invalid_evaluator", "")
        self.assertEqual(info.code, "evaluator")
        self.assertEqual(info.state, "failed")
        self.assertEqual(info.error_class, "invalid_evaluator")

    def test_unknown_service_error(self) -> None:
        info = ErrorPolicy().classify("service_error", "something odd happened")
        self.assertEqual(info.code, "service")
        self.assertEqual(info.state, "blocked")
        self.assertEqual(info.error_class, "service_unavailable")

    def test_custom_policy_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "policy.json"
            path.write_text(
                json.dumps({"classes": {"quota": {"cooldown_seconds": 42}}}),
                encoding="utf-8",
            )
            info = ErrorPolicy.from_file(path).classify("service_error", "usage limit")
            self.assertEqual(info.cooldown_seconds, 42)

    def test_no_agent_names_in_evald(self) -> None:
        root = Path(__file__).resolve().parents[1] / "evald"
        text = "\n".join(path.read_text(encoding="utf-8").lower() for path in root.glob("*.py"))
        for name in ("codex", "grok", "kimi", "zcode"):
            self.assertNotIn(name, text)


if __name__ == "__main__":
    unittest.main()
