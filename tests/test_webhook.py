from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from evalkit.adapters import _write_webhook_outputs


class WebhookOutputTests(unittest.TestCase):
    def test_files_and_reply_are_written(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            body = json.dumps(
                {
                    "reply": "done",
                    "files": [
                        {"path": "hello.txt", "content": "hello eval\n"},
                        {"path": "src/app.ts", "content": "export const ok = true;\n"},
                    ],
                }
            )
            written = _write_webhook_outputs(workspace, body)
            self.assertEqual((workspace / "hello.txt").read_text(encoding="utf-8"), "hello eval\n")
            self.assertTrue((workspace / "src" / "app.ts").is_file())
            self.assertTrue((workspace / "RESPONSE.md").is_file())
            self.assertEqual(len(written), 3)

    def test_path_traversal_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            body = json.dumps({"files": [{"path": "../escape.txt", "content": "bad"}]})
            _write_webhook_outputs(workspace, body)
            self.assertFalse((workspace.parent / "escape.txt").exists())

    def test_plain_text_response(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            _write_webhook_outputs(workspace, "plain answer")
            self.assertEqual((workspace / "RESPONSE.md").read_text(encoding="utf-8"), "plain answer")


if __name__ == "__main__":
    unittest.main()
