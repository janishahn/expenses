import { expect, test, type Page } from "./fixtures"
import {
  assistantTurns,
  chatIdFrom,
  composer,
  editAndUndoJourney,
  quoteJourney,
  sendQuestion,
  stopJourney,
  thread,
  unique,
  userTurns,
} from "./assistant-journeys"

const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==", "base64")

const ANSWER = "You spent **1 234,56 €** in May.\n\n- Groceries: 800,00 €\n- Rent: 434,56 €\n\nThat is less than in April. See [Budgets](page:budgets) or [this offer](https://example.invalid/offer).\n\n![Chart](https://example.invalid/chart.png)"

const ledgerFooter = (page: Page) => page.getByText(/^(\d+–\d+ of \d+|\d+ transactions?)$/)
const ledgerCount = (total: number) => new RegExp(`(^| of )${total}( transactions?)?$`)

async function ledgerTotal(page: Page): Promise<number> {
  await page.goto("/transactions")
  await expect(ledgerFooter(page).or(page.getByText("No transactions yet"))).toBeVisible()
  return (await ledgerFooter(page).count()) ? Number(/(\d+)( transactions?)?$/.exec(await ledgerFooter(page).innerText())![1]) : 0
}

test.describe("Assistant", () => {
  test("streams a turn with its activity, keeps the chat, and reopens it", async ({ page }) => {
    const question = unique("How much did I spend in May?")
    await page.goto("/assistant")
    await expect(page.getByRole("heading", { name: "Assistant", level: 1 })).toBeVisible()
    await expect(composer(page)).toHaveAttribute("placeholder", "Ask anything")
    await sendQuestion(page, question)

    const assistant = assistantTurns(page).last()
    await expect(userTurns(page).last()).toContainText(question)
    await expect(assistant).toContainText("You spent 1 234,56 € in May.")
    await expect(assistant.locator("strong")).toHaveText("1 234,56 €")
    await expect(assistant.getByRole("link", { name: "Budgets" })).toHaveAttribute("href", "/budgets")
    await expect(assistant.getByText("this offer")).toBeVisible()
    await expect(assistant.getByRole("link", { name: "this offer" })).toHaveCount(0)
    await expect(page.getByRole("button", { name: "Send" })).toBeVisible()
    await expect(page).toHaveURL(/\?chat=[0-9a-f]{32}$/)

    const activity = assistant.getByRole("button", { name: "Spending by category, May 2026" })
    await expect(activity).toHaveAttribute("aria-expanded", "false")
    await activity.click()
    await expect(activity).toHaveAttribute("aria-expanded", "true")
    await expect(assistant.getByText("I'll check May's spending.")).toBeVisible()
    await expect(assistant.getByRole("img", { name: "Done" })).toHaveCount(2)
    const reasoning = assistant.getByRole("button", { name: /^Thought for \d+s$/ })
    await reasoning.click()
    await expect(assistant.getByText("Checking May by category")).toBeVisible()
    await expect(assistant.getByText("the statement page")).toBeVisible()
    await expect(assistant.getByRole("link", { name: "the statement page" })).toHaveCount(0)

    await page.context().grantPermissions(["clipboard-read", "clipboard-write"])
    await assistant.getByRole("button", { name: "Copy response" }).click()
    await expect(assistant.getByRole("button", { name: "Copied" })).toBeVisible()
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(ANSWER)

    await page.reload()
    await expect(userTurns(page)).toHaveCount(1)
    await expect(assistantTurns(page).last()).toContainText("You spent 1 234,56 € in May.")
    await expect(assistantTurns(page).last().getByRole("button", { name: "Spending by category, May 2026" })).toBeVisible()

    await page.getByRole("button", { name: "New chat" }).click()
    await expect(userTurns(page)).toHaveCount(0)
    await expect(page).toHaveURL(/\/assistant$/)
    const recent = page.getByRole("region", { name: "Recent chats" })
    await expect(recent.getByRole("button").filter({ hasText: `Title for ${question}` })).toContainText("Today")
    await recent.getByRole("button").filter({ hasText: `Title for ${question}` }).click()
    await expect(assistantTurns(page).last()).toContainText("You spent 1 234,56 € in May.")

    const chatId = chatIdFrom(page)
    await page.getByRole("button", { name: "New chat" }).click()
    await page.getByRole("button", { name: "Recent chats" }).click()
    await page.getByRole("menuitem").filter({ hasText: `Title for ${question}` }).click()
    await expect(userTurns(page).last()).toContainText(question)
    expect(chatIdFrom(page)).toBe(chatId)

    await page.getByRole("button", { name: "New chat" }).click()
    const chooser = page.waitForEvent("filechooser")
    await page.getByRole("button", { name: "Attach images" }).click()
    await (await chooser).setFiles({ name: "receipt.png", mimeType: "image/png", buffer: PNG })
    await expect(page.getByRole("img", { name: "Attachment 1" })).toBeVisible()
    await sendQuestion(page, unique("What is in this picture?"))
    await expect(assistantTurns(page).last()).toContainText("I see 1 image.")
    await page.reload()
    const sent = userTurns(page).last().getByRole("img", { name: "Attachment 1" })
    await expect(sent).toBeVisible()
    await expect.poll(() => sent.evaluate((image: HTMLImageElement) => image.naturalWidth)).toBeGreaterThan(0)
  })

  test("applies an approved change, refreshes the ledger, links the new transaction, and dismisses a long card after listing every row", async ({ page }) => {
    const totalBefore = await ledgerTotal(page)
    await page.getByRole("link", { name: "Assistant", exact: true }).click()
    await sendQuestion(page, unique("Add lunch for 12,50"))

    const assistant = assistantTurns(page).last()
    const card = assistant.getByRole("region", { name: "Add 1 transaction" })
    await expect(card).toContainText("Lunch")
    await expect(card).toContainText("Uncategorized")
    await expect(card).toContainText("12,50 €")
    await expect(composer(page)).toBeEnabled()

    await card.getByRole("button", { name: "Add" }).click()
    await expect(card).toContainText("Added")
    await expect(card.getByRole("button")).toHaveCount(0)
    await expect(assistant).toContainText("Added Lunch.")
    await expect(assistant.getByRole("button", { name: "Retry" })).toHaveCount(0)

    await page.getByRole("link", { name: "Transactions", exact: true }).click()
    await expect(ledgerFooter(page)).toHaveText(ledgerCount(totalBefore + 1))
    await page.goBack()
    await expect(assistant).toContainText("Added Lunch.")

    await assistant.getByRole("link", { name: "Lunch" }).click()
    const peek = page.getByRole("complementary", { name: "Lunch" })
    await expect(peek).toContainText("12,50")
    await expect(composer(page)).toBeVisible()
    await peek.getByRole("button", { name: "Open full view" }).click()
    await expect(page.locator("main h1")).toHaveText("Lunch")
    await page.getByRole("navigation", { name: "Breadcrumb" }).getByRole("link", { name: "Assistant" }).click()
    await expect(assistantTurns(page).last()).toContainText("Added Lunch.")
    await expect(page.getByRole("complementary", { name: "Lunch" })).toHaveCount(0)

    await page.reload()
    await expect(assistantTurns(page).last().getByRole("region", { name: "Add 1 transaction" })).toContainText("Added")

    await sendQuestion(page, "Add ten lunches again")
    const second = assistantTurns(page).last().getByRole("region", { name: "Add 10 transactions" })
    await expect(second.getByText("Lunch", { exact: true })).toHaveCount(8)
    await second.getByRole("button", { name: "Show 2 more" }).click()
    await expect(second.getByText("Lunch", { exact: true })).toHaveCount(10)
    await second.getByRole("button", { name: "Dismiss" }).click()
    await expect(second).toContainText("Dismissed")
    await expect(assistantTurns(page).last()).toContainText("Okay, nothing changed.")
    await page.getByRole("link", { name: "Transactions", exact: true }).click()
    await expect(ledgerFooter(page)).toHaveText(ledgerCount(totalBefore + 1))
  })

  test("tags transactions from a card and undoes it", async ({ page }) => {
    await editAndUndoJourney(page)
  })

  test("keeps the reader's place when the window is maximized and restored", async ({ page }) => {
    const small = { width: 1150, height: 650 }
    await page.setViewportSize(small)
    await page.goto("/assistant")
    for (const count of [1, 2, 3]) {
      await sendQuestion(page, Array.from({ length: 12 }, (_, index) => `line ${index + 1}`).join("\n"))
      await expect(userTurns(page)).toHaveCount(count)
      await expect(page.getByRole("button", { name: "Send" })).toBeVisible()
    }
    await page.reload()
    await expect(assistantTurns(page)).toHaveCount(3)
    const scrollTop = () => thread(page).evaluate((element) => element.scrollTop)
    await thread(page).evaluate((element) => {
      element.scrollTop -= 200
    })
    await expect(page.getByRole("button", { name: "Scroll to latest message" })).toBeVisible()
    const reading = await scrollTop()

    for (const size of [{ width: 1920, height: 1040 }, small]) {
      await page.setViewportSize(size)
      await expect.poll(() => page.evaluate(() => window.innerHeight)).toBe(size.height)
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
    }
    expect(await scrollTop()).toBe(reading)
  })

  test("quotes passages of an answer and keeps the text under each quote", async ({ page }) => {
    await quoteJourney(page)
  })

  test("stops an answer mid-stream and follows a running answer after a reload", async ({ page }) => {
    await stopJourney(page)
  })
})
