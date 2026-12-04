import type { APIRequestContext, Page } from "@playwright/test"
import { expect, test } from "./fixtures"
import { createBooking, createDepot, loginAsIsolatedUser, setModules } from "./helpers"

test.describe.configure({ mode: "parallel" })

// A real ISIN the offline market does not list, so its name stays the ISIN.
const ISIN = "DE0005933931"

type Stored = { id: number; kind: string; quantity_e8: number | null; price_micros: number | null; gross_cents: number; fee_cents: number; net_cents: number }

async function signIn(page: Page): Promise<{ request: APIRequestContext; csrfToken: string; depotId: number }> {
  await page.goto("/")
  const { request, csrfToken } = await loginAsIsolatedUser(page)
  await setModules(request, csrfToken, { portfolio_enabled: true })
  const depotId = await createDepot(request, csrfToken, "Consorsbank")
  return { request, csrfToken, depotId }
}

async function stored(request: APIRequestContext): Promise<Stored[]> {
  const response = await request.get("/api/portfolio/transactions")
  expect(response.ok()).toBeTruthy()
  return ((await response.json()) as { transactions: Stored[] }).transactions
}

// Amounts group thousands with a narrow space and end in a no-break space and €.
function eur(text: string): RegExp {
  return new RegExp(text.replace("+", "\\+").replace("−", "\\u2212").replace(/ /g, "\\s"))
}

test.describe("Portfolio activity", () => {
  test("adds, edits and deletes a booking and keeps the input of a refused one", async ({ page }) => {
    const { request, csrfToken } = await signIn(page)
    await page.goto("/portfolio/activity")
    const empty = page.getByText("No bookings yet").locator("..")
    await expect(empty.getByRole("button", { name: "Import statements" })).toBeVisible()

    await empty.getByRole("button", { name: "Add booking" }).click()
    let dialog = page.getByRole("dialog", { name: "Add booking" })
    await dialog.getByLabel("Date").fill("2026-11-02")
    // With nothing booked there is no security to choose: the ISIN field stands alone.
    await expect(dialog.getByLabel("Security")).toHaveCount(0)
    await dialog.getByLabel("ISIN").fill(ISIN)
    await dialog.getByLabel("Shares", { exact: true }).fill("1,5")
    await dialog.getByLabel("Price", { exact: true }).fill("100,125")
    // Gross follows shares × price, rounded to the cent, and Net follows gross, fee and tax,
    // until they are typed in.
    await expect(dialog.getByLabel("Gross")).toHaveValue("150,19")
    await dialog.getByLabel("Fee", { exact: true }).fill("1")
    await expect(dialog.getByLabel("Net")).toHaveValue("151,19")
    await dialog.getByRole("button", { name: "Add booking" }).click()
    await expect(dialog).toHaveCount(0)

    // A buy stores its net as money paid.
    expect(await stored(request)).toEqual([
      expect.objectContaining({
        kind: "buy",
        quantity_e8: 150_000_000,
        price_micros: 100_125_000,
        gross_cents: 15_019,
        fee_cents: 100,
        net_cents: -15_119,
      }),
    ])
    const list = page.getByRole("list", { name: "Bookings" })
    const row = list.getByRole("listitem", { name: ISIN })
    await expect(row).toContainText("Buy")
    // Months head the list with their net; the day sits in the row.
    await expect(list.getByText(/^November( 2026)?$/)).toBeVisible()
    await expect(row).toContainText("2 Nov")
    await expect(row).toContainText(eur("151,19 €"))
    await expect(list.getByText(eur("−151,19 €"))).toBeVisible()

    // Selling more than the depot holds is refused; the dialog keeps what was typed.
    await page.getByRole("button", { name: "Add booking" }).click()
    dialog = page.getByRole("dialog", { name: "Add booking" })
    await dialog.getByLabel("Type").selectOption("sell")
    await dialog.getByLabel("Date").fill("2026-11-03")
    // A sale needs a security; No security is offered for a fee or tax only.
    await expect(dialog.getByRole("option", { name: "No security" })).toBeDisabled()
    await dialog.getByLabel("Security").selectOption({ label: ISIN })
    await dialog.getByLabel("Shares", { exact: true }).fill("5")
    await dialog.getByLabel("Price", { exact: true }).fill("110")
    await expect(dialog.getByLabel("Net")).toHaveValue("550,00")
    // A typed net wins over the one that follows, also when typed key by key into the emptied field.
    await dialog.getByLabel("Net").fill("")
    await dialog.getByLabel("Net").pressSequentially("549")
    await dialog.getByLabel("Fee", { exact: true }).fill("2")
    await expect(dialog.getByLabel("Net")).toHaveValue("549")
    await dialog.getByRole("button", { name: "Add booking" }).click()
    await expect(dialog.getByRole("alert")).toContainText("exceeds the 1.5 held")
    await expect(dialog.getByLabel("Shares", { exact: true })).toHaveValue("5")
    await expect(dialog.getByLabel("Net")).toHaveValue("549")
    await dialog.getByRole("button", { name: "Cancel" }).click()
    await expect(dialog).toHaveCount(0)

    await row.click()
    dialog = page.getByRole("dialog", { name: "Edit booking" })
    await expect(dialog.getByLabel("Security")).toHaveValue(/\d+/)
    await expect(dialog.getByLabel("Price", { exact: true })).toHaveValue("100,125")
    await dialog.getByLabel("Net").fill("152")
    await dialog.getByRole("button", { name: "Save" }).click()
    await expect(dialog).toHaveCount(0)
    expect(await stored(request)).toEqual([expect.objectContaining({ price_micros: 100_125_000, net_cents: -15_200 })])
    await expect(row).toContainText(eur("152,00 €"))

    await row.click({ button: "right" })
    await page.getByRole("menuitem", { name: "Delete" }).click()
    await page.getByRole("dialog", { name: "Delete this booking?" }).getByRole("button", { name: "Delete" }).click()
    await expect(page.getByText("No bookings yet")).toBeVisible()
    expect(await stored(request)).toEqual([])

    // Activity filtered to a depot books and imports into it; a tax booking says which way its money
    // goes, and with nothing booked it may leave the ISIN empty.
    const other = await createDepot(request, csrfToken, "ING")
    await page.goto(`/portfolio/activity?depot=${other}`)
    await page.getByRole("button", { name: "Add booking" }).first().click()
    dialog = page.getByRole("dialog", { name: "Add booking" })
    await expect(dialog.getByLabel("Depot")).toHaveValue(String(other))
    await dialog.getByLabel("Type").selectOption("tax")
    // A tax booking moves exactly its tax, so it has no net field.
    await expect(dialog.getByLabel("Net")).toHaveCount(0)
    await dialog.getByLabel("Tax", { exact: true }).fill("25")
    await expect(dialog.getByText("Tax paid")).toContainText(eur("25,00 €"))
    await dialog.getByLabel("Tax", { exact: true }).fill("-25")
    await expect(dialog.getByText("Tax refund")).toContainText(eur("+25,00 €"))
    await dialog.getByRole("button", { name: "Add booking" }).click()
    await expect(dialog).toHaveCount(0)
    expect(await stored(request)).toEqual([expect.objectContaining({ kind: "tax", net_cents: 2_500 })])
    // A stored refund reopens as one and saves unchanged.
    await page.getByRole("list", { name: "Bookings" }).getByRole("listitem", { name: "ING" }).click()
    dialog = page.getByRole("dialog", { name: "Edit booking" })
    await expect(dialog.getByText("Tax refund")).toContainText(eur("+25,00 €"))
    await dialog.getByRole("button", { name: "Save" }).click()
    await expect(dialog).toHaveCount(0)
    expect(await stored(request)).toEqual([expect.objectContaining({ kind: "tax", net_cents: 2_500 })])
    // A dividend's gross follows net + tax until typed, never a blank zero.
    await page.getByRole("button", { name: "Add booking" }).click()
    dialog = page.getByRole("dialog", { name: "Add booking" })
    await dialog.getByLabel("Type").selectOption("dividend")
    await dialog.getByLabel("ISIN").fill(ISIN)
    await dialog.getByLabel("Net").fill("85")
    await dialog.getByLabel("Tax", { exact: true }).fill("15")
    await expect(dialog.getByLabel("Gross")).toHaveValue("100,00")
    // Cleared, it follows them again.
    await dialog.getByLabel("Gross").fill("")
    await expect(dialog.getByLabel("Gross")).toHaveValue("100,00")
    await dialog.getByRole("button", { name: "Add booking" }).click()
    await expect(dialog).toHaveCount(0)
    expect(await stored(request)).toContainEqual(expect.objectContaining({ kind: "dividend", gross_cents: 10_000, tax_cents: 1_500, net_cents: 8_500 }))
    await page.getByRole("button", { name: "Import", exact: true }).click()
    const importDialog = page.getByRole("dialog", { name: "Import bookings" })
    await expect(importDialog.getByLabel("Depot")).toHaveValue(String(other))
    await expect(importDialog.getByText("Drop up to 50 Consorsbank or ING statements (PDF) or one CSV file, or choose them")).toBeVisible()
    await expect(importDialog.getByRole("button", { name: "CSV template" })).toBeVisible()
    await request.dispose()
  })

  test("imports a generic CSV after a preview, skips what is already booked, and finds it imported on the second upload", async ({ page }) => {
    const { request, csrfToken, depotId } = await signIn(page)
    // Entered by hand before the broker's file arrives: the CSV's buy repeats it.
    await createBooking(request, csrfToken, {
      account_id: depotId,
      kind: "buy",
      occurred_on: "2026-11-02",
      isin: ISIN,
      quantity_e8: 2e8,
      price_micros: 50_000_000,
      gross_cents: 10_000,
      fee_cents: 100,
      net_cents: -10_100,
    })
    await page.goto("/portfolio/activity")
    const csv = {
      name: "depot.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(
        ["date;isin;kind;quantity;price;gross;fee;tax;net", `2026-11-02;${ISIN};buy;2;50;100;1;0;-101`, `2026-11-20;${ISIN};dividend;;;3,50;0;0,90;2,60`].join("\n")
      ),
    }

    const open = async () => {
      await page.getByRole("button", { name: "Import", exact: true }).click()
      const dialog = page.getByRole("dialog", { name: "Import bookings" })
      await expect(dialog.getByLabel("Depot")).toHaveValue(/\d+/)
      return dialog
    }

    let dialog = await open()
    // A CSV and PDFs together are refused with the server's reason.
    await dialog.getByLabel("Consorsbank or ING statements, or a CSV file").setInputFiles([csv, { name: "statement.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4") }])
    await expect(dialog.getByRole("alert")).toHaveText("Upload one CSV file, or PDF statements.")

    await dialog.getByLabel("Consorsbank or ING statements, or a CSV file").setInputFiles(csv)
    await expect(dialog.getByText("2 – 20 Nov 2026")).toBeVisible()
    await expect(dialog).toContainText(/New\s*1\s*Already booked\s*1/)
    const preview = dialog.getByRole("list", { name: "New bookings" })
    await expect(preview.getByRole("listitem")).toHaveCount(1)
    await expect(preview.getByRole("listitem")).toContainText(eur("+2,60 €"))
    const booked = dialog.getByRole("list", { name: "Already booked" })
    await expect(booked.getByRole("listitem")).toHaveCount(1)
    await expect(booked.getByRole("listitem")).toContainText(ISIN)
    await expect(booked.getByRole("listitem")).toContainText("Buy")
    await dialog.getByRole("button", { name: "Import 1 booking" }).click()
    await expect(dialog).toHaveCount(0)
    await expect(page.getByText("Imported 1 booking, skipped 1 already booked")).toBeVisible()

    const rows = page.getByRole("list", { name: "Bookings" }).getByRole("listitem")
    await expect(rows).toHaveCount(2)
    await expect(rows.first().getByRole("img", { name: "Imported from a CSV file" })).toBeVisible()
    expect((await stored(request)).map((booking) => [booking.kind, booking.net_cents])).toEqual([
      ["dividend", 260],
      ["buy", -10_100],
    ])

    dialog = await open()
    await dialog.getByLabel("Consorsbank or ING statements, or a CSV file").setInputFiles(csv)
    await expect(dialog).toContainText(/New\s*0\s*Already imported\s*1\s*Already booked\s*1/)
    await expect(dialog.getByRole("button", { name: "Import 0 bookings" })).toBeDisabled()
    await dialog.getByRole("button", { name: "Cancel" }).click()
    expect(await stored(request)).toHaveLength(2)
    await request.dispose()
  })
})
