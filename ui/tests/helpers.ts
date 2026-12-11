import { expect, request as playwrightRequest } from "@playwright/test"
import type { APIRequestContext, Locator, Page } from "@playwright/test"
import { spawnSync } from "node:child_process"
import { dirname, join, resolve } from "node:path"
import { fileURLToPath } from "node:url"
import { loginWith } from "./auth-helpers"

const repoRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..")

// Radix starts handling outside presses and Escape a moment after a layer
// mounts. Wait for the entrance and one timer tick before dismissing it.
export async function waitForEntrance(layer: Locator): Promise<void> {
  await layer.evaluate(async (node) => {
    await Promise.all(node.getAnimations({ subtree: true }).map((animation) => animation.finished))
    await new Promise((resolve) => window.setTimeout(resolve, 0))
  })
}

export async function getCsrfToken(request: APIRequestContext): Promise<string> {
  const response = await request.get("/api/csrf")
  const payload = (await response.json()) as { token: string }
  return payload.token
}

// Signs the browser page in as a brand-new account so tests can assert exact
// dashboard states (budget counts, empty states, exact KPI amounts) without
// interference from data other tests seeded for the shared worker admin user.
export async function loginAsIsolatedUser(
  page: Page
): Promise<{ request: APIRequestContext; csrfToken: string }> {
  const credentials = {
    username: `e2e-isolated-${Date.now()}-${Math.floor(Math.random() * 1_000_000)}`,
    password: "hunter22",
  }
  const context = await playwrightRequest.newContext({
    baseURL: new URL(page.url()).origin,
    storageState: { cookies: [], origins: [] },
  })
  const signupResponse = await context.post("/api/auth/signup", {
    data: credentials,
  })
  if (!signupResponse.ok()) {
    throw new Error(
      `signup failed: ${signupResponse.status()} ${await signupResponse.text()}`
    )
  }
  const loginResponse = await context.post("/api/auth/login", {
    data: credentials,
  })
  if (!loginResponse.ok()) {
    throw new Error(`login failed: ${loginResponse.status()}`)
  }
  await page.context().clearCookies()
  await loginWith(page, credentials)
  return { request: context, csrfToken: await getCsrfToken(context) }
}

export async function ensureCategory(
  request: APIRequestContext,
  csrfToken: string,
  type: "income" | "expense",
  namePrefix: string
): Promise<number> {
  const listResponse = await request.get("/api/categories?period=all")
  const listPayload = (await listResponse.json()) as {
    categories: Array<{
      id: number
      name: string
      type: string
      archived_at: string | null
    }>
  }

  const existing = listPayload.categories.find(
    (item) => item.type === type && item.archived_at === null
  )
  if (existing) {
    return existing.id
  }

  const createResponse = await request.post("/api/categories", {
    headers: { "X-CSRF-Token": csrfToken },
    data: {
      name: `${namePrefix} ${Date.now()}`,
      type,
      order: 0,
    },
  })
  const created = (await createResponse.json()) as { id: number }
  return created.id
}

export async function createCategory(
  request: APIRequestContext,
  csrfToken: string,
  type: "income" | "expense",
  name: string,
  color?: number
): Promise<number> {
  const response = await request.post("/api/categories", {
    headers: { "X-CSRF-Token": csrfToken },
    data: { name, type, order: 0, color },
  })
  expect(response.ok()).toBeTruthy()
  return ((await response.json()) as { id: number }).id
}

export async function createTransaction(
  request: APIRequestContext,
  csrfToken: string,
  payload: {
    date: string
    occurred_at: string
    type: "income" | "expense"
    amount_cents: number
    category_id: number
    title: string
    description?: string
    tags: string[]
    is_reimbursement?: boolean
  }
): Promise<number> {
  const response = await request.post("/api/transactions", {
    headers: { "X-CSRF-Token": csrfToken },
    data: payload,
  })
  const body = (await response.json()) as { id: number }
  return body.id
}

export async function uploadAttachment(
  request: APIRequestContext,
  csrfToken: string,
  transactionId: number,
  file: {
    name: string
    mimeType: string
    buffer: Buffer
  }
): Promise<number> {
  const response = await request.post(
    `/api/transactions/${transactionId}/attachments`,
    {
      headers: { "X-CSRF-Token": csrfToken },
      multipart: {
        file: {
          name: file.name,
          mimeType: file.mimeType,
          buffer: file.buffer,
        },
      },
    }
  )
  const body = (await response.json()) as { id: number }
  return body.id
}

export async function createUncategorizedExpense(
  request: APIRequestContext,
  csrfToken: string,
  title: string,
  amountCents = 1500
): Promise<number> {
  const response = await request.post("/api/transactions", {
    headers: { "X-CSRF-Token": csrfToken },
    data: {
      date: new Date().toISOString().slice(0, 10),
      occurred_at: new Date().toISOString(),
      type: "expense",
      amount_cents: amountCents,
      title,
      tags: [],
    },
  })
  expect(response.ok()).toBeTruthy()
  return ((await response.json()) as { id: number }).id
}

// Two months of Insights data for a fresh user: last month 2.000 € Salary income and a 500 €
// Rent expense tagged Trip; this month a 120 € Dining expense with a 300 € monthly Dining budget.
export async function provisionInsightsData(request: APIRequestContext, csrfToken: string) {
  const now = new Date()
  const key = (offset: number) => {
    const target = new Date(now.getFullYear(), now.getMonth() + offset, 1)
    return `${target.getFullYear()}-${String(target.getMonth() + 1).padStart(2, "0")}`
  }
  const lastMonth = key(-1)
  const thisMonth = key(0)
  const salaryId = await createCategory(request, csrfToken, "income", "Salary")
  const rentId = await createCategory(request, csrfToken, "expense", "Rent")
  const diningId = await createCategory(request, csrfToken, "expense", "Dining")
  const tagResponse = await request.post("/api/tags", {
    headers: { "X-CSRF-Token": csrfToken },
    data: { name: "Trip", is_hidden_from_budget: false },
  })
  expect(tagResponse.ok()).toBeTruthy()
  const tagId = ((await tagResponse.json()) as { id: number }).id
  const add = (
    date: string,
    type: "income" | "expense",
    amount_cents: number,
    category_id: number,
    title: string,
    tags: string[] = []
  ) =>
    createTransaction(request, csrfToken, {
      date,
      occurred_at: `${date}T09:00:00`,
      type,
      amount_cents,
      category_id,
      title,
      tags,
    })
  await add(`${lastMonth}-10`, "income", 200_000, salaryId, "Salary payment")
  await add(`${lastMonth}-12`, "expense", 50_000, rentId, "Rent payment", ["Trip"])
  await add(`${thisMonth}-01`, "expense", 12_000, diningId, "Team dinner")
  const budgetResponse = await request.post("/api/budgets/templates", {
    headers: { "X-CSRF-Token": csrfToken },
    data: {
      frequency: "monthly",
      category_id: diningId,
      amount_cents: 30_000,
      starts_on: `${lastMonth}-01`,
      ends_on: null,
    },
  })
  expect(budgetResponse.ok()).toBeTruthy()
  return { lastMonth, thisMonth, rentId, diningId, tagId }
}

// Portfolio: module switches, depots, bookings and manual prices through the API.
export async function setModules(
  request: APIRequestContext,
  csrfToken: string,
  modules: { expenses_enabled?: boolean; portfolio_enabled?: boolean; phone_tabs?: string[] | null }
): Promise<void> {
  const response = await request.put("/api/portfolio/preferences", {
    headers: { "X-CSRF-Token": csrfToken },
    data: modules,
  })
  expect(response.ok()).toBeTruthy()
}

export async function createDepot(
  request: APIRequestContext,
  csrfToken: string,
  name: string
): Promise<number> {
  const response = await request.post("/api/portfolio/accounts", {
    headers: { "X-CSRF-Token": csrfToken },
    data: { name },
  })
  expect(response.ok()).toBeTruthy()
  return ((await response.json()) as { id: number }).id
}

// A booking as the API takes it: quantities in 1e-8 shares, prices in micros, amounts in cents.
export async function createBooking(
  request: APIRequestContext,
  csrfToken: string,
  booking: {
    account_id: number
    kind: string
    occurred_on: string
    isin?: string
    quantity_e8?: number
    price_micros?: number
    gross_cents?: number
    fee_cents?: number
    tax_cents?: number
    net_cents?: number
    split_numerator?: number
    split_denominator?: number
    carried_cost_cents?: number
    carried_acquired_on?: string
  }
): Promise<{ id: number; instrument: { id: number } | null }> {
  const response = await request.post("/api/portfolio/transactions", {
    headers: { "X-CSRF-Token": csrfToken },
    data: booking,
  })
  expect(response.ok(), await response.text()).toBeTruthy()
  return (await response.json()) as { id: number; instrument: { id: number } | null }
}

export async function setManualPrice(
  request: APIRequestContext,
  csrfToken: string,
  instrumentId: number,
  priceDate: string,
  priceMicros: number
): Promise<void> {
  const response = await request.put(`/api/portfolio/instruments/${instrumentId}/manual-prices`, {
    headers: { "X-CSRF-Token": csrfToken },
    data: { price_date: priceDate, price_micros: priceMicros },
  })
  expect(response.ok()).toBeTruthy()
}

// A security's holding once the server has looked up its symbol and stored its prices, which it
// does in the background after the first booking.
export async function waitForPricedHolding(
  request: APIRequestContext,
  isin: string
): Promise<{ instrument: { id: number; name: string }; value_cents: number }> {
  type Holding = { instrument: { id: number; isin: string; name: string }; value_cents: number }
  let found: Holding | undefined
  await expect
    .poll(
      async () => {
        const response = await request.get("/api/portfolio/holdings")
        const payload = (await response.json()) as { holdings: Holding[] }
        found = payload.holdings.find((holding) => holding.instrument.isin === isin)
        return Boolean(found)
      },
      { timeout: 30_000 }
    )
    .toBe(true)
  return found!
}

// YYYY-MM-DD for a day this many days before today, in the browser's time zone.
export function isoDaysAgo(days: number): string {
  const date = new Date()
  date.setDate(date.getDate() - days)
  return [date.getFullYear(), String(date.getMonth() + 1).padStart(2, "0"), String(date.getDate()).padStart(2, "0")].join("-")
}

// Stores a bank's holdings file for a depot, and sales of shares the depot never booked, through
// the ledger in the worker's database: only an import stores a holdings file, and the API refuses
// a sale beyond the shares held.
export function seedHoldingsFile(
  dataDir: string,
  file: {
    accountId: number
    takenOn: string
    positions: Array<{ isin: string; quantity_e8: number; cost_cents: number }>
    sales?: Array<{ isin: string; occurred_on: string; quantity_e8: number; price_micros: number; net_cents: number }>
  }
): void {
  const script = [
    "import json, sys",
    "from datetime import date",
    "from sqlalchemy import create_engine",
    "from sqlalchemy.orm import Session",
    "from expenses.db.models import PortfolioAccount",
    "from expenses.schemas.portfolio import PortfolioTransactionIn",
    "from expenses.services.portfolio.ledger import SnapshotPosition, create_snapshot, create_transactions",
    "spec = json.loads(sys.argv[2])",
    "with Session(create_engine('sqlite:///' + sys.argv[1])) as db:",
    "    account = db.get(PortfolioAccount, spec['accountId'])",
    "    sales = [PortfolioTransactionIn(account_id=account.id, kind='sell', gross_cents=sale['net_cents'], **sale) for sale in spec.get('sales', [])]",
    "    create_transactions(db, account.user_id, [(sale, 'manual', None) for sale in sales])",
    "    create_snapshot(db, account.user_id, account.id, taken_on=date.fromisoformat(spec['takenOn']), source='consorsbank_csv',",
    "        content_hash=spec['takenOn'], quantity_decimals=3, positions=[SnapshotPosition(**position) for position in spec['positions']])",
    "    db.commit()",
  ].join("\n")
  const stored = spawnSync("uv", ["run", "python", "-c", script, join(dataDir, "expenses.db"), JSON.stringify(file)], { cwd: repoRoot, encoding: "utf8" })
  expect(stored.status, stored.stderr).toBe(0)
}

// A synthetic Consorsbank Depotübersicht with (name, WKN, Stück, Einstandswert) rows.
export function holdingsFile(rows: [string, string, string, string][]): Buffer {
  const header =
    "Name;WKN;Gattung;Stück/Nominal;Einstandskurs inkl. NK;Einstandskurs inkl. NK Währung/Prozent;Einstandswert;Einstandswert Währung;Kurs;Kurs Währung/Prozent;Datum/Uhrzeit;Handelsplatz;Gesamtwert;Gesamtwert Währung;Entwicklung absolut (Heute);Entwicklung absolut (Heute) Währung;Entwicklung prozentual (Heute);Entwicklung absolut (Seit Kauf);Entwicklung absolut (Seit Kauf) Währung;Entwicklung prozentual (Seit Kauf)"
  const lines = [
    "Depot;Inhaber;Portfolio Ansicht;Exportdatum",
    "123456789;Erika Muster;Alle Positionen;24.11.2026, 14:03:22",
    "",
    "Gesamtdepot",
    "Gesamtwert;Währung",
    "1.234,56;EUR",
    "",
    "Positionen",
    header,
    ...rows.map(([name, wkn, shares, cost]) => `${name};${wkn};Aktie;${shares};9,50;EUR;${cost};EUR;10,00;EUR;24.11.2026 17:30:00;Xetra;99,99;EUR;1,00;EUR;0,10;0,01;EUR;0,01`),
  ]
  return Buffer.from(`\ufeff${lines.join("\n")}\n`, "utf8")
}
