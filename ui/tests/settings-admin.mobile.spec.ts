import { expect, test, type Page } from "./fixtures"
import { getCsrfToken } from "./helpers"

async function expectNoHorizontalOverflow(page: Page) {
  const width = await page.evaluate(() => ({
    client: document.documentElement.clientWidth,
    scroll: document.documentElement.scrollWidth,
  }))
  expect(width.scroll).toBeLessThanOrEqual(width.client)
}

test.describe("Settings and administration (mobile)", () => {
  test.use({ locale: "de-DE" })

  test("previews and imports a CSV file in German and switches back to English", async ({ page }) => {
    await page.goto("/settings/appearance")
    const language = page.getByRole("radiogroup", { name: "Sprache" })
    await expect(page.locator("html")).toHaveAttribute("lang", "de")
    await expect(language.getByRole("radio", { name: "System" })).toBeChecked()
    await language.getByRole("radio", { name: "Deutsch" }).tap()
    await expect(language.getByRole("radio", { name: "Deutsch" })).toBeChecked()
    await page.reload()
    await expect(language.getByRole("radio", { name: "Deutsch" })).toBeChecked()
    await page.getByRole("link", { name: "Einstellungen", exact: true }).tap()
    await page.getByRole("link", { name: "Import und Export", exact: true }).tap()
    await expect(page).toHaveURL("/settings/data")

    const csrfToken = await getCsrfToken(page.request)
    const csvCategory = "Appearance"
    const createCategoryResponse = await page.request.post("/api/categories", {
      headers: { "X-CSRF-Token": csrfToken },
      data: { name: csvCategory, type: "expense", order: 0 },
    })
    expect(createCategoryResponse.ok()).toBeTruthy()

    const csvTitle = "Download transactions as CSV"
    await page.getByLabel("CSV-Datei").setInputFiles({
      name: "mobile-import.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(
        [
          "Date,Type,IsReimbursement,Amount,Category,Title",
          `${new Date().toISOString().slice(0, 10)},expense,0,12.50,${csvCategory},${csvTitle}`,
        ].join("\n")
      ),
    })
    const previewRow = page.getByRole("list", { name: "Vorschau" }).getByRole("listitem", { name: csvTitle })
    await expect(previewRow).toContainText("12,50 €")
    await expectNoHorizontalOverflow(page)

    await page.getByRole("button", { name: "1 Transaktion importieren" }).tap()
    await expect(page.getByRole("status").filter({ hasText: "1 Transaktion importiert." })).toBeVisible()
    const imported = await page.request.get(`/api/transactions?period=all&q=${encodeURIComponent(csvTitle)}`)
    expect(JSON.stringify(await imported.json())).toContain(csvTitle)

    await page.goto(`/transactions?q=${encodeURIComponent(csvTitle)}`)
    const ledger = page.getByRole("list", { name: "Transaktionen" })
    const row = ledger.getByRole("listitem", { name: csvTitle })
    await expect(row).toContainText("12,50 €")
    await row.tap()
    await expect(page.getByRole("complementary", { name: csvTitle })).toContainText(csvCategory)
    await expectNoHorizontalOverflow(page)

    await page.goto("/settings/appearance")
    await language.getByRole("radio", { name: "English" }).tap()
    await expect(page.locator("html")).toHaveAttribute("lang", "en")
    await expect(page.getByRole("radiogroup", { name: "Language" }).getByRole("radio", { name: "English" })).toBeChecked()
  })
})
