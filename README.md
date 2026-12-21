# CodesWhat shared workflows and actions

CodesWhat repositories use this repo for reusable CI workflows, composite
actions and default issue forms. The published versions live on `main`.

Start with the [repository onboarding checklist](REPOSITORY_ONBOARDING.md)
when setting up a repository.

Using a [workflow](.github/workflows) or action for the first time? In the
[changelog](CHANGELOG.md), open the pull request for the latest promotion
to `main`. Open its merge commit and select **Browse files**. Check the
exact path from your `uses` line in that commit. For a workflow, look for
the YAML file. For an action, look for `action.yml` in the action directory.
Copy that commit’s full SHA after `@` in your `uses` line.

To update an existing pin, find the changelog
entry that describes the change you need. Open the pull request linked in
that entry’s heading and check **Files changed**.

If the heading has no link, open the
[merged promotions](https://github.com/CodesWhat/.github/pulls?q=is%3Apr+is%3Amerged+base%3Amain+head%3Adev%2Frepository-standards).
Several promotions can share a date. Open each candidate’s **Files changed**
tab and look for the one that added your entry to `CHANGELOG.md`.

If the promotion only updates documentation, keep your current pin.
If it changes the workflow or action itself, or a script it loads from the
pinned revision, use that promotion’s full merge commit SHA.

For scripts in your repository, update your own copy. For example,
`go-ci.yml` runs `scripts/ci/go-test.sh` from your checkout.

- [Changes gate](actions/changes-gate/README.md) skips expensive jobs when
  a pull request changes only files outside the paths you specify.
- [Tree receipt](actions/tree-receipt/README.md) reuses a successful check
  when a trusted push already verified the same Git tree.

## Community

[Ask a question about shared workflows and actions](https://github.com/CodesWhat/.github/issues/new?template=question.yml).
