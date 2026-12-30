# Testing

This document is the authoritative testing policy for Expenses. Product planning or redesign working documents do not define test coverage.

## Commands

```bash
uv run fast-tests
uv run full-tests
```

`fast-tests` is the gate for feature work, shared code or configuration changes, and code changes prepared for a pull request. Docs-only and isolated low-risk local changes may use focused checks. The gate runs Ruff, the ty type checker, the import layer check, catalog validation, the backend test suite, frontend lint, and the TypeScript/Vite production build with its bundle size budget concurrently, with the backend tests distributed across CPU cores by pytest-xdist.

When web behavior or layout changes, pair the gate with focused Playwright specs for each materially distinct affected layout. Do not escalate to the complete matrix because a diff is large or a page was redesigned. After checks pass, repeat or broaden them only for relevant changes, failures, or unresolved concerns.

Reserve `full-tests` for release candidates, changes to shared browser/runtime infrastructure whose risk spans most routes (such as authentication bootstrap, Playwright fixtures, migrations/startup, or global navigation), or an explicit request. It runs the fast gate and then the complete Playwright suite in a single invocation. On every pull request, the **Fast tests** workflow runs the fast gate and then a browser smoke set: the critical journeys and the desktop and mobile layout audits. The **Full tests** workflow runs nightly and on demand; it skips the fast gate and splits the complete Playwright suite across four parallel shards. A failed nightly run opens the issue **Nightly Full tests are failing**, or comments on it while it is open; close the issue once `main` passes again. Every Playwright worker boots its own backend through the fixtures in `ui/tests/fixtures.ts`: a fresh temporary SQLite data directory, applied migrations, and FastAPI on a free local port serving the built `ui/dist` application and API on one origin. It never reuses a developer server or database.

Worker count scales with CPU cores, so spec files run concurrently while tests within a file stay serial against their worker's database by default. Long files whose tests are fully self-sufficient (read-only checks, or every test provisions its own data through the API) opt into per-test distribution with `test.describe.configure({ mode: "parallel" })`; a file may only opt in when no test depends on data or state left by an earlier test in that file. Test and assertion timeouts are set above the Playwright defaults because browser startup and paint slow down while many workers share one machine, and `reportSlowTests` flags any file that grows past two minutes so it can be split or opted into parallel mode before it caps the run again. The desktop and mobile auth specs each run first-run setup on a pristine instance; every other project bootstraps its worker's backend once and shares that authenticated storage state. Each worker's server also starts a stub OpenAI-compatible AI backend (`tests/e2e_ai_provider.py`), and the worker turns every AI feature on with it. It also answers market data (symbol lookup, prices, and logos) from the offline stub in `tests/e2e_market_provider.py`, which knows a few fictitious securities, so portfolio tests never reach the network. The run produces one HTML report covering all projects.

Install all browser binaries once after cloning or updating Playwright:

```bash
npm --prefix ui run test:e2e:install
```

Focused browser commands run from `ui/` after `npm run build`:

```bash
npm run test:e2e -- --project=desktop-chromium
npm run test:e2e -- --project=mobile-webkit
npm run test:e2e -- --project=critical-desktop-firefox
npm run test:e2e -- --project=critical-desktop-webkit
npm run test:e2e -- --project=critical-mobile-chromium
npm run test:e2e:ui
npm run test:e2e:headed
```

Visual baselines exist for macOS (`darwin`) and Linux. On macOS, screenshot tests hide scrollbars so the system scrollbar preference cannot change the captured content width. Layout and interaction tests use the browser defaults. Regenerate the macOS files locally with `--update-snapshots`. For the Linux files, run the **Full tests** workflow on the branch with `update_snapshots` checked, then copy the files from its `visual-baselines-linux` artifact into `ui/tests/`.

## iOS contract

The iOS tests decode real API responses with the app's own decoder. `uv run export-ios-fixtures` seeds a throwaway backend with the mock data, the stub AI backend, and the offline market data, calls every path the iOS client uses, and writes each JSON answer to `ios/ExpensesApp/Fixtures/` (not committed). It fails when the client calls a path that has neither a fixture nor a reason in its `NO_FIXTURE` list. Then run the `ExpensesAppTests` target:

```bash
uv run export-ios-fixtures
xcodebuild test -project ios/ExpensesApp/ExpensesApp.xcodeproj -scheme ExpensesApp \
  -destination "platform=iOS Simulator,name=iPhone 17" -derivedDataPath ios/DerivedData
```

The test fails when a fixture has no decode check or a check has no fixture. The export also writes `amount_inputs`, a generated table of amount texts with the cents the CSV importer reads from each. Every iOS amount field must read those cents or reject the text, and `tests/test_csv_utils.py` holds the web amount field to the same table. `AppRulesTests` in the same target pins the formatting, amount parsing, Assistant link and image, download name, API date, and app lock rules. `LargeTextAmountTests` shows the Dashboard and the ledger in German at the largest text size on a 375-point-wide screen, scrolls through them, and reads the amounts from the rendered pixels with text recognition, so a clipped or truncated amount fails even though its accessibility label is complete. When the workflow fails, it prints the failure and uploads the result bundle, which holds a screenshot of every page the test read. The **iOS tests** workflow runs both steps on `macos-latest`, whose Xcode can be a major version behind the one the app is built with, so keep long SwiftUI modifier chains split into named pieces. It runs for every pull request, merge queue, and push to `main`, and passes without building when nothing under `ios/`, `src/expenses/`, `alembic/`, `alembic.ini`, the dependency files, the test stubs, or the workflow changed.

## Policy

Expenses keeps a small test suite. A check that a static tool can make belongs in that tool, and a test protects behavior that the tools cannot see.

### Static checks

- ty type-checks `src` and reports no errors. Fix a reported error instead of suppressing it; use `# ty: ignore[rule]` only where the code is correct and the checker cannot see it. ty is pinned to an exact version because its releases before 1.0 can change results; fix any new errors in the same change that updates the pin.
- Ruff adds rules for likely bugs, async code, string-built SQL, server-clock dates where `local_today()` or `local_now()` belongs, commented-out code, blanket suppressions, swallowed exceptions, stray prints, and unused arguments. A function may branch at most 25 ways; split a function that grows past that instead of suppressing the rule.
- ast-grep checks project rules from `lint-rules/` that the other linters cannot express, such as dividing cents with `/`.
- ast-grep, Oxlint, and the CSS check reject comments and docstrings in Python, Swift, and the web app; only tool directives stay, and docstrings that code reads at runtime, such as Assistant tool descriptions, carry `# ast-grep-ignore: no-docstrings`.
- `lint-imports` orders every backend package in layers, from top to bottom: `cli`; `app`; `api` and the `recurrence` scheduler; `ai`, `exporters`, `importers`, and `reports`; `services`; `auth`, `infra`, and `schemas`; `db`; `core`. A module never imports from a layer above it, and packages that share a layer never import each other.
- Oxlint, TypeScript strict mode, and the local design rules check the web app. The build also type-checks the Playwright configuration, specs, and helpers. Lint warnings fail the gate like errors. Oxlint runs with type information, so it also flags unhandled promises and switches that miss a case. It also checks keyboard access, import cycles, and branching; the same limit of 25 applies, and older components above it carry a disable comment.
- Localization checks require German entries for literal backend `translate()` calls, HTTP error details, and registered iOS catalog keys, and check that web, backend, and iOS translations preserve placeholders. TypeScript checks web message keys and variables, and Oxlint checks literal JSX copy in visible text and named accessible or display props. The Linux gate also checks simple iOS UI literals in `AppLanguage.text`, `Text`, `Label`, `Button`, `navigationTitle`, and `accessibilityLabel` against the catalog. Build iOS in Xcode to register new keys, including interpolated and other complex Swift expressions.
- Ruff and Oxlint reject skipped, expected-to-fail, and focused tests. Fix a failing test, or delete it when the policy below no longer keeps it.
- Do not write a test that only repeats what these checks enforce, such as response shapes, argument wiring, or that a removed feature stays removed. Write a test for a removed feature only when the application keeps a live route or code path that blocks it.

### What a test protects

Add or keep a test only when it protects one of these:

- Money: amounts, totals, allocation, reimbursements, budgets, forecasts, and currency conversion.
- Access: authentication, admin elevation, and isolation between users.
- Stored data: migrations, imports, exports, backups, and reconciliation.
- Assistant changes: the Assistant changes data only through a card that the user approves.
- Interactions where a regression can lose input, move the reader unexpectedly, or make an action hard to reach.

In backend tests, prefer one Hypothesis property across many inputs (pinning known failures with `@example`) over many example tests. Extend an existing test or spec file; add a file only when none fits.

### Bug fixes

A bug fix does not add a test for its one case by default.

- First make the class of bug impossible where a type, a lint rule, or a schema can do it.
- If the bug breaks one of the rules above, extend the test that checks that rule so it would have failed. Add a test only when no test checks that rule yet.
- For a recurring UI issue, check other uses of the same pattern and correct any guidance that led to it. Prefer a shared component or type over a new rule.
- Leave subjective choices to review. Use the cheapest check that can expose the failure, such as an app rule test for a scroll decision and a simulator gesture for keyboard dismissal.
- Delete a test when the code path it guarded no longer exists.

### Browser tests

- Add a browser test only when a failure in a protected area could pass static checks and backend tests, or when behavior requires a real browser. Delete a browser test once a cheaper check catches the same failure.
- Group desktop journeys in one spec file per surface (split only if a file approaches `reportSlowTests`), keeping independent workflows as separate `test()` blocks so failures and retries stay isolated. Reserve request interception for deterministic failure injection, external resources, and paid or nondeterministic providers.
- Keep full runs fast and deterministic: `--fail-on-flaky-tests` treats retry-passing tests as failures, and any shard exceeding ~3 minutes triggers trimming or parallelization.
- A mobile spec covers only interactions that differ on mobile, such as sheets, the tab bar, and Select mode. Mobile behavior belongs in `*.mobile.spec.ts`, and tests use the controls actually visible in that layout.
- Canonical authenticated routes are scanned for automatically detectable structural WCAG A/AA violations and browser runtime errors. Mobile routes additionally assert that the document does not overflow horizontally. Axe color-contrast checks are excluded because translucent and chart surfaces require design-token and screenshot review instead of computed-background inference.
- Stable high-risk page and dialog archetypes have reviewed screenshot baselines. Update snapshots only for intentional UI changes and inspect the image diff before accepting it.
- The three compatibility projects run only the critical create-and-read ledger journey.
- Each browser test must check the behavior that its title tells, and the check must occur in a standard run. Code that only writes optional audit artifacts is not coverage.
- Synchronize browser tests on an observable UI state or a request or response. Lint flags `waitForTimeout` in browser tests and helpers. Use the Playwright clock when testing elapsed time.
- An audit spec must not do a journey again when a feature spec owns that journey. An audit spec adds only checks that apply across features, for example theme, overflow, or accessibility.

## Browser matrix

| Project | Engine and layout | Scope |
|---|---|---|
| `auth-bootstrap-chromium` | Chromium desktop | Fresh setup, login, logout, signup, and route guards |
| `auth-bootstrap-mobile-webkit` | WebKit with iPhone 15 emulation | Fresh setup, login, logout, signup, and route guards on the mobile layout |
| `desktop-chromium` | Chromium, 1280×800 | Desktop journeys, accessibility, and visual contracts |
| `mobile-webkit` | WebKit with iPhone 15 emulation | Mobile-specific interactions, accessibility, overflow, and visual contracts |
| `critical-desktop-firefox` | Firefox, 1280×800 | Critical authenticated navigation and transaction creation |
| `critical-desktop-webkit` | WebKit, 1280×800 | Critical authenticated navigation and transaction creation |
| `critical-mobile-chromium` | Chromium with Pixel 7 emulation | Critical mobile transaction creation and detail navigation |

Playwright mobile projects emulate viewport, user agent, touch, and browser-engine behavior; they do not run physical iOS Safari. Real-device or iOS Simulator Safari remains a supplemental manual check when a browser-engine issue requires it.

## Failure artifacts

Playwright writes the HTML report to `ui/playwright-report` and failures to `ui/test-results`. Failed tests retain a screenshot and trace; both CI workflows upload the two directories when a browser test fails. Open a local trace with:

```bash
cd ui
npx playwright show-trace test-results/<test>/trace.zip
```
