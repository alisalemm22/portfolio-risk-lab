"""Verify source provenance for an installed application without Git."""

import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src import research


class InstalledProvenanceTests(unittest.TestCase):
    def test_valid_build_revision_and_source_hash_without_git(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)
            calculator = b"financial calculation source\n"
            (source / "calculator.py").write_bytes(calculator)
            revision_file = source / "_build_revision"
            with patch.object(research, "__file__", str(source / "research.py")), patch.object(
                research.subprocess, "check_output", side_effect=FileNotFoundError,
            ):
                for revision, expected in ((None, None), ("manual build", None), ("a" * 40, "a" * 40)):
                    with self.subTest(revision=revision):
                        if revision is not None:
                            revision_file.write_text(revision + "\n", encoding="ascii")
                        observed = research.code_version(("calculator.py",))
                        self.assertEqual(observed["git_commit"], expected)
                        self.assertEqual(observed["source_sha256"], {
                            "calculator.py": hashlib.sha256(calculator).hexdigest(),
                        })
