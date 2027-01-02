import AxeBuilder from "@axe-core/playwright"
import { expect, test, type Page } from "./fixtures"
import { createBooking, createDepot, createDepotWithHolding, holdingsFile, isoDaysAgo, loginAsIsolatedUser, seedHoldingsFile, setModules, waitForPricedHolding } from "./helpers"
import { layoutViolations } from "./layout-invariants"

test.describe.configure({ mode: "parallel" })

function tabLinks(page: Page) {
  return page.getByRole("navigation", { name: "Tabs" }).getByRole("link")
}

async function expectFitsThePhone(page: Page) {
  await page.evaluate(async () => {
    const entrances = document.getAnimations().filter((animation) => animation.effect?.getTiming().iterations !== Infinity)
    await Promise.all(entrances.map((animation) => animation.finished))
  })
  const fit = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  expect(fit).toBeLessThanOrEqual(0)
  expect(await layoutViolations(page, 44)).toEqual([])
  const accessibility = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .disableRules(["color-contrast"])
    .analyze()
  expect(accessibility.violations).toEqual([])
}

test.describe("Portfolio (mobile)", () => {
  test("the narrow range sheet keeps custom dates on re-selection and switches back to presets", async ({ page }) => {
    await page.goto("/")
    const { request, csrfToken } = await loginAsIsolatedUser(page)
    await setModules(request, csrfToken, { portfolio_enabled: true })
    await createDepotWithHolding(request, csrfToken)
    await page.setViewportSize({ width: 320, height: 780 })
    await page.goto("/portfolio")
    const trigger = page.getByRole("button", { name: /^Range/ })
    await trigger.evaluate((button) => button.scrollIntoView({ block: "start" }))
    await trigger.tap()
    const sheet = page.getByRole("dialog", { name: "Range" })
    await expect(sheet.getByRole("button")).toHaveCount(7)
    await expectFitsThePhone(page)
    const custom = sheet.getByRole("button", { name: "Custom" })
    await custom.tap()
    await expect(sheet).toBeHidden()
    const from = page.getByLabel("From", { exact: true })
    const to = page.getByLabel("To", { exact: true })
    await expect(from).toBeInViewport({ ratio: 1 })
    await expect(to).toBeInViewport({ ratio: 1 })
    await page.evaluate(
      (days) => {
        for (const [label, day] of days) {
          const input = document.querySelector<HTMLInputElement>(`input[aria-label="${label}"]`)!
          Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, day)
          input.dispatchEvent(new Event("input", { bubbles: true }))
        }
      },
      [["From", isoDaysAgo(14)], ["To", isoDaysAgo(2)]]
    )
    await expect(trigger).toContainText("Custom")
    await trigger.tap()
    await expect(custom).toHaveAttribute("aria-pressed", "true")
    await custom.tap()
    await expect(sheet).toBeHidden()
    await expect(from).toHaveValue(isoDaysAgo(14))
    await expect(to).toHaveValue(isoDaysAgo(2))
    await trigger.tap()
    await sheet.getByRole("button", { name: "1 month" }).tap()
    await expect(page).toHaveURL(/range=1m/)
    await expect(from).toBeHidden()
  })

  test("puts the chosen pages in the phone tab bar and resets it", async ({ page }) => {
    await page.goto("/")
    const { request, csrfToken } = await loginAsIsolatedUser(page)
    await setModules(request, csrfToken, { portfolio_enabled: true })
    await page.goto("/settings/appearance")
    await expect(tabLinks(page)).toHaveText(["Dashboard", "Transactions", "Budgets", "Insights"])

    await page.getByLabel("Tab 4").selectOption({ label: "Portfolio" })
    await expect(tabLinks(page)).toHaveText(["Dashboard", "Transactions", "Budgets", "Portfolio"])
    await page.getByLabel("Tab 1").selectOption({ label: "Portfolio" })
    await expect(tabLinks(page)).toHaveText(["Portfolio", "Transactions", "Budgets", "Dashboard"])
    await page.getByLabel("Tab 2").selectOption({ label: "None" })
    await expect(tabLinks(page)).toHaveText(["Portfolio", "Budgets", "Dashboard"])

    await page.reload()
    await expect(tabLinks(page)).toHaveText(["Portfolio", "Budgets", "Dashboard"])
    await page.getByRole("navigation", { name: "Tabs" }).getByRole("button", { name: "More" }).click()
    const more = page.getByRole("dialog", { name: "More" })
    await expect(more.getByRole("link", { name: "Transactions", exact: true })).toBeVisible()
    await expect(more.getByRole("link", { name: "Activity", exact: true })).toHaveCount(0)
    await page.keyboard.press("Escape")
    await expect(more).toBeHidden()

    await page.getByLabel("Tab 1").selectOption({ label: "Portfolio dividends" })
    await expect(tabLinks(page)).toHaveText(["Dividends", "Budgets", "Dashboard"])
    await setModules(request, csrfToken, { expenses_enabled: false })
    await page.reload()
    await expect(tabLinks(page)).toHaveText(["Portfolio", "Dividends"])
    const scope = await createDepot(request, csrfToken, "First")
    await page.goto(`/portfolio?depot=${scope}`)
    await tabLinks(page).filter({ hasText: "Dividends" }).tap()
    await expect(page).toHaveURL(new RegExp(`/portfolio/dividends\\?depot=${scope}$`))
    await page.goto("/settings/appearance")
    await setModules(request, csrfToken, { expenses_enabled: true })
    await page.reload()

    await page.getByRole("button", { name: "Reset" }).click()
    await expect(tabLinks(page)).toHaveText(["Dashboard", "Transactions", "Budgets", "Insights"])
  })

  test("portfolio pages fit the phone and stay accessible", async ({ page, backend }) => {
    await page.goto("/")
    const { request, csrfToken } = await loginAsIsolatedUser(page)
    await setModules(request, csrfToken, { portfolio_enabled: true })
    const depot = await createDepotWithHolding(request, csrfToken)
    await createBooking(request, csrfToken, {
      account_id: depot,
      kind: "transfer_in",
      occurred_on: isoDaysAgo(30),
      isin: "XXDEMO000122",
      quantity_e8: 5e8,
      carried_cost_cents: 50_000,
      carried_acquired_on: isoDaysAgo(60),
    })
    await createBooking(request, csrfToken, {
      account_id: depot,
      kind: "transfer_in",
      occurred_on: isoDaysAgo(30),
      isin: "DE0005933931",
      quantity_e8: 2e8,
      carried_cost_cents: 10_000,
      carried_acquired_on: isoDaysAgo(60),
    })
    const saleDate = isoDaysAgo(10)
    await createBooking(request, csrfToken, {
      account_id: depot,
      kind: "sell",
      occurred_on: saleDate,
      isin: "DE0005933931",
      quantity_e8: 2e8,
      price_micros: 60_000_000,
      gross_cents: 12_000,
      net_cents: 12_000,
    })
    const ideas = await request.post("/api/portfolio/accounts", { headers: { "X-CSRF-Token": csrfToken }, data: { name: "Ideas", kind: "paper" } })
    expect(ideas.ok()).toBeTruthy()
    await createBooking(request, csrfToken, {
      account_id: ((await ideas.json()) as { id: number }).id,
      kind: "transfer_in",
      occurred_on: isoDaysAgo(20),
      isin: "XXDEMO000015",
      quantity_e8: 2e8,
      carried_cost_cents: 20_000,
      carried_acquired_on: isoDaysAgo(40),
    })
    const second = await createDepot(request, csrfToken, "Second")
    await createBooking(request, csrfToken, {
      account_id: second,
      kind: "transfer_in",
      occurred_on: isoDaysAgo(30),
      isin: "XXDEMO000015",
      quantity_e8: 5e8,
      carried_cost_cents: 50_000,
      carried_acquired_on: isoDaysAgo(60),
    })
    await createBooking(request, csrfToken, {
      account_id: depot,
      kind: "split",
      occurred_on: isoDaysAgo(5),
      isin: "XXDEMO000015",
      split_numerator: 2,
      split_denominator: 1,
    })
    const holding = await waitForPricedHolding(request, "XXDEMO000015")

    await page.goto("/portfolio")
    await expect(page.getByRole("list", { name: "Holdings" }).getByRole("listitem", { name: holding.instrument.name })).toBeVisible()
    await page.getByRole("radiogroup", { name: "Range" }).getByRole("radio", { name: "1M" }).click()
    await expect(page).toHaveURL(/range=1m/)
    await page.getByRole("button", { name: /^Sort by Value/ }).click()
    await page.getByRole("button", { name: "1M" }).click()
    await expect(page.getByRole("list", { name: "Holdings" }).getByRole("listitem", { name: holding.instrument.name })).toContainText(
      /[+−]?[\d\s]+,\d\d\s€.*[\d\s]+,\d\d\s€/
    )
    await expectFitsThePhone(page)

    await page.getByRole("radiogroup", { name: "Positions" }).getByRole("radio", { name: "Closed" }).click()
    await expect(page.getByRole("list", { name: "Closed positions" }).getByRole("listitem", { name: "DE0005933931" })).toContainText("+20,00")
    await expectFitsThePhone(page)
    await page.getByRole("radiogroup", { name: "Positions" }).getByRole("radio", { name: "Open" }).click()

    await page.getByRole("list", { name: "Holdings" }).getByRole("listitem", { name: holding.instrument.name }).click()
    await expect(page.getByRole("region", { name: "Lots" })).toBeVisible()
    await expectFitsThePhone(page)
    const warning = page.getByText(/^A 2:1 split on .+ is not booked$/)
    await expect(warning).toBeVisible()
    await expect(page.getByRole("button", { name: "Book split" })).toBeVisible()
    seedHoldingsFile(backend.dataDir, { accountId: second, takenOn: isoDaysAgo(3), positions: [{ isin: "XXDEMO000015", quantity_e8: 10e8, cost_cents: 50_000 }] })
    await page.goto(`/portfolio/activity?depot=${second}`)
    const missing = page.getByRole("region", { name: "Missing bookings" })
    await expect(missing).toContainText(/shows 5 more shares than booked, as the 2:1 split on .+ is not booked/)
    await missing.getByRole("button", { name: "Book the split" }).click()
    const split = page.getByRole("dialog", { name: "Book split" })
    await expect(split.getByLabel("Depot")).toHaveValue(String(second))
    await split.getByRole("button", { name: "Book split" }).click()
    await expect(split).toHaveCount(0)
    await expect(missing).toHaveCount(0)
    await page.goBack()
    await expect(warning).toHaveCount(0)

    await page.goto("/portfolio")
    await page.getByRole("button", { name: "Unrealized gain" }).tap()
    await expect(page.getByRole("dialog", { name: "Unrealized gain" })).toContainText("Before tax.")
    await page.getByRole("button", { name: "Unrealized gain" }).tap()
    await expect(page.getByRole("dialog", { name: "Unrealized gain" })).toHaveCount(0)
    await page.getByRole("radiogroup", { name: "Range" }).getByRole("radio", { name: "Custom" }).click()
    await expect(page.getByLabel("From")).toBeVisible()
    await page.getByRole("radiogroup", { name: "Chart" }).getByRole("radio", { name: "Return" }).click()
    await expect(page).toHaveURL(/chart=return/)
    await page.getByRole("button", { name: "Compare with…" }).click()
    await page.getByRole("button", { name: "Other ISIN…" }).click()
    const other = page.getByRole("dialog").filter({ has: page.getByLabel("ISIN") })
    await other.getByRole("button", { name: "Cancel" }).click()
    await expect(other).toHaveCount(0)
    await expect(page.getByRole("region", { name: "Period" })).toContainText("Money-weighted return")
    await expect(page.getByRole("region", { name: "Returns" }).getByText("In progress")).toBeVisible()
    await expectFitsThePhone(page)
    await page.getByRole("button", { name: "All depots" }).click()
    await page.getByRole("button", { name: "Ideas (paper)" }).click()
    await expect(page.getByRole("list", { name: "Holdings" }).getByRole("listitem")).toHaveCount(1)
    await expectFitsThePhone(page)
    const scope = new URL(page.url()).searchParams.get("depot")
    await page.getByRole("heading", { name: "Portfolio", level: 1 }).getByRole("button").tap()
    await page.getByRole("dialog", { name: "Portfolio sections" }).getByRole("button", { name: "Dividends" }).tap()
    await expect(page.getByRole("heading", { name: "Dividends", level: 1 })).toBeVisible()
    await expect(page).toHaveURL(new RegExp(`/portfolio/dividends\\?depot=${scope}$`))
    await expect(page.getByRole("button", { name: "Ideas (paper)" })).toBeVisible()

    const saleYear = saleDate.slice(0, 4)
    await page.goto(`/portfolio/activity?year=${saleYear}&kind=sell&q=DE0005933931`)
    await expect(page.getByRole("searchbox", { name: "Search bookings" })).toBeVisible()
    await expect(page.getByTestId("route-loading")).toHaveCount(0)
    await expect(page.getByRole("list", { name: "Bookings" }).getByRole("listitem", { name: "DE0005933931" })).toBeVisible()
    for (const label of [saleYear, "Sell"]) {
      const text = page.getByRole("button", { name: label, exact: true }).getByText(label, { exact: true })
      expect(await text.evaluate((element) => element.scrollWidth - element.clientWidth)).toBeLessThanOrEqual(1)
    }
    await expectFitsThePhone(page)

    for (const path of ["/portfolio/dividends", "/portfolio/year", "/settings/depots"]) {
      await page.goto(path)
      await page.waitForLoadState("networkidle")
      await expect(page.getByTestId("route-loading")).toHaveCount(0)
      await expectFitsThePhone(page)
    }
  })

  test("the booking import sheet fits the phone when a file needs an ISIN", async ({ page }) => {
    await page.goto("/")
    const { request, csrfToken } = await loginAsIsolatedUser(page)
    await setModules(request, csrfToken, { portfolio_enabled: true })
    await createDepot(request, csrfToken, "Broker")
    await page.goto("/portfolio/activity")
    await page.getByRole("button", { name: "Import", exact: true }).click()
    const importing = page.getByRole("dialog", { name: "Import bookings" })
    await importing.getByLabel("Consorsbank or ING statements, ZIP archives of them, or a CSV file").setInputFiles({
      name: "fees.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(`date;isin;kind;quantity;price;gross;fee;tax;net\n${isoDaysAgo(3)};;fee;;;;1;0;-1`),
    })
    await importing.getByLabel("Depot").selectOption("New depot")
    await expect(importing.getByLabel("Name")).toHaveValue("Depot")
    await expect(importing.getByRole("button", { name: "Import 1 booking" })).toBeEnabled()
    await expectFitsThePhone(page)
    await importing.getByRole("button", { name: "Other files" }).click()
    await importing.getByLabel("Consorsbank or ING statements, ZIP archives of them, or a CSV file").setInputFiles({
      name: "Depotuebersicht.csv",
      mimeType: "text/csv",
      buffer: holdingsFile([["BANK AG MIT EINEM SEHR LANGEN NAMEN", "514000", "2,00", "20,00"]]),
    })
    const isin = importing.getByLabel("ISIN of BANK AG MIT EINEM SEHR LANGEN NAMEN")
    await expect(importing.getByText("Consorsbank doesn't know 1 WKN. Enter its ISIN from a statement.")).toBeVisible()
    expect((await isin.boundingBox())?.width).toBeGreaterThan(120)
    await expectFitsThePhone(page)
  })

  test("opens and removes a holdings file from the phone activity list", async ({ page, backend }) => {
    await page.goto("/")
    const { request, csrfToken } = await loginAsIsolatedUser(page)
    await setModules(request, csrfToken, { portfolio_enabled: true })
    await createDepotWithHolding(request, csrfToken)
    const bank = await createDepot(request, csrfToken, "Bank")
    seedHoldingsFile(backend.dataDir, {
      accountId: bank,
      takenOn: isoDaysAgo(15),
      positions: [{ isin: "XXDEMO000015", quantity_e8: 4e8, cost_cents: 40_000 }],
    })
    const holding = await waitForPricedHolding(request, "XXDEMO000015")
    await page.goto(`/portfolio/holdings/${holding.instrument.id}?depot=${bank}`)
    await expect(page.getByRole("region", { name: "Lots" }).getByText("Starting balance")).toBeVisible()
    await page.goto(`/portfolio/activity?depot=${bank}`)
    await page.getByRole("list", { name: "Bookings" }).getByRole("listitem", { name: /^Holdings from the bank file/ }).click()
    const file = page.getByRole("dialog", { name: "Holdings from the bank file" })
    await expect(file.getByRole("list", { name: "Positions" }).getByRole("listitem")).toContainText(holding.instrument.name)
    await expectFitsThePhone(page)
    await file.getByRole("button", { name: "Remove" }).click()
    await page.getByRole("dialog", { name: "Remove these holdings?" }).getByRole("button", { name: "Remove" }).click()
    await expect(file).toHaveCount(0)
    await expect(page.getByText("No matching bookings")).toBeVisible()
  })
})
