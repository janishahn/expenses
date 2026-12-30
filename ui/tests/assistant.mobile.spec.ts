import { expect, test } from "./fixtures"
import { assistantTurns, composer, quoteJourney, sendQuestion, thread, unique, userTurns } from "./assistant-journeys"

test.describe("Assistant (mobile)", () => {
  test("docks the composer above the tab bar and hides the tab bar while typing", async ({ page }) => {
    await page.goto("/assistant")
    await expect(page.locator("main h1")).toHaveText("Assistant")
    await expect(composer(page)).toBeVisible()
    await expect(page.getByRole("button", { name: "Add transaction" })).toHaveCount(0)

    const tabs = page.getByRole("navigation", { name: "Tabs" })
    const composerBounds = await page.locator("form").filter({ has: composer(page) }).boundingBox()
    const tabBarBounds = await tabs.boundingBox()
    expect(composerBounds).not.toBeNull()
    expect(tabBarBounds).not.toBeNull()
    if (composerBounds && tabBarBounds) {
      const gap = tabBarBounds.y - (composerBounds.y + composerBounds.height)
      expect(gap).toBeGreaterThanOrEqual(0)
      expect(gap).toBeLessThan(48)
    }

    await composer(page).focus()
    await expect(tabs).toBeHidden()
    await composer(page).blur()
    await expect(tabs).toBeVisible()

    await page.goto("/transactions")
    await expect(page.getByRole("button", { name: "Add transaction", exact: true })).toBeVisible()
  })

  test("keeps the end of the chat in view while a long draft changes, and answers the first tap", async ({ page }) => {
    const draft = (lines: number) => Array.from({ length: lines }, (_, index) => `line ${index + 1}`).join("\n")
    const send = page.getByRole("button", { name: "Send" })
    const toLatest = page.getByRole("button", { name: "Scroll to latest message" })
    const fromEnd = () => thread(page).evaluate((element) => Math.round(element.scrollHeight - element.clientHeight - element.scrollTop))
    const typeAndPaint = async (key: string) => {
      await page.keyboard.press(key)
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
    }

    await page.goto("/assistant")
    for (const [index, lines] of [1, 45, 12].entries()) {
      await composer(page).fill(draft(lines))
      await send.tap()
      await expect(userTurns(page)).toHaveCount(index + 1)
      await expect(send).toBeVisible()
      const questionTop = async () => {
        const question = await userTurns(page).last().boundingBox()
        const chat = await thread(page).boundingBox()
        return question && chat ? question.y - chat.y : Infinity
      }
      await expect.poll(questionTop).toBeLessThanOrEqual(21)
      expect(await questionTop()).toBeGreaterThanOrEqual(15)
    }

    await page.reload()
    await expect(assistantTurns(page)).toHaveCount(3)
    const activity = assistantTurns(page).last().locator("button[aria-expanded]").first()
    for (const open of ["true", "false"]) {
      await activity.click()
      await expect(activity).toHaveAttribute("aria-expanded", open)
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
    }
    await composer(page).fill(draft(5))
    await expect.poll(fromEnd).toBeLessThanOrEqual(1)
    await typeAndPaint("x")
    expect(await fromEnd()).toBeLessThanOrEqual(1)
    await typeAndPaint("Shift+Enter")
    expect(await fromEnd()).toBeLessThanOrEqual(1)

    await thread(page).evaluate((element) => {
      element.scrollTop -= 300
    })
    await expect(toLatest).toBeVisible()
    const reading = await thread(page).evaluate((element) => element.scrollTop)
    await typeAndPaint("Shift+Enter")
    expect(await thread(page).evaluate((element) => element.scrollTop)).toBe(reading)

    const size = page.viewportSize() ?? { width: 0, height: 0 }
    for (const height of [size.height + 400, size.height]) {
      await page.setViewportSize({ ...size, height })
      await expect.poll(() => page.evaluate(() => window.innerHeight)).toBe(height)
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
    }
    expect(await thread(page).evaluate((element) => element.scrollTop)).toBe(reading)

    await toLatest.tap()
    await expect.poll(fromEnd).toBeLessThanOrEqual(1)
    await expect(composer(page)).toBeFocused()
  })

  test("quotes passages of an answer and keeps the text under each quote", async ({ page }) => {
    await quoteJourney(page)
  })

  test("fits a long change card to the phone width, lists every row, applies it, and opens the linked transaction", async ({ page }) => {
    await page.goto("/assistant")
    await sendQuestion(page, unique("Add ten lunches for 12,50"))

    const card = assistantTurns(page).last().getByRole("region", { name: "Add 10 transactions" })
    await expect(card.getByText("Lunch", { exact: true })).toHaveCount(8)
    await card.getByRole("button", { name: "Show 2 more" }).click()
    await expect(card.getByText("Lunch", { exact: true })).toHaveCount(10)
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    expect(overflow).toBeLessThanOrEqual(1)

    await card.getByRole("button", { name: "Add" }).click()
    await expect(card).toContainText("Added")
    await expect(assistantTurns(page).last()).toContainText("Added Lunch.")

    await assistantTurns(page).last().getByRole("link", { name: "Lunch" }).click()
    const peek = page.getByRole("complementary", { name: "Lunch" })
    await expect(peek).toContainText("12,50")
    await expect(composer(page)).toBeHidden()
    await peek.getByRole("button", { name: "Assistant" }).click()
    await expect(peek).toHaveCount(0)
    await expect(composer(page)).toBeVisible()
  })
})
