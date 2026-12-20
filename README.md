# CodesWhat shared workflows and actions

CodesWhat repositories use this repo for reusable CI workflows, composite
actions and default issue forms. The published versions live on `main`.

Start with the [repository onboarding checklist](REPOSITORY_ONBOARDING.md)
when setting up a repository.

To pin a [workflow](.github/workflows) or action, find the change you need
in the [changelog](CHANGELOG.md). Open the pull request linked in that
heading and copy its full merge commit SHA after `@` in your `uses` line.
If the latest dated heading has no link yet, open the
[merged promotions](https://github.com/CodesWhat/.github/pulls?q=is%3Apr+is%3Amerged+base%3Amain+head%3Adev%2Frepository-standards)
and find the PR for that date. Check its changelog diff if several merged
on the same day.

- [Changes gate](actions/changes-gate/README.md) skips expensive jobs when
  a pull request changes only files outside the paths you specify.
- [Tree receipt](actions/tree-receipt/README.md) reuses a successful check
  when a trusted push already verified the same Git tree.

## Community

For setup questions about these shared workflows and actions,
[open a question](https://github.com/CodesWhat/.github/issues/new?template=question.yml).
