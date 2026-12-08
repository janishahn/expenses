import { t } from "../i18n/messages"
import type { BankReconciliationTransaction } from "../app/api-types"

// A bank row's name: the payee, else the booking text or purpose.
export function bankRowTitle(row: { payee: string | null; booking_text: string | null; purpose: string | null }): string {
  return row.payee || row.booking_text || row.purpose || t("Bank transaction")
}

export function candidateTitle(transaction: BankReconciliationTransaction): string {
  return transaction.title || t("Untitled transaction")
}

// How far the transaction's date is from the booking: "same day", "2 days earlier", "1 day later".
export function dayDistance(days: number): string {
  if (days === 0) return t("same day")
  const count = Math.abs(days)
  return days > 0
    ? (count === 1 ? t("{count} day earlier", { count: count }) : t("{count} days earlier", { count: count }))
    : (count === 1 ? t("{count} day later", { count: count }) : t("{count} days later", { count: count }))
}
