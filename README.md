# Expenses

Private, self-hosted expense tracking for one person or a household. Expenses includes a web app, a native iOS app, and an ingest endpoint for logging a purchase as soon as you pay.

[![CI](https://github.com/janishahn/expenses/actions/workflows/ci.yml/badge.svg)](https://github.com/janishahn/expenses/actions/workflows/ci.yml)
[![License: PolyForm Noncommercial 1.0.0](https://img.shields.io/badge/license-PolyForm%20Noncommercial%201.0.0-blue.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/)

![Expenses dashboard](docs/screenshots/dashboard-light.png)

Expenses keeps transactions, budgets, receipts, reports, and bank reconciliation in one place. It stores data on hardware you control and runs well on modest hosts, including a Raspberry Pi 4B. SQLite is the default database, and money is stored as integer cents.

> **Project status:** This is my personal, source-available project. I maintain it as time allows and do not seek outside contributions, so I may not review issues or pull requests. You may fork it for your own noncommercial use under the [license](#license).

## Highlights

- A responsive web app and a native SwiftUI app use the same backend. Both follow the device language and support English and German. Set a device-specific override in **Settings → Appearance → Language** on the web or **Settings → Language** on iOS.
- Transactions support search, filters, tags, categories, receipts, locations, soft deletion, and CSV export.
- Monthly and annual budgets sit alongside recurring income and expenses, forecasts, and what-if plans.
- Dashboards, insights, digests, and PDF reports help explain where money went without hiding exact values.
- Bank reconciliation imports Commerzbank transaction CSV files and keeps unresolved rows in one review queue.
- Each user has separate data, so one private instance can serve a household.
- A token-protected endpoint can record purchases from Apple Shortcuts or another automation.
- Optional AI tools can help with categorization and answer read-only questions about spending. They are off by default.

## A quick tour

### Dashboard

Start here for a quick answer to “where do I stand?” Choose a period to see your available balance, income, spending, net movement, and budget pace together. Recent transactions and spending charts then give you a useful next place to look without turning the page into a report.

### Transactions

![Transactions ledger](docs/screenshots/transactions-light.png)

Transactions is the full ledger. Add purchases and income here, or search and filter what you already recorded. Categories and tags keep the list useful over time; receipts, locations, notes, and soft deletion add detail without making every entry harder to create.

### Budgets

![Budgets](docs/screenshots/budgets-light.png)

Use Budgets when you want to plan, not only review. Set monthly or annual limits, move between periods, and compare what you planned with what you spent. A one-month adjustment can handle an unusual month without changing the rest of the plan.

### Insights

![Insights](docs/screenshots/insights-light.png)

Insights helps when totals alone do not tell the full story. Change the period or narrow the view by tags, then compare income with spending, separate recurring costs from everything else, follow each category or tag month by month, and see which days of the week you spend most. Charts link back to the transactions behind them.

### Recurring income and expenses

![Recurring rules](docs/screenshots/recurring-light.png)

Add salary, rent, subscriptions, and other regular payments once. Expenses can post them when they fall due and keeps an audit trail of what it created. These rules also make forecasts more useful because fixed payments stay separate from estimates based on past spending.

### Categorization rules

![Categorization rules](docs/screenshots/rules-light.png)

Rules take care of repeated sorting. Match a title, amount, or transaction type, then apply a category and tags to new or existing entries. If you turn on rule suggestions, Expenses can suggest rules from your history; you still review them before they take effect.

For local automatic categorization, enable **Automatic categorization** in **Settings → Categorization**
on the web or iOS. It is off by default for each user.
The recommended minimum confidence is **80%**; a higher value leaves more
expenses uncategorized. Confidence estimates can still be wrong.

Enabling starts background training using that user's categorized expenses.
Training needs at least 60 titled expenses across two categories. The lightweight
model compares title character fragments, amounts, and optional locations, with
confidence calibrated on later transactions that were not in each training fold.
It uses at most the latest 2,000 eligible expenses and 12,000 title fragments,
without additional ML dependencies or external requests.

Only new, non-recurring expenses still Uncategorized after deterministic rules
are eligible. Manual categories always win. Edits do not rerun the model, and
automatic predictions do not enter training until their category is changed by
the user. While enabled, an hourly background check trains when seven days have
passed since the last check, and only if eligible history changed. Missed checks
resume after startup. Saved models load on demand and remain cached; the previous
model stays active during retraining or if training fails. Turning the feature off
stops predictions and scheduled training without changing existing transactions.

### More tools

- **Forecast and What If** project cash flow and let you test a change before it becomes real.
- **Digest and Reports** turn recent activity into a short review or an exportable PDF.
- **Reconcile** compares a Commerzbank transaction CSV with your ledger and guides you through unresolved rows.
- **Assistant** answers questions about your spending when an admin turns it on. It can also propose new
  transactions, edits, reimbursement allocations, and budgets, which change nothing until you approve them.
  A question can carry images when the model accepts them.
  The server keeps chats for 14 days after the last message; change this in **Settings → Assistant**.
- **Templates, categories, and tags** make frequent entries quick to create and old entries easier to find. Tags can be archived without losing historical assignments and hidden from filter menus independently.

### Portfolio

Turn on **Portfolio** in **Settings → Modules** to track a securities depot next to your expenses, or on its own. Portfolio values your holdings at delayed Yahoo Finance prices and shows gains, returns, dividends, and a year summary. A paper depot holds trial or mirrored bookings and stays out of every total.

Add bookings by hand on **Portfolio activity**, or import them there:

- **Consorsbank's holdings file (Depotübersicht, CSV):** the depot's securities, shares and cost on the day of the export. The depot starts from it, and returns before that day are unknown. Statements added later, in any order, fill in the history; the app shows where the bank's holdings and your bookings differ. Each WKN gets its ISIN from your statements or from Consorsbank's market data; enter it yourself when neither knows it. Bonds are skipped with the reason.

- **Consorsbank and ING statements (PDF), or ZIP archives of them** such as Consorsbank's document archive: buy and sell statements, dividend and income credits, and Vorabpauschale statements, up to 1000 documents at once. Account statements, reports and other documents without bookings are counted and skipped; bonds, cancellations, and corporate actions are skipped with the reason.
- **A CSV file in the app's own format**, one booking per row. **CSV template** in the import dialog downloads an example. Every row needs `date`, `kind`, and `net`. A buy or sell also needs `isin`, `quantity`, `price`, and `gross`; a dividend needs `isin` and `gross`; a fee needs `fee`, and a tax needs `tax`. The other columns are optional, as is `isin` for a fee or tax. `kind` is one of `buy`, `sell`, `dividend`, `fee`, or `tax`. Write `net` with or without a sign; the kind sets it. A negative `tax` is a refund. German headers (`Datum`, `Art`, `Stück`, `Kurs`, `Brutto`, `Gebühr`, `Steuer`, `Netto`) and German numbers (`1.234,56`) work too.

The import shows a preview first and skips bookings it has already imported or that you already entered by hand. Consorsbank statements go to the depot with their depot number; the first import of a depot stores the number on it, or creates a depot named after the bank.

## Run with Docker

Docker is the shortest path to a working install. It builds the web app, runs database migrations on startup, and keeps the database, receipts, logs, and generated secrets in a named volume.

```bash
git clone https://github.com/janishahn/expenses.git
cd expenses
docker compose up --build -d
```

Open `http://localhost:8000`. On first launch, Expenses asks you to create the admin account.

```bash
docker compose logs -f expenses
docker compose ps
docker compose down
```

You can set common options in a repo-root `.env` file:

```env
EXPENSES_HTTP_PORT=8000
EXPENSES_ENV=Production
EXPENSES_TIMEZONE=Europe/Berlin
EXPENSES_AUTH_SIGNUP_ENABLED=false
```

## Run on bare metal

You need Python 3.12+, Node.js 20+, npm, SQLite, and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/janishahn/expenses.git
cd expenses
uv sync --frozen --no-dev
npm ci --prefix ui
npm run --prefix ui build
uv run --no-dev migrations
uv run --no-dev uvicorn expenses.app:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips 127.0.0.1
```

The repo also includes [`start.sh`](start.sh) as a small service entry point. Set `EXPENSES_DATA_DIR` to a persistent directory when you run it as a service. PDF export uses WeasyPrint and may need the system Cairo and Pango libraries.

## Configuration

Use [`.env.example`](.env.example) as a starting point. These are the main settings for a normal install:

| Setting | Purpose | Default |
|---|---|---|
| `EXPENSES_DATA_DIR` | Stores the SQLite database, imports, and generated secrets. | `./data` (`/data` in Docker) |
| `EXPENSES_DATABASE_URL` | Selects the database. SQLite is the intended self-hosted option. | `sqlite:///<data directory>/expenses.db` |
| `EXPENSES_RECEIPTS_DIR` | Stores uploaded receipt files. | `<data directory>/receipts` |
| `EXPENSES_LOG_DIR` | Stores structured application logs. | `logs/` beside the data directory (`/data/logs` in Docker) |
| `EXPENSES_TIMEZONE` | Sets the timezone for recurring transactions and date defaults. | `Europe/Berlin` |
| `EXPENSES_AUTH_SETUP_TOKEN` | Optionally protects first-time setup with an `X-Setup-Token` header. | unset |
| `EXPENSES_AUTH_SIGNUP_ENABLED` | Allows users to create accounts after the first admin exists. | `true` |
| `EXPENSES_FORWARDED_ALLOW_IPS` | Lists the direct proxy addresses that Uvicorn may trust for forwarded headers. | `127.0.0.1` |
| `EXPENSES_TRUSTED_PROXY_IPS` | Lists direct proxy addresses whose `X-Forwarded-Proto` value the app may trust. | unset |

### Optional AI assistance

AI features are off by default. They send the financial context a request needs to the AI provider you choose, so use only providers you trust with that data.

First define one or more backends in the server environment. Each backend has a name, a kind, and its connection settings:

```env
EXPENSES_AI_BACKENDS=claude,local

EXPENSES_AI_CLAUDE_KIND=anthropic
EXPENSES_AI_CLAUDE_API_KEY=sk-ant-...

EXPENSES_AI_LOCAL_KIND=openai-compatible
EXPENSES_AI_LOCAL_BASE_URL=http://example-tailnet-host:8080/v1
```

| Kind | Connects to | Required |
| --- | --- | --- |
| `anthropic` | The Anthropic API | `API_KEY`; `BASE_URL` is optional |
| `openai` | The OpenAI Responses API | `API_KEY`; `BASE_URL` is optional |
| `openrouter` | OpenRouter | `API_KEY` |
| `openai-compatible` | Any OpenAI-compatible chat completions endpoint, such as a local model server | `BASE_URL`; `API_KEY` only if the endpoint needs one |

Backend names use lowercase letters, digits, and underscores. Restart the server after changing backends.

Then an admin turns on each feature in **Admin → AI** on the web or iOS: the Assistant, chat titles, categorization suggestions, rule suggestions, and receipt items. Chat titles names each new Assistant chat after its first message; without it, a chat is listed by that message's first line. Receipt items needs a model that reads images: each receipt image added to a transaction is read in the background into its lines, which the transaction shows and the Assistant can query. Each feature has its own backend, model, and thinking level. Model menus list the backend's models; choose **Enter model ID…** for a model that is not listed. **Model default** leaves the thinking level to the model. A feature whose backend is removed from the environment turns off until an admin chooses another backend.

**Admin → AI usage** shows token use and estimated cost for all users, by feature, backend, and model, on the web and iOS. Open a model to see its usage alone, or an Assistant chat to see its latest 100 turns. Other users' chats show without their titles. Costs are estimates in US dollars from published model prices; models without a published price, such as a self-hosted model, show tokens only. The server keeps each run's usage, and clears its stored prompts and outputs after 30 days or beyond each user's latest 1,000 runs.

## Serving & Access

Expenses serves the web app and API over plain HTTP on one port. Keep that port on localhost or a private network, and put HTTPS in front of it before remote use.

The simplest private setup uses [Tailscale](https://tailscale.com/):

```bash
tailscale serve --bg 8000
tailscale serve status
```

Use the resulting `https://<host>.<tailnet>.ts.net` address in the browser, the iOS app, and ingest automations.

The app trusts forwarded headers only from the addresses in `EXPENSES_FORWARDED_ALLOW_IPS` (`127.0.0.1` by default; `start.sh` reads it from its environment, not from `.env`, and Docker Compose passes it to the image). Without that trust, the session cookie is issued without `Secure` and login throttling sees one address for every client. With Docker Compose on Linux, `tailscale serve` requests reach the container from the compose network's gateway, not from `127.0.0.1`. To check, sign in through the Tailscale address and look at the session cookie in the browser's developer tools: if it lacks `Secure`, pin the compose subnet as shown in [`docker-compose.yml`](docker-compose.yml) and set `EXPENSES_FORWARDED_ALLOW_IPS` to its gateway in `.env`. Publish the port on the loopback address only (prefix the `ports` entry with `127.0.0.1:`), so `tailscale serve` is the only way in through the trusted gateway. Do not do this on Docker Desktop, where every client arrives from the gateway.

If you use a public reverse proxy or tunnel, remember that the same origin also exposes the mobile and ingest APIs. Read [`SECURITY.md`](SECURITY.md) before exposing an instance outside a private network.

## Data and backups

Back up the Docker `expenses_data` volume or the directory set by `EXPENSES_DATA_DIR`. A useful backup includes:

- `expenses.db`, including its `-wal` and `-shm` files while the app runs
- `receipts/`
- `secrets/csrf_secret`, unless you set the secret elsewhere

Treat the database, receipts, logs, generated secrets, and backups as private financial data.

## Development

Install the dependencies and start the backend and Vite development server:

```bash
uv sync --group dev
npm ci --prefix ui
uv run dev
```

Create the sample database with `uv run mock-db`. It adds a local demo user with the username and password `test`.

Run `uv run ui-shots` to save light and dark, desktop and mobile screenshots of every web route to `test-results/ui-shots` (needs `npm --prefix ui run build` or `--build`). Pass `--language en` or `--language de` to set the browser language for the screenshots. Pass `--worst-case` to either command to replace the demo names and amounts with the longest and oddest values real data produces.

For a private preview on your current Tailscale network, run `uv run dev --tailnet`. Add `--detach` to keep it running after the terminal closes, then stop it with `uv run dev --tailnet --stop`.

The main checks are:

```bash
uv run fast-tests
uv run full-tests
```

`fast-tests` is the normal local gate. See [`TESTING.md`](TESTING.md) for focused browser commands and when to use the full suite. See [`releasing.md`](releasing.md) for the release process.

## Automatic ingest

Each user can create an ingest token in **Settings → Ingest Token**. The token is shown once, so copy it when you create it. You can rotate or revoke it from the same screen.

Send the token as a bearer token to `POST /api/ingest`:

```bash
curl -X POST https://<host>.<tailnet>.ts.net/api/ingest \
  -H "Authorization: Bearer <ingest-token>" \
  -H "Content-Type: application/json" \
  -d '{"amount_cents": 990, "title": "Bakery", "category": "Groceries"}'
```

The endpoint creates expenses. It requires `amount_cents` and `title`, and also accepts `date`, `category`, `latitude`, and `longitude`.

### Apple Wallet shortcut

You can record a card payment without opening Expenses:

1. In Shortcuts, create a **Personal Automation → Transaction**, choose the cards to watch, and select **Run Immediately**.
2. Calculate `Amount × 100`, then round it to the nearest integer. This converts euros to cents.
3. Add **Get Contents of URL**. Send a `POST` request to `https://<host>.<tailnet>.ts.net/api/ingest` with the header `Authorization: Bearer <ingest-token>` and a JSON body containing the calculated `amount_cents` and a `title`. Use the Wallet merchant when available, or a short fixed title.
4. Add `category` if useful, or add `latitude` and `longitude` together to store the location. You can also add **Show Notification** to display the response after each payment.

## Native iOS app

The SwiftUI client lives in [`ios/ExpensesApp`](ios/ExpensesApp) and targets iOS 26+. To run it on an iPhone, create `ios/ExpensesApp/Local.xcconfig` with your signing team (Xcode → Settings → Accounts) and a bundle identifier of your own:

```
DEVELOPMENT_TEAM = ABCDE12345
PRODUCT_BUNDLE_IDENTIFIER = com.yourname.expenses
```

Then open `ios/ExpensesApp/ExpensesApp.xcodeproj` in Xcode, or build, install, and launch it on the paired iPhone with:

```bash
uv run run-ios-device          # this checkout
uv run run-ios-device --main   # the latest origin/main
```

Builds from every checkout share `~/Library/Caches/expenses-ios`, so later builds recompile only what changed. You can delete that folder when no device build is running; the next build is then a full one.

Set the app's backend URL to your Expenses HTTPS address. Mobile sessions stay in Keychain, and the app unlocks with Face ID, Touch ID, the device passcode, or the account password.

<p>
  <img src="docs/screenshots/ios/dashboard-dark.png" alt="iPhone dashboard" height="530">
  <img src="docs/screenshots/ios/transactions-dark.png" alt="iPhone transactions" height="530">
  <img src="docs/screenshots/ios/insights-dark.png" alt="iPhone insights" height="530">
  <img src="docs/screenshots/ios/assistant-dark.png" alt="iPhone spending assistant" height="530">
</p>

## License

Expenses uses the [PolyForm Noncommercial License 1.0.0](LICENSE). You may use, copy, change, and share it for permitted noncommercial purposes. The license does not allow commercial use, so this project is source-available rather than open source.
