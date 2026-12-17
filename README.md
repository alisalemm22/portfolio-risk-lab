# Portfolio Risk & Resilience Lab 1.0.0 security evidence

This branch preserves the original scan archives from the successful `main` push workflow for the v1.0.0 source commit `a38efe1edab7328ed4166b5fe1ae07960f23d9f3`. The ZIPs contain the scanner reports, and `SHA256SUMS.txt` records their SHA-256 checksums. [Final CI run](https://github.com/alisalemm22/portfolio-risk-lab/actions/runs/49988802471)

| File | Evidence |
| --- | --- |
| `v1.0.0-container-scans.zip` | Trivy API and dashboard image reports, including package inventories. |
| `v1.0.0-python-dependency-scan.zip` | pip-audit report for 61 locked Python dependencies. |

Both image reports show zero critical findings, zero high findings with a listed fix and zero `CVE-2026-150246` findings. Each image still has 49 high findings with no listed fix. The Python dependency report lists zero known vulnerabilities. [Release](https://github.com/alisalemm22/portfolio-risk-lab/releases/tag/v1.0.0) · [Security and operating scope](https://github.com/alisalemm22/portfolio-risk-lab/blob/a38efe1edab7328ed4166b5fe1ae07960f23d9f3/docs/security-audit.md)

Download both archives and `SHA256SUMS.txt` to the same directory, then verify them with `sha256sum -c SHA256SUMS.txt`.
