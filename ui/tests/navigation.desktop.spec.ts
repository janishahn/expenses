import { test, expect, type Page } from "./fixtures"
import { createBooking, createDepot, createUncategorizedExpense, loginAsIsolatedUser, setModules } from "./helpers"

test.describe.configure({ mode: "parallel" })

test.describe("Navigation", () => {
  const clickSidebarLink = async (page: Page, name: string) => {
    const sidebar = page.getByRole("complementary", {
      name: "Application navigation",
    })
    await expect(sidebar).toBeVisible()
    await sidebar.getByRole("link", { name, exact: true }).click()
  }

  const chooseAppMenuItem = async (page: Page, name: string) => {
    await page.getByRole("button", { name: "Expenses", exact: true }).click()
    await page.getByRole("menuitem", { name }).click()
  }

  test("signs out from the app-name menu", async ({ page }) => {
    await page.goto("/")
    await loginAsIsolatedUser(page)
    await page.goto("/")
    await chooseAppMenuItem(page, "Sign out")
    await expect(page).toHaveURL(/\/login(?:\?|$)/)
    await expect(page.getByTestId("app-shell-root")).toHaveCount(0)
  })

  test("should preserve period across primary navigation", async ({ page }) => {
    await page.goto("/")
    await page.getByRole("button", { name: /^Period:/ }).click()
    await page.getByRole("menuitemcheckbox", { name: "This month" }).click()
    await expect(page).toHaveURL(/period=this_month/)

    await clickSidebarLink(page, "Transactions")
    await expect(page).toHaveURL(/\/transactions\?period=this_month/)

    await clickSidebarLink(page, "Dashboard")
    await expect(page).toHaveURL(/\/\?period=this_month/)
  })

  test("navigates to every sidebar destination", async ({ page }) => {
    test.setTimeout(90_000)
    await page.goto("/")

    const routes = [
      { label: "Transactions", path: "/transactions", heading: "Transactions" },
      { label: "Insights", path: "/insights", heading: "Insights" },
      { label: "Forecast", path: "/forecast", heading: "Forecast" },
      { label: "Budgets", path: "/budgets", heading: "Budgets" },
      { label: "Digest", path: "/digest", heading: "Digest" },
      { label: "Assistant", path: "/assistant", heading: "Assistant" },
      { label: "Recurring", path: "/recurring", heading: "Recurring" },
      { label: "Templates", path: "/templates", heading: "Templates" },
      { label: "Rules", path: "/rules", heading: "Rules" },
      { label: "Categories", path: "/categories", heading: "Categories" },
      { label: "Tags", path: "/tags", heading: "Tags" },
      { label: "Reports", path: "/reports/builder", heading: "Reports" },
      { label: "What If", path: "/scenarios", heading: "What If" },
      { label: "Reconcile", path: "/reconciliation", heading: "Reconcile" },
    ]

    for (const route of routes) {
      await clickSidebarLink(page, route.label)
      await expect(page).toHaveURL(route.path)
      await expect(
        page.getByRole("heading", { name: route.heading, level: 1 })
      ).toBeVisible()
    }

    await chooseAppMenuItem(page, "Admin")
    await expect(page).toHaveURL(/\/admin\/elevate\?redirect=/)
    await expect(page.locator("main h1")).toContainText("Health")
    await expect(page.getByRole("heading", { name: "Enter your password" })).toBeVisible()
  })

  test("shows the 404 page for unknown routes and returns to the dashboard", async ({ page }) => {
    await page.goto("/unknown-route-12345?from=test")
    await expect(page.locator("main h1")).toHaveText("This page does not exist")
    await expect(page.locator("main")).toContainText("/unknown-route-12345?from=test")
    await page.getByRole("link", { name: "Go to dashboard" }).click()
    await expect(page).toHaveURL("/")
    await expect(page.locator("main h1")).toContainText("Dashboard")
  })

  test("keeps the page and every icon in place while sections swap with the labels", async ({ page }) => {
    await page.goto("/")
    const { request, csrfToken } = await loginAsIsolatedUser(page)
    await setModules(request, csrfToken, { portfolio_enabled: true })
    await createUncategorizedExpense(request, csrfToken, "Unsorted")
    const first = await createDepot(request, csrfToken, "First")
    const second = await createDepot(request, csrfToken, "Second")
    const year = new Date().getFullYear()
    for (const [account_id, net_cents] of [[first, 1_000], [second, 500]])
      await createBooking(request, csrfToken, { account_id, kind: "dividend", occurred_on: `${year}-01-01`, isin: "DE0005933931", gross_cents: net_cents, net_cents })
    await page.goto("/transactions?period=this_month")
    const sidebar = page.getByRole("complementary", { name: "Application navigation" })
    const primary = sidebar.getByRole("navigation", { name: "Primary" })
    await expect(primary.getByRole("link", { name: /^Uncategorized/ })).toBeVisible()
    const places = () =>
      page.evaluate(() => {
        const at = (element: Element) => {
          const { x, y } = element.getBoundingClientRect()
          return [x, y]
        }
        return [document.querySelector("main")!, ...document.querySelectorAll("aside nav[aria-label='Primary'] a > svg")].map(at)
      })
    const before = await places()

    await primary.getByRole("link", { name: "Portfolio", exact: true }).dblclick()
    await expect(page).toHaveURL(/\/portfolio\?period=this_month$/)
    await expect(page.getByRole("heading", { name: "Portfolio", level: 1 })).toBeVisible()
    expect(await places()).toEqual(before)
    const sections = sidebar.getByRole("navigation", { name: "Portfolio sections" })
    await sections.getByRole("link", { name: "First" }).click()
    await sections.getByRole("link", { name: "Dividends" }).click()
    await expect(page).toHaveURL(new RegExp(`/portfolio/dividends\\?period=this_month&depot=${first}$`))
    const payments = page.getByRole("list", { name: "Payments" }).getByRole("listitem")
    await expect(payments).toHaveCount(1)
    await sections.getByRole("link", { name: "Second" }).click()
    await expect(payments).toContainText(/\+5,00/)
    await sections.getByRole("link", { name: "All depots" }).click()
    await expect(payments).toHaveCount(2)
    await primary.getByRole("link", { name: "Budgets" }).hover()
    await expect(page.getByRole("tooltip")).toHaveText("Budgets")
    await primary.getByRole("link", { name: "Transactions", exact: true }).hover()
    await expect(page.getByRole("tooltip")).toHaveText("Transactions")
    const activity = (await sections.getByRole("link", { name: "Activity" }).boundingBox())!
    await page.mouse.click(activity.x + 20, activity.y + activity.height / 2)
    await expect(page).toHaveURL(/\/portfolio\/activity/)

    await primary.getByRole("link", { name: "Dashboard", exact: true }).click()
    await expect(sections).toHaveCount(0)
    for (let presses = 0; presses < 20 && !(await primary.getByRole("link", { name: "Portfolio", exact: true }).evaluate((link) => link === document.activeElement)); presses++)
      await page.keyboard.press("Tab")
    await page.keyboard.press("Enter")
    await expect(sections).toBeVisible()
    await page.mouse.move(700, 400)
    await expect(page.locator("[data-radix-popper-content-wrapper]")).toHaveCount(0)

    await chooseAppMenuItem(page, "Settings")
    await expect(page.getByRole("heading", { name: "Account", level: 1 })).toBeVisible()
    await expect(sections).toHaveCount(0)
    expect(await places()).toEqual(before)
    await primary.getByRole("link", { name: "Transactions", exact: true }).click()
    await expect(page.getByRole("heading", { name: "Transactions", level: 1 })).toBeVisible()
    await expect(sidebar.getByRole("navigation", { name: "Settings sections" })).toHaveCount(0)
    expect(await places()).toEqual(before)
    await request.dispose()
  })

  test("follows the module switches in navigation, routes and settings", async ({ page }) => {
    await page.goto("/")
    await loginAsIsolatedUser(page)
    await page.goto("/settings/modules")
    const expenses = page.getByRole("switch", { name: "Expenses" })
    const portfolio = page.getByRole("switch", { name: "Portfolio" })
    await portfolio.click()
    await expect(portfolio).toBeChecked()
    await expect(page.getByRole("status")).toContainText("Portfolio is on")
    await page.getByRole("status").getByRole("button", { name: "Open" }).click()
    await expect(page).toHaveURL(/\/portfolio$/)
    await page.goto("/settings/modules")
    await expenses.click()
    await expect(expenses).not.toBeChecked()
    await expect(portfolio).toBeDisabled()
    await expect(page.getByRole("link", { name: "Depots" })).toBeVisible()
    await expect(page.getByRole("link", { name: "Categorization" })).toHaveCount(0)

    await page.goto("/")
    await expect(page).toHaveURL(/\/portfolio$/)
    const sidebar = page.getByRole("complementary", { name: "Application navigation" })
    for (const name of ["Portfolio", "Activity", "Dividends"]) {
      await expect(sidebar.getByRole("link", { name, exact: true })).toBeVisible()
    }
    await expect(sidebar.getByRole("link", { name: "Dashboard", exact: true })).toHaveCount(0)
    await page.goto("/transactions")
    await expect(page).toHaveURL(/\/portfolio$/)
  })
})
