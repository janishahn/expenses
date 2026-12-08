import { formatLocale, t } from "../i18n/messages"
import { categoryLabel } from "./categories"
import { useEffect, useState } from "react"
import type { QueryClient } from "@tanstack/react-query"
import type { ReceiptFile } from "../components/ui/receipt-file"
import type { ReceiptAttachment, TransactionDetail, TransactionListItem } from "./api-types"
import { formatDayOfMonth, formatCurrency } from "./format"
import type { components } from "./api-schema"

export type TransactionType = "expense" | "income"

// Fields a peek or full view edits; anything missing keeps the stored value.
export type TransactionChanges = {
  occurred_at?: string
  type?: TransactionType
  amount_cents?: number
  category_id?: number | null
  title?: string
  description?: string | null
  is_reimbursement?: boolean
  tags?: string[]
}

// Every view that shows transaction-derived figures. Category options never are; tag
// options only change when a save adds a new tag.
const TRANSACTION_QUERY_ROOTS = new Set([
  "transactions",
  "transaction",
  "dashboard",
  "insights",
  "budgets",
  "forecast",
  "categories",
  "tags",
  "tag",
  "digest",
  "reconciliation",
  "recurring",
])

type TransactionInvalidation = { tagsChanged: boolean }

function invalidateLocalTransactionData(queryClient: QueryClient, { tagsChanged }: TransactionInvalidation) {
  void queryClient.invalidateQueries({
    predicate: ({ queryKey: [root, scope] }) =>
      // Net worth adds the ledger balance to the portfolio.
      (root === "portfolio" && scope === "net-worth") ||
      (typeof root === "string" && TRANSACTION_QUERY_ROOTS.has(root) && (scope !== "options" || (root === "tags" && tagsChanged))),
    // A hidden tab only marks its data stale; it refetches once it is shown again.
    refetchType: document.visibilityState === "hidden" ? "none" : "active",
  })
}

// Other open tabs of the app hear about each change, so their figures do not go stale.
const syncChannel = typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel("expenses-sync")

export function invalidateTransactionData(queryClient: QueryClient, { tagsChanged = true }: { tagsChanged?: boolean } = {}) {
  invalidateLocalTransactionData(queryClient, { tagsChanged })
  syncChannel?.postMessage({ kind: "transactions", tagsChanged } satisfies TransactionInvalidation & { kind: "transactions" })
}

export function announcePortfolioChange() {
  syncChannel?.postMessage({ kind: "portfolio" })
}

// A channel does not hear its own messages, so a received change is never sent back.
export function syncDataAcrossTabs(queryClient: QueryClient) {
  syncChannel?.addEventListener("message", (event: MessageEvent<{ kind?: string; tagsChanged?: boolean }>) => {
    if (event.data.kind === "transactions") {
      invalidateLocalTransactionData(queryClient, { tagsChanged: event.data.tagsChanged !== false })
    } else if (event.data.kind === "portfolio") {
      void queryClient.invalidateQueries({ queryKey: ["portfolio"], refetchType: document.visibilityState === "hidden" ? "none" : "active" })
    }
  })
}

// A list search as the server sees it: typing reaches it once input pauses, and clearing applies at once.
export function useSettledSearch(search: string): string {
  const [settled, setSettled] = useState(search)
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(search), search ? 250 : 0)
    return () => window.clearTimeout(timer)
  }, [search])
  return search ? settled : ""
}

// "2026-10-22T20:15" from a stored occurred_at, falling back to noon on the booking date.
export function occurredAtInput(detail: Pick<TransactionDetail, "occurred_at" | "date">): string {
  return detail.occurred_at?.slice(0, 16) || `${detail.date}T12:00`
}

// The full PUT body: the stored values with `changes` applied. Coordinates are omitted,
// which keeps them. The booking date and time go back as stored unless the date was edited.
export function transactionPayload(detail: TransactionDetail, changes: TransactionChanges) {
  const edited = changes.occurred_at
  const type = changes.type ?? detail.type
  return {
    date: edited ? edited.slice(0, 10) : detail.date,
    occurred_at: edited ? `${edited.slice(0, 16)}:00` : (detail.occurred_at ?? `${detail.date}T12:00:00`),
    type,
    amount_cents: changes.amount_cents ?? detail.amount_cents,
    category_id: changes.category_id !== undefined ? changes.category_id : detail.category_id,
    title: changes.title ?? detail.title,
    description: changes.description !== undefined ? changes.description : detail.description,
    is_reimbursement: type === "income" ? (changes.is_reimbursement ?? detail.is_reimbursement) : false,
    tags: changes.tags ?? detail.tags,
  } satisfies components["schemas"]["TransactionIn"]
}

// The stored record as it reads after `changes` saved; the category object is resolved by the caller.
export function applyTransactionChanges(detail: TransactionDetail, changes: TransactionChanges): TransactionDetail {
  const payload = transactionPayload(detail, changes)
  return {
    ...detail,
    ...payload,
    net_amount_cents:
      payload.type === "expense" ? Math.max(payload.amount_cents - detail.reimbursed_total_cents, 0) : payload.amount_cents,
  }
}

// One written number: "12,34", "12.34", ".5", "1.234,56", "1,234.56" or "1.234.567".
// A lone separator followed by three digits, as in "1.234", could be either, so it is refused.
function parseNumber(token: string): number | null {
  const lastDot = token.lastIndexOf(".")
  const lastComma = token.lastIndexOf(",")
  let decimal: "." | "," | null = null
  let grouping: "." | "," | null = null
  if (lastDot >= 0 && lastComma >= 0) {
    decimal = lastDot > lastComma ? "." : ","
    grouping = decimal === "." ? "," : "."
  } else if (lastDot >= 0 || lastComma >= 0) {
    const separator = lastDot >= 0 ? "." : ","
    // One separator marks decimals; several can only group thousands.
    if (token.split(separator).length === 2) decimal = separator
    else grouping = separator
  }
  const [whole, fraction = "", ...extra] = decimal ? token.split(decimal) : [token]
  if (extra.length || !/^\d{0,2}$/.test(fraction)) return null
  const groups = grouping ? whole.split(grouping) : [whole]
  if (groups.length > 1 && !(/^\d{1,3}$/.test(groups[0]) && groups.slice(1).every((group) => /^\d{3}$/.test(group)))) {
    return null
  }
  const digits = groups.join("")
  if (!/^\d*$/.test(digits) || (!digits && !fraction)) return null
  return Number(`${digits || "0"}.${fraction || "0"}`)
}

// Sums like "12,50+4,20", "84/3" or "3*(4,50+1)", evaluated without eval. Null when malformed.
function evaluateAmount(input: string): number | null {
  const tokens = input.match(/[\d.,]+|[-+*/()]|./g) ?? []
  let position = 0

  const expression = (): number | null => {
    let value = term()
    while (value !== null && (tokens[position] === "+" || tokens[position] === "-")) {
      const operator = tokens[position++]
      const right = term()
      value = right === null ? null : operator === "+" ? value + right : value - right
    }
    return value
  }
  const term = (): number | null => {
    let value = factor()
    while (value !== null && (tokens[position] === "*" || tokens[position] === "/")) {
      const operator = tokens[position++]
      const right = factor()
      value = right === null ? null : operator === "*" ? value * right : value / right
    }
    return value
  }
  const factor = (): number | null => {
    const token = tokens[position++]
    if (token === "-") {
      const value = factor()
      return value === null ? null : -value
    }
    if (token === "+") return factor()
    if (token === "(") {
      const value = expression()
      return tokens[position++] === ")" ? value : null
    }
    return token === undefined ? null : parseNumber(token)
  }

  const value = expression()
  return position === tokens.length ? value : null
}

function stripCurrencyMarker(text: string, currency: string): string | null {
  const code = currency.trim().toUpperCase()
  const symbols = code === "EUR" ? ["€", "EUR"] : code === "USD" ? ["$", "USD"] : [code]
  const matchToken = (pattern: RegExp): string | null => {
    const found = text.match(pattern)
    return found ? found[1].toUpperCase() : null
  }
  const signedLead = text.match(/^([+-])([€$]|[A-Za-z]{3})/)
  const lead = signedLead ? signedLead[2].toUpperCase() : matchToken(/^([€$]|[A-Za-z]{3})/)
  const trail = matchToken(/([€$]|[A-Za-z]{3})$/)
  if (lead && trail) return null
  const marker = lead ?? trail
  if (!marker) return text
  if (!symbols.includes(marker)) return null
  if (signedLead) return signedLead[1] + text.slice(signedLead[0].length)
  return lead ? text.slice(marker.length) : text.slice(0, -marker.length)
}

// Accepts typed and pasted amounts such as "12,34", "1 234,56 €", "EUR 1,234.56" and simple
// sums like "12,50+4,20", rounded to the cent; null for anything else.
export function parseSignedAmountCents(raw: string, currency = "EUR"): number | null {
  const compact = raw.replace(/\s/g, "").replace(/−/g, "-")
  const normalized = stripCurrencyMarker(compact, currency)
  if (!normalized) return null
  const value = evaluateAmount(normalized)
  if (value === null || !Number.isFinite(value)) return null
  // Six places absorb float error, so exact half cents round away from zero symmetrically.
  // oxlint-disable-next-line design/no-hand-formatted-numbers -- parses input; nothing is displayed.
  const magnitude = Math.round(Number((Math.abs(value) * 100).toFixed(6)))
  return value < 0 ? -magnitude : magnitude
}

export function parseAmountCents(raw: string, currency = "EUR"): number | null {
  const cents = parseSignedAmountCents(raw, currency)
  return cents === null || cents < 0 ? null : cents
}

export function amountInput(cents: number): string {
  return formatCurrency(cents)
}

export function receiptFiles(attachments: ReceiptAttachment[]): ReceiptFile[] {
  return attachments.map((attachment) => ({
    id: attachment.id,
    name: attachment.original_filename,
    sizeBytes: attachment.size_bytes,
    pdf: attachment.mime_type === "application/pdf",
    previewUrl: attachment.mime_type.startsWith("image/") ? `/api/attachments/${attachment.id}/thumbnail` : null,
    fileUrl: `/api/attachments/${attachment.id}/download`,
    itemsStatus: attachment.items_status,
  }))
}

const WEEKDAY = new Intl.DateTimeFormat(formatLocale("en-GB"), { weekday: "short" })
const SHORT_MONTH = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short" })
const TIME = new Intl.DateTimeFormat(formatLocale("en-GB"), { hour: "2-digit", minute: "2-digit" })

function localDate(iso: string): Date {
  const [year, month, day] = iso.slice(0, 10).split("-").map(Number)
  return new Date(year, month - 1, day)
}

// "22 Oct"; en-GB would write "Sept".
function dayMonth(date: Date): string {
  return `${formatDayOfMonth(date.getDate())} ${SHORT_MONTH.format(date)}`
}

function sameDay(a: Date, b: Date): boolean {
  return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate()
}

// "Thu 22 Oct", or "Thu 22 Oct 2025" outside the current year.
export function dayLabel(isoDate: string, today = new Date()): string {
  const date = localDate(isoDate)
  const label = `${WEEKDAY.format(date)} ${dayMonth(date)}`
  return date.getFullYear() === today.getFullYear() ? label : `${label} ${date.getFullYear()}`
}

// "22 Oct", or "22 Oct 2025" outside the current year.
export function shortDateLabel(isoDate: string, today = new Date()): string {
  const date = localDate(isoDate)
  const label = dayMonth(date)
  return date.getFullYear() === today.getFullYear() ? label : `${label} ${date.getFullYear()}`
}

// "Thu 22 Oct 2026, 20:15" from "2026-10-22T20:15".
export function occurredLabel(occurredAt: string): string {
  const date = localDate(occurredAt)
  const [hours, minutes] = occurredAt.slice(11, 16).split(":").map(Number)
  date.setHours(hours || 0, minutes || 0)
  return `${WEEKDAY.format(date)} ${dayMonth(date)} ${date.getFullYear()}, ${TIME.format(date)}`
}

// "Today", "Yesterday", or the dayLabel, for the ledger's day bands.
export function relativeDayLabel(isoDate: string, today = new Date()): string {
  const date = localDate(isoDate)
  const yesterday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1)
  return sameDay(date, today) ? t("Today") : sameDay(date, yesterday) ? t("Yesterday") : dayLabel(isoDate, today)
}

// "Today, 14:32", "Yesterday, 09:10", or "Thu 22 Oct, 20:15" for the entry dialog's date chip.
export function occurredChipLabel(occurredAt: string, today = new Date()): string {
  return `${relativeDayLabel(occurredAt, today)}, ${occurredAt.slice(11, 16)}`
}

export function currentLocalDateTime(): string {
  const now = new Date()
  now.setSeconds(0, 0)
  return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 16)
}

export function rowTitle(row: TransactionListItem): string {
  return row.title || categoryLabel(row.category?.name) || t("Untitled")
}

// Rows by booking date, in the order each date first appears. The list is ordered by time,
// which can put a row away from others of its booking date.
export function groupByDay(rows: TransactionListItem[]): Array<{ date: string; rows: TransactionListItem[] }> {
  const days = new Map<string, TransactionListItem[]>()
  for (const row of rows) {
    const day = days.get(row.date)
    if (day) day.push(row)
    else days.set(row.date, [row])
  }
  return [...days].map(([date, dayRows]) => ({ date, rows: dayRows }))
}

// "reimbursed" marks an expense paid back in part or full; "reimbursement" marks the income that paid one back.
export type Reimbursement = "reimbursed" | "reimbursement"

// The fields that decide how a transaction's amount shows.
export type AmountRow = Pick<
  TransactionListItem,
  "type" | "amount_cents" | "net_amount_cents" | "reimbursed_total_cents" | "is_reimbursement"
>

export function reimbursementOf(row: AmountRow): Reimbursement | null {
  if (row.type === "expense") return row.reimbursed_total_cents > 0 ? "reimbursed" : null
  return row.is_reimbursement ? "reimbursement" : null
}

// A day's net with the summary's rules: income that is not a reimbursement, minus expenses
// after their reimbursements.
export function dayNet(rows: TransactionListItem[]): number {
  return rows.reduce((total, row) => {
    if (row.type === "expense") return total - row.net_amount_cents
    return row.is_reimbursement ? total : total + row.amount_cents
  }, 0)
}
