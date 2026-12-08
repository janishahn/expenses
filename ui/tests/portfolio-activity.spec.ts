import type { APIRequestContext, Page } from "@playwright/test"
import { expect, test } from "./fixtures"
import { createBooking, createDepot, holdingsFile, loginAsIsolatedUser, seedHoldingsFile, setModules } from "./helpers"

test.describe.configure({ mode: "parallel" })

// Real ISINs the offline market does not list, so their names stay the ISIN.
const ISIN = "DE0005933931"
const OTHER_ISIN = "IE00B4L5Y983"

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

const FILES_LABEL = "Consorsbank or ING statements, ZIP archives of them, or a CSV file"

// A one-page PDF that prints each line of text, as a broker's statement does.
function pdf(text: string): Buffer {
  const lines = text.split("\n").map((line) => line.replace(/[\\()]/g, (char) => `\\${char}`))
  const content = Buffer.from(`BT /F1 9 Tf 11 TL 40 800 Td\n${lines.map((line) => `(${line}) Tj T*\n`).join("")}ET`, "latin1")
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    `<< /Length ${content.length} >>\nstream\n${content.toString("latin1")}\nendstream`,
  ]
  let body = "%PDF-1.4\n"
  const offsets = objects.map((object, index) => {
    const offset = body.length
    body += `${index + 1} 0 obj\n${object}\nendobj\n`
    return offset
  })
  const xref = body.length
  body += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n${offsets.map((offset) => `${String(offset).padStart(10, "0")} 00000 n \n`).join("")}`
  body += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`
  return Buffer.from(body, "latin1")
}

// A synthetic Consorsbank holdings file (Depotübersicht): name, WKN, shares, and cost per row.
// Amounts group thousands with a narrow space and end in a no-break space and €.
function eur(text: string): RegExp {
  return new RegExp(text.replace("+", "\\+").replace("−", "\\u2212").replace(/ /g, "\\s"))
}

test.describe("Portfolio activity", () => {
  test("adds, edits and deletes a booking, keeps the input of a refused one, lists a holdings file, and adds the shares a sale is missing", async ({ page, backend }) => {
    const { request, csrfToken, depotId } = await signIn(page)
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
    // A sale needs a security, so its empty choice is blank and disabled; No security is offered for a fee or tax only.
    const noSecurity = dialog.getByLabel("Security").locator('option[value=""]')
    await expect(noSecurity).toHaveText("")
    await expect(noSecurity).toBeDisabled()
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
    await expect(importDialog.getByText("Drop Consorsbank or ING statements (PDF or ZIP) or a CSV file, or choose them")).toBeVisible()
    await expect(importDialog.getByRole("button", { name: "CSV template" })).toBeVisible()
    // Files without a depot number go to the depot the list is filtered to.
    await importDialog.getByLabel(FILES_LABEL).setInputFiles({ name: "fees.csv", mimeType: "text/csv", buffer: Buffer.from("date;kind;fee;net\n2026-11-03;fee;1;-1") })
    await expect(importDialog.getByLabel("Depot")).toHaveValue(String(other))
    await importDialog.getByRole("button", { name: "Cancel" }).click()
    // Reading stores nothing, so Cancel works while the files are read. A late preview that would
    // import at once (its depot certain) then neither reopens the dialog nor imports.
    let release = () => {}
    const held = new Promise<void>((resolve) => (release = resolve))
    await page.route("**/api/portfolio/imports/preview", async (route) => {
      await held
      const response = await route.fetch()
      const previewed = await response.json()
      await route.fulfill({ response, json: { ...previewed, depot: { ...previewed.depot, certain: true } } })
    })
    let committed = 0
    page.on("request", (sent) => {
      if (sent.url().endsWith("/api/portfolio/imports/commit")) committed += 1
    })
    const before = await stored(request)
    await page.getByRole("button", { name: "Import", exact: true }).click()
    await importDialog.getByLabel(FILES_LABEL).setInputFiles({ name: "fees.csv", mimeType: "text/csv", buffer: Buffer.from("date;kind;fee;net\n2026-11-03;fee;1;-1") })
    await expect(importDialog.getByText("Reading the files and looking up their securities…")).toBeVisible()
    await importDialog.getByRole("button", { name: "Cancel" }).click()
    await expect(importDialog).toHaveCount(0)
    const late = page.waitForResponse("**/api/portfolio/imports/preview")
    release()
    await late
    await page.unroute("**/api/portfolio/imports/preview")
    await expect(importDialog).toHaveCount(0)
    // Opened again, the import starts afresh.
    await page.getByRole("button", { name: "Import", exact: true }).click()
    await expect(importDialog.getByRole("button", { name: "CSV template" })).toBeVisible()
    await importDialog.getByRole("button", { name: "Cancel" }).click()
    expect(committed).toBe(0)
    expect(await stored(request)).toEqual(before)

    // The bank's holdings file starts the first depot, and a later sale of shares it never held
    // gets missing shares: both show among the bookings, and the overview counts what is missing.
    seedHoldingsFile(backend.dataDir, {
      accountId: depotId,
      takenOn: "2026-11-20",
      positions: [{ isin: ISIN, quantity_e8: 10e8, cost_cents: 100_000 }],
      sales: [{ isin: OTHER_ISIN, occurred_on: "2026-11-25", quantity_e8: 3e8, price_micros: 90_000_000, net_cents: 27_000 }],
    })
    await page.goto(`/portfolio?depot=${depotId}`)
    await expect(page.getByText("1 missing booking")).toBeVisible()
    await page.getByRole("button", { name: "Review" }).click()
    await expect(page).toHaveURL(new RegExp(`/portfolio/activity\\?depot=${depotId}$`))
    // Dismissed, the row stays hidden after a reload; Activity keeps listing the gap.
    await page.goBack()
    await page.getByRole("button", { name: "Dismiss" }).click()
    await expect(page.getByText("1 missing booking")).toHaveCount(0)
    await page.reload()
    await expect(page.getByRole("radiogroup", { name: "Range" })).toBeVisible()
    await expect(page.getByText("1 missing booking")).toHaveCount(0)
    await page.goto(`/portfolio/activity?depot=${depotId}`)
    const ledger = page.getByRole("list", { name: "Bookings" })
    await expect(ledger.getByRole("listitem", { name: "Holdings from the bank file, 20 Nov 2026" })).toContainText("1 security")
    await expect(ledger.getByRole("listitem", { name: ISIN })).toContainText(/Starting balance.*\+10 shares/)
    const gap = ledger.getByRole("listitem", { name: OTHER_ISIN }).filter({ hasText: "Shares missing before this sale" })
    await expect(gap).toContainText("+3 shares")
    const missing = page.getByRole("region", { name: "Missing bookings" })
    await expect(missing).toContainText(`${OTHER_ISIN}: Sold 3 more shares than booked on 25 Nov 2026`)
    // The purchase starts as the shares the sale took, in its depot and on its day; the user adds the cost.
    await missing.getByRole("button", { name: "Add the purchase" }).click()
    dialog = page.getByRole("dialog", { name: "Add booking" })
    await expect(dialog.getByLabel("Type")).toHaveValue("transfer_in")
    await expect(dialog.getByLabel("Depot")).toHaveValue(String(depotId))
    await expect(dialog.getByLabel("Date")).toHaveValue("2026-11-25")
    await expect(dialog.getByLabel("Shares", { exact: true })).toHaveValue("3")
    await dialog.getByLabel("Original cost").fill("240")
    await dialog.getByLabel("Originally bought").fill("2025-03-14")
    await dialog.getByRole("button", { name: "Add booking" }).click()
    await expect(dialog).toHaveCount(0)
    await expect(missing).toHaveCount(0)
    await expect(gap).toHaveCount(0)
    await page.goto(`/portfolio?depot=${depotId}`)
    await expect(page.getByRole("radiogroup", { name: "Range" })).toBeVisible()
    await expect(page.getByText("1 missing booking")).toHaveCount(0)
    await request.dispose()
  })

  test("imports a generic CSV after a preview, skips what is already booked, finds it imported on the second upload, and routes statements by their depot number", async ({ page }) => {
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
      return dialog
    }

    let dialog = await open()
    // Two CSV files are refused with the server's reason.
    await dialog.getByLabel(FILES_LABEL).setInputFiles([csv, { ...csv, name: "other.csv" }])
    await expect(dialog.getByRole("alert")).toHaveText("Upload one CSV file at a time.")

    await dialog.getByLabel(FILES_LABEL).setInputFiles(csv)
    await expect(dialog.getByLabel("Depot")).toHaveValue(String(depotId))
    await expect(dialog.getByText("2 – 20 Nov 2026")).toBeVisible()
    await expect(dialog).toContainText(/Already booked\s*1/)
    const preview = dialog.getByRole("list", { name: "New bookings" })
    await expect(preview).toContainText(/^New\s*1/)
    await expect(preview.getByRole("listitem")).toHaveCount(1)
    await expect(preview.getByRole("listitem")).toContainText(eur("+2,60 €"))
    const booked = dialog.getByRole("list", { name: "Already booked" })
    await expect(booked.getByRole("listitem")).toHaveCount(1)
    await expect(booked.getByRole("listitem")).toContainText(ISIN)
    await expect(booked.getByRole("listitem")).toContainText("Buy")
    await dialog.getByRole("button", { name: "Import 1 booking" }).click()
    // The dialog ends on what was imported, in which depot.
    await expect(dialog.getByText("Imported 1 booking, skipped 1 already booked")).toBeVisible()
    await expect(dialog).toContainText(/Depot\s*Consorsbank/)
    await dialog.getByRole("button", { name: "Done" }).click()
    await expect(dialog).toHaveCount(0)

    const rows = page.getByRole("list", { name: "Bookings" }).getByRole("listitem")
    await expect(rows).toHaveCount(2)
    await expect(rows.first().getByRole("img", { name: "Imported from a CSV file" })).toBeVisible()
    expect((await stored(request)).map((booking) => [booking.kind, booking.net_cents])).toEqual([
      ["dividend", 260],
      ["buy", -10_100],
    ])

    dialog = await open()
    await dialog.getByLabel(FILES_LABEL).setInputFiles(csv)
    await expect(dialog).toContainText(/Already imported\s*1\s*Already booked\s*1/)
    // Nothing in them is new, so the way on is other files.
    await expect(dialog.getByRole("list", { name: "New bookings" })).toHaveCount(0)
    await expect(dialog.getByRole("button", { name: "Choose other files" })).toBeVisible()
    await expect(dialog.getByRole("button", { name: "Other files", exact: true })).toHaveCount(0)
    await expect(dialog.getByRole("button", { name: /^Import / })).toHaveCount(0)
    await dialog.getByRole("button", { name: "Cancel" }).click()
    expect(await stored(request)).toHaveLength(2)

    // Statements go to the depot their number names; the only one without a number holds CSV imports,
    // so a new depot named after the bank is proposed. Documents without bookings are one count,
    // another depot's are left out, and unreadable files say why.
    dialog = await open()
    const statement = pdf(
      [
        "Consorsbank",
        "Depotnummer: 1123 456 789",
        "KAUF AM 23.11.2026 UM 10:15:00 XETRA NR. 555000111.001",
        "Bezeichnung WKN ISIN",
        `MUSTER AG 593393 ${ISIN}`,
        "Einheit Umsatz ST 4",
        "Preis pro Anteil 25,000000 EUR",
        "Kurswert 100,00 EUR",
        "Provision 4,95 EUR",
        "zulasten Konto-Nr. 1234567890 104,95 EUR",
      ].join("\n")
    )
    const junk = (name: string) => ({ name, mimeType: "application/pdf", buffer: Buffer.from("not a pdf") })
    await dialog
      .getByLabel(FILES_LABEL)
      .setInputFiles([
        { name: "buy.pdf", mimeType: "application/pdf", buffer: statement },
        junk("KONTOAUSZUG_VERRECHNUNGSKONTO_123456789_dat20261101_id0000000001.pdf"),
        junk("KAUF_987654321_ord555000999_001_wkn593393.pdf"),
        junk("notes.pdf"),
      ])
    await expect(dialog.getByLabel("Depot")).toHaveValue("new")
    await expect(dialog).toContainText(/Depot number\s*…6789/)
    await expect(dialog.getByText("Skipped 1 document without bookings, such as account statements")).toBeVisible()
    await expect(dialog.getByText("1 document belongs to another depot (…4321)")).toBeVisible()
    await expect(dialog.getByText("notes.pdf: Not a readable PDF")).toBeVisible()
    // Named after the bank, told apart from the depot already so named, until the user names it.
    await expect(dialog.getByLabel("Name")).toHaveValue("Consorsbank 6789")
    await dialog.getByLabel("Name").fill("Consorsbank")
    await dialog.getByRole("button", { name: "Import 1 booking" }).click()
    await expect(dialog.getByLabel("Name")).toHaveAccessibleDescription("A depot with this name already exists")
    await dialog.getByLabel("Name").fill("Second depot")
    await dialog.getByRole("button", { name: "Import 1 booking" }).click()
    await expect(dialog).toContainText(/Depot\s*Second depot \(new\)/)
    await dialog.getByRole("button", { name: "Done" }).click()
    await expect(dialog).toHaveCount(0)
    const depots = (await (await request.get("/api/portfolio/accounts")).json()) as { accounts: { id: number; name: string }[] }
    const second = depots.accounts.find((depot) => depot.name === "Second depot")
    expect(second).toBeDefined()
    expect((await stored(request)).filter((booking) => booking.net_cents === -10_495)).toHaveLength(1)

    // Without any depot, the import creates one named after the bank, with the holdings from the
    // bank's file: a WKN takes its ISIN from the statement, another from the user.
    const fresh = await loginAsIsolatedUser(page)
    await setModules(fresh.request, fresh.csrfToken, { portfolio_enabled: true })
    await page.goto("/portfolio/activity")
    await page.getByRole("button", { name: "Import statements" }).click()
    dialog = page.getByRole("dialog", { name: "Import bookings" })
    await dialog.getByLabel(FILES_LABEL).setInputFiles([
      { name: "buy.pdf", mimeType: "application/pdf", buffer: statement },
      {
        name: "Depotuebersicht.csv",
        mimeType: "text/csv",
        buffer: holdingsFile([
          ["MUSTER AG", "593393", "4,00", "104,95"],
          ["BANK AG", "514000", "2,00", "20,00"],
        ]),
      },
    ])
    await expect(dialog.getByLabel("Depot")).toHaveValue("new")
    await expect(dialog.getByLabel("Name")).toHaveValue("Consorsbank")
    const holdings = dialog.getByRole("list", { name: "Holdings" })
    await expect(holdings.getByRole("listitem").first()).toContainText(ISIN)
    await expect(dialog.getByRole("button", { name: "Import holdings and 1 booking" })).toBeDisabled()
    // The offline Consorsbank knows no WKN, so the user enters the ISIN.
    await expect(dialog.getByText("Consorsbank doesn't know 1 WKN. Enter its ISIN from a statement.")).toBeVisible()
    await dialog.getByLabel("ISIN of BANK AG").fill("DE0005140008")
    await dialog.getByRole("button", { name: "Import holdings and 1 booking" }).click()
    await expect(page.getByText("Imported holdings and 1 booking")).toBeVisible()
    const created = (await (await fresh.request.get("/api/portfolio/accounts")).json()) as { accounts: { id: number; name: string }[] }
    expect(created.accounts.map((depot) => depot.name)).toEqual(["Consorsbank"])
    const snapshots = (await (await fresh.request.get(`/api/portfolio/accounts/${created.accounts[0].id}/snapshots`)).json()) as {
      snapshots: { taken_on: string; positions: { instrument: { isin: string } }[] }[]
    }
    expect(snapshots.snapshots.map((snapshot) => [snapshot.taken_on, snapshot.positions.map((position) => position.instrument.isin).sort()])).toEqual([
      ["2026-11-24", ["DE0005140008", ISIN]],
    ])
    await fresh.request.dispose()
    await request.dispose()
  })

  test("opens the import from the overview's header and from files dropped anywhere on a portfolio page", async ({ page }) => {
    const { request, csrfToken, depotId } = await signIn(page)
    await createBooking(request, csrfToken, {
      account_id: depotId,
      kind: "buy",
      occurred_on: "2026-11-02",
      isin: ISIN,
      quantity_e8: 2e8,
      price_micros: 50_000_000,
      gross_cents: 10_000,
      net_cents: -10_000,
    })
    await page.goto(`/portfolio?depot=${depotId}`)
    await page.getByRole("button", { name: "Import", exact: true }).click()
    const dialog = page.getByRole("dialog", { name: "Import bookings" })
    await expect(dialog.getByLabel(FILES_LABEL)).toBeAttached()
    await dialog.getByRole("button", { name: "Cancel" }).click()
    await expect(dialog).toHaveCount(0)

    // Files dragged over the page show that it takes them; dropped, they open the import with their
    // preview, in the depot the page is filtered to.
    const transfer = await page.evaluateHandle(() => {
      const data = new DataTransfer()
      data.items.add(new File(["date;kind;fee;net\n2026-11-03;fee;1;-1"], "fees.csv", { type: "text/csv" }))
      return data
    })
    await page.dispatchEvent("main", "dragenter", { dataTransfer: transfer })
    await expect(page.getByText("Drop to import")).toBeVisible()
    await page.dispatchEvent("main", "drop", { dataTransfer: transfer })
    await expect(page.getByText("Drop to import")).toHaveCount(0)
    await expect(dialog.getByLabel("Depot")).toHaveValue(String(depotId))
    await expect(dialog.getByRole("button", { name: "Import 1 booking" })).toBeEnabled()
    await request.dispose()
  })

  test("imports files with nothing to decide at once and undoes the import", async ({ page }) => {
    await page.goto("/")
    const { request, csrfToken } = await loginAsIsolatedUser(page)
    await setModules(request, csrfToken, { portfolio_enabled: true })
    const statement = {
      name: "buy.pdf",
      mimeType: "application/pdf",
      buffer: pdf(
        [
          "Consorsbank",
          "Depotnummer: 1123 456 789",
          "KAUF AM 23.11.2026 UM 10:15:00 XETRA NR. 555000111.001",
          "Bezeichnung WKN ISIN",
          `MUSTER AG 593393 ${ISIN}`,
          "Einheit Umsatz ST 4",
          "Preis pro Anteil 25,000000 EUR",
          "Kurswert 100,00 EUR",
          "zulasten Konto-Nr. 1234567890 100,00 EUR",
        ].join("\n")
      ),
    }
    const depotNames = async () =>
      ((await (await request.get("/api/portfolio/accounts")).json()) as { accounts: { name: string }[] }).accounts.map((depot) => depot.name)

    // The statement names its depot, which no depot holds yet, and nothing else is open: it is
    // imported without a review, into a new depot named after the bank.
    await page.goto("/portfolio")
    await page.getByLabel(FILES_LABEL).setInputFiles(statement)
    const dialog = page.getByRole("dialog", { name: "Import bookings" })
    await expect(dialog.getByText("Imported 1 booking")).toBeVisible()
    await expect(dialog).toContainText(/Depot\s*Consorsbank \(new\)/)
    await expect(dialog.getByRole("button", { name: "Import 1 booking" })).toHaveCount(0)
    // Undo removes the booking and the depot the import created.
    await dialog.getByRole("button", { name: "Undo" }).click()
    await expect(dialog).toHaveCount(0)
    await expect(page.getByText("Import undone")).toBeVisible()
    expect(await depotNames()).toEqual([])
    expect(await stored(request)).toHaveLength(0)

    await page.getByLabel(FILES_LABEL).setInputFiles(statement)
    await expect(dialog.getByText("Imported 1 booking")).toBeVisible()
    await dialog.getByRole("button", { name: "Done" }).click()
    await expect(dialog).toHaveCount(0)
    expect(await depotNames()).toEqual(["Consorsbank"])
    // Dropped again, nothing is new, and the dialog says so without a review.
    await page.getByRole("button", { name: "Import", exact: true }).click()
    await dialog.getByLabel(FILES_LABEL).setInputFiles(statement)
    await expect(dialog.getByText("Everything in these files was imported before.")).toBeVisible()
    await expect(dialog.getByRole("button", { name: "Undo" })).toHaveCount(0)
    await dialog.getByRole("button", { name: "Done" }).click()
    expect(await stored(request)).toHaveLength(1)
    await request.dispose()
  })
})
