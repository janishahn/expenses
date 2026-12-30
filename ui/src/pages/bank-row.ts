import { t } from "../i18n/messages"
import type { BankReconciliationTransaction } from "../app/api-types"

export function bankRowTitle(row: { payee: string | null; booking_text: string | null; purpose: string | null }): string {
  return row.payee || row.booking_text || row.purpose || t("Bank transaction")
}

export function bankRowName(row: Parameters<typeof bankRowTitle>[0]): string {
  const title = bankRowTitle(row)
  return title.split("//")[0].trim() || title
}

export function candidateTitle(transaction: BankReconciliationTransaction): string {
  return transaction.title || t("Untitled transaction")
}

export function dayDistance(days: number): string {
  if (days === 0) return t("same day")
  const count = Math.abs(days)
  return days > 0
    ? (count === 1 ? t("{count} day earlier", { count: count }) : t("{count} days earlier", { count: count }))
    : (count === 1 ? t("{count} day later", { count: count }) : t("{count} days later", { count: count }))
}
