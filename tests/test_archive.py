from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from evalkit.archive import archive_paths


class ArchiveTests(unittest.TestCase):
    def test_moves_directory_and_writes_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "run-A"
            source.mkdir()
            (source / "run-record.json").write_text('{"ok": true}\n', encoding="utf-8")
            manifest = archive_paths([source], root / "archives")
            self.assertFalse(source.exists())
            self.assertEqual(manifest["entries"][0]["status"], "moved")
            target = Path(manifest["entries"][0]["target"])
            self.assertTrue((target / "run-record.json").is_file())
            self.assertTrue((root / "archives" / manifest["archived_at"] / "manifest.json").is_file())

    def test_copy_keeps_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "report.md"
            source.write_text("hello\n", encoding="utf-8")
            manifest = archive_paths([source], root / "archives", copy=True)
            self.assertTrue(source.is_file())
            self.assertEqual(manifest["entries"][0]["status"], "copied")


if __name__ == "__main__":
    unittest.main()
