# Integration preflight for PRs #1–#5

## Verified state

All five PRs are open. GitHub reported each as clean and mergeable against its current base. The remote branch tips and the PR base and head commits matched. The local commit graph confirms a single ancestor chain from `main` through Phase 2A, with two commits in PR #4. No PR or branch settings were changed.

| PR | Current base branch and commit | Head branch and commit | GitHub checks |
|---|---|---|---|
| [#1](https://github.com/alisalemm22/portfolio-risk-lab/pull/1) | `main` at `6b7bfe362a24de5900117a7a25510a21b27ce4ff` | `fix/portfolio-calculations` at `dd081df27d30ed27d803804c8e7acce33151d8eb` | None listed |
| [#2](https://github.com/alisalemm22/portfolio-risk-lab/pull/2) | `fix/portfolio-calculations` at `dd081df27d30ed27d803804c8e7acce33151d8eb` | `research/phase-0-foundation` at `7bf34fca021675f5603aa6d99bc75f73cc911b89` | None listed |
| [#3](https://github.com/alisalemm22/portfolio-risk-lab/pull/3) | `research/phase-0-foundation` at `7bf34fca021675f5603aa6d99bc75f73cc911b89` | `research/phase-1a-execution` at `41451f28dcdc222ef4603b02d48591cb7e0d197b` | None listed |
| [#4](https://github.com/alisalemm22/portfolio-risk-lab/pull/4) | `research/phase-1a-execution` at `41451f28dcdc222ef4603b02d48591cb7e0d197b` | `research/phase-1b-reliability` at `aa23b4e5648dbfe85138b201ba3293f3cabce1b4` | [Offline unit tests passed](https://github.com/alisalemm22/portfolio-risk-lab/actions/runs/48199039739/job/147946266843) |
| [#5](https://github.com/alisalemm22/portfolio-risk-lab/pull/5) | `research/phase-1b-reliability` at `aa23b4e5648dbfe85138b201ba3293f3cabce1b4` | `research/phase-2a-risk-attribution` at `13be329a3097c311efa0e390f10a74348f24360d` | [Offline unit tests passed](https://github.com/alisalemm22/portfolio-risk-lab/actions/runs/48202105544/job/147956748169) |

The Phase 2B baseline rerun at the Phase 2A tip passed all 68 offline tests. The repository permits merge commits and has automatic branch deletion disabled. GitHub reported no required status checks on `main` at preflight, so review and test checks are manual gates for the first three PRs.

## Sequence after explicit approval

1. Start with PR #1 against `main`. Check the current base, expected phase-only diff, reviews, and offline suite. Use a merge commit to keep the original head commit in `main`'s history.
2. Verify that `main` contains the approved head. Retarget only the immediate child to `main`. Check that its commit list and three-dot diff still contain only that phase, and rerun its tests and fixture commands on the proposed merged result. Keep the other PR bases and branches in place during review.
3. Repeat in order for PRs #2, #3, #4, and #5. Phase 2B can follow under separate approval once its Phase 2A base is integrated. The workflow introduced in PR #4 applies from that point. Preserve the historical branches and confirm the retargeted GitHub check before approving each next merge.

Use `git merge-base --is-ancestor <approved-head> <current-main>`, `git log --oneline <current-main>..<child-head>`, and `git diff --stat <current-main>...<child-head>` to inspect the ancestry and scope. If a squash or rebase merge is chosen, the original parent commit ID changes. Prepare a separate rebased child branch that replays only the commits after its original parent tip onto the new `main`. Verify the phase-only diff and tests there, then coordinate any proposed replacement or update of the PR under explicit approval. Direct retargeting after a squash can display earlier phases again or create conflicts.

## Cross-phase checks and known limits

There were no merge conflicts or suite regressions on the reviewed stack. Retargeting could still expose concurrent changes to `main`. Review the overlap in `README.md`, the live entry point in `src/main.py`, and the shared validation and research helpers in `src/portfolio.py` and `src/research.py`.

| Area | What reviewers should verify |
|---|---|
| Portfolio API and fixture | PR #1 moved callers to ticker-labeled weights. Confirm reordered columns still produce the same returns and the Phase 0 fixture still has returns of −5% and +5%, cumulative return −0.25%, and drawdown −5%. |
| Execution and reliability | Phase 0 and Phase 2A use adjusted closes for return analysis. PR #3's strategy CLI uses action-free, unadjusted open and close prices and moved execution out of the live script. Confirm next-open fills and the gross/net benchmark fixture. PR #4 resets capital at each fold, and distinct folds should remain separate in reports. |
| Frozen holdout provenance | PR #4 compares the saved development report to a recomputed report including the exact Git commit and dependency versions. A new merge commit or runtime version can invalidate an earlier report even when result fields would match. Run an already-frozen analysis on its recorded revision and environment. Exercise a fresh development/holdout pair when checking an integrated revision. |
| Attribution | PR #5 shares portfolio validation and requires the snapshot tickers to match the supplied weights exactly. Check the as-of cutoff, negative contributions, and undefined metrics on the attribution fixture. There is no issuer look-through or currency conversion. |
| Runtime and market data | CI installs unpinned numerical libraries and performs offline tests. Floating-point output or provider behavior can change across environments. A missing row can bridge multiple sessions into one apparent daily return. A local probe confirmed that January 2 and January 4 rows produced one 10% return with January 3 absent. Check real-market snapshots against an exchange calendar. |

One input-hardening issue was reproduced outside the fixtures. The Phase 0 runner accepted a JSON weight object with two `AAA` entries and retained the last value. The existing research CLIs use ordinary JSON decoding, so manually edited configurations can silently override a repeated field. The reviewed fixtures have unique keys. Duplicate-key rejection is a separate improvement and this preflight does not change the existing parsers.
