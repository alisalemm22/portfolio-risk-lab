# Version 1.0 release candidate

Version 1.0 completes the planned research platform through audit and integration preparation. The versioned API continues at `/api/v1`. [Release candidate PR](https://github.com/alisalemm22/portfolio-risk-lab/pull/13)

## Release notes

- Portfolio performance runs against declared daily total-return proxy inputs with validated weights, dated evaluation and initial-wealth drawdown. Phase 6 fixes out-of-window price validation and rejects unrepresentable or overflowing results.
- Strategy research covers close signals and next-open execution, cost-matched buy-and-hold, rolling and expanding folds, parameter and cost sensitivity, and separate frozen holdout scoring.
- Portfolio risk research covers volatility attribution, correlations and concentration, historical replay, forward factor shocks, constrained reverse stress, and dated ETF issuer and sector exposure.
- FastAPI provides the authoritative calculations and provenance. Streamlit offers nine interactive sections, bounded upload templates and session-scoped report downloads.
- Two restricted Docker images support a loopback demo and optional access through an authenticated SSH tunnel. Phase 6 adds strict worker result validation, two signed operating system updates and a release scan gate for every critical finding. [Security audit](security-audit.md)
- Phase 6 also adds independent fixture calculations, refreshed market research, a full-stack Git rehearsal and learning and career material. [Research showcase](research-showcase.md) · [Technical handover](learning/README.md)

## Readiness record

| Stage | Evidence and status |
| --- | --- |
| Development | Implemented on `release/phase-6-final-audit`. Baseline 225 offline tests, candidate 232 offline tests, plus independent checks of nine CLI reports. The final PR records the exact revision and its evidence. [PR checks](https://github.com/alisalemm22/portfolio-risk-lab/pull/13/checks) |
| Local container deployment | Built and exercised on a clean GitHub-hosted Docker runner using the loopback/private deployment configuration and the simulated integrated tree. The local work environment verified a patched base image and native Chromium. Its Docker daemon lacks effective cgroup enforcement, so hosted CI is the container verification record. [Release rehearsal](https://github.com/alisalemm22/portfolio-risk-lab/actions/runs/49709133146) |
| Controlled remote access | The [deployment guide](deployment.md#access-from-another-computer) gives the supported SSH tunnel setup. A named operator can provision it on a trusted Docker host with a persistent mounted key. No remote host was provisioned for Phase 6. |
| Integration into `main` | Pending explicit approval. The ordered merge-commit sequence has been rehearsed without moving branches. [Integration preflight](integration-preflight.md) |
| Public deployment | Pending a separate decision and a verified public access boundary. No public deployment or release assets were published through Phase 6. |

Before approval, check the review, candidate's exact head, all three fresh CI jobs, complete scan archives and known residual risks. Record the final integration revision and a passing run on `main` once authorized. The data used for public-facing examples remains synthetic or published only as aggregates with provenance. Keep provider snapshots and deployment secrets private.

## Tag and publish after separate approval

After authorized integration, use a clean full checkout. Confirm GitHub Actions passed on the exact `main` commit and that it matches the reviewed source tree. Verify the tag is unused locally and remotely before creating it. Keep the versioned release notes and verification links with the draft release.

```sh
git fetch origin main --tags
release_sha="$(git rev-parse origin/main)"
git log -1 --oneline "$release_sha"
git ls-remote --tags origin refs/tags/v1.0.0
# Confirm the intended revision, green CI and no existing tag before continuing.
git tag -a v1.0.0 "$release_sha" -m "Portfolio Risk & Resilience Lab 1.0.0"
git push origin refs/tags/v1.0.0
gh release create v1.0.0 --verify-tag --draft \
  --title "Portfolio Risk & Resilience Lab 1.0.0" \
  --notes-file docs/release-1.0.md
```

Review the draft and publish only with the owner's approval. Use the rehearsal and CI links for evidence and the [release branch](https://github.com/alisalemm22/portfolio-risk-lab/tree/release/phase-6-final-audit) for candidate review. Document provider access limitations, unfixed image advisories, current pricing conventions and any host-specific deployment limits in release communications.
