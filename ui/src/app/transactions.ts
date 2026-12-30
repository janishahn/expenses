import { formatLocale, t } from "../i18n/messages"
import { categoryLabel } from "./categories"
import type { QueryClient } from "@tanstack/react-query"
import type { ReceiptFile } from "../components/ui/receipt-file"
import { useDebouncedValue } from "../components/ui/hooks"
import type { ReceiptAttachment, TransactionDetail, TransactionListItem } from "./api-types"
import { formatDayOfMonth, formatCurrency } from "./format"
import type { components } from "./api-schema"

export { parseAmountCents, parseSignedAmountCents } from "./amount-input"

export type TransactionType = "expense" | "income"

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
      (root === "portfolio" && scope === "net-worth") ||
      (typeof root === "string" && TRANSACTION_QUERY_ROOTS.has(root) && (scope !== "options" || (root === "tags" && tagsChanged))),
    refetchType: document.visibilityState === "hidden" ? "none" : "active",
  })
}

const syncChannel = typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel("expenses-sync")

export function invalidateTransactionData(queryClient: QueryClient, { tagsChanged = true }: { tagsChanged?: boolean } = {}) {
  invalidateLocalTransactionData(queryClient, { tagsChanged })
  syncChannel?.postMessage({ kind: "transactions", tagsChanged } satisfies TransactionInvalidation & { kind: "transactions" })
}

export function announcePortfolioChange() {
  syncChannel?.postMessage({ kind: "portfolio" })
}

export function syncDataAcrossTabs(queryClient: QueryClient) {
  syncChannel?.addEventListener("message", (event: MessageEvent<{ kind?: string; tagsChanged?: boolean }>) => {
    if (event.data.kind === "transactions") {
      invalidateLocalTransactionData(queryClient, { tagsChanged: event.data.tagsChanged !== false })
    } else if (event.data.kind === "portfolio") {
      void queryClient.invalidateQueries({ queryKey: ["portfolio"], refetchType: document.visibilityState === "hidden" ? "none" : "active" })
    }
  })
}

export function useSettledSearch(search: string): string {
  const settled = useDebouncedValue(search, search ? 250 : 0)
  return search ? settled : ""
}

export function occurredAtInput(detail: Pick<TransactionDetail, "occurred_at" | "date">): string {
  return detail.occurred_at?.slice(0, 16) || `${detail.date}T12:00`
}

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

export function applyTransactionChanges(detail: TransactionDetail, changes: TransactionChanges): TransactionDetail {
  const payload = transactionPayload(detail, changes)
  return {
    ...detail,
    ...payload,
    net_amount_cents:
      payload.type === "expense" ? Math.max(payload.amount_cents - detail.reimbursed_total_cents, 0) : payload.amount_cents,
  }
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

function dayMonth(date: Date): string {
  return `${formatDayOfMonth(date.getDate())} ${SHORT_MONTH.format(date)}`
}

function sameDay(a: Date, b: Date): boolean {
  return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate()
}

export function dayLabel(isoDate: string, today = new Date()): string {
  const date = localDate(isoDate)
  const label = `${WEEKDAY.format(date)} ${dayMonth(date)}`
  return date.getFullYear() === today.getFullYear() ? label : `${label} ${date.getFullYear()}`
}

export function shortDateLabel(isoDate: string, today = new Date()): string {
  const date = localDate(isoDate)
  const label = dayMonth(date)
  return date.getFullYear() === today.getFullYear() ? label : `${label} ${date.getFullYear()}`
}

export function occurredLabel(occurredAt: string): string {
  const date = localDate(occurredAt)
  const [hours, minutes] = occurredAt.slice(11, 16).split(":").map(Number)
  date.setHours(hours || 0, minutes || 0)
  return `${WEEKDAY.format(date)} ${dayMonth(date)} ${date.getFullYear()}, ${TIME.format(date)}`
}

export function relativeDayLabel(isoDate: string, today = new Date()): string {
  const date = localDate(isoDate)
  const yesterday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1)
  return sameDay(date, today) ? t("Today") : sameDay(date, yesterday) ? t("Yesterday") : dayLabel(isoDate, today)
}

export function occurredChipLabel(occurredAt: string, today = new Date()): string {
  return `${relativeDayLabel(occurredAt, today)}, ${occurredAt.slice(11, 16)}`
}

export function currentLocalDateTime(): string {
  const now = new Date()
  now.setSeconds(0, 0)
  return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 16)
}

export function daysAgo(days: number): string {
  const day = new Date()
  day.setDate(day.getDate() - days)
  return `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, "0")}-${String(day.getDate()).padStart(2, "0")}`
}

export function rowTitle(row: TransactionListItem): string {
  return row.title || categoryLabel(row.category?.name) || t("Untitled")
}

export function groupByDay(rows: TransactionListItem[]): Array<{ date: string; rows: TransactionListItem[] }> {
  const days = new Map<string, TransactionListItem[]>()
  for (const row of rows) {
    const day = days.get(row.date)
    if (day) day.push(row)
    else days.set(row.date, [row])
  }
  return [...days].map(([date, dayRows]) => ({ date, rows: dayRows }))
}

export type Reimbursement = "reimbursed" | "reimbursement"

export type AmountRow = Pick<
  TransactionListItem,
  "type" | "amount_cents" | "net_amount_cents" | "reimbursed_total_cents" | "is_reimbursement"
>

export function reimbursementOf(row: AmountRow): Reimbursement | null {
  if (row.type === "expense") return row.reimbursed_total_cents > 0 ? "reimbursed" : null
  return row.is_reimbursement ? "reimbursement" : null
}

export function dayNet(rows: TransactionListItem[]): number {
  return rows.reduce((total, row) => {
    if (row.type === "expense") return total - row.net_amount_cents
    return row.is_reimbursement ? total : total + row.amount_cents
  }, 0)
}
