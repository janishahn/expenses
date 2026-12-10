import AxeBuilder from "@axe-core/playwright"
import { expect, test, type Page } from "./fixtures"
import { createBooking, createDepot, isoDaysAgo, loginAsIsolatedUser, setModules, waitForPricedHolding } from "./helpers"

test.describe.configure({ mode: "parallel" })

// The offline market data (tests/e2e_market_provider.py) prices the first ISIN and knows nothing
// of the second.
const LISTED = "XXDEMO000015"
const UNLISTED = "XXDEMO000122"
// A real ISIN the offline market does not list either.
const SOLD = "DE0005933931"

// Amounts group thousands with a narrow space: "1 087,10 €".
function euros(cents: number, sign = ""): RegExp {
  const figure = new Intl.NumberFormat("de-DE", { minimumFractionDigits: 2 }).format(cents / 100)
  return new RegExp(`${sign.replace("+", "\\+")}${figure.replace(/\./g, "[\\s.]")}\\s€`)
}

// The label of a metric in the strip, with its value and detail beneath.
function metric(page: Page, label: string) {
  // A Glossary term's label is a button inside the label line.
  return page.getByText(label, { exact: true }).first().locator("xpath=ancestor-or-self::div[contains(@class, '_lab_')]/..")
}

async function expectAccessible(page: Page) {
  const accessibility = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .disableRules(["color-contrast"])
    .analyze()
  expect(accessibility.violations).toEqual([])
}

async function portfolioUser(page: Page) {
  await page.goto("/")
  const { request, csrfToken } = await loginAsIsolatedUser(page)
  await setModules(request, csrfToken, { portfolio_enabled: true })
  const depot = await createDepot(request, csrfToken, "Broker")
  // A transfer in carries its cost, so the test needs no market price for a buy.
  const transferIn = (isin: string, quantity: number, costCents: number) =>
    createBooking(request, csrfToken, {
      account_id: depot,
      kind: "transfer_in",
      occurred_on: isoDaysAgo(30),
      isin,
      quantity_e8: quantity * 1e8,
      carried_cost_cents: costCents,
      carried_acquired_on: isoDaysAgo(60),
    })
  const sell = (isin: string, quantity: number, priceMicros: number, netCents: number) =>
    createBooking(request, csrfToken, {
      account_id: depot,
      kind: "sell",
      occurred_on: isoDaysAgo(10),
      isin,
      quantity_e8: quantity * 1e8,
      price_micros: priceMicros,
      gross_cents: netCents,
      net_cents: netCents,
    })
  return { request, csrfToken, depot, transferIn, sell }
}

test.describe("Portfolio", () => {
  test("values holdings at their latest price and keeps unpriced securities out of the total", async ({ page }) => {
    const { request, csrfToken, transferIn, sell } = await portfolioUser(page)
    await transferIn(LISTED, 10, 100_000)
    await transferIn(UNLISTED, 5, 50_000)
    // Sold off: a closed position with a realized gain of 20,00 €.
    await transferIn(SOLD, 2, 10_000)
    await sell(SOLD, 2, 60_000_000, 12_000)
    const holding = await waitForPricedHolding(request, LISTED)
    const tagged = await request.patch(`/api/portfolio/instruments/${holding.instrument.id}/settings`, {
      headers: { "X-CSRF-Token": csrfToken },
      data: { tag: "Core" },
    })
    expect(tagged.ok()).toBeTruthy()

    await page.goto("/portfolio")
    await expect(metric(page, "Value")).toContainText(euros(holding.value_cents))
    await expect(metric(page, "Unrealized gain")).toContainText(euros(holding.value_cents - 100_000, holding.value_cents >= 100_000 ? "+" : "−"))
    // A term's label opens its definition on hover.
    await page.getByRole("button", { name: "Unrealized gain" }).hover()
    await expect(page.getByRole("dialog", { name: "Unrealized gain" })).toContainText("Before tax.")
    await page.mouse.move(0, 0)
    await expect(page.getByRole("dialog", { name: "Unrealized gain" })).toHaveCount(0)
    const holdings = page.getByRole("list", { name: "Holdings" })
    const row = holdings.getByRole("listitem", { name: holding.instrument.name })
    // Each cell shows one figure; the Unrealized and Value heads switch which, and this browser keeps the choice.
    await expect(row).toContainText(euros(holding.value_cents))
    await page.getByRole("button", { name: "Value, show share" }).click()
    await expect(row).toContainText(/100\s%/)
    await expect(row).not.toContainText(euros(holding.value_cents))
    await page.getByRole("button", { name: "Unrealized in percent, show in euros" }).click()
    await page.reload()
    await expect(page.getByRole("button", { name: "Unrealized in euros, show in percent" })).toBeVisible()
    await expect(row).toContainText(/100\s%/)
    await page.getByRole("button", { name: "Share, show value" }).click()
    await expect(row).toContainText(euros(holding.value_cents))
    await expect(holdings.getByText("Unpriced", { exact: true })).toBeVisible()
    await expect(holdings.getByRole("listitem", { name: UNLISTED })).toContainText("5")
    await expect(holdings.getByRole("listitem", { name: UNLISTED })).toContainText("No symbol")
    // The value says once what the totals leave out, and leads to it.
    const unpricedNote = page.getByRole("link", { name: "Excludes 1 unpriced holding" })
    await expect(unpricedNote).toHaveCount(1)
    await unpricedNote.click()
    await expect(holdings.getByRole("listitem", { name: UNLISTED })).toBeFocused()

    // A position sold off stays reachable, and its breadcrumb returns to the closed list.
    await page.getByRole("radiogroup", { name: "Positions" }).getByRole("radio", { name: "Closed" }).click()
    await expect(page).toHaveURL(/holdings=closed/)
    const closed = page.getByRole("list", { name: "Closed positions" })
    await expect(closed.getByRole("listitem", { name: SOLD })).toContainText(euros(2_000, "+"))
    await closed.getByRole("listitem", { name: SOLD }).click()
    // Sold off, its strip leads with the realized gain, without an empty value.
    await expect(metric(page, "Realized gain")).toContainText(euros(2_000, "+"))
    await expect(page.getByText("No shares held")).toHaveCount(0)
    await page.getByRole("navigation", { name: "Breadcrumb" }).getByRole("link", { name: "Portfolio" }).click()
    await expect(page).toHaveURL(/holdings=closed/)
    await expect(closed.getByRole("listitem", { name: SOLD })).toBeVisible()
    // The note leads back from the closed list to the unpriced row.
    await unpricedNote.click()
    await expect(holdings.getByRole("listitem", { name: UNLISTED })).toBeFocused()

    // 1D's change is today's change in the headline, so no gain or period of daily closes beside
    // it, and no return to draw.
    await page.getByRole("radiogroup", { name: "Range" }).getByRole("radio", { name: "1D" }).click()
    await expect(page.getByRole("region", { name: "Returns" })).toBeVisible()
    await expect(page.getByRole("region", { name: "Period" })).toHaveCount(0)
    await expect(page.getByRole("button", { name: "Gain", exact: true })).toHaveCount(0)
    await expect(page.getByRole("radiogroup", { name: "Chart" }).getByRole("radio", { name: "Return" })).toBeDisabled()
    await page.getByRole("radiogroup", { name: "Range" }).getByRole("radio", { name: "Max" }).click()
    await expect(page).toHaveURL(/range=max/)
    // Each holding's gain over the range sorts under the range's name.
    const performance = (await (await request.get("/api/portfolio/performance")).json()) as {
      holding_gains: Array<{ instrument_id: number; gain_cents: number }>
    }
    const rangeGain = performance.holding_gains.find((entry) => entry.instrument_id === holding.instrument.id)!.gain_cents
    await page.getByRole("button", { name: /^Sort by Value/ }).click()
    await page.getByRole("menuitemcheckbox", { name: "Max" }).click()
    await expect(page.getByRole("button", { name: "Sort by Max, Highest first" })).toBeVisible()
    await expect(holdings.getByRole("listitem", { name: holding.instrument.name })).toContainText(euros(Math.abs(rangeGain), rangeGain > 0 ? "+" : rangeGain < 0 ? "−" : ""))
    // The period splits the range's gain.
    const periodCard = page.getByRole("region", { name: "Period" })
    for (const label of ["Price gain", "Dividends", "Taxes", "Fees"]) await expect(periodCard).toContainText(label)
    const allocation = page.getByRole("region", { name: "Allocation" })
    await allocation.getByRole("radio", { name: "Depot" }).click()
    await expect(allocation).toContainText("Broker")
    // A tag opens to its holdings, each leading to its page.
    const tags = page.getByRole("list", { name: "Value by tag" })
    await tags.getByRole("button", { name: "Show holdings of Core" }).click()
    await expect(tags.getByRole("listitem", { name: holding.instrument.name })).toContainText(euros(holding.value_cents))
    await expectAccessible(page)

    await tags.getByRole("listitem", { name: holding.instrument.name }).click()
    await expect(page).toHaveURL(new RegExp(`/portfolio/holdings/${holding.instrument.id}$`))
    await expect(metric(page, "Value")).toContainText(euros(holding.value_cents))
    await expect(metric(page, "Unrealized gain")).toContainText(euros(holding.value_cents - 100_000, holding.value_cents >= 100_000 ? "+" : "−"))

    // Net worth lives on the Dashboard while both modules are on.
    await page.goto("/")
    await expect(page.getByRole("region", { name: "Net worth" })).toContainText("Excludes 1 unpriced holding")

    // A paper depot is made in settings; a buy into it starts at the stored close.
    await page.goto("/settings/depots")
    await page.getByRole("button", { name: "Add depot" }).click()
    const depotDialog = page.getByRole("dialog", { name: "Add depot" })
    await depotDialog.getByLabel("Name").fill("Ideas")
    await depotDialog.getByRole("switch", { name: "Paper depot" }).click()
    await depotDialog.getByRole("button", { name: "Add depot" }).click()
    await expect(page.getByRole("list", { name: "Depots" }).getByRole("listitem", { name: "Ideas" })).toContainText("Paper")
    await page.goto("/portfolio/activity")
    await page.getByRole("button", { name: "Add booking" }).click()
    const booking = page.getByRole("dialog", { name: "Add booking" })
    await booking.getByLabel("Depot").selectOption({ label: "Ideas (paper)" })
    await booking.getByLabel("Date").fill(isoDaysAgo(7))
    await booking.getByLabel("Security").selectOption({ label: holding.instrument.name })
    const quote = (await (await request.get(`/api/portfolio/price-on?isin=${LISTED}&on=${isoDaysAgo(7)}`)).json()) as { price: { price_micros: number } }
    await expect(booking.getByLabel("Price", { exact: true })).toHaveValue(String(quote.price.price_micros / 1e6).replace(".", ","))
    await booking.getByLabel("Shares", { exact: true }).fill("2")
    await booking.getByLabel("Net").fill(await booking.getByLabel("Gross").inputValue())
    await booking.getByRole("button", { name: "Add booking" }).click()
    await expect(booking).toHaveCount(0)

    // Real totals leave the paper depot out; its own scope shows only it.
    await page.goto("/portfolio")
    await expect(metric(page, "Value")).toContainText(euros(holding.value_cents))
    await page.getByRole("button", { name: "All depots" }).click()
    await expect(page.getByRole("menuitem", { name: "Manage depots…" })).toBeVisible()
    await page.getByRole("menuitemcheckbox", { name: "Ideas (paper)" }).click()
    await expect(page).toHaveURL(/depot=\d+/)
    const ideas = new URL(page.url()).searchParams.get("depot")
    const scoped = (await (await request.get(`/api/portfolio/holdings?depot_id=${ideas}`)).json()) as { value_cents: number }
    await expect(metric(page, "Value")).toContainText(euros(scoped.value_cents))
    await expect(holdings.getByRole("listitem")).toHaveCount(1)
    // The chosen depot is in the pill, not repeated on every row.
    await expect(holdings.getByRole("listitem", { name: holding.instrument.name })).not.toContainText("Ideas (paper)")

    // A custom range sums up its period; returns go by month and year.
    await page.getByRole("radiogroup", { name: "Range" }).getByRole("radio", { name: "Custom" }).click()
    await page.getByLabel("To").fill(isoDaysAgo(3))
    await page.getByLabel("From").fill(isoDaysAgo(20))
    await expect(page).toHaveURL(new RegExp(`from=${isoDaysAgo(20)}&to=${isoDaysAgo(3)}`))
    await expect(page.getByLabel("To")).toHaveValue(isoDaysAgo(3))
    const period = page.getByRole("region", { name: "Period" })
    await expect(period).toContainText("Opening value")
    await expect(period).toContainText("Money-weighted return")
    await expect(metric(page, "Gain")).toContainText(/from \d+\s\w+\s\d{4} to \d+\s\w+\s\d{4}/)
    const returnsCard = page.getByRole("region", { name: "Returns" })
    // Months read as a grid of every year on desktop.
    await expect(returnsCard.getByText(String(new Date().getFullYear()), { exact: true })).toBeVisible()
    await returnsCard.getByRole("button", { name: "Chart options" }).click()
    await page.getByRole("menuitemcheckbox", { name: "Show as table" }).click()
    await expect(returnsCard.getByRole("table", { name: "Returns by month" })).toContainText("in progress")
    await page.getByRole("radiogroup", { name: "Returns by" }).getByRole("radio", { name: "Year" }).click()
    await expect(returnsCard.getByRole("table", { name: "Returns by year" })).toContainText(`${new Date().getFullYear()}, in progress`)

    // The value chart shows its return beside an ETF's price return, set from the return view.
    const valueCard = page.getByRole("region", { name: "Value", exact: true })
    await valueCard.getByRole("radiogroup", { name: "Chart" }).getByRole("radio", { name: "Return" }).click()
    await expect(page).toHaveURL(/chart=return/)
    await valueCard.getByRole("button", { name: "Compare with…" }).click()
    await expect(page.getByRole("menuitemcheckbox", { name: "None" })).toBeChecked()
    await page.getByRole("menuitemcheckbox", { name: "Other ISIN…" }).click()
    const compare = page.getByRole("dialog", { name: "Compare with" })
    await compare.getByLabel("ISIN").fill(LISTED)
    await compare.getByRole("button", { name: "Save" }).click()
    await expect(compare).toHaveCount(0)
    await expect(valueCard).toContainText(`${holding.instrument.name}, price`)
    // The comparison has values, not only a legend.
    await expect(page.getByRole("menu")).toHaveCount(0)
    await valueCard.getByRole("button", { name: "Chart options" }).click()
    await page.getByRole("menuitemcheckbox", { name: "Show as table" }).click()
    const returns = valueCard.getByRole("table", { name: "Portfolio return" })
    await expect(returns.getByRole("columnheader", { name: `${holding.instrument.name}, price` })).toBeVisible()
    await expect(returns.getByRole("row").last().getByRole("cell").nth(1)).toHaveText(/^[+−]?\d+,\d\s%$/)
    await expectAccessible(page)
  })

  test("values a security without a listing at the user's own price", async ({ page }) => {
    const { request, csrfToken, depot, transferIn } = await portfolioUser(page)
    // Without bookings, the page offers both ways to add them in place; dropped files open their preview.
    await page.goto("/portfolio")
    await expect(page.getByText("No bookings yet")).toBeVisible()
    await page.getByRole("button", { name: "Add booking" }).click()
    await expect(page.getByRole("dialog", { name: "Add booking" })).toBeVisible()
    await page.keyboard.press("Escape")
    await page.getByLabel("Consorsbank or ING statements, ZIP archives of them, or a CSV file").setInputFiles({
      name: "fees.csv",
      mimeType: "text/csv",
      buffer: Buffer.from("date;kind;fee;net\n2026-11-03;fee;1;-1"),
    })
    await expect(page.getByRole("dialog", { name: "Import bookings" }).getByRole("button", { name: "Import 1 booking" })).toBeVisible()
    await page.keyboard.press("Escape")
    const { instrument } = await transferIn(UNLISTED, 15, 15_000)

    await page.goto(`/portfolio/holdings/${instrument!.id}`)
    await expect(page.getByText("No price for this security yet")).toBeVisible()
    // 15 shares that cost 150,00 €; the warning row leads to a price.
    await expect(metric(page, "Average cost")).toContainText(euros(1_000))
    const noPrice = page.getByText("No price for this security yet")
    await page.getByRole("button", { name: "Set price", exact: true }).click()
    const dialog = page.getByRole("dialog", { name: "Set price" })
    await dialog.getByLabel("Price").fill("12,50")
    await dialog.getByRole("button", { name: "Set price" }).click()
    await expect(dialog).toHaveCount(0)
    await expect(noPrice).toHaveCount(0)

    // 15 shares at 12,50 € against a cost of 150,00 €.
    await expect(metric(page, "Value")).toContainText(euros(18_750))
    await expect(metric(page, "Unrealized gain")).toContainText(euros(3_750, "+"))
    const lots = page.getByRole("list", { name: "Lots" })
    await expect(lots.getByRole("listitem")).toHaveCount(1)
    await expect(lots.getByRole("listitem")).toContainText(euros(18_750))
    const security = page.getByRole("region", { name: "Security" })
    await expect(security).toContainText(/12,50\s€/)
    await expectAccessible(page)

    // A split booked in one depot that another held into: Book split starts in the other.
    const second = await createDepot(request, csrfToken, "Second")
    await createBooking(request, csrfToken, {
      account_id: second,
      kind: "transfer_in",
      occurred_on: isoDaysAgo(30),
      isin: UNLISTED,
      quantity_e8: 5e8,
      carried_cost_cents: 5_000,
      carried_acquired_on: isoDaysAgo(60),
    })
    await createBooking(request, csrfToken, {
      account_id: depot,
      kind: "split",
      occurred_on: isoDaysAgo(5),
      isin: UNLISTED,
      split_numerator: 2,
      split_denominator: 1,
    })
    await page.reload()
    const warning = page.getByText(/^A 2:1 split on .+ is not booked$/)
    await expect(warning).toBeVisible()
    await page.getByRole("button", { name: "Book split" }).click()
    const split = page.getByRole("dialog", { name: "Book split" })
    await expect(split.getByLabel("Depot")).toHaveValue(String(second))
    await split.getByRole("button", { name: "Book split" }).click()
    await expect(split).toHaveCount(0)
    await expect(warning).toHaveCount(0)

    // A price saved by mistake can be taken back.
    await security.getByRole("button", { name: "Remove" }).click()
    await page.getByRole("dialog", { name: "Remove this price?" }).getByRole("button", { name: "Remove" }).click()
    await expect(noPrice).toBeVisible()
    await expect(security).not.toContainText("Own price")
  })

  test("values a CFD in a paper depot at its underlying's close", async ({ page }) => {
    const { request, csrfToken } = await portfolioUser(page)
    const created = await request.post("/api/portfolio/accounts", {
      headers: { "X-CSRF-Token": csrfToken },
      data: { name: "Ideas", kind: "paper" },
    })
    expect(created.ok()).toBeTruthy()
    const ideas = ((await created.json()) as { id: number }).id

    await page.goto(`/portfolio?depot=${ideas}`)
    const cfds = page.getByRole("region", { name: "CFDs" })
    await expect(cfds).toContainText("No open CFDs")
    await cfds.getByRole("button", { name: "Add CFD" }).click()
    const dialog = page.getByRole("dialog", { name: "Add CFD" })
    await dialog.getByLabel("Yahoo symbol").fill("MERWE.DE")
    await dialog.getByLabel("Yahoo symbol").blur()
    await expect(dialog.getByLabel("Underlying")).toHaveValue(/^Meridian World Equity UCITS ETF, /)
    await dialog.getByRole("radio", { name: "Short" }).click()
    await dialog.getByLabel("Units").fill("2")
    await dialog.getByLabel(/^Opening price/).fill("100")
    await dialog.getByLabel("Opened on").fill(isoDaysAgo(10))
    await dialog.getByLabel("Margin", { exact: true }).fill("100")
    await dialog.getByLabel("Margin currency").selectOption("EUR")
    await dialog.getByRole("button", { name: "Save" }).click()
    await expect(dialog).toHaveCount(0)

    // 2 units short from 100,00 € on a margin of 100,00 €: worth the margin less the rise since.
    const book = (await (await request.get(`/api/portfolio/accounts/${ideas}/cfds`)).json()) as {
      cfds: { price_micros: number; value_cents: number; leverage: number }[]
    }
    const [cfd] = book.cfds
    expect(cfd.leverage).toBe(2)
    expect(cfd.value_cents).toBe(Math.round(10_000 - (2 * (cfd.price_micros - 100_000_000)) / 10_000))
    const row = cfds.getByRole("listitem", { name: "Meridian World Equity UCITS ETF" })
    await expect(row).toContainText("Short 2×")
    await expect(row).toContainText(euros(cfd.value_cents))
    await expect(metric(page, "Value")).toContainText(euros(cfd.value_cents))
    await expectAccessible(page)

    // An edited CFD shows its own underlying; deleting it empties the card.
    await row.click()
    const edit = page.getByRole("dialog", { name: "Edit CFD" })
    await expect(edit.getByLabel("Underlying")).toHaveValue(/^Meridian World Equity UCITS ETF, /)
    await edit.getByRole("button", { name: "Delete" }).click()
    await page.getByRole("dialog", { name: "Delete this CFD?" }).getByRole("button", { name: "Delete" }).click()
    await expect(edit).toHaveCount(0)
    await expect(cfds).toContainText("No open CFDs")
  })
})
