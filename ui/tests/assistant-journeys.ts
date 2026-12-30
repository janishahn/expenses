import { expect, type Page } from "@playwright/test"
import { createTransaction, ensureCategory, getCsrfToken } from "./helpers"

export const thread = (page: Page) => page.getByRole("log", { name: "Conversation" })
export const assistantTurns = (page: Page) => page.getByRole("article", { name: "Assistant" })
export const userTurns = (page: Page) => page.getByRole("article", { name: "You" })
export const composer = (page: Page) => page.getByRole("textbox", { name: "Message the Assistant" })

const newToken = () => Math.random().toString(36).slice(2, 8)
export const unique = (text: string) => `${text} ${newToken()}`

export async function sendQuestion(page: Page, text: string) {
  const input = composer(page)
  await input.click()
  await input.fill(text)
  await page.getByRole("button", { name: "Send" }).click()
}

export const chatIdFrom = (page: Page) => new URL(page.url()).searchParams.get("chat")

async function transaction(page: Page, id: number) {
  return (await (await page.request.get(`/api/transactions/${id}`)).json()) as { tags: string[]; reimbursed_total_cents: number }
}

export async function stopJourney(page: Page) {
  await page.goto("/assistant")
  await sendQuestion(page, unique("Give me a slow answer"))

  const assistant = assistantTurns(page).last()
  await expect(assistant.locator("p")).toContainText("Word30")
  await expect(assistant).not.toContainText("Word399")
  await page.getByRole("button", { name: "Stop" }).click()

  await expect(page.getByRole("button", { name: "Send" })).toBeVisible()
  await expect(assistant).toContainText("Stopped")
  await expect(assistant.getByRole("button", { name: "Retry" })).toBeVisible()

  const chatId = chatIdFrom(page)
  await expect
    .poll(async () => {
      const response = await page.request.get(`/api/assistant/chats/${chatId}`)
      return response.ok() ? ((await response.json()) as { turns: { status: string }[] }).turns[0]?.status : null
    })
    .toBe("stopped")
  await page.reload()
  await expect(assistantTurns(page).last()).toContainText("Word30")
  await expect(assistantTurns(page).last()).toContainText("Stopped")

  await page.getByRole("button", { name: "New chat" }).click()
  await sendQuestion(page, unique("Give me a slow answer"))
  await expect(assistantTurns(page).last().locator("p")).toContainText("Word30")
  await expect(page).toHaveURL(/[?&]chat=[0-9a-f]+/)
  await page.reload()
  await expect(assistantTurns(page).last()).toContainText("Word30")
  await expect(assistantTurns(page).last().locator("p")).toContainText("Word90")
  await page.getByRole("button", { name: "Stop" }).click()
  await expect(assistantTurns(page).last()).toContainText("Stopped")
  await expect(assistantTurns(page).last()).not.toContainText("Word399")
}

async function selectInAnswer(page: Page, text: string) {
  await assistantTurns(page).last().evaluate((answer, passage) => {
    const walker = document.createTreeWalker(answer.querySelector("[data-quotable]")!, NodeFilter.SHOW_TEXT)
    const nodes: Text[] = []
    while (walker.nextNode()) nodes.push(walker.currentNode as Text)
    const from = nodes.map((node) => node.data).join("").indexOf(passage)
    if (from < 0) throw new Error(`"${passage}" is not in the answer`)
    const at = (offset: number, last: boolean): [Text, number] => {
      let passed = 0
      for (const node of nodes) {
        if (last ? offset <= passed + node.length : offset < passed + node.length) return [node, offset - passed]
        passed += node.length
      }
      throw new Error("Offset is past the answer")
    }
    document.getSelection()!.setBaseAndExtent(...at(from, false), ...at(from + passage.length, true))
  }, text)
}

export async function quoteJourney(page: Page) {
  const reply = page.getByRole("button", { name: "Reply", exact: true })
  const quote = async (text: string) => {
    await selectInAnswer(page, text)
    await reply.click({ timeout: 5000 })
    await expect(composer(page)).toBeFocused()
    await expect(composer(page)).toHaveValue("")
  }
  await page.goto("/assistant")
  await sendQuestion(page, unique("How much did I spend in May?"))
  await expect(page.getByRole("button", { name: "Send" })).toBeVisible()
  await expect(assistantTurns(page).last().getByText("Rent: 434,56 €")).toBeVisible()

  await composer(page).fill("Two things")
  await quote("Rent: 434,56 €")
  await page.keyboard.type("Did this change?")
  await quote("less than in April")
  await page.keyboard.type("By how much?")
  await expect(page.getByRole("textbox", { name: "Start of the message" })).toHaveValue("Two things")
  const first = page.getByRole("textbox", { name: "Reply to quote 1" })
  await expect(first).toHaveValue("Did this change?")

  await quote("Groceries")
  await page.keyboard.press("Backspace")
  await expect(composer(page)).toHaveValue("By how much?")
  await expect(composer(page)).toBeFocused()
  await page.getByRole("button", { name: "Remove quote 1" }).click()
  const start = page.getByRole("textbox", { name: "Start of the message" })
  await expect(start).toHaveValue("Two things\nDid this change?")
  await expect(start).toBeFocused()
  await start.fill("")
  await composer(page).focus()
  await expect(start).toHaveCount(0)

  await quote("Groceries: 800,00 €")
  await page.keyboard.type("Which shops?")
  await page.getByRole("button", { name: "Send" }).click()
  const sent = userTurns(page).last()
  for (const load of [false, true]) {
    if (load) await page.reload()
    await expect(sent.locator("blockquote")).toHaveText(["less than in April", "Groceries: 800,00 €"])
    await expect(sent).toContainText("By how much?")
    await expect(sent).toContainText("Which shops?")
    await expect(composer(page)).toHaveValue("")
  }
  await expect
    .poll(async () => {
      const chat = (await (await page.request.get(`/api/assistant/chats/${chatIdFrom(page)}`)).json()) as { turns: { user_text: string }[] }
      return chat.turns[1]?.user_text.replaceAll("\r\n", "\n")
    })
    .toBe("> less than in April\n\nBy how much?\n\n> Groceries: 800,00 €\n\nWhich shops?")
  await expect(sent.locator("blockquote").first()).toHaveJSProperty("textContent", "less than in April")

  await page.evaluate(() => localStorage.setItem("ew.privacy", "on"))
  await page.reload()
  await expect(assistantTurns(page).last()).toContainText("less than in April")
  await selectInAnswer(page, "less than in April")
  await expect(reply).toBeVisible()
  await assistantTurns(page).last().evaluate((answer) => document.getSelection()!.selectAllChildren(answer.querySelector("[data-quotable] li")!))
  await expect(reply).toHaveCount(0)
}

export async function editAndUndoJourney(page: Page) {
  const token = newToken()
  const csrfToken = await getCsrfToken(page.request)
  const categoryId = await ensureCategory(page.request, csrfToken, "expense", "Assistant")
  const ids = await Promise.all(
    ["2021-03-02", "2021-03-09"].map((date) =>
      createTransaction(page.request, csrfToken, {
        date,
        occurred_at: `${date}T09:00:00`,
        type: "expense",
        amount_cents: 350,
        category_id: categoryId,
        title: `Coffee ${token}`,
        tags: [],
      })
    )
  )
  const tags = async () => Promise.all(ids.map(async (id) => (await transaction(page, id)).tags))

  await page.goto("/assistant")
  await sendQuestion(page, `Tag the coffees as work ${token}`)
  const card = assistantTurns(page).last().getByRole("region", { name: "Update 2 transactions" })
  await expect(card).toContainText("Add tag work")
  await expect(card.getByText(`Coffee ${token}`, { exact: true })).toHaveCount(2)
  await card.getByRole("button", { name: "Update" }).click()
  await expect(card).toContainText("Updated")
  await expect(assistantTurns(page).last()).toContainText("Done: Updated 2 transactions.")
  await expect.poll(tags).toEqual([["work"], ["work"]])

  await sendQuestion(page, "Undo that")
  const undo = assistantTurns(page).last().getByRole("region", { name: "Undo: Updated 2 transactions" })
  await expect(undo.getByText(`Coffee ${token}`, { exact: true })).toHaveCount(2)
  await expect(undo).toContainText("Remove tag work")
  await undo.getByRole("button", { name: "Undo" }).click()
  await expect(undo).toContainText("Undone")
  await expect.poll(tags).toEqual([[], []])
  await page.reload()
  await expect(assistantTurns(page).last().getByRole("region", { name: "Undo: Updated 2 transactions" })).toContainText("Undone")
}
