import { isPrivacyOn } from "./privacy"

const CURRENCY_FORMAT_WITH_CENTS = new Intl.NumberFormat("de-DE", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})
const CURRENCY_FORMAT_NO_CENTS = new Intl.NumberFormat("de-DE", {
  minimumFractionDigits: 0,
  maximumFractionDigits: 0,
})

const COUNT_FORMAT = new Intl.NumberFormat("de-DE", { maximumFractionDigits: 0 })

// Thousands are grouped with a narrow no-break space, so a figure never wraps inside.
const GROUP = "\u202f"
// A no-break space keeps a currency or percent sign on the line of its figure.
const NBSP = "\u00a0"
const MINUS = "\u2212"

// Whole counts group thousands like amounts.
export function formatCount(value: number): string {
  return COUNT_FORMAT.format(value).replace(/\./g, GROUP)
}

// A sign attached to its figure: a true minus for negatives and decreases, "+" for
// positives and increases, none at zero. "−4,20 €", "+3 050,00 €", "+12 %".
export function formatSigned(value: number, magnitude: string): string {
  return `${value < 0 ? MINUS : value > 0 ? "+" : ""}${magnitude}`
}

// "43 %", "−5 %", with a no-break space before the percent sign; `signed` marks increases with "+".
// A share that is not zero but rounds to it reads "<1 %".
export function formatPercent(percent: number, { signed = false, share = false } = {}): string {
  const rounded = Math.round(percent)
  if (share && rounded === 0 && percent > 0) return `<1${NBSP}%`
  const magnitude = `${formatCount(Math.abs(rounded))}${NBSP}%`
  return signed ? formatSigned(rounded, magnitude) : `${rounded < 0 ? MINUS : ""}${magnitude}`
}

const RATIO_FORMAT = new Intl.NumberFormat("de-DE", { minimumFractionDigits: 2, maximumFractionDigits: 2 })

// "0,59×": how fast something runs against an even pace.
export function formatRatio(ratio: number): string {
  return `${RATIO_FORMAT.format(ratio)}×`
}

// An amount typed into a field: "12,50", without grouping.
export function formatAmountInput(cents: number): string {
  return (cents / 100).toFixed(2).replace(".", ",")
}

export function formatCurrency(cents: number, includeCents = true): string {
  const formatter = includeCents
    ? CURRENCY_FORMAT_WITH_CENTS
    : CURRENCY_FORMAT_NO_CENTS
  return formatter.format(cents / 100).replace(/\./g, GROUP)
}

export function formatEuroDate(isoDate: string): string {
  if (!isoDate) return ""
  const [year, month, day] = isoDate.split("-")
  if (!year || !month || !day) return isoDate
  return `${day}.${month}.${year}`
}

export function formatEuroDateTime(isoDateTime: string): string {
  if (!isoDateTime) return ""
  const [datePart, timePart] = isoDateTime.split("T")
  if (!datePart) return isoDateTime
  const date = formatEuroDate(datePart)
  if (!timePart) return date
  return `${date} ${timePart.slice(0, 5)}`
}

export function formatFileSize(sizeBytes: number): string {
  if (sizeBytes >= 1024 ** 3) {
    return `${(sizeBytes / 1024 ** 3).toFixed(1)} GB`
  }
  if (sizeBytes >= 1024 ** 2) {
    return `${(sizeBytes / 1024 ** 2).toFixed(1)} MB`
  }
  if (sizeBytes >= 1024) {
    return `${(sizeBytes / 1024).toFixed(1)} KB`
  }
  return `${sizeBytes} B`
}

export function formatCoordinate(value: number): string {
  return value.toFixed(6)
}

// expense: ink, no sign. income: income tone with "+". signed: "+"/"−" by value, none at zero.
// balance: "−" only when negative. Expenses are never red.
export type AmountKind = "expense" | "income" | "signed" | "balance"

// The value a figure shows: whole euros that round to zero carry no sign, so −0,40 € reads "0 €", never "−0 €".
export function shownValue(cents: number, decimals: boolean): number {
  return decimals || Math.round(Math.abs(cents) / 100) > 0 ? cents : 0
}

export function formatAmount(cents: number, kind: AmountKind = "balance", decimals = true, symbol = "€"): string {
  const value = formatCurrency(Math.abs(cents), decimals)
  const amount = `${value}${NBSP}${symbol}`
  const shown = shownValue(cents, decimals)
  if (kind === "income") return formatSigned(1, amount)
  if (kind === "signed") return formatSigned(shown, amount)
  if (kind === "balance") return formatSigned(Math.min(shown, 0), amount)
  return amount
}

// For tooltips, table cells and accessible names: masked while privacy mode is on.
export function formatAmountPrivate(cents: number, kind: AmountKind = "balance", decimals = true, symbol = "€"): string {
  return isPrivacyOn() ? `••••${NBSP}${symbol}` : formatAmount(cents, kind, decimals, symbol)
}

// en-US, because en-GB writes September as "Sept".
const SHORT_MONTH = new Intl.DateTimeFormat("en-US", { month: "short", timeZone: "UTC" })

function dateParts(isoDate: string) {
  const date = new Date(`${isoDate}T00:00:00Z`)
  return { day: date.getUTCDate(), month: SHORT_MONTH.format(date), year: date.getUTCFullYear() }
}

// "12 Oct 2026" from an ISO date or date-time.
export function formatShortDate(iso: string): string {
  const { day, month, year } = dateParts(iso.slice(0, 10))
  return `${day} ${month} ${year}`
}

// "12 Oct 2026, 14:20" from an ISO date-time, with the time as stored.
export function formatShortDateTime(iso: string): string {
  const time = iso.slice(11, 16)
  return time ? `${formatShortDate(iso)}, ${time}` : formatShortDate(iso)
}

// The window a change compares with: "Nov" for a whole month, "1–2 Nov" for part of one,
// "28 Oct – 3 Nov" across two, with the year when it differs from `year`: "3–9 Nov 2025".
export function formatComparisonWindow(start: string, end: string, year: number): string {
  const a = dateParts(start)
  const b = dateParts(end)
  const suffix = b.year === year ? "" : ` ${b.year}`
  const nextDay = dateParts(new Date(Date.parse(`${end}T00:00:00Z`) + 86_400_000).toISOString().slice(0, 10))
  if (a.day === 1 && nextDay.day === 1 && a.month === b.month && a.year === b.year) return `${a.month}${suffix}`
  if (a.month === b.month && a.year === b.year) return `${a.day === b.day ? a.day : `${a.day}–${b.day}`} ${b.month}${suffix}`
  const startYear = a.year === b.year ? "" : ` ${a.year}`
  return `${a.day} ${a.month}${startYear} – ${b.day} ${b.month}${suffix}`
}

// The forecast's p10–p90 band.
export const RANGE_LABEL = `${formatPercent(80)} range`

// "1 – 20 Apr 2026", "28 Mar – 3 Apr 2026", "28 Dec 2025 – 3 Jan 2026".
export function formatDateRange(start: string, end: string): string {
  const a = dateParts(start)
  const b = dateParts(end)
  const tail = `${b.day} ${b.month} ${b.year}`
  if (a.year !== b.year) return `${a.day} ${a.month} ${a.year} – ${tail}`
  if (a.month !== b.month) return `${a.day} ${a.month} – ${tail}`
  return `${a.day} – ${tail}`
}
