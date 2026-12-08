import { formatDayOfMonth } from "../app/format"
import { formatLocale, t } from "../i18n/messages"
import { localIsoDate } from "../app/portfolio"

// The portfolio's chart ranges. 1D and 1W draw delayed intraday points; the others daily values.
export type ChartRange = "1d" | "1w" | "1m" | "ytd" | "1y" | "max"

export const RANGE_OPTIONS: Array<{ value: ChartRange; label: string }> = [
  { value: "1d", label: t("1D") },
  { value: "1w", label: t("1W") },
  { value: "1m", label: t("1M") },
  { value: "ytd", label: t("YTD") },
  { value: "1y", label: t("1Y") },
  { value: "max", label: t("Max") },
]

export function parseRange(value: string | null, fallback: ChartRange): ChartRange {
  return RANGE_OPTIONS.some((option) => option.value === value) ? (value as ChartRange) : fallback
}

// The portfolio's value also takes a custom window of two dates.
export type ValueRange = ChartRange | "custom"
export const VALUE_RANGE_OPTIONS: Array<{ value: ValueRange; label: string }> = [...RANGE_OPTIONS, { value: "custom", label: t("Custom") }]

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/

// The days a value range covers: from `start` (none for all time) to `end` (none for today). A
// custom window reads its dates from `from` and `to`, defaulting to this year so far. Dates typed
// in the wrong order swap, and none passes today.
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
  // The same day of the earlier month, or its last day when that month is shorter: 31 Mar → 28 Feb.
  const day = Math.min(today.getDate(), new Date(year, month + 1, 0).getDate())
  return localIsoDate(new Date(year, month, day - days))
}

// The day whose closing value a range compares with: a change "since" that day. None for Max.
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

// The day a value range's change counts from, as Gain and Period name it ("since 6 Dec 2025"): the
// range's base close, or the day the scope's figures start (`first`) when that is later. None for a
// custom window, which names its first and last day.
export function sinceDay(range: ValueRange, start: string | null, first: string): string | null {
  if (range === "custom") return null
  return first === start ? rangeBase(range) : first
}

// The first day a daily range shows: the day after its base.
export function rangeStart(range: ChartRange, today = new Date()): string | null {
  const base = rangeBase(range, today)
  if (!base) return null
  const [year, month, day] = base.split("-").map(Number)
  return localIsoDate(new Date(year, month - 1, day + 1))
}

// en-US months, because en-GB writes September as "Sept".
const MONTH = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short", timeZone: "UTC" })
const LOCAL_MONTH = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short" })
const WEEKDAY = new Intl.DateTimeFormat(formatLocale("en-US"), { weekday: "short" })
const HOUR = new Intl.DateTimeFormat(formatLocale("en-GB"), { hour: "2-digit", minute: "2-digit" })

// An intraday point's time in the browser's time zone: "Fri 6 Sep, 14:20".
export function formatPointTime(iso: string): string {
  const date = new Date(iso)
  return `${WEEKDAY.format(date)} ${formatDayOfMonth(date.getDate())} ${LOCAL_MONTH.format(date)}, ${HOUR.format(date)}`
}

// Axis labels for daily dates: years across long ranges, months across a few months, else days.
// `ticks` are the indexes worth labelling; the chart thins them to fit.
export function dayAxis(dates: string[]): { labels: string[]; ticks: number[] } {
  if (!dates.length) return { labels: [], ticks: [] }
  const first = Date.parse(`${dates[0]}T00:00:00Z`)
  const last = Date.parse(`${dates[dates.length - 1]}T00:00:00Z`)
  const spanDays = (last - first) / 86_400_000
  const unit = spanDays > 3 * 366 ? "year" : spanDays > 62 ? "month" : "day"
  const labels = dates.map((date) => {
    const parsed = new Date(`${date}T00:00:00Z`)
    if (unit === "year") return String(parsed.getUTCFullYear())
    // Past a year, January names its year so repeated months stay apart.
    if (unit === "month") return spanDays > 366 && parsed.getUTCMonth() === 0 ? String(parsed.getUTCFullYear()) : MONTH.format(parsed)
    return `${formatDayOfMonth(parsed.getUTCDate())} ${MONTH.format(parsed)}`
  })
  // Days every week from the first, or every day across a week or so; months and years where a new
  // one starts.
  const everyDay = spanDays < 10
  const ticks = dates
    .map((_, index) => index)
    .filter((index) => (unit === "day" ? everyDay || index % 7 === 0 : index > 0 && labels[index] !== labels[index - 1]))
  return { labels, ticks }
}

// Axis labels for intraday times: hours within a day, weekdays across several days.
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

// At most about `max` of the points, evenly spaced, always with the last and those `keep` names:
// long ranges stay light to draw, and every drawn point is a real one.
export function thinned<T>(points: T[], max = 600, keep?: (index: number) => boolean): T[] {
  if (points.length <= max) return points
  const step = Math.ceil(points.length / max)
  return points.filter((_, index) => index % step === 0 || index === points.length - 1 || keep?.(index))
}
