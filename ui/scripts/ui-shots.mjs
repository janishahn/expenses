// Driven by `uv run ui-shots`: full-page screenshots of every authenticated route.
import { chromium, devices, webkit } from "@playwright/test"
import { mkdirSync } from "node:fs"
import { join } from "node:path"
import { authenticatedSurfaces, portfolioSurfaces } from "../tests/surface-contracts.ts"

const { SHOTS_URL: baseURL, SHOTS_OUT: out, SHOTS_LANGUAGE: language } = process.env
const filters = (process.env.SHOTS_ROUTES ?? "").split("\n").filter(Boolean).map((s) => s.toLowerCase())
const layouts = {
  desktop: { browser: chromium, options: { viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 } },
  mobile: { browser: webkit, options: devices["iPhone 15"] },
}
const only = (value, all) => (value ? [value] : all)
const surfaces = [...authenticatedSurfaces, ...portfolioSurfaces].filter(
  ({ name, path }) => !filters.length || filters.some((f) => `${name}\n${path}`.toLowerCase().includes(f)),
)

mkdirSync(out, { recursive: true })
for (const layout of only(process.env.SHOTS_LAYOUT, Object.keys(layouts))) {
  const browser = await layouts[layout].browser.launch()
  for (const scheme of only(process.env.SHOTS_SCHEME, ["light", "dark"])) {
    const context = await browser.newContext({
      ...layouts[layout].options,
      baseURL,
      colorScheme: scheme,
      locale: language === "de" ? "de-DE" : language === "en" ? "en-US" : undefined,
      reducedMotion: "reduce",
    })
    await context.addInitScript((theme) => localStorage.setItem("ew.theme.preference", theme), scheme)
    const login = await context.request.post("/api/auth/login", { data: { username: "test", password: "test" } })
    if (!login.ok()) throw new Error(`login failed: ${login.status()}`)
    for (const { path } of surfaces) {
      const page = await context.newPage()
      await page.goto(path, { waitUntil: "networkidle" })
      await page.getByRole("main").first().waitFor()
      await page.locator('[data-testid="route-loading"], [data-testid="app-loading-fallback"]').waitFor({ state: "detached" })
      if (language && await page.locator("html").getAttribute("lang") !== language) {
        throw new Error(`expected ${language} on ${path}`)
      }
      const slug = path.replace(/^\//, "").replace(/[^a-z0-9]+/gi, "-").replace(/-$/, "") || "dashboard"
      const file = join(out, `${layout}-${scheme}-${slug}.png`)
      // Pages scroll inside the app frame, so grow the viewport until the tallest scroller fits.
      const hidden = await page.evaluate(() =>
        Math.max(
          0,
          ...[...document.querySelectorAll("*")]
            .filter((el) => /auto|scroll/.test(getComputedStyle(el).overflowY))
            .map((el) => el.scrollHeight - el.clientHeight),
        ),
      )
      const viewport = page.viewportSize()
      if (hidden > 0) await page.setViewportSize({ width: viewport.width, height: Math.min(viewport.height + hidden, 8000) })
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
      await page.screenshot({ path: file, fullPage: true })
      process.stdout.write(`${file}\n`)
      await page.close()
    }
    await context.close()
  }
  await browser.close()
}
