import { language, t } from "../i18n/messages"
import { DEFAULT_CATEGORY_ICON_KEY } from "./categoryIconsCatalog"

const germanLabels: Readonly<Record<string, string>> | null = language === "de"
  ? (await import("./categoryIconLabels.de.json")).default
  : null

export function iconLabel(iconKey: string): string {
  if (germanLabels) {
    const parts = iconKey.split("-")
    const translated: string[] = []
    for (let start = 0; start < parts.length;) {
      let end = parts.length
      let label: string | undefined
      while (end > start) {
        const phrase = parts.slice(start, end).join("-")
        if (Object.hasOwn(germanLabels, phrase)) {
          label = germanLabels[phrase]
          break
        }
        end--
      }
      translated.push(label ?? parts[start].toUpperCase())
      start = label ? end : start + 1
    }
    return translated.join(", ")
  }
  const words = iconKey.replace(/-/g, " ")
  return words.charAt(0).toUpperCase() + words.slice(1)
}

export function categoryIconName(iconKey: string | null): string {
  return !iconKey || iconKey === DEFAULT_CATEGORY_ICON_KEY ? t("Automatic") : iconLabel(iconKey)
}
