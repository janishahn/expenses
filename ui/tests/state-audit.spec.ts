import { expect, test } from "./fixtures"
import {
  createTransaction,
  ensureCategory,
  getCsrfToken,
} from "./helpers"
import { expectSavingEntry, useAuditTheme } from "./state-audit.helpers"

test.describe("State audit", () => {
  test("a failed add keeps the entered values, shows the API detail, and saves on retry", async ({
    page,
  }) => {
    await useAuditTheme(page, "light")
    await page.goto("/transactions")
    await page.getByRole("button", { name: "Add transaction", exact: true }).click()
    const dialog = page.getByRole("dialog", { name: "Add transaction" })
    const submit = dialog.getByRole("button", { name: "Add transaction" })
    const title = `Audit pending transaction ${Date.now()}`

    let failNext = true
    await page.route("**/api/transactions", async (route) => {
      if (route.request().method() !== "POST") return route.continue()
      await expectSavingEntry(dialog)
      if (!failNext) return route.continue()
      failNext = false
      await route.fulfill({
        status: 422,
        contentType: "application/json",
        body: JSON.stringify({
          detail: [
            {
              loc: ["body", "amount_cents"],
              msg: "Audit amount must be positive.",
              type: "greater_than",
            },
          ],
        }),
      })
    })

    await dialog.getByLabel("Amount").fill("56.78")
    await dialog.getByLabel("Title").fill(title)
    await submit.click()
    await expect(dialog.getByText("Audit amount must be positive.")).toBeVisible()
    await expect(submit).toBeEnabled()
    await expect(dialog.getByLabel("Amount")).toHaveValue("56.78")
    await expect(dialog.getByLabel("Title")).toHaveValue(title)
    await expect(dialog.getByLabel("Title")).toBeEditable()

    await submit.click()
    await expect(dialog).toBeHidden()
    await expect(page.getByRole("status")).toContainText("Transaction added")
  })

  test("a failed list load shows an error and Retry recovers the rows", async ({
    page,
    request,
  }) => {
    await useAuditTheme(page, "light")
    const token = await getCsrfToken(request)
    const categoryId = await ensureCategory(request, token, "expense", "Audit state")
    const title = `Audit recovery ${Date.now()}`
    await createTransaction(request, token, {
      date: "2026-04-18",
      occurred_at: "2026-04-18T13:10:00",
      type: "expense",
      amount_cents: 3_456,
      category_id: categoryId,
      title,
      tags: [],
    })

    let recover = false
    await page.route(/\/api\/transactions(?:\?|$)/, (route) => {
      if (recover) return route.continue()
      return route.fulfill({
        status: 500,
        contentType: "application/json",
        body: '{"detail":"Audit list unavailable"}',
      })
    })
    await page.goto(`/transactions?period=all&q=${encodeURIComponent(title)}`)
    await expect(page.getByRole("heading", { name: "Transactions", level: 1 })).toBeVisible()
    await expect(page.getByRole("alert")).toHaveText("Unable to load transactions.")
    const retry = page.getByRole("button", { name: "Retry" })
    await expect(retry).toBeVisible()

    recover = true
    await retry.click()
    await expect(page.getByRole("listitem", { name: title })).toBeVisible()
    await expect(page.getByRole("alert")).toHaveCount(0)
  })

  test("a page that cannot reach the server keeps retrying and loads by itself", async ({
    page,
  }) => {
    await useAuditTheme(page, "light")
    await page.goto("/")
    await expect(page.getByRole("heading", { name: "Dashboard", level: 1 })).toBeVisible()

    let serverDown = true
    await page.route("**/api/**", (route) =>
      serverDown ? route.abort("connectionrefused") : route.continue(),
    )
    await page
      .getByRole("complementary", { name: "Application navigation" })
      .getByRole("link", { name: "Budgets", exact: true })
      .click()
    await expect(page.getByRole("heading", { name: "Budgets", level: 1 })).toBeVisible()
    await expect(page.getByRole("alert")).toContainText("Can't reach the server")
    await expect(page.getByRole("button", { name: "Retry now" })).toBeVisible()

    serverDown = false
    await expect(page.getByRole("button", { name: "Add budget" }).first()).toBeVisible({
      timeout: 10_000,
    })
    await expect(page.getByRole("alert")).toHaveCount(0)
  })

  test("transaction detail distinguishes server failure from a missing record", async ({
    page,
  }) => {
    await useAuditTheme(page, "light")
    await page.route("**/api/transactions/999999998", (route) =>
      route.fulfill({
        status: 500,
        contentType: "application/json",
        body: '{"detail":"Audit transaction unavailable"}',
      }),
    )
    await page.goto("/transactions/999999998")
    await expect(
      page.getByRole("alert").filter({ hasText: "Unable to load transaction." }),
    ).toBeVisible()
    await expect(page.getByRole("button", { name: "Retry" })).toBeVisible()
    await expect(page.getByRole("link", { name: "Back to transactions" })).toHaveCount(0)

    await page.goto("/transactions/999999999")
    await expect(page.getByRole("alert").filter({ hasText: "Transaction not found." })).toBeVisible()
    await page.getByRole("link", { name: "Back to transactions" }).click()
    await expect(page).toHaveURL(/\/transactions$/)
  })
})
