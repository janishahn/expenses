# Releasing Expenses

Only release when the user asks. A release publishes the container image, and
self-hosted instances that track the latest release update to it.

## Release

1. Write `CHANGELOG.md` `[Unreleased]` from the PR titles merged since the
   previous tag: `git fetch --tags origin && git log --format=%s <previous-tag>..origin/main`.
   Keep operator-visible behavior, setup, API, workflow, and dependency changes;
   skip internal chores. Follow the style of the existing sections. Leave the
   change uncommitted.
2. Run `uv run release X.Y.Z` with the next Semantic Versioning number. It
   creates `release/X.Y.Z` from `origin/main`, sets the version in
   `pyproject.toml`, runs `uv lock`, moves `[Unreleased]` into a dated
   `[X.Y.Z]` section with updated compare links, commits `Release X.Y.Z`, opens
   the release PR, and starts the Full tests workflow on the branch. It refuses
   an empty `[Unreleased]`.
3. Once Full tests pass on the PR's head, merge with
   `gh pr merge --auto --squash`. Fix a product failure in its own PR, run
   `git fetch origin main && git merge origin/main` on the release branch, push,
   and run Full tests again
   (`gh workflow run full-tests.yml --ref release/X.Y.Z`). Report an
   infrastructure failure separately.

## Publish

Merging a version without a `vX.Y.Z` tag starts the Release workflow on `main`.
It builds, smoke-tests and pushes the image, then creates the tag and the GitHub
Release, marked latest, with the matching changelog section as notes. Confirm
that the run succeeds.

If the run fails, fix the cause in a PR and run the workflow again on `main`
(`gh workflow run release.yml --ref main`). To push the latest release's image
again, run it on its tag (`--ref vX.Y.Z`). Do not tag by hand.

Do not edit published release notes. Record corrections in the next release.
