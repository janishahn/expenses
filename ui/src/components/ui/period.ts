import { formatLocale, t } from "../../i18n/messages"
import { formatDayOfMonth } from "../../app/format"
export type PeriodSelection =
  | { slug: "this_month" | "last_month" | "all" }
  | { slug: "custom"; start: string; end: string }

export type PeriodPreset = { label: string; selection: PeriodSelection }

export const DEFAULT_PERIOD_PRESETS: PeriodPreset[] = [
  { label: t("This month"), selection: { slug: "this_month" } },
  { label: t("Last month"), selection: { slug: "last_month" } },
  { label: t("All time"), selection: { slug: "all" } },
]

const MONTH_LABEL = new Intl.DateTimeFormat(formatLocale("en-GB"), { month: "long", year: "numeric", timeZone: "UTC" })
const SHORT_MONTH = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short", timeZone: "UTC" })

function dayMonth(date: Date): string {
  return `${formatDayOfMonth(date.getUTCDate())} ${SHORT_MONTH.format(date)}`
}

function isoDate(date: Date): string {
  return date.toISOString().slice(0, 10)
}

function parseIso(value: string): Date {
  return new Date(`${value}T00:00:00Z`)
}

function monthStart(offset: number, today: Date): Date {
  return new Date(Date.UTC(today.getFullYear(), today.getMonth() + offset, 1))
}

function monthRange(start: Date): { start: string; end: string } {
  const end = new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth() + 1, 0))
  return { start: isoDate(start), end: isoDate(end) }
}

function monthOffset(selection: PeriodSelection, today: Date): number | null {
  if (selection.slug === "this_month") return 0
  if (selection.slug === "last_month") return -1
  if (selection.slug !== "custom") return null
  const start = parseIso(selection.start)
  if (start.getUTCDate() !== 1 || monthRange(start).end !== selection.end) return null
  return (start.getUTCFullYear() - today.getFullYear()) * 12 + start.getUTCMonth() - today.getMonth()
}

function selectionForOffset(offset: number, today: Date): PeriodSelection {
  if (offset === 0) return { slug: "this_month" }
  if (offset === -1) return { slug: "last_month" }
  return { slug: "custom", ...monthRange(monthStart(offset, today)) }
}

export function periodDates(selection: PeriodSelection, today = new Date()): { start: string; end: string } | null {
  if (selection.slug === "custom") return { start: selection.start, end: selection.end }
  const offset = monthOffset(selection, today)
  return offset === null ? null : monthRange(monthStart(offset, today))
}

export function samePeriod(a: PeriodSelection, b: PeriodSelection): boolean {
  if (a.slug !== b.slug) return false
  if (a.slug === "custom" && b.slug === "custom") return a.start === b.start && a.end === b.end
  return true
}

export function stepPeriod(selection: PeriodSelection, direction: -1 | 1, today = new Date()): PeriodSelection | null {
  const offset = monthOffset(selection, today)
  return offset === null ? null : selectionForOffset(offset + direction, today)
}

export function periodLabel(selection: PeriodSelection, presets: PeriodPreset[], today = new Date()): string {
  const preset = presets.find((candidate) => samePeriod(candidate.selection, selection))
  if (selection.slug === "all") return preset?.label ?? t("All time")
  const offset = monthOffset(selection, today)
  if (offset !== null) return MONTH_LABEL.format(monthStart(offset, today))
  if (preset) return preset.label
  if (selection.slug !== "custom") return ""
  const start = parseIso(selection.start)
  const end = parseIso(selection.end)
  const startLabel = start.getUTCFullYear() === end.getUTCFullYear() ? dayMonth(start) : `${dayMonth(start)} ${start.getUTCFullYear()}`
  return `${startLabel} – ${dayMonth(end)} ${end.getUTCFullYear()}`
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/

export function periodFromSearch(params: URLSearchParams, fallback: PeriodSelection): PeriodSelection {
  const slug = params.get("period")
  const start = params.get("start")
  const end = params.get("end")
  if (slug === "this_month" || slug === "last_month" || slug === "all") return { slug }
  if (slug === "custom" && start && end && ISO_DATE.test(start) && ISO_DATE.test(end) && start <= end) {
    return { slug, start, end }
  }
  return fallback
}

export function writePeriodToSearch(params: URLSearchParams, selection: PeriodSelection): URLSearchParams {
  const next = new URLSearchParams(params)
  next.set("period", selection.slug)
  next.delete("start")
  next.delete("end")
  if (selection.slug === "custom") {
    next.set("start", selection.start)
    next.set("end", selection.end)
  }
  return next
}
