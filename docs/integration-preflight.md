# Integration preflight for PRs #1–#13

## Verified stack

The initial base is `main` at `6b7bfe362a24de5900117a7a25510a21b27ce4ff`. For every row after #1, the current base branch and exact base commit are the head branch and commit in the previous row. The initial Phase 6 remote checks found every PR open and mergeable with a clean merge state. The Phase 5C head was 22 commits ahead and zero behind `main`. The repository allows merge commits, squash and rebase, with automatic branch deletion disabled. GitHub reported `main` unprotected and no effective branch rules. Each review and passing check must be confirmed manually for the proposed sequence.

| PR | Head branch | Exact head | Phase files | Recorded CI |
| --- | --- | --- | ---: | --- |
| [#1](https://github.com/alisalemm22/portfolio-risk-lab/pull/1) | `fix/portfolio-calculations` | `dd081df27d30ed27d803804c8e7acce33151d8eb` | 5 | No hosted check |
| [#2](https://github.com/alisalemm22/portfolio-risk-lab/pull/2) | `research/phase-0-foundation` | `7bf34fca021675f5603aa6d99bc75f73cc911b89` | 7 | No hosted check |
| [#3](https://github.com/alisalemm22/portfolio-risk-lab/pull/3) | `research/phase-1a-execution` | `41451f28dcdc222ef4603b02d48591cb7e0d197b` | 10 | No hosted check |
| [#4](https://github.com/alisalemm22/portfolio-risk-lab/pull/4) | `research/phase-1b-reliability` | `aa23b4e5648dbfe85138b201ba3293f3cabce1b4` | 10 | [Passed](https://github.com/alisalemm22/portfolio-risk-lab/actions/runs/48199039739) |
| [#5](https://github.com/alisalemm22/portfolio-risk-lab/pull/5) | `research/phase-2a-risk-attribution` | `13be329a3097c311efa0e390f10a74348f24360d` | 9 | [Passed](https://github.com/alisalemm22/portfolio-risk-lab/actions/runs/48202105544) |
| [#6](https://github.com/alisalemm22/portfolio-risk-lab/pull/6) | `research/phase-2b-historical-stress` | `c24aa9d2cd67bb5aaaf86af7b45c927522c0c6e1` | 10 | [Passed](https://github.com/alisalemm22/portfolio-risk-lab/actions/runs/48203636818) |
| [#7](https://github.com/alisalemm22/portfolio-risk-lab/pull/7) | `research/phase-3a-factor-stress` | `3d2edc6a7dc4b5a19afb966f1f80094af8d82ff0` | 19 | [Passed](https://github.com/alisalemm22/portfolio-risk-lab/actions/runs/49008350630) |
| [#8](https://github.com/alisalemm22/portfolio-risk-lab/pull/8) | `research/phase-3b-reverse-stress` | `139c876f4eedb1ab4d5975437f4aad4c37ee82a5` | 12 | [Passed](https://github.com/alisalemm22/portfolio-risk-lab/actions/runs/49010180632) |
| [#9](https://github.com/alisalemm22/portfolio-risk-lab/pull/9) | `research/phase-4-etf-exposure` | `7de29c44fd24310cdce3b72067eb8329118a2fcd` | 10 | [Passed](https://github.com/alisalemm22/portfolio-risk-lab/actions/runs/49012336368) |
| [#10](https://github.com/alisalemm22/portfolio-risk-lab/pull/10) | `application/phase-5a-api` | `3394028e662326a9460cd7a65e0326162d2f5092` | 18 | [Passed](https://github.com/alisalemm22/portfolio-risk-lab/actions/runs/49214505929) |
| [#11](https://github.com/alisalemm22/portfolio-risk-lab/pull/11) | `application/phase-5b-dashboard` | `241fea511585b3f09ff6e94f902cfa79992843d5` | 34 | [Passed](https://github.com/alisalemm22/portfolio-risk-lab/actions/runs/49341215815) |
| [#12](https://github.com/alisalemm22/portfolio-risk-lab/pull/12) | `application/phase-5c-deployment` | `4a08afab2c1be17a4aee45dca05d7f52aca46487` | 32 | [Passed](https://github.com/alisalemm22/portfolio-risk-lab/actions/runs/49705896196) |
| [#13](https://github.com/alisalemm22/portfolio-risk-lab/pull/13) | `release/phase-6-final-audit` | [Reviewed PR head](https://github.com/alisalemm22/portfolio-risk-lab/pull/13/commits) | [Phase 6 diff](https://github.com/alisalemm22/portfolio-risk-lab/pull/13/files) | [Current checks](https://github.com/alisalemm22/portfolio-risk-lab/pull/13/checks) |

The 15, 22 and 37 offline tests for PRs #1, #2 and #3 passed in clean archives of their exact heads during Phase 6. Those three heads have no hosted check records.

Read the phase file counts as the difference from each current base, with cumulative scope obtained from `git diff --shortstat origin/main...release/phase-6-final-audit`. The changes move from portfolio calculations and reproducibility through the research engines, API, dashboard, deployment and audit. Shared files include portfolio validation, research metadata and the README. Always recheck the exact head and base on GitHub before acting.

## Ancestry rehearsal

The [rehearsal script](../scripts/rehearse_integration.sh) builds 13 deterministic two-parent merge commits in the Git object store. It verifies the starting `main`, checks the current merge base for each phase, runs Git's merge machinery and verifies that each merged tree equals the approved phase's tree. The integrated result preserves the original heads as ancestors. It does not update any branch or remote reference. Phase 6 GitHub Actions runs offline, CLI, restricted Compose, financial parity, browser, restart and image checks against a detached checkout of the rehearsed tree. Dependency checks use the identical lock file. [Rehearsal evidence](https://github.com/alisalemm22/portfolio-risk-lab/actions/runs/49709133146) · [Current release checks](https://github.com/alisalemm22/portfolio-risk-lab/pull/13/checks)

Use a full clone from the repository root to reproduce the rehearsal. The temporary worktree has its own working files. Run the [deployment checks](deployment.md#reproduce-a-result) there on a Docker host with cgroup v2.

```bash
git fetch origin main release/phase-6-final-audit
release_head="$(git ls-remote origin refs/heads/release/phase-6-final-audit | cut -f1)"
candidate="$(bash scripts/rehearse_integration.sh "$release_head")"
scratch="$(mktemp -d)"
git worktree add --detach "$scratch" "$candidate"
git diff --exit-code "$release_head" "$candidate"
git -C "$scratch" log --first-parent --oneline -14
```

In the scratch worktree with the release lock file installed, use the [offline commands](../README.md#test-and-reproduce). The generated commit ID differs from a future GitHub merge commit because the commit messages and signatures differ. Equal trees establish that the software inputs match. Reports intentionally record the exact checkout, so a fresh report from the official merge has a different Git identifier.

## Sequence after explicit approval

1. Record the authorized heads, current `main`, last green checks, review status and expected per-phase diff. Start with PR #1, currently targeting `main`. For PRs #1–#3, run the appropriate revision's offline tests in a separate clean checkout and record the result. Later PRs should have a fresh successful check on their proposed merge. Reinstall each changed dependency lock before testing.
2. Confirm the current PR has the authorized head and expected base. Use GitHub's **Create a merge commit** mode, or `gh pr merge "$parent_pr" --merge --match-head-commit "$parent_head"`. After the merge, fetch `main`, record the merge commit and verify that the approved head is an ancestor. Keep the original phase branches.
3. Retarget only the immediate child using GitHub or `gh pr edit "$child_pr" --base main`. The earlier base at this step was the approved parent head. Check its exact change list using the commands below, then rerun the tests and review the new check on that base.
4. Repeat in order from #1 through #13. Use the full deployment and browser suite when integrating Phase 5C and Phase 6. At the end, compare the integrated tree to the verified Phase 6 tree, confirm all heads are ancestors and wait for green `main` CI. Record the actual integration and CI commits before considering a tag. [Release checklist](release-1.0.md)

For each parent/child step in a Git Bash shell, substitute the full authorized values in `parent_head` and `child_head`. Set `child_pr` to the number of the immediate child.

```bash
git fetch origin main
gh pr view "$child_pr" --json baseRefName,headRefOid,mergeable,mergeStateStatus,statusCheckRollup
git merge-base --is-ancestor "$parent_head" origin/main
test "$(git merge-base origin/main "$child_head")" = "$parent_head"
git log --oneline "origin/main..$child_head"
git diff --stat "origin/main...$child_head"
diff -u <(git diff "$parent_head" "$child_head") <(git diff "origin/main...$child_head")
gh pr checks "$child_pr"
```

### Stop conditions and recovery

- Stop for an unexpected base or head, concurrent updates to `main`, a changed phase-only diff, a conflict or unexpected merge mode. An ordinary merge commit preserves the parent SHA and lets the child retain its original ancestry.
- Stop for an unavailable or failing critical check, a parity difference, unexpected API contract drift, or an unreviewed critical or fixable high image advisory. Use a new detached rehearsal at the proposed tree and identify the first affected phase before proceeding.
- If an authorized merge must be rolled back, pause the remaining stack and record the last verified tree. Prepare a separate revert branch from the current `main`. Use `git revert -m 1 <merge-commit>` on the affected merge commit, working newest to oldest if several dependent phases must be reverted. Resolve only reviewed conflicts, rerun tests and open a rollback PR subject to approval. Reverting preserves the original ancestry. If integration resumes, review a revert of the revert or a new corrective PR because Git may already see the original heads as merged. Keep the original refs and review history.

## Cross-phase checks

| Integration area | Risk and verification |
| --- | --- |
| Portfolio contracts | Verify ticker-keyed weights, initial capital drawdown, scored-window validation and finite results. Confirm adjusted-close inputs and next-open trade inputs remain separated. |
| Strategy and reliability | Regenerate fresh development/holdout reports on the integrated revision. Historical CLI freezes compare report provenance, including code/dependency revisions. API freezes depend on the exact configuration and calculation identity and on the deployment signing key. |
| Risk, stress and factors | Inspect the as-of cutoff, negative risk contributions, benchmark dates, asset P&L and mixed units. SciPy and numerical settings must be installed consistently before comparing solver results. |
| Coverage | Keep product data and licensing separate from synthetic regression inputs. An entirely missing row can bridge adjacent observations if no expected calendar is provided. ETF issuer mappings and effective/publication dates remain input assumptions. |
| Application and deployment | Confirm all nine sections, all ten API demos, uploads and safe downloads, process timeouts, safe worker-failure recovery, and valid holdout scoring after API restart with the same mounted signing key. Consult the [financial audit](financial-audit.md) and [security audit](security-audit.md). |
