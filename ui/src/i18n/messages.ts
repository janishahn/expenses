import type German from "./de.json"

export type LanguagePreference = "system" | "en" | "de"
const storageKey = "expenses.language"
const saved = localStorage.getItem(storageKey)
export const languagePreference: LanguagePreference = saved === "de" || saved === "en" ? saved : "system"
const preferred = navigator.languages.find((tag) => /^(de|en)(-|$)/i.test(tag))
export const language = languagePreference === "system" ? (preferred?.toLowerCase().startsWith("de") ? "de" : "en") : languagePreference

// Only German sessions download the translated messages.
const german = language === "de" ? (await import("./de.json")).default : null

export function setLanguagePreference(value: LanguagePreference) {
  if (value === languagePreference) return
  localStorage.setItem(storageKey, value)
  // Recreate module-level navigation labels and date formatters in the selected language.
  window.location.reload()
}

export function formatLocale(english: "en-US" | "en-GB") {
  return language === "de" ? "de-DE" : english
}

type Message = keyof typeof German
type Slots<S extends string> = S extends `${string}{${infer Name}}${infer Rest}` ? Name | Slots<Rest> : never
type Variables<K extends Message> = Record<Slots<K>, string | number>

export function t<K extends Message>(key: K, ...args: [Slots<K>] extends [never] ? [] : [Variables<K>]): string {
  const values: Record<string, string | number> | undefined = args[0]
  const message = german ? german[key] : key
  return values ? message.replace(/\{(\w+)\}/g, (_, name: string) => String(values[name])) : message
}
