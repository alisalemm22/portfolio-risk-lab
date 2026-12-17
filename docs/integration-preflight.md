# Integration preflight for PRs #1–#9 and Phase 5A

## Verified state

All nine existing PRs are open. GitHub reported each as clean and mergeable against its current base. The remote branch tips and the PR base and head commits matched. The local commit graph confirms a single ancestor chain from `main` through Phase 4. No PR or branch settings were changed.

| PR | Current base branch and commit | Head branch and commit | GitHub checks |
|---|---|---|---|
| [#1](https://github.com/alisalemm22/portfolio-risk-lab/pull/1) | `main` at `6b7bfe362a24de5900117a7a25510a21b27ce4ff` | `fix/portfolio-calculations` at `dd081df27d30ed27d803804c8e7acce33151d8eb` | None listed |
| [#2](https://github.com/alisalemm22/portfolio-risk-lab/pull/2) | `fix/portfolio-calculations` at `dd081df27d30ed27d803804c8e7acce33151d8eb` | `research/phase-0-foundation` at `7bf34fca021675f5603aa6d99bc75f73cc911b89` | None listed |
| [#3](https://github.com/alisalemm22/portfolio-risk-lab/pull/3) | `research/phase-0-foundation` at `7bf34fca021675f5603aa6d99bc75f73cc911b89` | `research/phase-1a-execution` at `41451f28dcdc222ef4603b02d48591cb7e0d197b` | None listed |
| [#4](https://github.com/alisalemm22/portfolio-risk-lab/pull/4) | `research/phase-1a-execution` at `41451f28dcdc222ef4603b02d48591cb7e0d197b` | `research/phase-1b-reliability` at `aa23b4e5648dbfe85138b201ba3293f3cabce1b4` | [Offline unit tests passed](https://github.com/alisalemm22/portfolio-risk-lab/actions/runs/48199039739/job/147946266843) |
| [#5](https://github.com/alisalemm22/portfolio-risk-lab/pull/5) | `research/phase-1b-reliability` at `aa23b4e5648dbfe85138b201ba3293f3cabce1b4` | `research/phase-2a-risk-attribution` at `13be329a3097c311efa0e390f10a74348f24360d` | [Offline unit tests passed](https://github.com/alisalemm22/portfolio-risk-lab/actions/runs/48202105544/job/147956748169) |
| [#6](https://github.com/alisalemm22/portfolio-risk-lab/pull/6) | `research/phase-2a-risk-attribution` at `13be329a3097c311efa0e390f10a74348f24360d` | `research/phase-2b-historical-stress` at `c24aa9d2cd67bb5aaaf86af7b45c927522c0c6e1` | [Offline unit tests passed](https://github.com/alisalemm22/portfolio-risk-lab/actions/runs/48203636818/job/147961954603) |
| [#7](https://github.com/alisalemm22/portfolio-risk-lab/pull/7) | `research/phase-2b-historical-stress` at `c24aa9d2cd67bb5aaaf86af7b45c927522c0c6e1` | `research/phase-3a-factor-stress` at `3d2edc6a7dc4b5a19afb966f1f80094af8d82ff0` | [Offline unit tests passed](https://github.com/alisalemm22/portfolio-risk-lab/actions/runs/49008350630/job/150741204975) |
| [#8](https://github.com/alisalemm22/portfolio-risk-lab/pull/8) | `research/phase-3a-factor-stress` at `3d2edc6a7dc4b5a19afb966f1f80094af8d82ff0` | `research/phase-3b-reverse-stress` at `139c876f4eedb1ab4d5975437f4aad4c37ee82a5` | [Offline unit tests passed](https://github.com/alisalemm22/portfolio-risk-lab/actions/runs/49010180632/job/150747186158) |
| [#9](https://github.com/alisalemm22/portfolio-risk-lab/pull/9) | `research/phase-3b-reverse-stress` at `139c876f4eedb1ab4d5975437f4aad4c37ee82a5` | `research/phase-4-etf-exposure` at `7de29c44fd24310cdce3b72067eb8329118a2fcd` | [Offline unit tests passed](https://github.com/alisalemm22/portfolio-risk-lab/actions/runs/49012336368/job/150754360771) |

The Phase 5A baseline rerun at the Phase 4 tip passed all 157 offline tests. The repository permits merge commits and has automatic branch deletion disabled. GitHub reported no required status checks on `main` at preflight, so verify each review and test result before merging. PRs #1–#3 have no GitHub check runs listed.

Phase 5A starts from the exact PR #9 head on `application/phase-5a-api`. This preflight snapshot precedes publication of its PR. Check the Phase 5A PR's base, head, diff, and CI again before integration.

## Sequence after explicit approval

1. Start with PR #1 against `main`. Check the current base, expected phase-only diff, reviews, and offline suite. Use a merge commit to keep the original head commit in `main`'s history.
2. Verify that `main` contains the approved head. Retarget only the immediate child to `main`. Check that its commit list and three-dot diff still contain only that phase, and rerun its tests and fixture commands on the proposed merged result. Keep the other PR bases and branches in place during review.
3. Repeat for PRs #2 through #9 in numerical order. Phase 5A can follow under separate approval once Phase 4 is integrated. The workflow introduced in PR #4 applies from that point. Preserve the historical branches and verify a fresh check on every retargeted PR.

Use `git merge-base --is-ancestor <approved-head> <current-main>`, `git log --oneline <current-main>..<child-head>`, and `git diff --stat <current-main>...<child-head>` to inspect the ancestry and scope. If a squash or rebase merge is chosen, the original parent commit ID changes. Prepare a separate rebased child branch that replays only the commits after its original parent tip onto the new `main`. Verify the phase-only diff and tests there, then coordinate any proposed replacement or update of the PR under explicit approval. Direct retargeting after a squash can display earlier phases again or create conflicts.

## Cross-phase checks and known limits

There were no merge conflicts or suite regressions on the reviewed stack. Retargeting could still expose concurrent changes to `main`. Review the overlap in `README.md`, the live entry point in `src/main.py`, and the shared validation and research helpers in `src/portfolio.py` and `src/research.py`.

| Area | What reviewers should verify |
|---|---|
| Portfolio API and fixture | PR #1 moved callers to ticker-labeled weights. Confirm reordered columns still produce the same returns and the Phase 0 fixture still has returns of −5% and +5%, cumulative return −0.25%, and drawdown −5%. |
| Execution and reliability | Phase 0 and Phase 2A use adjusted closes for return analysis. PR #3's strategy CLI uses action-free, unadjusted open and close prices and moved execution out of the live script. Confirm next-open fills and the gross/net benchmark fixture. PR #4 resets capital at each fold, and distinct folds should remain separate in reports. |
| Frozen holdout provenance | PR #4 compares the saved development report to a recomputed report including the exact Git commit and dependency versions. A new merge commit or runtime version can invalidate an earlier report even when result fields would match. Run an already-frozen analysis on its recorded revision and environment. Exercise a fresh development/holdout pair when checking an integrated revision. |
| Attribution | PR #5 shares portfolio validation and requires the snapshot tickers to match the supplied weights exactly. Check the as-of cutoff, negative contributions, and undefined metrics on the attribution fixture. Its statistical risk estimates remain distinct from holdings-based issuer concentration. |
| Historical replay | PR #6 supports buy-and-hold and daily-rebalanced scenarios using adjusted closes. Check the initialization session, drawdown recovery, asset P&L reconciliation and documented benchmark policy. The replay applies declared exposures to historical changes, which may differ from positions actually held at the time. |
| Configuration and calendar checks | PR #7 rejects duplicate JSON keys and non-finite values, fixing the previously reproduced silent overwrite. Its optional session calendar detects entirely missing or unexpected rows. Without a calendar, coverage is unverified and a missing session can still bridge prices. An earlier probe without a calendar produced one apparent 10% daily return from January 2 and January 4 with January 3 absent. |
| Factor and reverse stress | PR #7 estimated the factor exposures used by PR #8, which reuses the factor snapshot loader and forward repricer. Check mixed factor units, infeasible targets, component reconciliation and the analytical reference. PR #8 adds SciPy. Reinstall dependencies for the retargeted revision. |
| ETF look-through and shocks | PR #9 uses stable issuer identifiers, a disclosure cutoff and bounded fund expansion. Check reconciliation of identified, unresolved and non-equity allocations and the handling of issuer overrides in sector shocks. Partial coverage affects the interpretation of overlap and portfolio P&L. ETF snapshots need separate effective and publication dates for point-in-time use. |
| Phase 5A API and environment | Install `requirements-lock.txt` under Python 3.12, then verify both CLI and API tests without provider access. Check the versioned OpenAPI contract, frozen holdout verification, strict in-memory validation, and consistency between API and direct engine results. Phase 5A CI uses the lock file. Keep restricted provider data outside the repository. |
