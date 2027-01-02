# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.11.5] - 2027-01-02

### Added
- On phones, a round + on the web Dashboard and Transactions pages opens Add transaction, as in the iOS app.
- On the web, Add transaction suggests up to three earlier titles while you type. Picking one fills the title and category, never the amount. The date chip offers Today, Yesterday and the day before. The API adds `GET /api/transactions/titles`.

### Changed
- On phones, the web app's Settings open as a grouped list that shows current values, with a page for each section. More shows its pages in two columns, and Sign out is in **Settings → Account**. Reconcile, Budgets, the booking form and the receipt viewer fit small screens better.
- On the web, closing a create dialog or the booking dialog discards the entry at once, also while you edit a booking.
- Web pages open sooner, and Insights with an excluded tag stays fast on databases with many refunds. The server sends scripts and styles that were compressed when the image was built, which takes about 1.6 MB more disk space, and refreshes its database statistics at startup and daily at 04:40.
- Pages on the web and iPhone keep their layout while they load, and buttons keep their width while saving. On iPhone, the old content stays visible while a new depot, period or year loads.
- In the iPhone app, AI settings save as soon as you change them, without a Save button.
- The server refuses budgets that end before they start, monthly budgets that don't start on the 1st, yearly budgets that don't start on 1 January, transactions whose `date` and `occurred_at` are on different days, and a recurring rule type that doesn't match its category. Existing transactions with different days stay editable while neither value changes.
- `uv run run-ios-device` rebuilds only what changed, so small iOS edits install in seconds.

### Fixed
- Yearly and five-year costs of recurring rules are exact. A €100 yearly rule no longer shows as €99.96 a year. The recurring API adds `yearly_equivalent_cents`, `five_year_equivalent_cents`, `total_yearly_expenses` and `total_five_year_expenses`.
- A month's spending no longer stays too high after an expense is restored from Trash and its entry is turned back into a reimbursement. **Rebuild monthly totals** in Admin repairs totals that are already wrong.
- For a future month, the Dashboard and Budgets show the same budget spending.
- Renaming a tag updates the rules that add it.
- Applying a budget from a month on no longer leaves later months without a budget when a shorter budget lies inside it.
- Category names that differ only in the case of a letter such as Ä count as the same name instead of causing a server error later.
- The Assistant can no longer reimburse more than an expense cost.
- In the web app installed on an iPhone, the bar above the keyboard no longer covers Cancel and Add transaction.
- On desktop, the Trash list scrolls, so later rows can be reached.
- In the iPhone app, text you type while a transaction refreshes is kept. If that field changed elsewhere, the app says so instead of overwriting it.

## [0.11.4] - 2026-12-30

### Added
- Highlight part of an Assistant answer and choose Reply to quote it in your message, on the web and in the iOS app. A message can hold several quotes, each with its own reply under it.
- New Assistant chats can get a short title generated from their first message. An admin turns on **Chat titles** in **Admin → AI**, with its own backend, model and thinking level. Until then, chats keep the first line of their first message as title.

### Changed
- On the web, the Assistant's approval cards and message box have rounder corners that match the buttons inside them, and the message box no longer shows a blue border while you type.

### Fixed
- The iPhone app no longer flashes the password form before Face ID when it opens.

## [0.11.3] - 2026-12-29

### Changed
- The Assistant can change the amount of existing transactions, alone or together with category, tag, title and notes edits. The approval card shows the old and new amount, and Undo restores the old one unless the transaction was edited since. An amount can't go below its reimbursement allocations. The original amount of a USD transaction stays as it was.
- On the web, the Assistant's attach button shows a plus instead of an image, as on iPhone, and the send button has rounder corners.

### Fixed
- On the web, the end of an Assistant chat stays in view while you type a long message, add images or resize the window. On phones, Send and the scroll button work on the first tap.
- On the web, a custom portfolio date range keeps both dates when you change them in quick succession, and chart tables wider than their card scroll by keyboard.

## [0.11.2] - 2026-12-12

### Changed
- Dashboards, transactions and portfolio charts load faster on the web and iPhone. Web charts respond faster as you move across data points, and large CSV exports use less server memory.

### Fixed
- Portfolio date ranges fit on small screens, and amounts stay readable on iPhone.
- Recurring payment estimates preserve cents.

## [0.11.1] - 2026-12-12

### Changed
- On the web, date pickers show which label opens the menu. The month arrows stay in place and are disabled for ranges that can't be stepped by month. On phones, active transaction filters wrap so their names stay readable.
- Web charts show the scale for amounts and returns, including small changes. Privacy mode hides the scale values.

### Fixed
- On iPhone, scrolling back in Assistant chat keeps your place as the keyboard moves. After you send a message, the chat waits for the keyboard to close before positioning your question.

## [0.11.0] - 2026-12-11

### Changed
- After a booking with a new security, a portfolio import or a new comparison ETF, Portfolio on the web and iPhone reloads as soon as the server has looked up the securities and fetched their prices. Before, it reloaded after 3, 10 and 30 seconds. The API adds `GET /api/portfolio/refresh-status`.
- The API documents a response schema for 25 operations that had none, and downloads declare their real media type. Responses are unchanged.

### Fixed
- Imports report a clear error instead of failing for over-long CSV cells, Commerzbank files in an unknown encoding, holdings values too large to store, and legacy databases with text that isn't UTF-8 or amounts and dates out of range. The legacy import preview now rejects the same rows as the import itself.
- On the web, signing in or out discards answers that were still loading for the previous session.

## [0.10.7] - 2026-12-10

### Added
- Paper depots track CFDs on the web and iPhone: leveraged long and short positions on any Yahoo symbol, including underlyings without an ISIN such as gold or bitcoin. A CFDs card below Holdings lists open and closed positions with their leverage, result and value, and the depot's CFD fees. A CFD is worth its margin plus its result. Prices stay in the underlying's currency, and the margin and result are converted at that day's exchange rate. A position without a price or rate stays unvalued. The margin counts as paid in on the opening day, the value at the close price as paid out on the closing day, and fees lower the value from their date. The allocation shows the CFDs as one slice. The daily market job keeps the underlyings' closes current. A paper depot with CFDs can't become a real depot. Migration `202612111200` adds the market series, CFD and CFD fee tables; the API adds `/api/portfolio/accounts/{id}/cfds`, `/api/portfolio/cfds`, `/api/portfolio/cfd-fees` and `/api/portfolio/cfd-underlyings/lookup`.

## [0.10.6] - 2026-12-10

### Changed
- On iPhone, the Assistant's attach button shows a plus instead of a photo.

### Fixed
- On iPhone, the Assistant's attach and send buttons sit centered on the text you type at every text size. At the default and smaller sizes they sat slightly low. Company logos, Allocation legend dots, AI Usage color squares and the retraining spinner center on their row's first line, and the Copy and Retry buttons under an answer line up with its text.

## [0.10.5] - 2026-12-10

### Changed
- On the web, cards, lists and row controls line up evenly. Cards without a title pad their top like their bottom, hovered and selected rows keep the list's rounded corners, checkboxes and switches sit centered in their rows, and Depot settings show a plain list.

### Fixed
- On the web, pinned list headers and bands sit flush with the top of the page, so rows no longer show through a thin strip above them, as on the Portfolio Holdings list. On a holding's page, the Lots column headers no longer stay pinned over the realized sales.

## [0.10.4] - 2026-12-10

### Removed
- The Vorabpauschale estimate and the **Fund type** setting are gone from the web and iPhone. The year summary still lists every tax your bank booked, including last year's Vorabpauschale. The `/api/portfolio/vorabpauschale` endpoint and the `fund_type` field of instrument settings are removed. Migration `202612101200` drops the column, along with settings rows that held nothing else. Price history for a newly added security now starts a week before its first booking instead of on 1 January.

## [0.10.3] - 2026-12-10

### Changed
- Explanations no longer repeat on screen or appear when you change a setting. On the web they sit in the popover of a term's dotted label, and on iPhone behind an info button next to the label, as for **Paper depot**, **Yahoo symbol** and the comparison ETF. Dialogs and pages drop the sentences that repeated them, such as the paper depot and Change symbol warnings, and a holding without a price says so once.

## [0.10.2] - 2026-12-09

### Changed
- On the web Portfolio page, each Holdings cell shows one figure. Click the **Unrealized** column head to switch the gain between percent and euros, and the **Value** head to switch between the value and its share of the portfolio. The browser remembers both choices, and sorting by Unrealized follows the figure shown.
- Browser tabs show the page name alone, such as "Portfolio", and the favicon is the receipt from the iPhone app icon, matching the browser's light or dark setting. A saved Transactions PDF is named "Transactions" with its period.

## [0.10.1] - 2026-12-09

### Added
- Use Expenses in German on the web and iPhone. Both apps follow the device language by default. Choose **System**, **English**, or **Deutsch** in **Settings → Appearance → Language** on the web or **Settings → Language** on iPhone. German covers accessibility labels, validation errors, PDF reports, and new Assistant responses. Transaction titles, notes, and user-defined names keep their original wording.

### Fixed
- On the web, choosing a What If adjustment keeps keyboard focus in the newly opened form.

## [0.10.0] - 2026-12-08

### Added
- Portfolio tracks securities across depots on the web and in the iOS app. Turn it on in **Settings → Modules**. Add real and paper depots, and book buys, sales, dividends, fees, taxes, transfers and splits by hand. You can also import Consorsbank holdings files, Consorsbank and ING statements (PDF or ZIP), or CSV files in the app's own format. Holdings are valued at delayed Yahoo Finance prices, or at prices you enter for unlisted securities. The overview charts value and return, with an optional comparison ETF. It shows allocation, tag targets with an Invest planner, the period's gain split into price gain, dividends, taxes and fees, money-weighted return, max drawdown, and monthly and yearly returns. Each holding has its own page with lots, realized sales and bookings. Dividends show income by month and year, the next 12 months' estimate, and yields. The year summary shows gains, taxes, and a Vorabpauschale estimate. The Dashboard shows net worth while both modules are on, and Hide Amounts covers every figure. Migration `202612031200` adds the portfolio tables. The API lives under `/api/portfolio`, and statement imports add the `pypdfium2` dependency.

### Changed
- iOS signing is per developer. The team and bundle identifier come from a gitignored `ios/ExpensesApp/Local.xcconfig`, described in the README. `uv run run-ios-device` picks the available iPhone, builds Release, and builds the latest `origin/main` with `--main`.

## [0.9.11] - 2026-12-06

### Changed
- The web app holds up with long names, large amounts and non-Latin text. Long category and tag names, unbreakable payees and seven-digit amounts no longer overflow cards, push controls off screen or cut amounts: detail views wrap names, lists end them with "…", tag lists keep their "+N" count, and every tab, filter and segmented control stays reachable on a 320px phone. Dashboard summary tiles use two columns on phones, What If keeps its month columns at 12 months and scrolls sideways, and Settings shows the current balance as its own row. `uv run mock-db --worst-case` and `uv run ui-shots --worst-case` seed this kind of data for development.
- Pages no longer jump while they load or after you act. Loading states keep the final layout of chart cards, page headers, controls and the settings and admin sidebar. Period steppers keep their width, dialog errors appear in the footer instead of pushing the submit button down, and Reconcile rows leave at the click and come back if the request fails. `GET /api/auth/bootstrap-status` adds `uncategorized_count`.
- The web app feels more native on phones. Controls respond the moment they are tapped, control labels no longer select on a long press, the page no longer bounces past its edges, and fields open a matching keyboard. Mobile sheets close from where they are, backdrops fade in step with their dialog, map tiles no longer fade in, and sending an Assistant message scrolls without animation.

## [0.9.10] - 2026-12-05

### Changed
- The Balance chart on the iOS Dashboard labels its grid lines with whole-euro amounts. Its scale fits the balances and the forecast range instead of starting from round bounds such as 0 €, so the line fills the chart.

## [0.9.9] - 2026-12-05

### Changed
- Labels in the web and iOS apps say one thing each instead of joining facts with "·". Each fact gets its own property, column or line, or the parts are connected with words, such as "Next on 4 Dec, then 4 Jan" or "2 628,33 € per month over 11 full months". On the web, an adjusted budget, a tag that adds itself, a receipt item's earlier price and a resolved Reconcile row's outcome show as icons with tooltips. Reconcile shows the bank's booking text as its own property, and creating a transaction from a bank row no longer copies the raw bank description into its notes. Assistant approval cards show tags as pills and one change per line. Their rows add `tags` and `lines`, and the edit card's `meta` is gone. PDF reports name their filters under the period, and the footer reads "Generated by Expenses".

## [0.9.8] - 2026-12-04

### Changed
- Assistant answers keep running on the server when you close the page, leave the app, or lose the connection, and are saved when they finish. Opening the chat again shows the finished answer, or follows it if it is still running. Stop ends the answer on the server and keeps what it wrote. A chat answers one message at a time; a second message while it answers returns `409`. `GET /api/assistant/chats/{chat_id}` adds `running`, `GET /api/assistant/chats/{chat_id}/stream` follows a running answer, and `POST /api/assistant/chats/{chat_id}/stop` stops it.

## [0.9.7] - 2026-12-03

### Changed
- A period in progress compares with the same days of the previous period, and the label names that window, such as "vs 1–2 Nov". Dashboard and digest responses add `comparison_period`.
- Budget pace no longer extrapolates spending posted by recurring rules, so rent posted on the 1st no longer reads as far over pace on the 2nd. The Insights average counts only full months, and Reconcile's "To review" count matches its rows.
- Categories store one of 8 color slots. Migration `202612021200` spreads existing categories across them, new categories get the least-used slot, and the web and iOS apps offer 8 swatches. Charts show the top 7 categories and fold the rest into Other. The portable export moves to format version 2.
- A Dashboard tag filter applies to every card except the balance. Durable purchases follow it, and Budgets and budget pace hide while it is set, since a budget covers all of a category's spending. `GET /api/durable-purchases` accepts `tags` and `exclude_tags`.
- Amounts use one form everywhere, including Assistant answers and PDFs: the sign touches the figure (−4,20 €), and percentages carry a no-break space (43 %). The web and iOS apps share one set of terms: Income, Likely, Today, On pace and Over pace.
- The web and iOS layouts are tidier. Totals line up with their columns, dates and amounts no longer truncate, touch targets are larger, and controls that only appeared on hover show on touch screens. On iOS, every list scrolls past the add button, and period menus step through months from one row and stay open while you step.
- The container image is built on Debian 13 (trixie) instead of Debian 12, with Python 3.12.16 and OpenSSL 3.5. The previous base image tag no longer received updates. Outbound HTTPS, such as calls to AI backends and exchange-rate sources, now offers hybrid post-quantum key exchange (X25519MLKEM768).

## [0.9.6] - 2026-12-03

### Changed
- Releases publish themselves. Merging a pull request that sets a new version in `pyproject.toml` builds, smoke-tests and pushes the container image, then creates the `vX.Y.Z` tag and the GitHub Release with the version's changelog section as notes. The Release workflow no longer starts on tag pushes, and a manual run takes no `tag` input: run it on `main` to finish a failed release, or on the latest release's tag to push its image again. `uv run release X.Y.Z` opens the release pull request and starts the Full tests run on it.

## [0.9.5] - 2026-12-01

### Added
- The web app can be installed as an app: it serves a web app manifest and home-screen icons. The server returns `manifest.webmanifest`, `apple-touch-icon.png`, `icon-192.png`, `icon-512.png`, and `expenses-mark.svg` from the built UI without a sign-in.
- On desktop, rows can open a right-click menu. `↑`/`↓` move through the list, `Enter` opens the peek, `F6` switches between list and peek, `/` focuses search, Shift-click selects a range, and `⌘Z`/`Ctrl+Z` undoes while an Undo toast shows.
- Amount fields accept pasted amounts with a currency, such as `1 234,56 €`, and simple arithmetic, such as `12,50+4,20` or `3*(4,50+1)`, rounded to the cent.
- A transaction change made in one browser tab updates the app's other open tabs.

### Changed
- Dark mode raises contrast: tertiary text is lighter, day bands stand apart from the list, and text on red and blue buttons and checked checkboxes is dark.
- On touch screens, charts show their tooltip while you drag a finger across them. A sheet being dragged or settling can be caught and moved again.
- Pages and the transaction peek load their code ahead of use, so they open faster.

## [0.9.4] - 2026-12-01

### Changed
- The Assistant fits more of a request into one approval card. Transactions it adds can carry notes, and one edit card can give each transaction its own title, notes, category, or tags. Before, it added transactions and then proposed their notes on a second card, and it proposed one card for each distinct title or note. Rows on approval cards wrap on desktop web and iOS instead of cutting off, so a whole note shows before you approve.
- The web app's routing library, React Router, moves from 7.18.2 to 7.18.7. The update adds URL checks on client-side navigation and redirects.

## [0.9.3] - 2026-11-30

### Security
- Assistant answers on the web and iOS show links to other sites as plain text; links to pages and transactions in Expenses still open. Answers can quote imported bank text, which a payer controls. Transaction notes on the web no longer load images, for the same reason.

## [0.9.2] - 2026-11-28

### Added
- A question to the Assistant can carry up to four images, on the web (attach or paste) and on iOS (Photo Library or camera). The attach button shows unless the model's backend says the model accepts no images: Anthropic and OpenRouter report this for each model, and an OpenAI-compatible server can list `architecture.input_modalities` the same way. OpenAI does not report it, so its models always show the button. A model that turns an image down ends the turn with a message that it doesn't accept images. Images are stored once with their chat, as JPEGs no longer than 1600 px, and the latest eight are sent again with the chat's history; they are deleted with the chat. `POST /api/assistant/messages/stream` now takes a form (`chat_id`, `message`, `images`) instead of JSON, `GET /api/assistant/capabilities` says whether to offer images, `GET /api/assistant/images/{id}` returns one, and turns add `images`. An iOS app from before this release can't send Assistant messages to this server.

### Changed
- The Full tests workflow no longer repeats the fast gate, which Fast tests already run on every pull request. It splits the Playwright suite across four parallel jobs and caches the browsers, so a run takes about a third of the time. Backend and browser tests hash passwords with 1000 iterations instead of 600 000, and `fast-tests` gives pytest one worker per logical CPU.

### Fixed
- On macOS, the Playwright backends can generate PDF reports again. The signed `uv` binary dropped the Homebrew library path that WeasyPrint needs, so the backends now start from the project's virtual environment.

## [0.9.1] - 2026-11-20

### Changed
- `uv run fast-tests` also type-checks the backend with ty and checks the backend import layers with import-linter, both new development dependencies. ty fails only on errors that are not in `ty-baseline.json`. Ruff and oxlint add rules for likely bugs, server-clock dates, unhandled promises, keyboard access, import cycles, deep branching, and common leftovers such as commented-out code and stray prints. Lint also rejects skipped and focused tests in pytest and Playwright. Oxlint now runs with type information through the new `oxlint-tsgolint` development dependency. `TESTING.md` replaces the browser coverage ledger with a budget of 120 Playwright test definitions, and the suite is cut to that budget. Browser tests now keep one journey per product surface plus checks that only a browser can make; the deleted cases are left to backend tests and the static checks. `fast-tests` also runs project rules from `lint-rules/` through ast-grep, a new development dependency; the first one rejects dividing cents with `/`. Backend tests add Hypothesis property tests, a new development dependency, for recurring schedules, reimbursement allocations, and CSV export and import; they replace single-case tests of the same rules.
- The OpenAPI contract lists response fields that have defaults as required, since responses always send them, and `GET /api/dashboard` sends `null` for an empty field instead of leaving it out. The `type` of transactions, templates, and recurring rules is listed as `income` or `expense`. The web app's API response and request types are generated from the contract with `openapi-typescript`, a new development dependency: `npm run gen:api` in `ui/` regenerates them after `uv run export-openapi`, and `npm run lint` fails when they are out of date.
- Saving a transaction that was changed in another tab or on another device since it was opened is refused with a message and the current version loads, instead of the older copy overwriting the newer edit. The web keeps your entry in the field and sends it again when you press Enter or go back into the field. iOS keeps a typed title, amount, or note in its field and saves it again only after you go back into that field or change it; pulling down discards it. A refused choice on iOS, such as a category or date, shows the current value. Renaming, merging, or deleting a tag counts as a change to its transactions. Transactions in the API add `updated_at`; `PUT /api/transactions/{id}` takes an optional `expected_updated_at`, answers 409 when it is outdated, and returns the new `updated_at`.
- Budget spend and pace refer to the same day. A past weekly digest counts what was spent by the end of that week, a dashboard period that ends mid-month counts spend up to its end, and an expense dated later in the month counts from its date, also in the Insights budget history and in yearly budget spend.
- The dashboard's "vs previous" compares whole calendar months with the same number of whole months before them, February with January and January to March with October to December, instead of with the same number of days. Other ranges keep the window of equal length.
- Recurring rules need a name, and an interval is at most 1000. Rules stored without a name keep posting, under their category's name, and can still be edited. Changing a rule's start moves its next posting onto the new schedule, and switching a rule to automatic posting no longer posts the occurrences missed while it was manual.
- Ended recurring rules no longer count in the recurring totals, the Audit mix, rule count, and cost list, the overdue count, or the PDF's upcoming payments. Rules in `GET /api/recurring` add `ended`.
- Uncategorized cannot be renamed, archived, or merged into another category, and no other category can take its name; the app finds it by name. If you renamed it earlier, merge the renamed category into Uncategorized.
- Merging two categories that both have a budget for the same months is refused and names the budgets to end first; before, one budget was dropped. Merging a tag that is excluded from budgets into one that is not, or the reverse, is refused until both have the same setting.
- Typing the name of an archived tag on a transaction is refused with a hint to restore it, instead of attaching the archived tag again.
- Amounts above 10 000 000 000,00 and dates outside 1900 to 2199 are rejected for transactions, ingest, CSV import, templates, rules, recurring rules, budgets, durable purchases, balance snapshots, and custom periods. A durable purchase's lifespan is at most 100 years, a rule's minimum amount cannot exceed its maximum, and PDF notes hold up to 2000 characters.
- CSV and bank statement imports report a blank, unreadable, or too large amount as a row error, and an amount such as `1.000` or `1,000`, which can mean a thousand or one, asks for decimals. Before, a blank amount imported as 0,00 and `1,000` as 1,00. A bank debit written as `12,00S` is read as a debit.
- **Create transaction** is refused for a bank row in a currency other than EUR; before, the foreign amount was booked as euros.
- Requests with a body over 1 MiB are refused with 413 before they are read; uploads keep their configured limits.
- Receipts and their thumbnails are checked against your session on every view instead of being kept in the browser cache for a day.
- `start.sh` honours `EXPENSES_FORWARDED_ALLOW_IPS`. The README explains how to trust `tailscale serve` in front of Docker Compose, so the session cookie is marked `Secure` and login throttling sees each client.
- Malformed `page`, `limit`, `year`, `month`, `budget_month`, and `week_of` values return 400 with a message instead of a server error.

### Fixed
- Restoring a transaction from the Trash no longer counts a reimbursement twice. The restore is refused, with what to remove first, when a reimbursement would be allocated beyond its amount or an expense reimbursed beyond its price. An allocation to a transaction in the Trash no longer blocks editing the other side.
- A recurring payment with "Skip weekends" no longer loses the following month's payment when a month-end date moves to Monday. "Skip that month" keeps a yearly 29 February rule and every-N-months rules on their schedule.
- One recurring rule with an extreme interval can no longer stop recurring posting for every user or keep the app from starting. A rule that cannot be advanced is skipped and logged.
- A transaction saved without a title, as an unnamed recurring rule posted it, opens, exports, and appears in the weekly digest and in Assistant cards under its category's name instead of failing.
- Dollar recurring payments post when the exchange rate was not cached yet, instead of failing with "database is locked".
- The forecast keeps manual spending in months where a quarterly or yearly rule did not post. What-If applies several changes to the same rule, each from its own month, and takes at most 50 changes.
- A request with a `date` to `/api/ingest` stores the time on that date, so a later edit keeps the booking day.
- Choosing an existing tag with letters outside ASCII, such as "ÖPNV", no longer fails, and ingest matches category names with umlauts.
- Merging categories moves transaction templates and pending AI suggestions to the merged category. Renaming, merging, or deleting a tag updates templates and pending rule suggestions, so a template no longer brings the old tag back.
- Rules no longer file transactions into an archived category, budgets cannot be set for one, and Assistant cards that add transactions or set budgets refuse when their category was archived after the card was shown. Rule suggestions no longer learn from the Trash or propose archived categories.
- PDF reports: the opening balance of a filtered report no longer subtracts reimbursements twice, the running balance no longer applies a transaction twice when a balance snapshot has the same time, the category breakdown lists every category instead of the top 8, and dollar recurring amounts show "$".
- A durable purchase with a very long lifespan no longer breaks the dashboard and Insights.
- A category budget of 0 with spending shows as over budget in the weekly digest, on the dashboard, and in the Insights budget history, instead of 0 % or a huge percentage.
- The CSV download in Settings and the admin export include every transaction instead of the newest 10,000. Transaction CSV files saved with a UTF-8 byte order mark import.
- Bank statements: identical bookings on the same day import as separate rows, a Commerzbank row without payee and purpose keeps its Buchungstext, and an upload uses far less memory.
- A CSV import whose regex rules take too long fails with a message instead of blocking other users' changes.
- A receipt whose file name has characters outside Latin-1 can be downloaded. A receipt thumbnail can no longer show the image of a deleted receipt. One receipt that fails to read no longer stops the others from being read at startup, and is not read again at every restart.
- Assistant: approving two changes at once keeps both, a card only applies the change it shows also with AI backends that reuse tool call ids, database queries return less data when rows are very large, and a running answer no longer holds database connections while waiting for the model.
- The admin system-health test-profile cookie is marked `Secure` over HTTPS.
- Web: editing a transaction's title, category, or notes no longer moves its booking date or drops the seconds of its time. The ledger shows one band per booking date.
- Web: bulk actions in Uncategorized and Transactions change only the selected rows that are still listed.
- Web: balance snapshots and What-If amounts reject "1.234" instead of reading it as 1,23 €, and a snapshot accepts a negative balance as the app shows it, "− 120,50 €". An amount with the euro sign between its digits, such as "12€50", is rejected instead of read as 1 250,00 €. What-If shows and changes dollar rules in dollars.
- Web: copying the ingest token reports when copying failed and selects the token. An overspent budget no longer shows a negative daily allowance.
- iOS: editing a transaction's title, category, or notes no longer moves its date or time, also when the app started without reaching the server. A changed date is saved in the server's time zone, and the date can be changed once that zone is known; while the server can't be reached, the date says so.
- iOS: a device set to a Buddhist, Japanese, Hebrew, or Islamic calendar no longer sends wrong dates or months.
- iOS: adding a rule, category, tag, template, balance snapshot, or receipt no longer reports a failure, which invited a duplicate, when only the refresh afterwards failed.
- iOS: an overspent budget no longer shows a negative daily allowance.
- iOS: a long message under a field shows in full instead of being cut to one line.
- Backup and export file names, the report's generated time, and the default 90-day window of AI rule suggestions use the configured timezone instead of the server clock.

## [0.9.0] - 2026-11-17

### Added
- **Receipt items**, a new AI feature an admin turns on in **Admin → AI** with a model that reads images. A receipt image added to a transaction is read in the background into its lines: what each item is, as printed and as a short product name shared across stores, with its quantity, unit price, and amount. A label read before keeps its product name, and each night at 04:30 the model merges product names that mean the same kind of product, but never merges away a name you typed. Clicking or tapping an item renames its product, on every receipt with the same printed line. An item shows its earlier price when the same printed line cost something else on an earlier receipt. The transaction shows the items on the web and iOS, and notes when they don't add up to its amount. **Read again** retries a receipt that failed or was misread; if reading again fails, the earlier items stay. A photo that is not a receipt shows no items section. Readings cut off by a restart resume at startup, and readings that could not reach the model are tried again each night at 04:30, before the merge. The Assistant can query the items, for example what you spend on eggs or how their price changed. Receipts added before the feature was on can be read with **Read items**. Attachments in the API add `items_status`, `items_error`, and `items`, with each item's `previous_price_cents`, `POST /api/attachments/{id}/items/read` starts a reading, and `PUT /api/attachments/{id}/items/{item_id}` renames an item's product. The portable export adds a `receipt_items` dataset.

### Changed
- The dashboard balance for a period that reaches today counts transactions up to now, as its "as of today" label says, instead of up to the end of the period. Budget pace and the budgets card follow any single selected month, not only the current and last month.
- Admin Health shows why the server status is not healthy. `GET /api/admin/system-health` adds the optional `status_reason`.
- CSV import in Settings cannot start while the preview has errors, and category and reimbursement errors name their row.
- Create dialogs on the web ask before discarding typed input. Add rule, Add template, and their iOS sheets start without a category instead of preselecting the first one.
- A durable purchase past its expected lifespan shows its days owned alone instead of "980 of 730 days".
- iOS asks before signing out and before discarding a chosen bank statement, confirms a saved export, and opens Restore and Delete Forever from a Trash row.
- Transaction day headers read "Today" and "Yesterday" and add the year for earlier years. The Transactions "…" menu can hide or show amounts. iOS section headers use one grey style on every screen.
- Neighbouring categories in a chart no longer share a colour.
- The "All time" monthly average in Insights divides by months that have transactions. `GET /api/insights` `month_count` counts only those months.
- A zero amount is rejected when adding a transaction or editing its amount.
- A stopped Assistant answer seen after a reload or on reopening reads "Interrupted". Budget history makes clear that the current month is not counted, and the web Transactions footer shows only the count when everything fits on one page.
- Auto-categorization also learns the title a transaction arrived with when you rename it, so after the weekly retraining it can recognize an ingested merchant string, such as a card terminal's name, and suggest or assign the category you chose for it.
- A security update moves the OpenTelemetry API to 1.45.2 for CVE-2026-126360.

### Fixed
- Web: Stop in the Assistant no longer sends the text in the composer. Editing a note with a table or task list no longer flattens it; such notes are edited as Markdown. Notes show list bullets, wrap long links, and style tables.
- Web: chart axes no longer clip the minus sign of negative balances, dashboard metrics and Insights labels no longer overlap on narrow windows, and the bulk bar no longer covers the last row and pager.
- Mobile web: form fields no longer make iOS Safari zoom, sheets stay above the on-screen keyboard, and landscape layouts keep clear of the notch.
- Web: a legacy import of a file that is not a SQLite database reports that instead of "Internal Server Error".
- iOS: a sent Assistant message keeps a gap below the header, and raising the keyboard during an answer no longer makes the chat jump.
- iOS: Return in a detail title no longer deletes a selected word. Notes, Reports notes, and Reconcile match results stay above the keyboard.
- iOS: the date picker in Add transaction, balance snapshots, and Create from bank row no longer opens sideways and clipped while the keyboard is up.
- iOS: the last transaction row scrolls clear of the Quick Add button, and the search field no longer squashes in Select mode.
- iOS: cancelling the device passcode sheet after returning to the app no longer shows it again in a loop.
- iOS: form errors clear when the field is corrected, a template keeps the amount and notes already typed (also on the web), and the Tags, Categories, and Insights screens stay readable at accessibility text sizes.

## [0.8.12] - 2026-10-28

### Added
- A durable purchase can have an end date, for when it is sold, breaks, or stops being used. Its days owned stop on that date, and the purchase shows what it actually cost per day. The dashboard keeps items past their lifespan at their actual cost per day and hides ended items until **Show ended**.
- Insights on the web and iOS has **Spread durables**, off by default. It counts each durable purchase at its cost per day for every day of its life instead of in full on its purchase date; an item that ended early puts what is left on its end date. Spent, budgets, the forecast, and the transaction list still count the purchase on its date. The Insights endpoints take `spread_durables=true`.

### Changed
- Forecasts leave expenses tracked as durable purchases out of the spending history they learn from, so a large one-off purchase no longer raises expected spending.
- Durable purchases spread their amount after reimbursements, as Spent does, so a shared purchase shows only its own share per day. The durable purchase API adds `ended_on`, `ended`, `actual_cost_per_day_cents`, and `net_amount_cents`.
- Security updates move the web build to Node.js 24.22.1, markdown-it to 14.3.3, Vite to 7.3.7, Pillow to 13.0.0, and certifi to 2026.10.19. These updates address the October Node.js security release, denial-of-service flaws in Markdown parsing, development-server command injection, image parsing flaws, and compromised eMudhra intermediate CA keys.
- Security updates move Brotli to 1.2.1 and the OpenTelemetry API to 1.45.1, and the development-only filelock and msgpack packages to 4.2.4 and 1.2.4. These updates address an out-of-bounds write in the Brotli decoder, slow parsing of long `tracestate` headers, lock-file flaws in filelock, and a msgpack memory leak on malformed input.
- brotlicffi moves to 1.2.1.0 for the same Brotli decoder flaw. It is installed only on Python implementations other than CPython, so the container image did not include it.

## [0.8.11] - 2026-10-19

### Changed
- In privacy mode, the web blurs hidden amounts, as the iOS app does, instead of covering them with grey blocks. The blur covers the same placeholder for every amount, so it no longer shows how large an amount is; amounts in the Assistant's text keep their length. Chart labels, tooltips, and printouts still show "••••".

## [0.8.10] - 2026-10-18

### Added
- The Assistant can change or remove a transaction's notes, add categories, and rename categories. Each change shows an approval card first and can be undone; undoing a new category archives it.

### Changed
- Forecasts estimate spending and income outside recurring payments from a weighted average of the last 12 months instead of their median. Recent months count more, and the largest month counts as the next largest, so a one-off purchase does not repeat. The median ignored large months that come back, such as trips, so longer forecasts ended too high.
- The forecast's 80% range now comes from how far the model missed each past month when it predicted that month from earlier months only, plus the uncertainty of the estimate itself, which repeats in every month. The previous range was too narrow. It now needs 9 months of history instead of 3.
- `uv run forecast-backtest` reports errors 1, 3, 6, and 12 months ahead, compares them with the 12-month average and with the same months last year, and reports range coverage for each horizon. Its JSON output changed.
- The forecast API reports `model.method` as `recent_average` or `seasonal_average` instead of `recent_median` or `seasonal_median`. Older iOS builds describe these forecasts as recurring only.

## [0.8.9] - 2026-10-18

### Added
- On iOS, a Scroll to Latest button appears above the Assistant's message field when the newest answer continues below the screen, as on the web.

### Changed
- The Assistant knows it can work out totals, averages, and other arithmetic with a data query, which is more reliable than adding numbers up itself.
- On iOS, amounts read "1 234,56 €" on every device, as on the web and in the Assistant's text. They followed the device's region before, so one Assistant card could show "1.751,75 €" beside "1 751,75 €".
- Each Assistant change card's title now starts with the verb on its button: "Add 3 transactions", "Update 2 transactions" (the button says Update instead of Apply), "Save 2 budgets", "Archive 1 category", and "End 1 recurring payment". The archive card notes that existing transactions keep the archived category or tag, and a budget set from a month on reads "From Oct 2026 on", as a removal does.
- In privacy mode, the web Assistant covers amounts in answers, questions, cards, and chat names with the same mask as amounts elsewhere, at about their width, instead of "••••".

### Fixed
- On iOS, opening the keyboard at the end of an Assistant chat covered the end of the newest answer. The chat now moves up with the keyboard when you are at its end, and keeps its place when you have scrolled back.
- A failed Assistant answer showed its reason only until the chat was reopened, and then only "This answer didn't finish." Reopened chats now show the same reason. Answers that failed before this release keep the generic text.
- On the web, a message sent in an Assistant chat that failed to load, such as an expired link, disappeared. Sending now waits until the chat has loaded. A chat that no longer exists offers New chat, and other failed loads offer Retry.
- On the web, amounts on Assistant cards were grey and light, and income amounts lost their green. They are now ink and medium weight, and dates and amounts line up from row to row.
- On the web, recent chats in a new Assistant chat sat off-center: long titles widened the list past the right edge of the message field, and on phones pushed the dates off the screen. Long titles now end in an ellipsis, and the list has the field's width: titles start where its text starts, and dates end at the send button. On phones, the message field now has the conversation's insets, so cards and questions are as wide as the field.
- On the web, wide tables in Assistant answers scroll sideways instead of breaking amounts across lines, and answer headings are no longer smaller than the text.
- On the web, approving a change in a reopened Assistant chat faded in the whole answer above the card again. Only new text fades in now.
- After you stopped the Assistant while it was reasoning, its activity line read "Thinking". It now reads "Thought", and "Reviewed N ledger views" counts only the reads that finished.
- On the web, Copy showed "Copied" even when the browser refused the clipboard. It now shows it only after the text was copied.
- On iOS, allocation rows on Assistant cards split "of" across two lines or dropped it ("214,00 €428,00 €") and cut titles short, and in privacy mode "of" vanished from every row. Each amount phrase now stays in one piece and moves under the titles when it doesn't fit beside them. The card footer no longer hyphenates Dismiss, and at large text sizes rows stack and dates stay on one line.
- On iOS, tables, code blocks, and quotes in Assistant answers ran together into one paragraph. They now show as a table, a code block, and an indented quote.
- On iOS, Copy Response on earlier Assistant answers was unavailable while a new answer streamed; now only Retry waits. Opening a chat shows the app's usual loading and "Couldn't load" states, "Stopped" matches the failure label, failed cards dim like dismissed ones, Dismiss and the card's verb have full-size touch targets, VoiceOver announces when an answer starts and ends, and Reduce Motion also stills the answer's fade-in.
- On the web, Assistant cards had several small inconsistencies: failed cards didn't dim like dismissed ones, outcomes used different icons and sizes, a narrow card wrapped its total onto two lines, and the first activity label appeared without its motion. Outcomes now share one style, a narrow card moves its buttons to their own line, and the activity line has a 44-pixel touch target on phones.

## [0.8.8] - 2026-10-18

### Fixed
- The Assistant sometimes listed single transactions at 100 times their amount, because it read amounts in cents as euros. Its tools now give each amount as euro text beside the cents, and the Assistant writes amounts from that text.
- On iOS, the Assistant's send button sat 1 point low in the message field. It is now centered, with even space around it.
- On iOS, after you sent a question of several lines, the empty message field kept their height until the answer arrived. It now returns to one line when you send.

## [0.8.7] - 2026-10-18

### Fixed
- After you approved a change, Anthropic rejected the Assistant's next request and the model continued without its earlier reasoning, because the start of the chat had changed. The date, categories, tags, and recent changes now come with your question and are sent again only when they change, so each request in a chat repeats the previous one.

## [0.8.6] - 2026-10-18

### Changed
- A release publishes its Docker image only after the image starts and answers `/api/mobile/status`, so a release that cannot start never becomes `latest`.

### Fixed
- With an Anthropic backend, every Assistant question failed in 0.8.5 because Anthropic rejected the schema of the tool that proposes changes as too complex. That tool's arguments are no longer enforced by Anthropic; the server still checks every change before it shows a card.

## [0.8.5] - 2026-10-18

### Added
- The Assistant can move transactions to Trash, archive categories and tags, remove budgets from a month on, and end recurring payments. Each change waits for your approval on a card, and Undo reverses it: transactions come back from Trash, archived categories and tags return, and budgets and end dates go back to what they were.
- The Assistant reads your data with a read-only query of your own rows, so it can filter, group, and count transactions in any way, and it now sees Trash, recurring payments, rules, and durable purchases. It also reads your balance history and forecast. Each query runs on a private copy of your rows, stops after 2 seconds, and returns at most 100 rows. The copy is a temporary file in the server's temp folder, deleted when the answer ends.
- The Assistant knows the app's pages and whether you use the web or iOS app, so it can say where to find something. Its links to pages, such as Budgets, open them in the app on the web and iOS.

### Changed
- On iOS, a short success tap now confirms copying a new ingest token, merging a category or tag, finishing a receipt upload on a transaction, importing a CSV file, and accepting a rule suggestion. The Quick Add button no longer taps when it opens the sheet.
- On iOS, sending an Assistant message hides the keyboard so the answer has room, and Send turns into Stop in place.
- Assistant answers on the web no longer show images. An image in an answer could load from any server and send data in its address.

### Fixed
- On iOS, the period menu tapped when a drill-down or Show all time changed the period. It now taps only when you pick a period from the menu.
- On iOS, Match all on the reconciliation screen tapped success when no row could be matched.
- On iOS, coming back to the Assistant showed the open chat from its first message. It now shows the latest answer.
- On iOS, scrolling to the end of an Assistant chat after sending could show extra empty space and hide the question under the header. The question now rests just below the header, with its answer below it.
- On iOS, a message could be sent while an Assistant chat was loading or had failed to load. A chat that fails to load now says so and offers Try Again.
- On iOS, a new Assistant chat could scroll although it fits the screen, its recent chats faded out under the first question, and Retry under a stopped answer without text sat out of line.

## [0.8.4] - 2026-10-17

### Changed
- On iOS, an image receipt opens at once like a photo: it zooms out of its preview, sharpens when the original arrives, zooms with a pinch or a double tap, and closes with a swipe down. Opening it again needs no new download until you sign out or the app restarts, when the downloaded copies are deleted. PDFs still open in Quick Look.
- On iOS, while you edit a field on a detail screen, Done sits in the navigation bar in place of the actions menu instead of floating above the keyboard.
- On iOS, photos taken or picked as receipts upload as standard-range JPEGs instead of HDR ones.

### Fixed
- On iOS, unlocking with Face ID after more than 20 seconds away opened the Dashboard. It now returns to the screen you left. An open sheet or receipt closes when the app locks.
- Receipt thumbnails of phone photos could show sideways, because the server ignored the turn the camera stores with the photo. The server makes new thumbnails in the receipts folder's `.thumbnails` folder; the old `.thumbs` folder is no longer used and can be deleted.
- A receipt thumbnail requested while the server was still making it could arrive cut off.
- On iOS, a receipt preview could stay a document icon after a slow or interrupted load, or when the server couldn't make a thumbnail. It now loads again next time, and shows the original image when the server has no thumbnail. On the web, an image receipt without a thumbnail showed a PDF icon; it now shows an image icon.
- A JPEG receipt over the server's 20-megapixel thumbnail limit, such as a 4500×6000 photo, got no thumbnail. The limit now applies to the size the server decodes, and it decodes a large baseline JPEG at a reduced scale. Progressive JPEGs and other formats over the limit still get no thumbnail.
- On iOS, the top-left corner of a detail screen's name was clipped.

## [0.8.3] - 2026-10-17

### Added
- Admin → AI usage, on the web and iOS, shows every AI feature's usage: the Assistant, categorization suggestions, and rule suggestions. A chart shows cost or tokens by day, week, or month for each feature's model and backend. Open a model to see its usage alone, and open an Assistant chat to see the tokens and cost of each of its latest 100 turns. Other users' chats show as "Chat by" their username, without their titles. Models without a published price, such as a self-hosted model, show tokens only.
- `GET /api/admin/ai/usage` and `GET /api/admin/ai/usage/chats/{chat_id}` return this usage. They need admin access.

### Changed
- Admin → Assistant usage is now Admin → AI usage.
- The server keeps every AI run's usage. It still clears the stored prompts and outputs of runs older than 30 days, or beyond each user's latest 1,000, but keeps their time, feature, backend, model, tokens, and cost. Before, it deleted those runs, so All time covered only the last 30 days. A run cut off mid-call, for example by a restart, counts as failed after a day.
- Runs from before this version show their backend's kind, such as `openrouter`, instead of its name. Assistant turns from before this version count in the totals but are not listed under a chat.
- Transaction lists show what a reimbursed expense cost you after reimbursements, matching the day totals. On the web desktop layout the charged amount sits struck through before it, and the printed ledger does the same. On mobile web and iOS the row shows the net with the reimbursement mark, so iOS rows now show reimbursements at all. Reimbursement income is muted and carries the same mark, since its expense already counts it. This applies to Transactions, tags, categories, and the dashboard's Recent list.

### Removed
- `GET /api/ai/usage/summary`. Use `GET /api/admin/ai/usage`.

## [0.8.2] - 2026-10-16

### Fixed
- With an Anthropic backend, every Assistant message failed because Anthropic's API refused the Assistant's tool definitions as too complex. The Assistant now answers with Anthropic models.

## [0.8.1] - 2026-10-16

### Changed
- An Assistant card from 0.8.0 that edits transactions, or that undoes added or edited transactions, says to ask again if it is still waiting after the update. The Assistant can't undo transactions it added or edited under 0.8.0.

### Fixed
- With an Assistant chat open in two windows, retrying an answer in one while approving its card in the other could leave the change applied with its card gone. The chat now keeps the approved answer and its card, and the retried answer isn't saved.
- Approving an Assistant card that edits transactions, or that undoes transactions it added, applied it even when a date, amount, title, or category on the card had changed since, or when the category it moves them to had been archived since. The card now says so and changes nothing.
- After a restart, the server stopped answering every request for several seconds on a Raspberry Pi the first time Admin > AI listed a backend's models, or the first time it made a categorization or rule suggestion, while it loaded the backend's library. Saving AI settings during that pause could fail and leave the Model menu empty. The server now answers other requests while the library loads.

## [0.8.0] - 2026-10-16

### Added
- When a web page can't reach the server, for example while it restarts after an update, the page shows a receipt that keeps trying again and loads the page by itself once the server answers. Retry now tries at once. Errors the server returns still show the reason and Retry, and so does a proxy's 502 or 504 for one request while the server itself still answers.
- Print the web Transactions ledger from ⋯ › Print… or with Cmd+P (Ctrl+P on Windows and Linux). The printout lists every transaction for the current period and filters, grouped by day, and closes with the period's Spent, Cash in, and Net. Hidden amounts stay hidden.
- On iOS Insights, touch and hold the daily spending calendar, then drag to scrub through the days. Each day ticks as you pass it, harder on days you spent more.
- The Assistant reads recurring payments, the forecast, balance history, reimbursements, and durable purchases. It can filter transactions by several categories and tags, amount, and text, and group them by category, tag, merchant, month, week, or weekday, with a comparison period.
- The Assistant keeps your chats on the web and iOS: the header opens Recent chats and starts a New chat, a new chat lists recent ones instead of suggested questions, and on the web the URL names the open chat. While it works, one line names the current step (thinking, a note, or a ledger read); when the answer starts it folds into a summary that opens to list each step and the reasoning summary. Answers write amounts the way the app does (1 234,56 €).
- Ask the Assistant to add transactions, change the category, tags, or title of transactions, allocate a reimbursement to expenses (for example half of each), or set budgets. It shows the exact change on a card, and nothing changes until you tap the card's button; Dismiss, or a new message, leaves your data as it was. Transactions it adds keep the card's category and tags; rules and suggested categories don't change them. Ask it to undo a change it made, and it shows that on a card too. `POST /api/assistant/chats/{chat_id}/approvals/stream` approves or dismisses a card and streams the rest of the answer.
- Assistant answers link the transactions they name. On the web a link opens the transaction in a peek beside the chat; on iOS it opens the transaction's page.
- Settings › Assistant on the web and iOS sets how long the server keeps your Assistant chats: 7, 14, 30, or 90 days after the last message, 14 by default. Older chats, and the record of changes made in them, are deleted each night. `GET` and `PUT /api/assistant/settings` read and change it.
- On iOS, a reimbursement's Allocate button opens a menu with the remaining amount, half, and a third of the expense, like the web's ½ and ⅓ buttons. Pick one to allocate it without typing; Other Amount… opens the amount field as before.
- Allocate a reimbursement from the expense it pays back. On the web, the expense's Reimbursed property has a + that picks a reimbursement with money left and an amount, with ½ and ⅓. On iOS, tap Reimbursed to pick a reimbursement, then Remaining, Half, Third, or Other Amount…. Reimbursements with money left are listed newest first, up to 10, by the new `GET /api/transactions/{id}/open-reimbursements`. With an older server, the iOS row shows only the total.

### Changed
- **Breaking:** AI configuration moves from `EXPENSES_LLM_*` to named backends in `EXPENSES_AI_BACKENDS`, with `EXPENSES_AI_<NAME>_KIND`, `_BASE_URL`, and `_API_KEY` for each. Kinds are `anthropic`, `openai`, `openrouter`, and `openai-compatible`, so the Anthropic API now works directly. The server refuses to start while any `EXPENSES_LLM_*` variable is set; see the AI section of the README. Docker Compose passes the repo-root `.env` file to the container, so backends of any name reach it.
- An admin turns on each AI feature (the Assistant, categorization suggestions, rule suggestions) in Admin > AI on the web and iOS, and picks its backend, model, and thinking level for the whole server. Per-user AI settings are gone, and every AI feature starts off after the update.
- Admin > Assistant usage covers all users and needs admin elevation. Costs are estimated in US dollars from published model prices.
- **Breaking (API):** The server stores Assistant chats. `POST /api/ai/spending-chat/stream` is replaced by `POST /api/assistant/messages/stream`; `/api/assistant/chats` lists, opens, and deletes chats, and `POST /api/assistant/chats/{chat_id}/retry/stream` answers the last message again. A stopped answer keeps what it wrote so far.
- Redesigned the iOS app to match the web redesign in light and dark. Dashboard, Transactions, Budgets, and Insights are tabs; More lists Forecast, Uncategorized, the Manage screens, the Tools, Settings, and Admin. Every screen takes the web page's content: transaction and Manage details save each field as you edit it, Uncategorized accepts or rejects suggested categories, Trash restores or deletes in bulk, Budgets steps through months with pace, Insights shades overspent months and shows the month grids, daily calendar, and budget history, Reconcile reviews statement rows in suggested, several-match, and no-match groups with ignore reasons, Ignore Remaining Rows, and a Resolved view, Settings and Admin have the web's sections, and the Assistant lists each tool step with its result. Without a stored session the app opens on one sign-in screen.
- The redesigned iOS app adapts to every text size, including the accessibility sizes, and follows Increase Contrast and Reduce Motion. Entry sheets ask before discarding what you entered, screens that fail to load offer Try Again, and the Insights, Forecast, and What If charts label their amounts.
- The iOS Transactions search field starts hidden. Pull down at the top of the list to show it.
- When the iOS app is locked and Face ID is canceled, the app shows a sign-in screen. Sign in with the server account there, or tap Unlock with Face ID to try again.
- Hide amounts on iOS covers every amount in the app, including Assistant answers, and blurs amounts instead of drawing gray boxes.
- iOS CSV export moves from Reports to Settings > Import and Export, next to the portable archive. Reports builds the web's report, including category and tag scope, and opens the PDF in Quick Look.
- The redesigned iOS app needs a 0.7.1 or later server.
- An expense's Durable property shows only while it is tracked. Start tracking from ⋯ › Track as durable… on the web, or ⋯ › Track as Durable… on iOS.
- The amount a reimbursement suggests for an expense it already pays back now includes what is allocated there, because saving replaces that allocation.
- The server records a device's last use at most every five minutes instead of on every iOS request, so the iOS device list can show a last use up to five minutes old.
- The web Transactions, Uncategorized, and Reconcile match searches ask the server once typing pauses instead of on every key. Printing the Transactions ledger loads 1,000 rows per request instead of 100, and Undo after Match All or Ignore Remaining Rows in Reconcile takes one request per 500 rows; rows that changed since stay as they are.
- Saving a transaction on the web no longer reloads every category's and tag's all-time totals for the pickers, and the Insights month grids and daily calendar no longer redraw every cell while the pointer moves.
- After a save, iOS reloads the Transactions pages already loaded four at a time instead of one after another. The Dashboard reloads after a change, or when you return to it a minute or more after its last load, instead of each time it appears. Assistant answers redraw less while they stream, and receipt photos are prepared off the main thread.

### Removed
- Sign in with ChatGPT, the `connect-chatgpt` command, and `EXPENSES_AI_CREDENTIAL_KEY_FILE`. Existing installs can delete `EXPENSES_DATA_DIR/secrets/chatgpt/` and revoke the Expenses connection in ChatGPT's settings.
- The iOS AI triage queue for uncategorized transactions, and the iOS Insights flow, rings, durables, and movement views.
- The Add another switch in the web and iOS add-transaction forms. The form now closes after each add.

### Fixed
- Admin › Assistant usage on the web and iOS rounds costs under 1 to three significant digits, so a cost such as $0.0000213 per chat no longer overflows its card.
- iOS camera receipts are saved at one pixel per point, so their thumbnails stay under the server's pixel limit.
- Canceling Face ID on the iOS lock screen no longer starts Face ID again right away.
- The web Budgets Annual band no longer counts spending and limits twice when an overall annual budget sits next to category budgets. With an overall annual budget, the band shows its figures.
- iOS searches and account labels that contain + no longer reach the server with a space in its place.
- The iOS app no longer keeps server responses, such as receipt images, in its disk cache.
- Editing a transaction on iOS while the phone is in another time zone than the server no longer moves its time or booking date: iOS shows and saves stored times in the server's time zone. Balance snapshot times no longer shift by the UTC offset on iOS, because `GET /api/settings` now returns each snapshot's `as_of_at` with the server zone's offset, as `occurred_at` already does.
- Amounts with a third decimal, such as 12,345, are rejected on the web and iOS instead of being rounded to cents.
- Periods, budgets, the weekly digest, and durable purchase ages now count days in `EXPENSES_TIMEZONE`, not the host's system clock. On a host that runs in UTC, today's transactions no longer drop out of the dashboard, transactions, and insights in the hours before UTC midnight, and This month no longer points at the previous month on the first day of a month.
- Opening a web page whose code can't load no longer leaves a blank window. While the server is down, the page shows the can't-reach-the-server receipt and reloads by itself once the server answers; otherwise, for example after an update renamed the page's files, it keeps the page title and offers Retry. When the add-transaction form's code can't load, a message offers Reload and the page stays.
- Moving a recurring rule's start later kept its earlier next occurrence, so the rule could post before its start. Saving a rule whose start is after its next occurrence now moves the next occurrence to the start.
- Saves made while an AI feature waited for its model, such as an Assistant answer, could stall for five seconds and fail with "database is locked". The AI job no longer holds the database's write lock during the model call.
- CSV and statement imports, archive imports, receipt uploads, and email ingest no longer pause every other request while the server processes them.
- When the iOS app's session expired or was revoked while the Dashboard or Transactions loaded, Sign in stayed disabled until the app restarted. Sign in now works right away.

## [0.7.1] - 2026-10-14

### Added
- Reconcile can ignore every remaining row to review at once from ⋯ › Ignore remaining rows…, within the account filter. `POST /api/reconciliation/bank-rows/ignore-open` ignores all open rows, optionally for one `account`, and returns their ids.
- The dashboard's `budget_pace` includes the overall budget's `spent_cents`, `remaining_cents`, `daily_remaining_cents`, and `days_remaining`.

### Changed
- On mobile, the dashboard opens with one summary card: Spent, the overall budget with what is left per day and the likely month total, then Balance, Cash in, and Net. Budgets and Recent follow, and Category share shows a small ring with its five largest shares.
- Insights' Income and expenses chart shades months where expenses exceed income as Overspent instead of Saved, and draws the month in progress dashed without shading.

### Fixed
- Category share on the dashboard included only the eight largest categories, so its total fell short of the period's spending.
- Text fields filled in by the browser or a password manager showed the browser's autofill color as a box inside the field.

## [0.7.0] - 2026-10-13

### Added
- API fields and endpoints for the redesigned web UI: a transaction list `total`; net and reimbursed amounts, `created_at`, and the linked bank row on transaction detail; paged Trash with bulk restore and permanent delete; an admin purge preview; month-end balance history; period totals on categories and tags; tag `created_at`; `category_id` on breakdown items; a 6- or 12-month category breakdown; and Insights month grids, recurring split, a 53-week day calendar, budget history, `recurring_cents`, and income and expense totals for the exact period with its month count.
- An optional `rule_anchor_date` on the recurring preview, so a saved rule previewed from its next occurrence keeps its original schedule, and the transaction `type` on Digest auto-posted items.
- Uncategorized transactions show local-model category suggestions while automatic categorization is on and trained. A rejected suggestion is remembered per transaction, follows its category through a merge, and is kept in portable exports.
- `GET /api/settings/auto-categorization`, and the minimum training history (`min_history`) in automatic categorization settings.
- Bulk transaction edits accept an optional `expected_category_id` and skip transactions in any other category, so undoing a category change leaves a transaction changed since as it is.
- Attachment uploads accept an optional `replaces_attachment_id`, which swaps that attachment for the new file in one request, so a receipt can be replaced at the five-attachment limit.
- Bank reconciliation records how each statement row was resolved (matched, created, or ignored) with an optional ignore reason. New endpoints list open and resolved rows by account with paging, list bank accounts, search all transactions of the row's direction for a match, accept suggested matches in bulk (accepting a suggestion returns the matched transaction), and optionally update the transaction amount to a EUR bank amount when matching, returning the replaced amount. Creating a transaction from a row accepts tags and notes. Reopening can move the created transaction to the trash, can require the row's expected outcome and transaction, returning 409 when the row changed, and can restore the amount a match replaced; matching can restore the created outcome, taking its transaction back out of the trash.

### Changed
- Redesigned the web app around one quiet visual system in light and dark. Desktop has a sidebar and an inset page panel; mobile has a tab bar with a More sheet. Every page, chart, dialog, and menu uses the same components, and charts can show their data as a table.
- Transactions open in a side peek or a full view where every field saves as you edit it; a failed save keeps your entry and shows the error. `/transactions/:id/edit` now opens the transaction. Adding a transaction starts from the Transactions header on every layout.
- Settings and Admin are sections with their own URLs, and changes save at once. Admin asks for your password in place before showing server sections.
- Reconcile reviews statement rows in suggested, several-match, and no-match groups, with Match all, a search for any transaction, ignore reasons, create and match, Undo for every action, and a Resolved view filtered by outcome and account.
- Bank rows matched to a transaction that is later moved to the trash are open for reconciliation again.
- Reconcile suggests a match for a non-EUR bank row only from a transaction entered in that currency with the same amount, not from a euro transaction with the same number.
- Upgrading backfills existing bank rows as ignored (if reviewed) or matched. Rows created from a statement before this release are marked matched, because they cannot be told apart from matched rows.

### Removed
- The separate transaction edit page, and the mobile navigation drawer and floating add button.

### Dependencies
- Replaced ESLint and its plugins with oxlint for web linting. `npm run lint` keeps the previous rules and adds design rules that keep pages on the shared component kit.
- Removed Recharts, class-variance-authority, tailwind-merge, and the IBM Plex Mono font from the web app. Tailwind CSS now supplies only the CSS reset.

## [0.6.1] - 2026-10-12

### Dependencies
- Updated Pydantic AI Slim and Pydantic Graph to 1.107.7, including upstream security fixes while remaining on the 1.x release line.
- Updated Mako to 1.4.2 to include upstream security and bug fixes in Alembic's template dependency.

## [0.6.0] - 2026-10-12

### Added
- Per-user local automatic categorization in web and iOS settings, off by default with an adjustable minimum confidence (default 80%). Settings show training progress and issues separately from unsaved changes; the toggle alone indicates when categorization is active. Enabling trains from categorized history; enabled users are checked weekly for changed training data.
- New expenses use calibrated title-neighbor predictions only after manual categories and deterministic rules. Unreviewed predictions are excluded from training, and the previous model remains available during retraining.
- Choose minimum confidence from 0–100% in 1% steps using a number field with up/down arrows on the web or a compact percentage row that opens a native wheel picker in an iOS bottom sheet.

### Fixed
- Restore focus to the mobile Add button after dismissing its dialog in WebKit.
- Ingest audit logs identify automatic category assignments instead of reporting the original category resolution.
- Discard unsaved iOS categorization settings and dismiss the confidence picker when the signed-in account changes.
- Ignore completed categorization saves and errors from an old iOS session after switching accounts.
- Preserve automatic-category confidence in portable exports so unreviewed predictions remain identifiable when migrating data.
- Bound temporary vocabulary collection during local model training to reduce peak memory for long, diverse transaction titles.
- Remember insufficient training histories so weekly checks retry only after eligible data changes, while retaining any previous model.

## [0.5.3] - 2026-10-06

### Added
- Optional Sign in with ChatGPT plan usage, with a local connection helper, protected per-user credentials, renewal, and disconnect controls.
- Per-feature provider, model, and thinking-level settings on web and iOS, with model discovery for ChatGPT and OpenAI-compatible providers.
- Custom ChatGPT model IDs on web and iOS, validated with the connected account before saving when absent from the model catalog.

### Fixed
- Preserve ChatGPT usage-limit recovery guidance for standalone streaming errors and SDK error envelopes.
- Compact AI settings on desktop with aligned model controls, responsive spacing, and save and validation feedback beside the save action.
- Apply OpenAI strict tool schemas to ChatGPT requests and preserve provider-specific recovery messages for failed requests.
- Gave the Dashboard recent-transactions link a minimum 44-by-44-pixel touch target on mobile.

### Dependencies
- Updated source-map-js to 1.2.2 to fix a source-map parsing denial-of-service vulnerability in frontend tooling.
- Removed the unused shadcn generator dependency and its vulnerable dependency chain from frontend installs.
- Updated Tiptap, HTTPX2/HTTPCore2, and frontend tooling dependencies to address reported security vulnerabilities. HTTPX2 now uses the operating system certificate trust store and bounds streaming decompression memory.
- Updated WeasyPrint to 70.0, AnyIO to 4.14.2, urllib3 to 2.8.0, ip-address to 10.7.2, undici to 7.30.0, and affected Markdown and frontend tooling dependencies to resolve current dependency audit findings.

## [0.5.2] - 2026-08-22

### Fixed
- Restored Dashboard spending-band categories to their correct stack positions after clearing a tag filter.

## [0.5.1] - 2026-08-22

### Fixed
- Aligned the Budgets and Digest period navigators, replaced the misplaced native iOS budget month picker with an anchored picker, and let both toolbars span the mobile viewport without changing their desktop widths.

## [0.5.0] - 2026-08-22

### Added
- Tags can be archived and restored without losing their settings or existing transaction associations; archived tags leave future assignment pickers while remaining editable and hard-deletable.
- Each tag can be hidden independently from analytical and transaction filter menus.

### Changed
- Historical filter menus continue to offer archived tags unless they are explicitly hidden, and applied hidden tag scopes remain named and removable.
- Editing transactions or applying name-based rules, templates, and bulk changes no longer silently restores archived tags.
- Removed redundant narration, repeated helper text, decorative sublines, and obvious-control copy across the web interface while retaining decision-critical consequences, exact values, states, errors, and accessibility text.
- Clarified that the Admin recurring catch-up action posts all overdue transactions.

### Fixed
- Kept the desktop sidebar's scroll gutter stable while hiding its scrollbar thumb until the navigation is hovered or keyboard-focused.
- Docker Compose now forwards `EXPENSES_AUTH_SIGNUP_ENABLED`, so setting it to `false` in `.env` disables self-service signup as documented.

### Dependencies
- Updated the locked pip tool from 26.1.2 to 26.2.1.

## [0.4.10] - 2026-08-21

### Added
- Dashboard, Insights, and Transactions can temporarily include or exclude several tags; transaction lists, summaries, exports, bulk scopes, drill-downs, and analysis values share the same scope while actual balances and budgets remain unchanged. iOS retains its multi-tag exclusion filter.
- PDF reports can include only transactions with any selected tag or exclude transactions with any selected tag across summaries, breakdowns, trends, subtotals, and transaction tables.
- `uv run dev --tailnet` now creates a temporary, loopback-backed Tailscale Serve preview with automatic port selection and cleanup; detached previews can be managed with `--detach` and `--stop`.

### Changed
- Reworked mobile web chrome around page-owned Menu/Back title rows and one overlay-aware floating create action shared by Dashboard, Transactions, and the planning, automation, and library pages. Removed the persistent web theme toggle so appearance is configured only in a more compact Settings card.
- Unified page-level web filtering around a visible quick period switch plus one shared Filters gateway for occasional type, category, and tag scopes. Desktop uses an anchored apply/cancel panel, mobile uses the matching bottom sheet, active badges count filter kinds, and compact chips summarize the applied scope. Insights keeps chart category and budget month beside the sections they configure.
- Kept Dashboard and Insights filtering focused on include-or-exclude tag scopes; transaction type remains a Transactions-ledger and report-builder option.
- Standardized period-based web pages on one responsive scope header, with title-left and quick period/Filters controls-right when space allows. Insights and Recurring now use URL-backed page tabs for their whole-page modes, and Transactions keeps Search directly available while grouping Inbox, Trash, and CSV export in an overflow menu.
- Tightened the mobile Transactions header by moving its overflow menu beside the page title and moving the four-choice period selector into the staged filter sheet, where non-default periods remain visible in the filter badge and active chips.
- Removed redundant explanatory sentences from filter panels and active-filter rows so the controls and concise state chips carry the interface.
- Hardened temporary Tailnet previews with per-checkout ownership checks, serialized lifecycle operations, private bounded logs, and recoverable cleanup state.

### Removed
- Removed the unused `/api/kpis` endpoint; Dashboard and report calculations continue to use their purpose-built service paths.

### Fixed
- Fixed elevated Admin routes rendering without their shared shell context and restored mobile navigation focus to the current route after drawer navigation.
- Prevented stale or contradictory transaction bulk scopes from being submitted while changed filters are still loading, and reject requests that try to include and exclude tags simultaneously.
- Kept Dashboard spending drill-downs, Insights top tags, and tag-scoped PDF running balances and subtotals within the selected tag scope, including reimbursement adjustments.
- Reduced filtered Dashboard sparkline work to batched monthly calculations suitable for constrained self-hosted hardware.
- Kept the checked-in iOS API contract and fixtures synchronized with report tag filtering, and fixed the native Dashboard request return path.
- Report generation now requires at least one selected tag when Only include or Exclude mode is chosen instead of silently generating an unfiltered report.
- Kept the desktop page canvas stationary when modal dialogs open and close on browsers with classic scrollbars.
- Aligned the mobile Transactions search clear control with the search field's trailing edge.
- Aligned desktop page actions with the centered content canvas on wide displays and kept the page stationary while anchored filter panels open and close.
- Kept the shared quick-period selector and Filters trigger at the same height across mobile and desktop page-scope headers.
- Mobile Transactions search now expands into a field inside the control row instead of opening a popover that rendered below the visible viewport, where tapping Search appeared to do nothing in Safari. Filters slides out of the row while search is open and returns when it closes.
- Kept the desktop page canvas stationary when switching between Insights tabs whose content needs different amounts of vertical space or opening the Transactions overflow menu.
- Kept desktop filter panels and their Apply/Cancel actions inside short browser viewports while allowing long filter lists to scroll.
- Removed the unintended outline-like ring from the Transactions page's search and header action buttons on desktop and mobile.
- Tag filter menus now let users choose Include or Exclude before selecting any tags and stay open for the following selection.
- Tag filter lists now show a distinct checkbox for every choice before it is selected.

## [0.4.9] - 2026-08-20

### Changed
- Unified analytical page headers, ordinary form fields, inline actions, and ledger surfaces around the shared web UI patterns so sibling workflows now keep the same hierarchy and control treatment on desktop and mobile.
- Admin purge, rollup rebuild, and recurring catch-up actions now report accessible inline outcomes instead of interrupting the workflow with native browser alerts.

## [0.4.8] - 2026-08-19

### Changed
- Reconciliation now processes CSV files into one focused inbox, makes likely transaction matches easier to scan, preserves a reviewed outcome for known discrepancies, and lets users edit a new transaction before creating and linking it to a bank row.

## [0.4.7] - 2026-08-16

### Changed
- Web charts now use Recharts SVG rendering, rounded chart geometry, roomier mono axes, quieter grid lines, compact theme-aware hover tooltips, and 15%-faster animation across the dashboard, Insights, Forecast, What If, Budgets, Tags, Recurring, and Admin views. Financial meaning, drill-downs, keyboard access, privacy behavior, and the surrounding page design remain unchanged; the native iOS app continues to use Swift Charts.

### Fixed
- Dashboard spending-band tooltips now render above their chart rows and nearby cards instead of being clipped to the 24px band, while the chart legend stays inside its card.
- Dashboard, Forecast, What If, and budget range areas now use their intended 16-18% shading instead of Recharts reducing them by another 40%.
- Dashboard actual and likely balance strokes now animate as one continuous timeline instead of drawing as two separate lines at the same time.
- Tag detail sparklines now preserve the full backend trend instead of treating coordinate pairs as raw values and plotting the wrong shape.
- Keyboard focus now enters and stays within the responsive navigation drawer without being reset mid-navigation, returns to the invoking control after drawers, dialogs, and sheets close, moves into revealed transaction search, and remains on a template after keyboard reordering; Admin logs also expose explicit keyboard and screen-reader Inspect actions.
- Mobile controls now keep at least a 44px effective touch target across navigation, filters, tags, selection, reports, imports, switches, chart data, and transaction maps while preserving compact desktop density; Transactions actions also stay beside the page title, and long native-select options no longer widen transaction editors beyond the viewport.
- Route and subquery failures now retain consistent page context and offer Retry, missing resources provide a direct return path, and failed mutations—including FastAPI validation responses—show accurate, readable detail instead of raw JavaScript or JSON error text.
- The Budgets Add action now appears only after its route data is ready, preventing a click during loading from being silently discarded.

### Dependencies
- Replaced Chart.js and react-chartjs-2 with Recharts and react-is in the web frontend.

## [0.4.6] - 2026-08-16

### Changed
- Replaced the web Sankey and the native iOS source/use lists with a responsive Net view built from recorded income and expense totals. Small categories group under Other without inventing links between income sources and spending; both clients include selection, details, and a full data view, while web keeps expense drill-downs.

### Dependencies
- Removed the web Sankey plug-in after replacing that chart with the focused Net view.

## [0.4.5] - 2026-08-15

### Changed
- Destructive and bulk actions across the web app now confirm through a shared in-app dialog instead of the browser's native confirm prompt, and rule deletion plus budget-plan removal now ask for confirmation before deleting.
- Web dialogs and bottom sheets now animate open and closed; previously they appeared and disappeared instantly because the motion styles never ran.
- Buttons across the web app share one press response (a subtle scale with fast, named transitions) instead of mixed or missing feedback per button style.
- Web pages now show their title and a panel-shaped placeholder while route data loads, replacing the bare "Loading …" text line that shifted the whole layout on arrival. The placeholder only appears when a load is still pending after 250ms, so fast page switches swap straight to content without a flash.
- Analytics charts no longer play Chart.js's default one-second redraw animation when periods or filters change, keeping updates instant and cheap on small hosts.

### Fixed
- Segmented controls (time range and mode selectors) no longer slide their selection highlight in from the control's corner when a page or sheet first renders; the highlight now appears directly under the active option and animates only on selection changes.

## [0.4.4] - 2026-08-14

### Changed
- Reworked the web tag detail page into a balanced summary, activity, settings, and breakdown layout. Tag settings now stay read-only until Edit opens the focused editor, matching the rest of the app instead of leaving a form permanently visible.

### Fixed
- Automatic start and end date fields now stay within tag modals on iPhone Safari instead of overflowing when WebKit miscalculates padded controls at full width.

## [0.4.3] - 2026-08-14

### Dependencies
- Updated Python AI and frontend dependencies to resolve the current published security advisories.

## [0.4.2] - 2026-08-14

### Added
- Tags can now define an inclusive automatic date range. Web and iOS transaction forms show matching tags as removable defaults, while token-authenticated ingest attaches them silently; recurring posts, reconciliation, and imports remain unchanged.

### Changed
- The Dashboard's six-month spending chart now shows the current month at the top instead of the bottom.

## [0.4.1] - 2026-07-23

### Changed
- Simplified the web login screen to one centered sign-in form, removed promotional copy, and capitalized the Expenses name consistently.

### Dependencies
- Updated frontend development dependencies to address high-severity security advisories.

## [0.4.0] - 2026-07-21

### Fixed
- Transaction search now accepts untitled records.
- Filtered transaction summaries now evaluate fuzzy title and description matching once per request instead of repeatedly scanning the ledger for each total.
- Query-wide bulk actions now wait for the authoritative matching count before they can run, preventing the selection copy from understating how many transactions will be affected; changing search or filters mid-selection re-disables them until the new count arrives instead of trusting the previous filter's count.
- Mobile transaction periods now remain staged until Apply, long Assistant replies stay scrolled within the conversation, and the Dashboard skips its desktop-only forecast request on mobile and historical periods.
- Keyboard focus is visible on shell actions and the reconciliation file picker; future budgets no longer show premature pace labels, Insights reports the selected range length, and reopened category/tag dialogs clear prior create errors.
- The Dashboard planning metric now shows overall pace when configured, otherwise summarizes category-budget health, and disappears without budgets; the no-budget layout uses three equal desktop metrics and a full-width mobile net-movement row instead of leaving a blank slot or permanent setup prompt.
- The web Dashboard now fills the available desktop recent-transactions panel with complete rows while keeping four rows on mobile, and category donuts use aligned responsive legends plus percentage-only segment tooltips, removing nested scroll regions that previously intercepted normal page scrolling.
- The Dashboard privacy toggle now keeps budget pace and recent transaction amounts readable while still concealing headline and analytical financial values.
- Forecasts now include expected cash flow between today and the end of the current month, removing the previous gap before the first projected month.
- Forecasts and the forecast backtest no longer double-count auto-posted recurring rules: a rule's monthly amount is only subtracted from months where the rule did not post its own transaction, so categories with an auto-posting rule keep their genuine variable spending in the model instead of it being zeroed out.
- Forecasts no longer learn manually recorded USD, yearly, or already-ended recurring payments as variable spending before projecting the same patterns again, and Dashboard balance history no longer plots unsupported points from before the first balance snapshot.
- The Dashboard balance chart and six-month category bands now label months correctly in timezones west of UTC; previously every month label rendered one month early there.
- Applying a bulk transaction change now leaves its outcome summary (resolved, skipped, deleted, and restored counts) visible on both desktop and mobile until dismissed, instead of closing the bulk panel with no confirmation.
- Accent-colored controls in dark mode now use dark ink text that meets WCAG AA contrast instead of low-contrast white, and the category-band chart assigns colors in stable first-appearance order so different categories no longer collide on the same color.

### Added
- Spending-chat `tool_call_end` stream events now carry a display-ready `result_summary` (for example "23 matches · €412.80 total") that the web Assistant shows in its expanded tool activity rows.
- Added an accessible six-month category-band view to the web Dashboard, backed by real monthly category totals and balances, plus filtered transaction summary totals for the working ledger.
- Added a comprehensive production-built Playwright gate covering desktop Chromium, mobile WebKit, route accessibility and overflow contracts, reviewed visual baselines, and critical Firefox, desktop WebKit, and mobile Chromium journeys.
- Added `uv run forecast-backtest` for read-only rolling historical accuracy and prediction-interval coverage checks.

### Changed
- Consolidated the web Budgets route into one monthly-first workspace: usual monthly plans, selected-month adjustments, and annual plans now share one editor and consistent rows instead of separate Month, Recurring, and Year tabs. Existing recurring plans, month overrides, annual budgets, and native iOS budget APIs remain compatible; changing a usual amount from a selected month now preserves prior periods and any already-scheduled future change.
- Reworked the web Assistant into a native chat-style workspace: its title and new-chat action now live in the top utility bar, the transcript is no longer enclosed in a card, tool lookups group into one expandable activity line, and scrolling up during a streamed reply no longer drags the reader back to the bottom. While a turn works, a shimmering progress line shows the active tool or the model's latest narration (static text plus spinner under reduced motion), sending scrolls the question to the top of the conversation with the reply streaming below in reading position, live answer text ends in an animated braille-sweep cursor, finished answers and sent questions offer copy actions, stopped or failed turns offer Try again without retyping the question, and screen readers get one completion announcement instead of per-chunk updates.
- Transaction search now uses case-insensitive substring matching plus RapidFuzz typo tolerance across titles and descriptions while retaining chronological ordering; period, type, category, and tag remain explicit filters.
- Tightened the mobile web Transactions header: Inbox, Trash, and Export CSV moved into an overflow menu, the filter trigger became a compact icon button with an active-filter count badge (replacing the mostly empty filters card), the search, filter, and overflow buttons now sit beside the page title in one row, and search opens as a full-width popover below that row.
- Reworked the web Transactions controls so higher-contrast page actions are separate from a height-aligned desktop filter bar whose period and type buttons keep comfortable spacing and whose category and tag filters widen into the available space; the desktop page-header search icon stretches sideways into an inline same-row title-and-description search bar with a text-only clear control and Escape/outside-click handling, while the mobile popover carries the same plain search and the filter sheet holds only period/type/category/tag. The redundant date-range readout was dropped from the collapsed mobile filters card to match desktop, page actions right-align on both viewports, and always-available row checkboxes plus an in-place segmented bulk scope replace the old Select mode and inserted bulk-controls row.
- Forecast now uses robust recent variable cash-flow medians, learns shrunken month-of-year patterns after two years of history, includes variable income, shows a deterministic 80% prediction range, and warns about expected intra-month balance lows. What-If comparisons reuse the same uncertainty paths so their deltas remain attributable to the selected changes.
- Replaced the old all-in-one `uv run test` command with `uv run fast-tests` for the normal Ruff, backend, frontend lint, and build gate plus `uv run full-tests` for deliberate complete browser verification; automatic CI now runs the fast gate while the full suite is manually dispatched.
- Reduced test-suite runtime: the fast gate now runs its checks concurrently with backend tests distributed across CPU cores, and the full Playwright suite gives every test worker its own isolated backend and temporary database so browser coverage scales with the machine in a single run with one report.
- Redesigned the complete web app as a responsive financial switchboard: desktop now exposes every available destination in a grouped sidebar, mobile uses a compact top action bar plus a labeled edge-attached menu, and each workflow now uses purpose-built planning, ledger, evidence, library, report, or conversation surfaces instead of generic card stacks.
- Dashboard, Transactions, Budgets, Insights, Forecast, What If, Digest, Recurring, Rules, Categories, Tags, Templates, Reconciliation, Reports, Assistant, Settings, Admin, and authentication now share the same warm paper surfaces, semantic signal colors, category icon language, monospaced financial figures, and intentional light/dark themes without changing their routes or supported actions.
- Refined the redesigned web workflows with flat divided ledger rows, compact dashboard composition charts and interactive category-band tooltips, a space-efficient Transactions filter sheet, page-specific create actions, modal Budget and Recurring editors, clearer transaction detail actions, a visual weekly Digest composition, and a bottom-anchored Assistant composer.
- Moved Templates, categorization Rules, Categories, and Tags to page-owned modal creation and editing, replaced compact row action labels with accessible icons, added a dedicated Tags merge modal, and made Templates directly reorderable by drag handle.
- Unified single-choice button groups around one sliding selection indicator, aligned the yearly Budget toolbar and Reconciliation file picker, removed duplicated period and balance-delta copy, and added exact custom hover values to Dashboard and What If balance charts.
- Reworked the mobile web layout around an unobtrusive top bar and full-height menu drawer, condensed Dashboard metrics and Transactions controls, removed the mobile balance history chart, made one-month Insights data visible, moved Budget and recurring-rule creation into the top-right action, and shortened recurring History controls.

### Removed
- Removed the legacy `search` metadata block from transaction-list and uncategorized-inbox API responses. No current client reads it; iOS apps older than this release fail to decode transaction lists until updated, so update the iOS app together with the server.
- Removed technical transaction-search syntax and its token metadata; search-like text such as `tag:Work` is now treated literally and filters are applied through the visible controls.
- Removed LLM-backed search translation, including its API endpoint and web/iOS client surfaces; natural-language transaction requests remain available through the read-only spending Assistant.

### Dependencies
- Added axe-core Playwright integration for automated accessibility checks across canonical web routes.
- Bundled IBM Plex Mono with the web app for privacy-preserving financial typography instead of loading a font from a third-party service at runtime.
- Added dnd-kit for accessible pointer and keyboard sorting of transaction templates.
- Updated Click and Pillow to releases that resolve their current published security advisories.
- Updated frontend transitive dependencies to resolve the current npm audit advisories.

## [0.3.4] - 2026-07-09

### Changed
- The native iOS transaction detail screen now shows the date and time on two separate rows (date above, time below) instead of on a single line.

### Fixed
- Transaction timestamps are no longer shown shifted by the timezone offset in the native iOS app (for example a transaction entered at 10:23 previously displayed, and pre-filled when editing, as 12:23 in Central European Summer Time). `occurred_at` is stored as a naive datetime in the configured local timezone; the API now emits it with that zone's offset so clients that would otherwise assume UTC display the correct local time. The web app was already correct and is unaffected. This applies to both manually entered and auto-ingested transactions.

## [0.3.3] - 2026-07-09

### Changed
- The native iOS transaction detail screen now shows a transaction's exact time next to the date (labeled "Date & time") when a time was recorded, instead of only the date. Transactions with no recorded time still show just the date. This matches the web detail page, which already displayed the time.
- Adding or editing a transaction now assigns tags by choosing from your existing tags instead of typing free text. The web Add/Edit forms show your current selection as removable chips plus a short "recent tags" chip row for one-tap picking and a search field to find the rest — a compact picker that stays small even with a large, growing tag set (for example many single-use, event-specific tags). The native iOS form's Tags row opens a searchable checklist of your tags, ordered newest-first. This makes the predefined tag list discoverable and avoids accidental typo-duplicates; new tags are still created on the Tags page (web) or in Organize (iOS), and archiving a finished tag removes it from the picker. A tag already on a transaction that has since been archived stays selected and is preserved unless you remove it.

### Fixed
- The native iOS app icon now follows the system's icon appearance, switching between its light, dark, and tinted variants automatically (for example when a Focus mode forces all icons dark, or in Dark Mode / tinted home-screen styles). The appearance-aware Icon Composer icon was present in the project but never wired into the app target's build, so the build fell back to a light-only icon set that ignored the system appearance.
- The web app's date and time fields (for example "When" in the Add transaction sheet) now center their displayed value on iPhone Safari and other mobile WebKit browsers. The previous centering rule targeted a pseudo-element that iOS Safari never renders, so the value sat left-aligned against the field edge.
- The web transaction detail page's Edit and Delete buttons now sit in the top-right corner of the header on mobile, on the same row as the "Transaction" title, instead of stacking on their own row beneath it.

### Dependencies
- Upgraded WeasyPrint (PDF report rendering) from 68.1 to 69.0 to resolve CVE-2026-49452.

## [0.3.2] - 2026-07-02

### Added
- The native iOS Transactions filter sheet now includes a "Time range" filter (All time / This month / Last month) alongside the existing type, category, and tag filters, so you can scope the list to the current or previous month. The active range shows as a filter chip and counts toward the filter button's active-state indicator (it applies to the active and uncategorized lists, and Bulk Edit's "All filtered" scope respects the selected range so bulk operations never reach transactions outside it).
- The native iOS Transactions list now shows clear empty states instead of a blank screen: a "No matching transactions" card (guiding you to adjust the search or clear filters) when a search or filter returns nothing, a "No transactions yet" card for a genuinely empty list, and an "Inbox zero" card when no transactions are waiting to be categorized.

### Changed
- The native iOS Assistant progress line now holds a freshly started tool's verb phrase for up to 3 seconds (was 2) before falling back to the model's reasoning or "Thinking…", so short-lived tool labels are easier to read.
- The native iOS Assistant now shows a single, ChatGPT-style shimmering progress line above the answer while it works, replacing the previous stacked "Thinking…" plus separate tool-ticker rows. It shows "Thinking…" by default, swaps in a verb phrase for the active tool (for example "Getting spending overview…"), and surfaces the model's intermediate reasoning in the same line — never in a bubble. No answer bubble appears until the final response arrives; a slow tool's label is capped at ~2 seconds before falling back so the line can't get stuck, and rapid tool bursts roll smoothly instead of flickering back to "Thinking…". A turn that ends with no answer (stopped, failed, or empty) now reads as a quiet status line rather than an empty bubble.
- The native iOS Assistant now scrolls a freshly sent question to the top of the viewport (instead of leaving the reply pinned to the bottom), so the answer has room to render in a natural reading position while earlier messages stay scrollable above. Extremely long questions are collapsed to a few lines with a "See more" toggle so a pasted wall of text can't dominate the transcript.

### Fixed
- The web category-breakdown donut legend (the Dashboard's Expenses/Income charts, and the same charts on the Tag detail and Recurring pages) no longer truncates category names to a single letter (for example "H…" instead of "Housing") when the chart sits in a narrow column. The donut and its legend now respond to the width actually available — stacking the legend below the chart at full width when the column is narrow — so names and amounts stay readable at every layout width and in both light and dark themes.
- The web mobile filter and bulk-edit sheets (Transactions filters, Transactions bulk edit, and Insights filters) now place their close (✕) button on the same line as the sheet title instead of dropping it onto its own line below the heading, removing an awkward empty gap at the top of each sheet.
- The web Reconciliation page's "Review queue" and "Only in Expenses" side cards no longer wrap a currency amount across two lines (for example "150,00" and "€" on separate lines) when an entry's title is long; the amount now stays on one line as a unit and the title truncates instead. The Digest page's "Top 5 categories this week" rows receive the same fix for long category names.
- The web recurring-rule occurrences page now shows the rule Type as "Income"/"Expense" (title-cased) instead of the raw lowercase "income"/"expense", matching how the transaction detail page presents it.
- The native iOS Insights "Monthly Trend" chart Y-axis now labels its gridlines in euros (for example "6.000 €") instead of raw cent values (for example "600.000"), which read as a wrong, inflated unit.
- The dashboard's budget pace and per-category budget progress now follow the selected time range's month instead of always showing the current month: choosing "Last month" shows that month's budgets and spending (evaluated as a completed month, so the pace reflects actual spend rather than a partway projection), while "This month" and "All time" continue to show the current month. This affects the web and native iOS dashboards.
- The native iOS deleted-transactions list now colors amounts with the app's semantic income/expense theme colors (matching the active list) instead of a literal green for income and an un-themed neutral tone for expenses.
- The native iOS Digest week-navigation chevrons now read "Previous week" and "Next week" to VoiceOver instead of the generic "Back"/"Forward", so their action is clear.
- The native iOS Insights Flow and Durables sections now show a loading indicator while their data loads instead of briefly flashing the "No flow loaded" / "No durable purchases loaded" empty message — most noticeable on slower self-hosted hardware.
- The native iOS Budgets "+" button is now disabled on the Year tab (which has no add action) instead of opening the unrelated "Set Month Budget" form, and the month-budget row's remove action in the "…" menu now reads "Remove Month Budget" to match its confirmation dialog.
- The native iOS Forecast "What If" scenario runner now shows an error message when a scenario fails to run (for example an invalid effective month) instead of silently doing nothing.
- The native iOS Recurring rule list now colors amounts with the app's semantic income/expense theme colors (expenses now read red like every other transaction screen, instead of plain black), and the left-swipe auto-posting toggle is labeled "Manual"/"Auto" to match the row badge instead of the ambiguous "Disable"/"Enable".
- The native iOS recurring-rule occurrences screen now shows a clear "Couldn't load occurrences" message with pull-to-refresh when the load fails, instead of spinning forever with no way to retry.
- The native iOS Organize category/tag merge sheets now open with a clean error slate instead of occasionally showing a leftover error message from an unrelated earlier action.
- The native iOS Assistant's "LLM features are turned off" state now uses the same glass card styling as the other unavailable states on that screen instead of a plain system placeholder.
- The native iOS Reconcile, Reports, Account, and Admin screens now show a single error message at a time instead of occasionally stacking a generic error beneath the action-specific one.
- The native iOS Admin screen's "Latest Result" Preview button now keeps working after the first auto-preview is dismissed — it reliably re-opens the last database backup or CSV export instead of disappearing with no way to view the file again.
- The native iOS Admin log-entry detail now offers separate "Copy Request ID" and "Copy Payload" actions instead of a single ambiguous "Copy Request ID or Payload" button that silently copied one or the other depending on whether the entry had a request ID.
- The native iOS transaction detail screen now shows a "Couldn't load transaction" message with pull-to-refresh when its data fails to load, instead of spinning forever with no way to retry — most noticeable when the connection drops or on slower self-hosted hardware.
- The native iOS transaction-detail and recurring-rule occurrences screens no longer briefly flash their "Couldn't load…" error during a normal cold open: each now tracks its own per-screen load state instead of the app-wide loading flag, which could read false on the first render (before the load starts) or be cleared by an unrelated concurrent request while the screen's own load was still in flight.
- The native iOS transaction detail's reimbursement amounts (linked reimbursement rows and the expense-search results) and the Forecast monthly breakdown amounts (income/expenses totals, recurring rules, variable estimates, one-time events) now use the app's semantic income/expense theme colors instead of literal green/red, so they match every other transaction screen — most visible in dark mode's warmer tones.
- Clearing the native iOS Transactions filters (the filter chip's clear button or the Filters sheet's Reset) now clears only the type/category/tag filters and keeps your active search text, instead of also wiping the search; the search field's own clear button still clears the search independently.
- Clarified copy in the native iOS bulk-edit sheet: the scope option that targets every transaction matching the current filters now reads "All filtered" (was the awkward "All loaded filter"), and the apply confirmation now reads "This will update every transaction in the selection." instead of referencing "the backend" and "resolved" transactions.
- The native iOS Insights Expenses/Income breakdown bars and ring now use the app's semantic income/expense theme colors instead of literal red/green, matching the Monthly Trend chart on the same screen and the rest of the app — most visible in dark mode.
- The native iOS local-unlock screen's "Check Settings" button (shown when device authentication isn't available) now actually opens Settings instead of silently re-running the failed unlock check, so the label matches what the button does.
- The native iOS Recurring screen now shows each rule's amount in its own currency ($ for USD rules) instead of always rendering euros — matching the web. The monthly Income/Expenses/Net totals stay in euros, with USD rules folded in at the backend's converted rate.
- The native iOS floating "+" Quick Add button now appears only at the root of the Dashboard and Transactions tabs and hides once you open a transaction's detail, instead of hovering over the detail content.
- The native iOS sign-in screen now recovers from a failed tracker-status check: it shows "Couldn't reach the tracker." with a Retry button (and supports pull-to-refresh) instead of staying stuck on "Checking tracker status…" with the setup/create-account buttons disabled.
- The native iOS Dashboard, Digest, Insights, Forecast, Budgets, and Recurring screens now show a distinct "Couldn't load …" error card (with the underlying reason and pull-to-refresh) when an initial load fails, instead of the same "No … loaded" empty state used for genuinely empty data.
- The native iOS Insights "Monthly Trend" chart Y-axis labels now render in a neutral secondary tone instead of picking up the accent color (the previous hierarchical `.secondary` style resolved against the app's accent tint, so the labels showed up teal in light mode and gold in dark), and the "Movement" Increases/Decreases amounts now use the app's semantic expense/income theme colors instead of literal system red/green — so they match the chart's own income/expense lines and the rest of the app, most visible in dark mode.
- The native iOS date+time timestamps on the Account (session expiry, ingest-token updated/last-used, balance-snapshot time), Diagnostics (session expiry), and Admin (elevation expiry, database/log modified) screens now use the app's abbreviated date style — for example "Sep 29, 2026 at 12:32" — instead of the terse all-numeric system default like "29.9.2026, 12:32", matching the "Jul 1, 2026" dates shown everywhere else in the app.
- The native iOS floating "+" Quick Add button now hides while the Transactions list is in multi-select mode, instead of hovering over the bulk-action bar and partly occluding its "Bulk Edit" button (which showed only as "Bulk"). It reappears when you leave selection mode.
- The native iOS form sheets now tint their controls with the app's current theme accent — most visibly menu-style pickers such as the Category selector, whose selected value now reads gold in dark mode instead of the light-mode teal. Presented sheets don't inherit the app's tint, so these pickers were falling back to the light accent regardless of appearance; this is now fixed consistently across the Add/Edit Transaction, recurring-rule, budget (month and recurring), forecast-scenario, and category/tag/rule/template editor sheets. Light mode is unchanged.

## [0.3.1] - 2026-06-29

### Added
- Added subtle, click-like haptic feedback throughout the native iOS app: a light tap on the floating Quick Add button, a selection tick on every toggle and segmented picker (the type/range/mode/section switches across Dashboard, Insights, Transactions, Organize, Budgets, Recurring, Reports, Admin, Planning, and Account), success/error feedback when saving a transaction, and a light tap when sending an Assistant message with a distinct sharper tap when stopping a streaming response. Haptics respect the system setting, so there is no separate control.

### Changed
- Renamed the web Assistant page title from "Spending Assistant" to "Assistant" (matching the navigation label) and turned its New Chat control into a compact icon-only button pinned beside the title, so it no longer wraps onto a second line under the title on narrow viewports.
- Refreshed the native iOS app icon with an editable Icon Composer Liquid Glass receipt source.
- Redesigned the native iOS Assistant composer as a floating rounded glass capsule with margins on all sides instead of an edge-to-edge bar, so it reads as an intentional floating control rather than a detached slab when the keyboard raises it.

### Fixed
- Transaction location maps now render OpenStreetMap tiles by default instead of a blank map. Tiles previously appeared only when the optional `VITE_MAP_TILE_URL` build setting was set, so self-hosted deployments that left it unset saw an empty map; the provider stays overridable via `VITE_MAP_TILE_URL`.
- Mobile Safari no longer zooms in when focusing web form fields (the transaction title and description, tags, selects, and other shared inputs): the shared field styles now render at 16px on mobile — keeping the compact 15.2px size on desktop — instead of a flat sub-16px size that overrode the existing 16px-on-mobile rule.
- Native iOS app no longer resets to the Dashboard after a brief background (for example pulling down the notification shade): the open Assistant chat, navigation depth, and an open Add-Transaction sheet now survive quick app switches within the local-unlock grace window. The local-unlock cover is now drawn in a separate top-level window above the live content — including any presented sheet — instead of replacing the content, so it preserves navigation state while still hiding sensitive content (sheets included) in the app switcher and under the notification shade.

## [0.3.0] - 2026-06-29

### Added
- Added a read-only spending chat streaming API backed by Pydantic AI tools for period summaries, comparisons, breakdowns, transaction search/detail, and budget context.
- Added a web Spending Assistant page that progressively streams the read-only spending chat — a live tool-activity ticker and incrementally rendered Markdown answers with smart typography (em dashes, ellipses) — within a single calm composer surface, and reuses conversation context across turns.
- Added a native iOS Assistant screen under More > Tools that streams the read-only spending chat over a mobile bearer session, surfacing work with a stable thinking row plus a second rolling tool ticker that retires once the final answer streams — with a compact working indicator kept visible while streaming — alongside Markdown-rendered assistant bubbles, a tab-bar-free composer, a stop control, and a new-chat reset, and reuses conversation context across turns.
- Added provider-reported LLM usage accounting for spending chat, including cached/reasoning token counters, precise cost decimals when available, structured chat lifecycle logs, and an authenticated usage-summary API for web and future mobile clients.
- Added an Assistant usage panel to the web Admin page summarizing Spending Assistant chats, token totals with cached/reasoning counters, provider-reported cost, average tokens per chat, and p95 latency, with a week/month/all-time period switch.

### Changed
- All AI features now respect `EXPENSES_LLM_ENABLED`: when it is off (the default), the web and iOS apps hide every AI surface — the Assistant nav entry and route, the rule-mining and suggestions controls, transaction triage, natural-language search, and the admin Assistant-usage panel — and every `/api/ai/*` endpoint returns `503`, so the feature is cleanly absent rather than failing on use. The flag is surfaced to clients via `/api/auth/bootstrap-status` and `/api/mobile/status`.
- Simplified LLM configuration to a single OpenAI-compatible base URL, model slug, optional API key, feature-specific reasoning settings, and optional global temperature/output-token overrides.
- Made LLM structured responses use prompted JSON parsing, tightened natural-language search validation against runtime categories and tags, and increased the transaction-triage output cap for reasoning-token headroom.
- Spending chat trace rows now retain only hashes and counts for both the request input and the response output, instead of persisting the prompt, the running message history, the final assistant text, or returned tool data.
- Polished the native iOS Assistant streaming presentation: the model's intermediate progress sentences now appear as an ephemeral full-width status row that stays out of the saved answer, the working status hands off cleanly to the Markdown answer, a trailing typing caret replaces the streaming progress spinner, a subtle shimmer marks ongoing status, and a quiet collapsed activity disclosure above each tool-using turn surfaces only high-level steps; all new motion is gated behind Reduce Motion, the tool ticker scales with Dynamic Type without clipping, and VoiceOver no longer narrates every status flip.

### Fixed
- Native iOS bottom tab bar now animates back in together with the pop transition when leaving the Assistant chat, instead of blinking into existence after the pop finishes; tab-bar hiding is now driven by the More navigation stack rather than the pushed detail view.
- Native iOS Assistant answers now render Markdown with real block structure — paragraph and list spacing is preserved instead of collapsing into one run, so sentences and bold category names no longer jam together.
- Spending chat streaming now separates model progress narration from final answer chunks before they reach clients, preventing intermediate narration from flashing as assistant answer text on iOS.
- Spending Assistant category breakdown tools now use SQL aggregation instead of hydrating transaction rows, and transaction-search tool chips include query/type details when present.
- Spending Assistant "largest transactions" searches now order by amount in the query, so the biggest transactions over long periods are no longer missed when they fall outside the most recent candidate window.
- Admin Assistant-usage cost totals now label the unit as `mixed` whenever costed jobs disagree on a unit, including when some jobs report a cost with no unit, instead of letting row order pick a single label for incompatible costs.
- Admin Assistant-usage average cost now keeps enough decimal scale for the division instead of rounding to the inputs' scale, so an average of `0.01` and `0.02` reports `0.015` rather than `0.02`.
- Spending Assistant now derives the current date and timestamp from `EXPENSES_TIMEZONE` instead of the process/UTC clock, so "today", "this month", and budget-progress answers use the configured local day even when the server runs in another timezone near midnight.
- Natural-language search now returns a clarification instead of a server error when LLM output cannot be made valid after retries.
- Natural-language search now rejects unsupported boolean connector syntax from LLM translations instead of treating it as title text.
- Docker Compose now forwards the current LLM endpoint, model, API key, temperature, and output-token environment variables.

## [0.2.1] - 2026-06-24

### Changed
- Renamed remaining legacy hyphenated app, service, API, export, and package identifiers to `expenses`.
- Renamed the Python import package to `expenses`.

## [0.2.0] - 2026-06-24

### Added
- Added a self-describing portable ZIP export for current-user data, including schema, manifest, NDJSON datasets, and receipt files for migration or agent-assisted import workflows.

### Changed
- Self-service account signup is now enabled by default; set `EXPENSES_AUTH_SIGNUP_ENABLED=false` to restrict the app to existing accounts.
- Reworked the web sign-in and sign-up screens into clearly separated flows, each with its primary action plus a labeled button to switch between signing in and creating an account.
- Reworked the README into a product-oriented feature tour, added native iOS app screenshots, and documented changelog-maintenance conventions for contributors.

### Fixed
- Pinned the mobile status and admin info tests to the running app version instead of a hard-coded value, so CI no longer breaks after a release version bump.

## [0.1.1] - 2026-06-24

### Removed
- Removed the non-functional iOS "Capture Wallet Transaction" App Shortcut; a working version may return in a future release.

## [0.1.0]

Initial public source-available release.

### Added
- Income and expense ledger with categories, tags, advanced search, bulk edit, soft-delete, markdown descriptions, locations, and receipt attachments.
- Monthly budgets with pace/burn-down indicators, recurring budget templates, and per-month overrides.
- Dashboard, digest, forecast, scenarios, and insights views, including cash-flow Sankey grouping.
- Recurring rules with idempotent auto-posting and subscription-style cost framing.
- CSV import/export, PDF reports, legacy SQLite import, and Commerzbank CSV reconciliation.
- Multi-user auth with per-user data isolation, one-time bootstrap setup, persistent web sessions, mobile bearer sessions, and short-lived admin elevation.
- Native SwiftUI iOS client targeting a self-hosted backend, with a Wallet transaction App Shortcut.
- Token-authenticated `/api/ingest` endpoint for external automations.
- Optional, disabled-by-default LLM assistance through an OpenAI-compatible endpoint.
- Docker and bare-metal deployment paths, with a recommended Tailscale tailnet serving model.

[Unreleased]: https://github.com/janishahn/expenses/compare/v0.11.5...HEAD
[0.11.5]: https://github.com/janishahn/expenses/compare/v0.11.4...v0.11.5
[0.11.4]: https://github.com/janishahn/expenses/compare/v0.11.3...v0.11.4
[0.11.3]: https://github.com/janishahn/expenses/compare/v0.11.2...v0.11.3
[0.11.2]: https://github.com/janishahn/expenses/compare/v0.11.1...v0.11.2
[0.11.1]: https://github.com/janishahn/expenses/compare/v0.11.0...v0.11.1
[0.11.0]: https://github.com/janishahn/expenses/compare/v0.10.7...v0.11.0
[0.10.7]: https://github.com/janishahn/expenses/compare/v0.10.6...v0.10.7
[0.10.6]: https://github.com/janishahn/expenses/compare/v0.10.5...v0.10.6
[0.10.5]: https://github.com/janishahn/expenses/compare/v0.10.4...v0.10.5
[0.10.4]: https://github.com/janishahn/expenses/compare/v0.10.3...v0.10.4
[0.10.3]: https://github.com/janishahn/expenses/compare/v0.10.2...v0.10.3
[0.10.2]: https://github.com/janishahn/expenses/compare/v0.10.1...v0.10.2
[0.10.1]: https://github.com/janishahn/expenses/compare/v0.10.0...v0.10.1
[0.10.0]: https://github.com/janishahn/expenses/compare/v0.9.11...v0.10.0
[0.9.11]: https://github.com/janishahn/expenses/compare/v0.9.10...v0.9.11
[0.9.10]: https://github.com/janishahn/expenses/compare/v0.9.9...v0.9.10
[0.9.9]: https://github.com/janishahn/expenses/compare/v0.9.8...v0.9.9
[0.9.8]: https://github.com/janishahn/expenses/compare/v0.9.7...v0.9.8
[0.9.7]: https://github.com/janishahn/expenses/compare/v0.9.6...v0.9.7
[0.9.6]: https://github.com/janishahn/expenses/compare/v0.9.5...v0.9.6
[0.9.5]: https://github.com/janishahn/expenses/compare/v0.9.4...v0.9.5
[0.9.4]: https://github.com/janishahn/expenses/compare/v0.9.3...v0.9.4
[0.9.3]: https://github.com/janishahn/expenses/compare/v0.9.2...v0.9.3
[0.9.2]: https://github.com/janishahn/expenses/compare/v0.9.1...v0.9.2
[0.9.1]: https://github.com/janishahn/expenses/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/janishahn/expenses/compare/v0.8.12...v0.9.0
[0.8.12]: https://github.com/janishahn/expenses/compare/v0.8.11...v0.8.12
[0.8.11]: https://github.com/janishahn/expenses/compare/v0.8.10...v0.8.11
[0.8.10]: https://github.com/janishahn/expenses/compare/v0.8.9...v0.8.10
[0.8.9]: https://github.com/janishahn/expenses/compare/v0.8.8...v0.8.9
[0.8.8]: https://github.com/janishahn/expenses/compare/v0.8.7...v0.8.8
[0.8.7]: https://github.com/janishahn/expenses/compare/v0.8.6...v0.8.7
[0.8.6]: https://github.com/janishahn/expenses/compare/v0.8.5...v0.8.6
[0.8.5]: https://github.com/janishahn/expenses/compare/v0.8.4...v0.8.5
[0.8.4]: https://github.com/janishahn/expenses/compare/v0.8.3...v0.8.4
[0.8.3]: https://github.com/janishahn/expenses/compare/v0.8.2...v0.8.3
[0.8.2]: https://github.com/janishahn/expenses/compare/v0.8.1...v0.8.2
[0.8.1]: https://github.com/janishahn/expenses/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/janishahn/expenses/compare/v0.7.1...v0.8.0
[0.7.1]: https://github.com/janishahn/expenses/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/janishahn/expenses/compare/v0.6.1...v0.7.0
[0.6.1]: https://github.com/janishahn/expenses/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/janishahn/expenses/compare/v0.5.3...v0.6.0
[0.5.3]: https://github.com/janishahn/expenses/compare/v0.5.2...v0.5.3
[0.5.2]: https://github.com/janishahn/expenses/compare/v0.5.1...v0.5.2
[0.5.1]: https://github.com/janishahn/expenses/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/janishahn/expenses/compare/v0.4.10...v0.5.0
[0.4.10]: https://github.com/janishahn/expenses/compare/v0.4.9...v0.4.10
[0.2.1]: https://github.com/janishahn/expenses/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/janishahn/expenses/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/janishahn/expenses/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/janishahn/expenses/releases/tag/v0.1.0
