"""Summarize a full Trivy image report and apply the release scan policy."""

from collections import Counter, defaultdict
import json
from pathlib import Path
import sys


def summarize(report):
    targets = report["Results"]
    if not any(target.get("Class") == "os-pkgs" for target in targets):
        raise ValueError("The Trivy report must include the image's operating-system package scan.")

    totals, fixable = Counter(), Counter()
    high_by_package = defaultdict(set)
    blockers = []
    for target in targets:
        for finding in target.get("Vulnerabilities") or []:
            severity = finding["Severity"]
            fixed_version = finding.get("FixedVersion") or None
            totals[severity] += 1
            fixable[severity] += bool(fixed_version)
            if severity in {"HIGH", "CRITICAL"}:
                high_by_package[finding["PkgName"]].add(finding["VulnerabilityID"])
            if severity == "CRITICAL" or (severity == "HIGH" and fixed_version):
                blockers.append({
                    "id": finding["VulnerabilityID"],
                    "package": finding["PkgName"],
                    "severity": severity,
                    "installed_version": finding.get("InstalledVersion"),
                    "fixed_version": fixed_version,
                })

    return {
        "totals": [
            {"severity": severity, "count": totals[severity], "fixable": fixable[severity]}
            for severity in sorted(totals)
        ],
        "high_or_critical_advisories_by_package": {
            package: sorted(advisories) for package, advisories in sorted(high_by_package.items())
        },
        "release_blockers": blockers,
    }


def main(path):
    summary = summarize(json.loads(Path(path).read_text(encoding="utf-8")))
    print(json.dumps(summary, indent=2))
    return int(bool(summary["release_blockers"]))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
