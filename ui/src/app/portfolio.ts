import { useQuery, type QueryClient } from "@tanstack/react-query"
import { apiFetch } from "./api"
import { shortDateLabel } from "./transactions"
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

// Names the day of a price change: "today", or the date of the latest price, such as before the
// market opens.
export function changeDay(priceDates: string[]): string {
  const latest = priceDates.reduce((last, date) => (date > last ? date : last), "")
  return !latest || latest === localIsoDate() ? "today" : `on ${shortDateLabel(latest)}`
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
