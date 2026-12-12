import AxeBuilder from "@axe-core/playwright"
import { expect, test } from "./fixtures"
import { createDepotWithHolding, loginAsIsolatedUser, setModules } from "./helpers"
import { layoutViolations } from "./layout-invariants"
import { authenticatedSurfaces } from "./surface-contracts"

test.describe.configure({ mode: "parallel" })

test.describe("Mobile surface contracts", () => {
  test("German portfolio ranges fit one row or collapse to the selected range on a narrow phone", async ({ page }) => {
    await page.goto("/")
    const { request, csrfToken } = await loginAsIsolatedUser(page)
    try {
      await setModules(request, csrfToken, { portfolio_enabled: true })
      const depot = await createDepotWithHolding(request, csrfToken)
      await page.addInitScript(() => localStorage.setItem("expenses.language", "de"))
      await page.goto(`/portfolio?depot=${depot}&range=custom`)
      const ranges = page.getByRole("radiogroup", { name: "Zeitraum" })
      const choices = ranges.getByRole("radio")
      await expect(choices).toHaveCount(7)
      expect(await choices.evaluateAll((items) => new Set(items.map((item) => item.getBoundingClientRect().top)).size)).toBe(1)
      await expect(ranges.getByRole("radio", { name: "Seit Jahresbeginn" })).toBeVisible()
      await expect(ranges.getByRole("radio", { name: "Benutzerdefiniert" })).toBeInViewport({ ratio: 1 })
      expect(await layoutViolations(page, 44)).toEqual([])

      await page.setViewportSize({ width: 320, height: 780 })
      await expect(page.getByRole("button", { name: "Alle Depots anzeigen" })).toBeVisible()
      await expect(page.getByRole("button", { name: /Zeitraum.*Benutzerdefiniert/ })).toBeInViewport({ ratio: 1 })
      expect(await layoutViolations(page, 44)).toEqual([])
    } finally {
      await request.dispose()
    }
  })

  for (const surface of authenticatedSurfaces) {
    test(`${surface.name} is accessible and fits the viewport`, async ({ page }) => {
      const runtimeErrors: string[] = []
      page.on("pageerror", (error) => runtimeErrors.push(error.message))
      page.on("console", (message) => {
        if (
          message.type() === "error" &&
          !message.text().startsWith("Failed to load resource:")
        ) {
          runtimeErrors.push(message.text())
        }
      })
      page.on("response", (response) => {
        if (response.status() < 400) return
        const path = new URL(response.url()).pathname
        if (
          surface.name === "Admin elevation" &&
          path === "/api/admin/info" &&
          response.status() === 403
        ) {
          return
        }
        runtimeErrors.push(`${response.status()} ${path}`)
      })

      await page.goto(surface.path, { waitUntil: "networkidle" })
      await expect(page.getByRole("main").first()).toBeVisible()
      await expect(page.getByTestId("app-loading-fallback")).toHaveCount(0, {
        timeout: 10_000,
      })
      await expect(page.getByTestId("route-loading")).toHaveCount(0, { timeout: 10_000 })
      await expect(page).toHaveURL(surface.path)

      const viewport = await page.evaluate(() => ({
        clientWidth: document.documentElement.clientWidth,
        scrollWidth: document.documentElement.scrollWidth,
        overflowingElements: Array.from(document.body.querySelectorAll("*"))
          .map((element) => ({
            element,
            rect: element.getBoundingClientRect(),
          }))
          .filter(
            ({ element, rect }) =>
              !element.closest(".sr-only") &&
              rect.width > 0 &&
              rect.right > document.documentElement.clientWidth + 1
          )
          .slice(0, 10)
          .map(({ element, rect }) => ({
            tag: element.tagName.toLowerCase(),
            className: element.getAttribute("class") ?? "",
            right: Math.round(rect.right),
            width: Math.round(rect.width),
          })),
      }))
      expect(
        viewport.scrollWidth,
        `Horizontal overflow: ${JSON.stringify(viewport.overflowingElements)}`
      ).toBeLessThanOrEqual(viewport.clientWidth)
      expect(await layoutViolations(page, 44)).toEqual([])

      const accessibility = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
        .disableRules(["color-contrast"])
        .analyze()

      expect(accessibility.violations).toEqual([])
      expect(runtimeErrors).toEqual([])
    })
  }
})
