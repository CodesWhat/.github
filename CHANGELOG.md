# Changelog

Each dated section links to a promotion to `main`. To adopt a workflow or action
change, pin its promotion’s full merge commit SHA. Documentation updates
alone don’t require a new pin. Repositories read the Renovate preset from
`main`, so a preset change applies on their next Renovate run.

## 2026-12-28 ([#151](https://github.com/CodesWhat/.github/pull/151))

- Every failure message from the released tag check says to rerun it if the tag
  is already on GitHub. The prerelease one also names `allow-prerelease` as an
  option. What passes and fails hasn't changed.

## 2026-12-28 ([#148](https://github.com/CodesWhat/.github/pull/148))

- When the released tag check finds no tags, it says to push the tag only if it
  isn't on GitHub yet, then rerun. The tag may have landed after the run started.
- The [reporting guide](decisions/quality-reporting.md) no longer calls 90 days
  the minimum retention in its risks list. It's the default.

## 2026-12-27 ([#145](https://github.com/CodesWhat/.github/pull/145))

- The released tag check says to push the tag and rerun when a repository has no
  tags yet. It only said not to call the workflow.
- The bug form's environment example has a line for the browser.
- The [reporting guide](decisions/quality-reporting.md) says 90 days is the
  default retention, and `retention_days` changes it.

## 2026-12-27 ([#142](https://github.com/CodesWhat/.github/pull/142))

- The release gate rejects a `workflow-files-json` that holds more than one JSON
  document. Before, some listed workflows could go unchecked.
- A push run of the released tag check now checks the commit that was pushed. A
  later tagged push can't turn it green anymore.
- That check now waits for a release tag even if `main` already has another tag,
  such as `latest` or an rc, or the repository has no tags yet. Private
  repositories still have to rerun it, since the wait can't fetch their tags.
- [changes-gate](actions/changes-gate) runs the job when the PR now targets a
  different branch than the event it's running for. A rerun after a retarget
  could skip a job it shouldn't.
- The quality report ignores target results when their download fails, so it ends
  as `error`. It could say `passed` before.
- Quality report validation rejects a report with more targets than expected, or
  with missing targets and no error.
- The star chart refresh now fails if `git status` fails or the chart path is
  gitignored. It used to say the chart was unchanged.
- The [onboarding checklist](REPOSITORY_ONBOARDING.md) says how to summon
  Greptile on pull requests from forks.

## 2026-12-27 ([#139](https://github.com/CodesWhat/.github/pull/139))

- The bug form's version field asks for a page URL too, so website reports have
  something to put there.
- The [onboarding checklist](REPOSITORY_ONBOARDING.md) says when the final
  dependency install and production build apply.
- The release tag check in that list matches the commit exactly, so a tag with
  the SHA in its name no longer counts.

## 2026-12-24 ([#136](https://github.com/CodesWhat/.github/pull/136))

- [quality-report](quality-report/v1) target results with a native numerator
  larger than the denominator are now rejected by name. Before, one could pass,
  or stop the whole report from being written.
- A quality report with both failed and flaked targets now has the outcome
  `failed`. It used to say `flaked`.
- The quality-report schema now rejects line breaks in text fields, which the
  validator already did.
- Quality report summaries show target names, diagnostics and errors as code, so
  GitHub no longer drops text like `<nil>`. They also say when a run had no
  scored mutants.
- The [reporting guide](decisions/quality-reporting.md) covers what the calling
  job needs, and why a badge has to check `outcome` too.
- The issue chooser links to the [security policy](SECURITY.md). GitHub was
  dropping the old email link. The bug and question forms point to private
  reporting first, and the bug form works for websites.
- The [onboarding checklist](REPOSITORY_ONBOARDING.md) checks release tags on
  the remote. The old command missed lightweight tags and accepted any annotated
  tag.

## 2026-12-24 ([#133](https://github.com/CodesWhat/.github/pull/133))

- The [tree-receipt example](actions/tree-receipt/README.md) gives its build
  job `contents: read`. Without it, checkout fails in a private
  repository. If you copied the example there, add the permission.
- The [onboarding checklist](REPOSITORY_ONBOARDING.md) says which branch to tag
  for stable releases and prereleases.
- [changes-gate](actions/changes-gate/README.md) now runs the job for patterns
  with a backslash, and for upper-case names against a negated class like
  `[!a-z]*`. Both could wrongly skip it before.
- Corrected the `release-gate.yml` `target-sha` description. It takes one
  successful push run of each listed workflow.
- Corrected the star chart dispatch example, which wasn't valid as written, and
  noted that a tag trigger has to pass `branch` explicitly.
- The [tree-receipt README](actions/tree-receipt/README.md) now says a reusable
  workflow called from `push` or `pull_request` can reuse a result.

## 2026-12-23 ([#130](https://github.com/CodesWhat/.github/pull/130))

- Updated setup-node to v7.2.0, codeql-action to v4.39.6 and harden-runner to
  v2.24.0. If you call `node-ci.yml` in block mode, allow
  `raw.githubusercontent.com:443`. setup-node uses it when the GitHub API can't
  return the Node version list.
- The [onboarding checklist](REPOSITORY_ONBOARDING.md) says which section 2
  items apply to every repository. It also explains when to use the default
  security policy and when to add your own.

## 2026-12-21 ([#126](https://github.com/CodesWhat/.github/pull/126))

- **Documentation only.** The [pinning guide](README.md) shows how to check
  the workflow or action path at the exact commit you plan to pin.

## 2026-12-20 ([#122](https://github.com/CodesWhat/.github/pull/122))

- **Documentation only.** The profile’s “Browse the tools” link opens the
  [catalogue](https://codeswhat.com/#specimens) directly. The [pinning guide](README.md)
  explains when to keep your current pin.

## 2026-12-20 ([#118](https://github.com/CodesWhat/.github/pull/118))

- **Documentation only.** The [tree receipt guide](actions/tree-receipt/README.md)
  explains why a failed verifier still fails the example’s final gate after a
  successful build.

## 2026-12-20 ([#115](https://github.com/CodesWhat/.github/pull/115))

- The issue chooser lists shared workflows, actions and project help.
  The question form explains when to use Discussions.
- The [pinning guide](README.md) shows how to match a changelog entry to
  its promotion when several pull requests merged on the same day.

## 2026-12-20 ([#112](https://github.com/CodesWhat/.github/pull/112))

- The question form now tells you where to ask about shared workflows and
  actions without sending you back to the README.
- The organization profile links to the project catalogue under “Browse the tools”.

## 2026-12-20 ([#109](https://github.com/CodesWhat/.github/pull/109))

- The organization profile now has a direct email link below the artwork.
- You can ask a question before installing a tool or trying any commands.
  The question form makes prior steps optional.

## 2026-12-20 ([#106](https://github.com/CodesWhat/.github/pull/106))

- The [repository guide](README.md) links to the setup checklist and action
  examples. The question form now directs open questions to Discussions
  where available.

## 2026-12-14 ([#102](https://github.com/CodesWhat/.github/pull/102))

- `quality-report-aggregate.yml`: emoji ranges next to a class like
  `[:alpha:]` in a `result_artifact_pattern` match the way minimatch does.

## 2026-12-14 ([#99](https://github.com/CodesWhat/.github/pull/99))

- `quality-report-aggregate.yml`: a `result_artifact_pattern` with an emoji in
  brackets, like `[😀]`, matches the way minimatch does.

## 2026-12-14 ([#97](https://github.com/CodesWhat/.github/pull/97))

- `quality-report-aggregate.yml`: a result file with very deep nesting, huge
  numbers or text that isn't valid Unicode is reported as an error. It used to
  crash the aggregator before it finished writing the report. Counts above
  2^53 - 1 are now rejected. SHA-pinned callers get this when they roll their
  pin.
- `quality_report.py validate`: a non-text `kind` or a malformed URL fails with
  a clear message instead of a traceback.
- Added fuzzing for the quality-report parser and the artifact pattern matcher,
  plus a check that compares the matcher with real minimatch 10.2.6.
- `dev/repository-standards` has the same ruleset as `main`, so the sync before
  a promotion goes through a pull request.
- Added this changelog.

## 2026-12-14 ([#93](https://github.com/CodesWhat/.github/pull/93))

No workflow or action that callers pin has changed.

- Added OpenSSF Scorecard, CodeQL for GitHub Actions, and a pull request
  workflow that runs the shared workflows against small fixtures.
- zizmor and shellcheck now cover the composite actions.

## 2026-12-14 ([#91](https://github.com/CodesWhat/.github/pull/91))

- Updated setup-go to v7.1.0, codeql-action to v4.39.5, qlty-action to v2.8.1,
  harden-runner to v2.23.0 and zizmor-action to v0.9.2. The newer zizmor can
  report findings the old one didn't.

## 2026-12-08 ([#90](https://github.com/CodesWhat/.github/pull/90))

- Renovate preset: digest updates with no release timestamp no longer stay
  pending forever.

## 2026-12-07 ([#88](https://github.com/CodesWhat/.github/pull/88))

- Renovate preset: npm updates wait 14 days. An inherited preset had cut that
  to 3.
- `main-is-released.yml`: tag checks no longer pipe into `grep -q`. Results are
  the same.

## 2026-11-27 ([#85](https://github.com/CodesWhat/.github/pull/85))

- `quality-report-aggregate.yml`: `result_artifact_pattern` follows minimatch
  10.2.6 default options, extglob included. Patterns past the work limits fail
  with an error.

## 2026-11-26 ([#81](https://github.com/CodesWhat/.github/pull/81))

- `main-is-released.yml`: passes when any tag on HEAD is a release tag.
- `release-gate.yml`: reads up to 1,000 runs, the most the API returns.
- `quality-report-aggregate.yml`: counts only artifacts from the current
  attempt. "Re-run failed jobs" now reports incomplete, so rerun all jobs.
- `starchart-refresh.yml`: API calls retry with timeouts, and the push rebases
  and retries.

## 2026-11-24 ([#79](https://github.com/CodesWhat/.github/pull/79))

- Updated harden-runner to v2.22.4 and codeql-action to v4.39.3.

## 2026-11-24 ([#76](https://github.com/CodesWhat/.github/pull/76))

- Added the `actions/tree-receipt` composite actions, and fixed
  `actions/changes-gate` so an error means the gated job runs.

## 2026-11-22 ([#71](https://github.com/CodesWhat/.github/pull/71))

- `node-ci.yml`: the `node-version` default is 26, up from 24.
- Added the `actions/changes-gate` composite action.

## 2026-11-18 ([#66](https://github.com/CodesWhat/.github/pull/66))

- `go-ci.yml` and `node-ci.yml`: new optional `artifact-namespace` input, empty
  by default.

## 2026-11-18 ([#64](https://github.com/CodesWhat/.github/pull/64))

- quality-report: oversized numbers are reported as contract errors, and
  fast-check failures need both `seed` and `path`.

## 2026-11-17 ([#62](https://github.com/CodesWhat/.github/pull/62))

- Updated zizmor-action to v0.8.1, codeql-action to v4.39.2 and qlty-action to
  v2.5.0. Callers that run the workflow-security job in block mode must allow
  `pypi.org:443` and `files.pythonhosted.org:443`.

## 2026-10-31 ([#59](https://github.com/CodesWhat/.github/pull/59))

- Updated harden-runner to v2.22.3, which fixes DNS failures on hosted runners.

## 2026-10-26 ([#56](https://github.com/CodesWhat/.github/pull/56))

- Every workflow runs on `ubuntu-26.04`. Python is 3.14 on that image, and
  native builds and system packages can behave differently.

Earlier promotions are listed in the
[merged pull requests to main](https://github.com/CodesWhat/.github/pulls?q=is%3Apr+is%3Amerged+base%3Amain).
