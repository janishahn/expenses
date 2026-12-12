import { CalendarDotsIcon } from "@phosphor-icons/react/CalendarDots"
import { formatDayOfMonth } from "../app/format"
import type { RangeOption } from "../components/ui/SegmentedControl"
import { formatLocale, t } from "../i18n/messages"
import { localIsoDate } from "../app/portfolio"

export type ChartRange = "1d" | "1w" | "1m" | "ytd" | "1y" | "max"

export const RANGE_OPTIONS: RangeOption<ChartRange>[] = [
  { value: "1d", label: t("1D"), menuLabel: t("1 day") },
  { value: "1w", label: t("1W"), menuLabel: t("1 week") },
  { value: "1m", label: t("1M"), menuLabel: t("1 month") },
  { value: "ytd", label: t("YTD"), menuLabel: t("Year to date"), compact: { label: "YTD", accessibleLabel: t("YTD (year to date)") } },
  { value: "1y", label: t("1Y"), menuLabel: t("1 year") },
  { value: "max", label: t("Max"), menuLabel: t("All time") },
]

export function parseRange(value: string | null, fallback: ChartRange): ChartRange {
  return RANGE_OPTIONS.some((option) => option.value === value) ? (value as ChartRange) : fallback
}

export type ValueRange = ChartRange | "custom"
export const VALUE_RANGE_OPTIONS: RangeOption<ValueRange>[] = [
  ...RANGE_OPTIONS,
  { value: "custom", label: t("Custom"), menuLabel: t("Custom"), compact: { icon: CalendarDotsIcon, iconOnly: true } },
]

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/

export function valueWindow(
  range: ValueRange,
  from: string | null,
  to: string | null,
  today = new Date()
): { start: string | null; end: string | null } {
  if (range !== "custom") return { start: rangeStart(range, today), end: null }
  const todayIso = localIsoDate(today)
  const typed = from && ISO_DATE.test(from) ? from : localIsoDate(new Date(today.getFullYear(), 0, 1))
  const first = typed < todayIso ? typed : todayIso
  const last = to && ISO_DATE.test(to) && to < todayIso ? to : todayIso
  const [start, end] = first <= last ? [first, last] : [last, first]
  return { start, end: end === todayIso ? null : end }
}

function shifted(today: Date, { days = 0, months = 0, years = 0 }): string {
  const year = today.getFullYear() - years
  const month = today.getMonth() - months
  const day = Math.min(today.getDate(), new Date(year, month + 1, 0).getDate())
  return localIsoDate(new Date(year, month, day - days))
}

export function rangeBase(range: ChartRange, today = new Date()): string | null {
  switch (range) {
    case "1d":
      return shifted(today, { days: 1 })
    case "1w":
      return shifted(today, { days: 7 })
    case "1m":
      return shifted(today, { months: 1 })
    case "ytd":
      return localIsoDate(new Date(today.getFullYear() - 1, 11, 31))
    case "1y":
      return shifted(today, { years: 1 })
    case "max":
      return null
  }
}

export function sinceDay(range: ValueRange, start: string | null, first: string): string | null {
  if (range === "custom") return null
  return first === start ? rangeBase(range) : first
}

export function rangeStart(range: ChartRange, today = new Date()): string | null {
  const base = rangeBase(range, today)
  if (!base) return null
  const [year, month, day] = base.split("-").map(Number)
  return localIsoDate(new Date(year, month - 1, day + 1))
}

const MONTH = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short", timeZone: "UTC" })
const LOCAL_MONTH = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short" })
const WEEKDAY = new Intl.DateTimeFormat(formatLocale("en-US"), { weekday: "short" })
const HOUR = new Intl.DateTimeFormat(formatLocale("en-GB"), { hour: "2-digit", minute: "2-digit" })

export function formatPointTime(iso: string): string {
  const date = new Date(iso)
  return `${WEEKDAY.format(date)} ${formatDayOfMonth(date.getDate())} ${LOCAL_MONTH.format(date)}, ${HOUR.format(date)}`
}

export function dayAxis(dates: string[]): { labels: string[]; ticks: number[] } {
  if (!dates.length) return { labels: [], ticks: [] }
  const first = Date.parse(`${dates[0]}T00:00:00Z`)
  const last = Date.parse(`${dates[dates.length - 1]}T00:00:00Z`)
  const spanDays = (last - first) / 86_400_000
  const unit = spanDays > 3 * 366 ? "year" : spanDays > 62 ? "month" : "day"
  const labels = dates.map((date) => {
    const parsed = new Date(`${date}T00:00:00Z`)
    if (unit === "year") return String(parsed.getUTCFullYear())
    if (unit === "month") return spanDays > 366 && parsed.getUTCMonth() === 0 ? String(parsed.getUTCFullYear()) : MONTH.format(parsed)
    return `${formatDayOfMonth(parsed.getUTCDate())} ${MONTH.format(parsed)}`
  })
  const everyDay = spanDays < 10
  const ticks = dates
    .map((_, index) => index)
    .filter((index) => (unit === "day" ? everyDay || index % 7 === 0 : index > 0 && labels[index] !== labels[index - 1]))
  return { labels, ticks }
}

export function timeAxis(times: string[]): { labels: string[]; ticks: number[] } {
  const days = times.map((time) => localIsoDate(new Date(time)))
  const severalDays = new Set(days).size > 1
  const labels = times.map((time) => (severalDays ? WEEKDAY.format(new Date(time)) : HOUR.format(new Date(time))))
  const ticks = times
    .map((_, index) => index)
    .filter((index) =>
      severalDays ? index === 0 || days[index] !== days[index - 1] : new Date(times[index]).getMinutes() === 0
    )
  return { labels, ticks }
}

export function thinned<T>(points: T[], max = 600, keep?: (index: number) => boolean): T[] {
  if (points.length <= max) return points
  const step = Math.ceil(points.length / max)
  return points.filter((_, index) => index % step === 0 || index === points.length - 1 || keep?.(index))
}
