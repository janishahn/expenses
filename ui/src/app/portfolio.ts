import { useQuery, type QueryClient } from "@tanstack/react-query"
import { apiFetch } from "./api"
import type {
  PortfolioAccount,
  PortfolioHolding,
  PortfolioHoldings,
  PortfolioInstrument,
  PortfolioTransaction,
  PortfolioTransactionKind,
} from "./api-types"

// Every portfolio query starts with this key, so one invalidation refreshes them all after a change.
export const PORTFOLIO_KEY = ["portfolio"] as const

export function invalidatePortfolio(queryClient: QueryClient): Promise<void> {
  return queryClient.invalidateQueries({ queryKey: PORTFOLIO_KEY })
}

export const BOOKING_KIND_LABEL: Record<PortfolioTransactionKind, string> = {
  buy: "Buy",
  sell: "Sell",
  dividend: "Dividend",
  fee: "Fee",
  tax: "Tax",
  transfer_in: "Transfer in",
  transfer_out: "Transfer out",
  split: "Split",
}

export const INSTRUMENT_KIND_LABEL: Record<NonNullable<PortfolioInstrument["kind"]>, string> = {
  stock: "Stock",
  etf: "ETF",
  fund: "Fund",
  etc: "ETC",
  other: "Other",
}

// A security's name until symbol lookup finds one: its ISIN.
export function instrumentName(instrument: Pick<PortfolioInstrument, "name" | "isin">): string {
  return instrument.name ?? instrument.isin
}

// A security's palette slot (1–8), the same on every page; two securities may share one.
export function instrumentSlot(instrument: Pick<PortfolioInstrument, "id">): number {
  return ((instrument.id - 1) % 8) + 1
}

// The name of a depot, or of a booking's depot.
export function depotName(accounts: PortfolioAccount[] | undefined, accountId: number): string {
  return accounts?.find((account) => account.id === accountId)?.name ?? "Depot"
}

// A booking's name in a list: its security, or for a fee or tax without one, its depot.
export function bookingTitle(booking: PortfolioTransaction, accounts: PortfolioAccount[] | undefined): string {
  return booking.instrument ? instrumentName(booking.instrument) : depotName(accounts, booking.account_id)
}

// The depot a new booking or import most likely goes to: the latest booking's, else the first active one.
export function likelyDepot(bookings: PortfolioTransaction[] | undefined, accounts: PortfolioAccount[] | undefined): number | null {
  return bookings?.[0]?.account_id ?? accounts?.find((account) => !account.archived_at)?.id ?? null
}

export function holdingPath(instrumentId: number): string {
  return `/portfolio/holdings/${instrumentId}`
}

export function useDepots() {
  return useQuery({
    queryKey: [...PORTFOLIO_KEY, "accounts"],
    queryFn: () => apiFetch<{ accounts: PortfolioAccount[] }>("/api/portfolio/accounts"),
    select: (data) => data.accounts,
  })
}

export function useHoldings() {
  return useQuery({
    queryKey: [...PORTFOLIO_KEY, "holdings"],
    queryFn: () => apiFetch<PortfolioHoldings>("/api/portfolio/holdings"),
  })
}

// Every booking, newest first; filtered by depot or security when given.
export function useBookings(filter: { accountId?: number; instrumentId?: number } = {}) {
  const params = new URLSearchParams()
  if (filter.accountId !== undefined) params.set("account_id", String(filter.accountId))
  if (filter.instrumentId !== undefined) params.set("instrument_id", String(filter.instrumentId))
  const query = params.toString()
  return useQuery({
    queryKey: [...PORTFOLIO_KEY, "transactions", query],
    queryFn: () =>
      apiFetch<{ transactions: PortfolioTransaction[] }>(`/api/portfolio/transactions${query ? `?${query}` : ""}`),
    select: (data) => data.transactions,
  })
}

// The securities a user's bookings name, by name; also those sold off, which holdings leave out.
export function bookedInstruments(bookings: PortfolioTransaction[] | undefined): PortfolioInstrument[] {
  const byId = new Map<number, PortfolioInstrument>()
  for (const booking of bookings ?? []) {
    if (booking.instrument) byId.set(booking.instrument.id, booking.instrument)
  }
  return [...byId.values()].sort((a, b) => instrumentName(a).localeCompare(instrumentName(b)))
}

const PLAIN_DECIMAL = /^(\d+([.,]\d+)?|[.,]\d+)$/
const GERMAN_GROUPED = /^\d{1,3}(\.\d{3})+(,\d+)?$/
const ENGLISH_GROUPED = /^\d{1,3}(,\d{3})+(\.\d+)?$/
// One separator before exactly three digits reads as a thousand or as a fraction.
const AMBIGUOUS_DECIMAL = /^[1-9]\d{0,2}[.,]\d{3}$/

// A positive number typed in German (1.234,5) or English (1,234.5) notation, as an exact whole
// count of 10^-places units: shares in 1e-8, prices in micros. String math, so no float error.
// "1,500" is refused as ambiguous, as in the generic CSV import.
export function parseDecimalUnits(raw: string, places: number): number | "ambiguous" | "precision" | null {
  const clean = raw.replace(/\s/g, "")
  if (AMBIGUOUS_DECIMAL.test(clean)) return "ambiguous"
  let parts: string[]
  if (PLAIN_DECIMAL.test(clean)) parts = clean.split(/[.,]/)
  else if (GERMAN_GROUPED.test(clean)) parts = clean.replace(/\./g, "").split(",")
  else if (ENGLISH_GROUPED.test(clean)) parts = clean.replace(/,/g, "").split(".")
  else return null
  const [whole, fraction = ""] = parts
  if (fraction.replace(/0+$/, "").length > places) return "precision"
  const units = Number(`${whole || "0"}${fraction.padEnd(places, "0").slice(0, places)}`)
  return Number.isSafeInteger(units) ? units : null
}

// Units of 10^-places as a field value, "1234,5678", that parseDecimalUnits reads back the same:
// three decimals after a small whole part gain a zero ("1,1250"), since "1,125" is ambiguous.
export function decimalUnitsInput(units: number, places: number): string {
  const digits = String(units).padStart(places + 1, "0")
  const whole = digits.slice(0, -places)
  const fraction = digits.slice(-places).replace(/0+$/, "")
  if (!fraction) return whole
  return `${whole},${fraction.length === 3 && whole !== "0" && whole.length <= 3 ? `${fraction}0` : fraction}`
}

// Shares × price in cents, rounded half up; the product of 1e-8 shares and micros passes 2^53.
export function marketValueCents(quantityE8: number, priceMicros: number): number {
  return Number((BigInt(quantityE8) * BigInt(priceMicros) + 500_000_000_000n) / 1_000_000_000_000n)
}

// Today in the browser's time zone, as YYYY-MM-DD.
export function localIsoDate(date = new Date()): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`
}

// A holding's price change since the price before, as a percentage of the earlier value. None for
// a stale price, whose change is not today's.
export function dayChangePercent(holding: Pick<PortfolioHolding, "value_cents" | "day_change_cents" | "price">): number | null {
  if (holding.day_change_cents === null || holding.price.stale) return null
  const before = holding.value_cents - holding.day_change_cents
  return before > 0 ? (holding.day_change_cents / before) * 100 : null
}

// A decimal typed by the user as an integer of `places` decimal places, exactly: "238,15" with 6
// places is 238150000. Commas are decimal marks and dots group thousands; a lone dot is a decimal
// mark unless it reads as grouping ("1.500"), which is ambiguous and refused. None when the text is
// not a non-negative number or has more decimals than `places`.
export function parseScaled(raw: string, places: number): number | null {
  // \s covers the no-break spaces of grouped figures.
  let text = raw.replace(/[\s€]/g, "")
  if (text.includes(",")) text = text.replace(/\./g, "").replace(",", ".")
  else if (/^\d{1,3}(\.\d{3})+$/.test(text)) return null
  const match = /^(\d+)(?:\.(\d*))?$/.exec(text)
  if (!match) return null
  const fraction = match[2] ?? ""
  if (fraction.length > places) return null
  const scaled = Number(`${match[1]}${fraction.padEnd(places, "0")}`)
  return Number.isSafeInteger(scaled) ? scaled : null
}
