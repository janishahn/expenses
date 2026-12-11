import { t } from "../i18n/messages"

export function categoryLabel(name: string): string
export function categoryLabel<T extends string | null | undefined>(name: T): string | T
export function categoryLabel(name: string | null | undefined): string | null | undefined {
  return name?.toLowerCase() === "uncategorized" ? t("Uncategorized") : name
}
