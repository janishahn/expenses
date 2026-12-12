import { expect, type Locator, type Page } from "@playwright/test"

export async function expectSavingEntry(dialog: Locator) {
  await expect(dialog.getByRole("button", { name: "Add transaction" })).toBeDisabled()
  await expect(dialog.getByLabel("Amount")).toBeDisabled()
  await expect(dialog.getByLabel("Title")).toBeDisabled()
  await expect(dialog.getByRole("radio", { name: "Income" })).toBeDisabled()
}

export async function useAuditTheme(page: Page, theme: "light" | "dark") {
  await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" })
  await page.addInitScript((selectedTheme) => {
    window.localStorage.setItem("ew.theme.preference", selectedTheme)
  }, theme)
}
