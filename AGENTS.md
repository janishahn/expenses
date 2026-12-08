# expenses: Agent Instructions

Expenses is a private, self-hosted finance app. It must run well on hardware down
to a Raspberry Pi 4B, so avoid heavy dependencies, unbounded memory use, and
unnecessary background work.

## Project Rules

- Use `uv` for Python dependencies and commands.
- Keep configuration explicit. Use environment variables mainly for secrets and
  deployment-specific values.
- Preserve equivalent behavior for shared web features on desktop and mobile;
  the layouts may differ.
- Do not invent financial relationships or values. Keep exact amounts available
  in accessible text or data views when a visual display summarizes them.

## Project Documents

- For changes to the stable web visual system, read the relevant part of
  `DESIGN.md`. Current code and tests define feature behavior.
- For native iOS appearance or interaction changes, read `ios/DESIGN.md`.
- For browser tests, coverage, or test infrastructure, read `TESTING.md`.
- Update `README.md` only when its documented setup, behavior, or commands change.
- Open and merge pull requests with
  `git push -u origin HEAD && gh pr create --fill && gh pr merge --auto --squash`;
  GitHub merges once Fast tests pass. The PR title becomes the squash commit and
  the release notes source, so write it as a user-facing sentence. Do not edit
  `CHANGELOG.md` in feature PRs; the release writes it.
- Use `releasing.md` only when the user asks to prepare or publish a release.

## Localization

- Add German copy with every new user-facing message, including accessible names, validation errors, and empty states. Use formal Sie where the message addresses the reader.
- Web uses `t("English copy")` from `ui/src/i18n/messages.ts` with a matching key in `ui/src/i18n/de.json`. Use named placeholders for dynamic values and keep the same names in both languages.
- iOS uses SwiftUI localized text or `AppLanguage.text("English copy")` for a plain String and the German entry in `ios/ExpensesApp/ExpensesApp/Localizable.xcstrings`. Build in Xcode to extract new keys. System permission prompts belong in `InfoPlist.xcstrings`. Use positional format specifiers such as `%2$@` when German changes argument order.
- Server-owned messages use `translate()` or the API error handler and `src/expenses/core/de.json`. Keep names, financial values, API identifiers, and machine-readable fields intact.
- Use `uv run python -m expenses.cli.check_localization` for the focused catalog check. See `TESTING.md` for coverage.

## Verification

- For Python edits, run `uv run ruff check --fix <changed-files>` and
  `uv run ruff format <changed-files>`.
- Docs-only and isolated low-risk changes may use focused checks. Run
  `uv run fast-tests` for feature work, shared code or configuration changes,
  and code changes prepared for a pull request.
- When web behavior or layout changes, also run focused Playwright specs for
  each affected web layout.
- Before calling web or iOS UI work done, look at the affected screens in light
  and dark on each layout (`uv run ui-shots` for web, the simulator for iOS) and
  go through the review checklist in `DESIGN.md` or `ios/DESIGN.md`.
- To build, sign, and install the iOS app on the user's iPhone, run
  `uv run run-ios-device` (`--main` builds the latest `origin/main`). For other
  device builds, pass `-allowProvisioningUpdates` only while the Mac is
  unlocked. On a locked Mac, Xcode drops the signed-in Apple ID, so build from
  a cached profile instead.
- Shut down iOS simulators once you no longer need them
  (`xcrun simctl shutdown <udid>`), so none keep running in the background.
- Use `uv run full-tests` for release candidates, shared browser or startup
  infrastructure, or an explicit request. It includes `fast-tests`.
- After checks pass, repeat or broaden them only for relevant changes,
  failures, or unresolved concerns. State which checks ran and which did not.
