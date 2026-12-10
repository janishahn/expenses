import { formatLocale, language, t } from "../i18n/messages"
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

const PERCENT_TENTHS = new Intl.NumberFormat("de-DE", { minimumFractionDigits: 1, maximumFractionDigits: 1 })

// "43 %", "−5 %", with a no-break space before the percent sign; `signed` marks increases with "+".
// A share that is not zero but rounds to it reads "<1 %". `tenths` keeps one decimal, for
// returns and price changes: "+0,6 %".
export function formatPercent(percent: number, { signed = false, share = false, tenths = false } = {}): string {
  const rounded = tenths ? Math.round(percent * 10) / 10 : Math.round(percent)
  if (share && rounded === 0 && percent > 0) return `<1${NBSP}%`
  const figure = tenths ? PERCENT_TENTHS.format(Math.abs(rounded)).replace(/\./g, GROUP) : formatCount(Math.abs(rounded))
  const magnitude = `${figure}${NBSP}%`
  return signed ? formatSigned(rounded, magnitude) : `${rounded < 0 ? MINUS : ""}${magnitude}`
}

// A difference of two percentages in percentage points, to one decimal: "+5,0 pp", "−23,2 pp".
export function formatPoints(points: number): string {
  return formatPercent(points, { signed: true, tenths: true }).replace(`${NBSP}%`, `${NBSP}pp`)
}

// Shares, from units of 1e-8, exact: "217,6971", "1 200", "0,00125".
const QUANTITY_FORMAT = new Intl.NumberFormat("de-DE", { maximumFractionDigits: 8 })
export function formatQuantity(quantityE8: number): string {
  const fraction = Math.abs(quantityE8 % 1e8)
  const whole = Math.abs(quantityE8 - (quantityE8 % 1e8)) / 1e8
  const decimals = fraction ? `,${String(fraction).padStart(8, "0").replace(/0+$/, "")}` : ""
  const sign = quantityE8 < 0 ? MINUS : ""
  return `${sign}${QUANTITY_FORMAT.format(whole).replace(/\./g, GROUP)}${decimals}`
}

const CURRENCY_SYMBOL: Record<string, string> = { EUR: "€", USD: "$", HKD: "HK$", GBP: "£" }

// A currency's symbol, or its code when it has no common one: "$", "CHF".
export function currencySymbol(code: string): string {
  return CURRENCY_SYMBOL[code] ?? code
}

// A price per share, from micros (1e-6 of the currency), exact with at least two decimals:
// "104,82 €", "0,3125 €", "47 486,91 $".
export function formatPrice(priceMicros: number, currency = "EUR"): string {
  const cents = Math.trunc(priceMicros / 10_000)
  const rest = priceMicros % 10_000
  const extra = rest ? String(rest).padStart(4, "0").replace(/0+$/, "") : ""
  const [euros, decimals] = formatCurrency(cents).split(",")
  return `${euros},${decimals}${extra}${NBSP}${currencySymbol(currency)}`
}

// For tooltips, table cells and accessible names: masked while privacy mode is on.
export function formatPricePrivate(priceMicros: number): string {
  return isPrivacyOn() ? `••••${NBSP}€` : formatPrice(priceMicros)
}

// A security's quoted time, "15:42", from an ISO date-time in the server's offset.
export function formatClockTime(isoDateTime: string): string {
  return new Intl.DateTimeFormat("de-DE", { hour: "2-digit", minute: "2-digit" }).format(new Date(isoDateTime))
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
const SHORT_MONTH = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short", timeZone: "UTC" })

function dateParts(isoDate: string) {
  const date = new Date(`${isoDate}T00:00:00Z`)
  return { day: date.getUTCDate(), month: SHORT_MONTH.format(date), year: date.getUTCFullYear() }
}

export function formatDayOfMonth(day: number): string {
  return language === "de" ? `${day}.` : String(day)
}

// "12 Oct 2026" from an ISO date or date-time.
export function formatShortDate(iso: string): string {
  const { day, month, year } = dateParts(iso.slice(0, 10))
  return `${formatDayOfMonth(day)} ${month} ${year}`
}

// A date that never breaks across lines: "3 Mar 2026".
export function formatUnbrokenDate(iso: string): string {
  return formatShortDate(iso).replace(/ /g, NBSP)
}

// A window in words: "from 3 Mar 2026 to 9 Apr 2026", or "on 3 Mar 2026" for one day.
export function formatFromTo(start: string, end: string): string {
  return start === end ? t("on {date}", { date: formatUnbrokenDate(start) }) : t("from {start} to {end}", { start: formatUnbrokenDate(start), end: formatUnbrokenDate(end) })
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
  if (a.month === b.month && a.year === b.year) return `${a.day === b.day ? formatDayOfMonth(a.day) : `${formatDayOfMonth(a.day)}–${formatDayOfMonth(b.day)}`} ${b.month}${suffix}`
  const startYear = a.year === b.year ? "" : ` ${a.year}`
  return `${formatDayOfMonth(a.day)} ${a.month}${startYear} – ${formatDayOfMonth(b.day)} ${b.month}${suffix}`
}

// The forecast's p10–p90 band.
export const RANGE_LABEL = t("{percent} range", { percent: formatPercent(80) })

// "1 – 20 Apr 2026", "28 Mar – 3 Apr 2026", "28 Dec 2025 – 3 Jan 2026".
export function formatDateRange(start: string, end: string): string {
  const a = dateParts(start)
  const b = dateParts(end)
  const tail = `${formatDayOfMonth(b.day)} ${b.month} ${b.year}`
  if (start === end) return tail
  if (a.year !== b.year) return `${formatDayOfMonth(a.day)} ${a.month} ${a.year} – ${tail}`
  if (a.month !== b.month) return `${formatDayOfMonth(a.day)} ${a.month} – ${tail}`
  return `${formatDayOfMonth(a.day)} – ${tail}`
}
