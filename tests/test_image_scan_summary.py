"""Verify release scan policy without downloading an advisory database."""

import unittest

from scripts.image_scan_summary import summarize


class ScanPolicyTests(unittest.TestCase):
    def test_critical_is_blocked_with_or_without_an_available_fix(self):
        findings = [
            {"Severity": severity, "VulnerabilityID": f"fixture-{index}", "PkgName": "package",
             "FixedVersion": fixed}
            for index, (severity, fixed) in enumerate((
                ("CRITICAL", ""), ("CRITICAL", "2"), ("HIGH", ""), ("HIGH", "2"), ("UNKNOWN", "2"),
            ))
        ]
        result = summarize({"Results": [{"Class": "os-pkgs", "Vulnerabilities": findings}]})
        self.assertEqual([item["id"] for item in result["release_blockers"]],
                         ["fixture-0", "fixture-1", "fixture-3"])
        self.assertEqual(result["high_or_critical_advisories_by_package"]["package"],
                         ["fixture-0", "fixture-1", "fixture-2", "fixture-3"])
        self.assertEqual(result["totals"][-1], {"severity": "UNKNOWN", "count": 1, "fixable": 1})

    def test_missing_operating_system_inventory_cannot_pass(self):
        for targets in ([], [{"Class": "lang-pkgs"}]):
            with self.subTest(targets=targets), self.assertRaisesRegex(ValueError, "operating-system"):
                summarize({"Results": targets})
