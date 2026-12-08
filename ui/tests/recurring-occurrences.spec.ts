import { request as playwrightRequest } from "@playwright/test"
import { ADMIN_USER } from "./auth-helpers"
import { expect, test } from "./fixtures"
import { createCategory, getCsrfToken } from "./helpers"

test.describe.configure({ mode: "parallel" })

const daysAgo = (days: number) =>
  new Date(Date.now() - days * 86_400_000).toISOString().slice(0, 10)

// Auto-post rules are posted by the scheduler; an elevated admin session runs the same catch-up now.
async function runCatchUp(baseURL: string): Promise<void> {
  const admin = await playwrightRequest.newContext({
    baseURL,
    storageState: { cookies: [], origins: [] },
  })
  try {
    expect((await admin.post("/api/auth/login", { data: ADMIN_USER })).ok()).toBeTruthy()
    const headers = { "X-CSRF-Token": await getCsrfToken(admin) }
    const elevated = await admin.post("/api/auth/admin-elevation", {
      headers,
      data: { password: ADMIN_USER.password },
    })
    expect(elevated.ok()).toBeTruthy()
    expect((await admin.post("/api/admin/recurring-catch-up", { headers })).ok()).toBeTruthy()
  } finally {
    await admin.dispose()
  }
}

async function seedWeeklyRule(
  request: Parameters<typeof getCsrfToken>[0],
  autoPost: boolean,
) {
  const token = await getCsrfToken(request)
  const stamp = `${Date.now()}-${Math.floor(Math.random() * 100000)}`
  const categoryId = await createCategory(request, token, "expense", `E2E History ${stamp}`)
  const name = `E2E History ${stamp}`
  const response = await request.post("/api/recurring", {
    headers: { "X-CSRF-Token": token },
    data: {
      name,
      type: "expense",
      currency_code: "EUR",
      amount_cents: 12345,
      category_id: categoryId,
      anchor_date: daysAgo(36),
      interval_unit: "week",
      interval_count: 1,
      next_occurrence: daysAgo(36),
      end_date: null,
      auto_post: autoPost,
      skip_weekends: false,
      month_day_policy: "snap_to_end",
    },
  })
  expect(response.ok()).toBeTruthy()
  return { id: ((await response.json()) as { id: number }).id, name }
}

test.describe("Recurring full view", () => {
  test("shows the peek's content at page width, edits the rule, and lists every posted transaction", async ({
    page,
    request,
    baseURL,
  }) => {
    const { id, name } = await seedWeeklyRule(request, true)
    await runCatchUp(baseURL!)

    await page.goto(`/recurring?peek=${id}`)
    const peek = page.getByRole("complementary", { name })
    await expect(peek.getByRole("list", { name: "Posted" }).getByRole("listitem")).toHaveCount(3)
    await peek.getByRole("button", { name: "Open full view" }).click()
    await expect(page).toHaveURL(new RegExp(`/recurring/${id}/occurrences$`))

    await expect(page.getByRole("heading", { level: 1, name })).toBeVisible()
    const main = page.getByRole("main")
    await expect(main.getByRole("button", { name: "Edit Amount" })).toContainText(/123,45\s*€/)
    await expect(main.getByRole("button", { name: "Edit Amount" })).toContainText("every week")
    await expect(main.getByRole("button", { name: /^Repeats / })).toContainText("Every week")
    await expect(main.getByRole("switch", { name: "Post automatically" })).toBeChecked()
    await expect(main.locator("section").filter({ hasText: "Cost" })).toContainText("Per year")
    await expect(main.locator("section").filter({ hasText: "Upcoming" })).toContainText(/Next on \d{1,2} \w{3}/)

    const posted = page.getByRole("list", { name: "Posted" })
    await expect(posted.getByRole("listitem")).toHaveCount(6)
    await expect(posted.getByRole("listitem").first()).toContainText(/123,45\s*€/)

    await main.getByRole("button", { name: "Edit Amount" }).click()
    await main.getByRole("textbox", { name: "Amount" }).fill("130,00")
    await main.getByRole("textbox", { name: "Amount" }).press("Enter")
    await expect(main.getByRole("button", { name: "Edit Amount" })).toContainText(/130,00\s*€/)
    await expect
      .poll(async () => {
        const rules = ((await (await request.get("/api/recurring")).json()) as { rules: Array<{ id: number; amount_cents: number }> }).rules
        return rules.find((rule) => rule.id === id)?.amount_cents
      })
      .toBe(13000)

    await posted.getByRole("listitem").first().click()
    await expect(page).toHaveURL(/\/transactions\/\d+/)
  })
})
