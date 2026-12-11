import { expect, test } from "./fixtures"
import { createBooking, createDepot, loginAsIsolatedUser, setModules } from "./helpers"

const FIRST = "DE0005933931"
const SECOND = "US0378331005"

function eur(text: string): RegExp {
  return new RegExp(text.replace("+", "\\+").replace(/ /g, "\\s"))
}

function cents(amount: number, sign = ""): RegExp {
  const figure = new Intl.NumberFormat("de-DE", { minimumFractionDigits: 2 }).format(Math.abs(amount) / 100)
  return new RegExp(`${sign.replace("+", "\\+")}${figure.replace(/\./g, "[\\s.]")}\\s€`)
}

test.describe("Portfolio dividends", () => {
  test("adds each security's dividends up to the month's total, compares the year with the last, and sums up a year", async ({ page }) => {
    const year = new Date().getFullYear()
    await page.clock.setFixedTime(new Date(`${year}-06-15T12:00:00`))
    await page.goto("/")
    const { request, csrfToken } = await loginAsIsolatedUser(page)
    await setModules(request, csrfToken, { portfolio_enabled: true })
    const depot = await createDepot(request, csrfToken, "Consorsbank")
    const book = (booking: Omit<Parameters<typeof createBooking>[2], "account_id">) =>
      createBooking(request, csrfToken, { account_id: depot, ...booking })
    await book({ kind: "dividend", occurred_on: `${year}-01-01`, isin: FIRST, gross_cents: 1_100, tax_cents: 100, net_cents: 1_000 })
    await book({ kind: "dividend", occurred_on: `${year}-01-01`, isin: SECOND, gross_cents: 500, net_cents: 500 })
    await book({ kind: "fee", occurred_on: `${year}-01-01`, fee_cents: 250, net_cents: -250 })
    await book({ kind: "dividend", occurred_on: `${year - 1}-01-01`, isin: FIRST, gross_cents: 400, net_cents: 400 })
    await book({ kind: "dividend", occurred_on: `${year - 1}-07-01`, isin: SECOND, gross_cents: 300, net_cents: 300 })
    await book({ kind: "buy", occurred_on: `${year - 1}-02-02`, isin: FIRST, quantity_e8: 10e8, price_micros: 10e6, gross_cents: 10_000, net_cents: -10_000 })
    await book({ kind: "sell", occurred_on: `${year - 1}-03-02`, isin: FIRST, quantity_e8: 10e8, price_micros: 12e6, gross_cents: 12_000, net_cents: 12_000 })
    await book({ kind: "buy", occurred_on: `${year - 1}-02-02`, isin: SECOND, quantity_e8: 5e8, price_micros: 20e6, gross_cents: 10_000, net_cents: -10_000 })
    const income = (await (await request.get("/api/portfolio/dividend-income")).json()) as {
      projected_gross_cents: number
      holdings: Array<{ instrument: { isin: string }; dividend_yield: number | null; yield_on_cost: number | null }>
    }
    const returns = (await (await request.get("/api/portfolio/returns")).json()) as { years: Array<{ year: number; gain_cents: number }> }
    const summary = (await (await request.get(`/api/portfolio/year-summary?year=${year - 1}`)).json()) as {
      value: { start_value_cents: number; net_invested_cents: number; end_value_cents: number } | null
    }
    await request.dispose()

    await page.goto("/portfolio/dividends")
    await expect(page.getByRole("button", { name: "Next year" })).toBeDisabled()
    const strip = page.locator("section").filter({ has: page.getByRole("button", { name: "Gross dividends" }) })
    const [dividends, gross, estimate] = [0, 1, 2].map((index) => strip.locator(":scope > div").nth(index))
    await expect(dividends).toContainText(eur("15,00 €"))
    await expect(dividends).toContainText(new RegExp(`${eur("+11 €").source} vs 1 Jan – 15 Jun ${year - 1}`))
    await expect(gross).toContainText(eur("16,00 €"))
    await expect(gross).toContainText(eur("Tax 1,00 €"))
    await expect(estimate).toContainText(cents(income.projected_gross_cents))

    const chart = page.getByRole("region", { name: "By month" })
    await chart.getByRole("button", { name: "Chart options" }).click()
    await page.getByRole("menuitemcheckbox", { name: "Show as table" }).click()
    const table = page.getByRole("table", { name: `Dividends by month in ${year}` })
    const january = (name: string) => table.getByRole("row", { name: new RegExp(`^${name}`) }).getByRole("cell").first()
    await expect(january(FIRST)).toHaveText(eur("10,00 €"))
    await expect(january(SECOND)).toHaveText(eur("5,00 €"))
    await expect(january("Total")).toHaveText(eur("15,00 €"))

    const payments = page.getByRole("list", { name: "Payments" })
    await expect(payments.getByText(eur("+15,00 €"))).toBeVisible()
    const first = payments.getByRole("listitem", { name: FIRST })
    await expect(first).toContainText(eur("Tax 1,00 €"))
    await expect(first).toContainText(eur("+10,00 €"))

    await page.getByRole("button", { name: "Previous year" }).click()
    await expect(page.getByRole("group", { name: "Year" })).toContainText(String(year - 1))
    await expect(dividends).toContainText(eur("7,00 €"))
    await expect(payments.getByRole("listitem")).toHaveCount(2)
    await expect(payments.getByRole("listitem", { name: FIRST })).toContainText(eur("+4,00 €"))
    await expect(payments.getByRole("listitem", { name: SECOND })).toContainText(eur("+3,00 €"))
    const held = income.holdings.find((entry) => entry.instrument.isin === SECOND)
    expect(held?.dividend_yield).toBeNull()
    const onCost = new Intl.NumberFormat("de-DE", { minimumFractionDigits: 1, maximumFractionDigits: 1 }).format((held?.yield_on_cost ?? 0) * 100)
    await expect(page.getByRole("list", { name: "Dividend income" }).getByRole("listitem", { name: SECOND })).toContainText(
      new RegExp(`–\\s*${onCost}\\s%$`)
    )

    await page.goto(`/portfolio/year?year=${year - 1}`)
    const lastYear = returns.years.find((entry) => entry.year === year - 1)
    const yearStrip = page.locator("section").filter({ has: page.getByRole("button", { name: "Gain", exact: true }) })
    const [gain, realized] = [0, 1].map((index) => yearStrip.locator(":scope > div").nth(index))
    await expect(gain).toContainText(lastYear ? cents(lastYear.gain_cents, lastYear.gain_cents > 0 ? "+" : lastYear.gain_cents < 0 ? "−" : "") : "–")
    await expect(realized).toContainText(eur("+20,00 €"))
    const value = page.getByRole("region", { name: "Value" })
    await expect(value).toContainText(cents(summary.value!.start_value_cents))
    await expect(value).toContainText(cents(summary.value!.net_invested_cents, summary.value!.net_invested_cents > 0 ? "+" : summary.value!.net_invested_cents < 0 ? "−" : ""))
    await expect(value).toContainText(cents(summary.value!.end_value_cents))
    const closed = page.getByRole("list", { name: "Closed positions" }).getByRole("listitem", { name: FIRST })
    await expect(closed).toContainText(eur("+20,00 €"))
    await page.getByRole("button", { name: "More actions" }).click()
    const download = page.waitForEvent("download")
    await page.getByRole("menuitem", { name: "Export bookings CSV" }).click()
    const csv = await (await download).createReadStream().then(async (stream) => {
      let text = ""
      for await (const chunk of stream) text += String(chunk)
      return text
    })
    expect(csv.split(/\r?\n/)).toContain(`Sale,${year - 1}-03-02,Consorsbank,${FIRST},,10,120.00,0.00,0.00,120.00,100.00,20.00`)
  })
})
