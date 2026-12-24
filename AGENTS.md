# Agent instructions for CodesWhat/.github

This repository is the organization's meta layer: community health defaults,
the repository onboarding checklist (`REPOSITORY_ONBOARDING.md`), reusable CI
workflows, the organization profile README and its generator, and the
contract tests that pin the shapes other repositories depend on.

## What lives here

- `.github/workflows/go-ci.yml`, `node-ci.yml`, `release-gate.yml`,
  `greptile-summon.yml`, `quality-report-aggregate.yml`,
  `main-is-released.yml`, `starchart-refresh.yml`: reusable workflows
  consumed by other CodesWhat repositories.
- `actions/changes-gate` and `actions/tree-receipt/{verify,record}`:
  composite actions consumers pin the same way. Each has its own README and
  contract test (`changes_gate_contract_test.py`,
  `tree_receipt_contract_test.py`).
- `.github/workflows/reusable-workflows-e2e.yml`: calls the reusable
  workflows and composite actions against the fixtures in
  `.github/tests/fixtures/e2e/` (scripts in `scripts/ci/`), so a broken
  contract fails here first. It skips release-gate, main-is-released,
  greptile-summon and starchart-refresh, which need releases or write
  access; those have script-level contract tests.
- `.github/workflows/security-scorecard.yml`: OpenSSF Scorecard with
  published results. Scorecard rejects run steps and unapproved actions in
  that job, so keep it to the four steps it has.
- `.github/tests/`: contract tests. These are the public API of the org's
  shared configs (the `greptile.json` shape, the quality-report v1 contract,
  the reusable CI inputs). Change a contract test and its consumers together,
  never one side alone.
- `fuzz/` and `.github/workflows/quality-fuzz.yml`: Atheris targets for the
  quality-report parser and artifact selector, plus a differential check
  against minimatch 10.2.6. The input logic is in `fuzz/harness.py` so
  `quality_fuzz_contract_test.py` can run it without atheris or node.
- `profile/`: the organization profile README plus generated SVG assets
  from `scripts/generate_profile_svg.py`. The untracked
  `profile/font_reference.svg` is user-owned; leave it alone.

## Rules that are specific to this repository

- Consumers pin the reusable workflows to frozen full commit SHAs. Treat
  every workflow change as breaking for pinned consumers: add new inputs
  with safe defaults, never repurpose an existing input, and let consumers
  adopt by rolling their pin deliberately.
- PRs target `dev/repository-standards`. `main` advances only through
  promotion PRs. Both branches have the same ruleset: changes need a PR with
  two approvals, a passing Standards Validation run and clean CodeQL results,
  so nothing is pushed to either one directly.
- Before promoting, account for released content:
  `git log --oneline origin/dev/repository-standards..origin/main` should list
  only the previous promotion's squash commit. Any other commit is content that
  landed on `main` directly; forward-port it to dev through a normal reviewed PR
  first, because the `ours` merge keeps dev's tree and silently drops it.
- Then reconcile on a branch cut from dev:
  `git merge -s ours origin/main -m "chore(sync): reconcile main before promotion"`.
  Open it as a PR into dev and merge it with `gh pr merge --merge`. A squash
  drops the link to `main`, and the promotion PR then conflicts. Once dev has
  that merge commit, open the promotion PR from dev to `main` and squash it.
  Anything a caller would notice gets a line under Unreleased in `CHANGELOG.md`
  in the PR that makes the change. Rename that heading to the date in the
  reconcile PR, and link the previous section to its promotion PR.
  Verify promotions with tree equality
  (`git diff --quiet origin/main origin/dev/repository-standards`), never
  commit ancestry.
- After opening a promotion PR, check its code scanning result before
  approving. `main`'s ruleset blocks merges on open alerts at high or above,
  and CodeQL here only analyzes pull requests, on `refs/pull/<n>/merge`, so a
  dev-branch query always returns 0 and proves nothing. Wait for both the
  Python and Actions analyses of the PR's current test merge commit, then count
  the open alerts on that ref. With `n` set to the promotion PR number, run
  this in bash. It must print 0:

  ```bash
  repo="repos/CodesWhat/.github"
  ref="refs/pull/$n/merge"
  if merge="$(gh api "$repo/pulls/$n" --jq .merge_commit_sha)" &&
    analyses="$(gh api --paginate \
      "$repo/code-scanning/analyses?ref=$ref&per_page=100")" &&
    jq -se --arg m "$merge" '
      ["/language:python", "/language:actions"]
      - [.[][] | select(.commit_sha == $m) | .category] == []' \
      <<<"$analyses" >/dev/null &&
    alerts="$(gh api --paginate \
      "$repo/code-scanning/alerts?state=open&ref=$ref&per_page=100")" &&
    [ "$(gh api "$repo/pulls/$n" --jq .merge_commit_sha)" = "$merge" ]; then
    jq -s '[.[][] | .rule | select(.security_severity_level == "high"
      or .security_severity_level == "critical" or .severity == "error")]
      | length' <<<"$alerts"
  else
    echo "check failed or an analysis of the merge commit is missing"
  fi
  ```

  Approve only at 0, at the head the check ran on, and run it again after any
  push. Fix each alert, or dismiss it with a reason once it's
  verified as a false positive. Never change the ruleset to get past it.
- There is no shared admission queue; pace hosted review and heavy CI with
  the maintainer directly. Add `review-ready` for a PR's first CodeRabbit
  review and request subsequent fix-batch reviews explicitly.
  Freeze pushes while review runs, read its output and verify the covered head.
  `.coderabbit.yaml` keeps default/dev targets but disables automatic review on
  ordinary pushes. Required review and protection remain effective.
- Approve ordinary dependency updates in the Renovate dashboard one at a time.
  This repo's wrapper targets `dev/repository-standards` and limits ordinary
  PRs/branches to one at a time and one new PR per hour. The shared preset is
  unchanged; urgent vulnerability updates keep their separate handling.
- Commits are plain Conventional Commits, `<type>(<optional scope>): <description>`,
  no emoji, no AI attribution trailers.
- Never weaken branch protection or rulesets to land a change.

## Validation

Run before pushing (the lefthook pre-push hook runs the same set):

```bash
bash scripts/validate.sh
```

That script mirrors the Standards Validation CI job: contract tests, Python
compile, YAML/JSON parse, markdownlint (with the separate profile config for
`profile/README.md`), and actionlint, shellcheck and zizmor when installed
locally. zizmor covers `.github/workflows/` and `actions/`, and
`scripts/lint_composite_actions.py` runs shellcheck over every composite
action's `run` blocks, since actionlint skips `action.yml`. Standards
Validation has a second CodeQL job for the `actions` language, separate from
the Python one so the ruleset's existing check name and category stay put.
