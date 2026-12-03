import { useQuery, type QueryClient } from "@tanstack/react-query"
import { apiFetch } from "./api"
import type {
  PortfolioAccount,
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
