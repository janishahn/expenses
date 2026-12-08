import { t } from "../i18n/messages"

// The reserved category name is stored in English. Translate it only when displaying a category.
export function categoryLabel(name: string): string
export function categoryLabel<T extends string | null | undefined>(name: T): string | T
export function categoryLabel(name: string | null | undefined): string | null | undefined {
  return name?.toLowerCase() === "uncategorized" ? t("Uncategorized") : name
}
