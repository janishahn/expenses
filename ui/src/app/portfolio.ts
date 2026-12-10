import { t } from "../i18n/messages"
import { useQueries, useQuery, type QueryClient } from "@tanstack/react-query"
import { useLocation, useNavigate, useSearchParams } from "react-router-dom"
import { apiFetch } from "./api"
import { formatCount } from "./format"
import { announcePortfolioChange, shortDateLabel } from "./transactions"
import type {
  PortfolioAccount,
  PortfolioDerivedEntry,
  PortfolioPreferences,
  PortfolioHolding,
  PortfolioHoldings,
  PortfolioInstrument,
  PortfolioSnapshot,
  PortfolioTransaction,
  PortfolioTransactionKind,
} from "./api-types"

// Every portfolio query starts with this key, so one invalidation refreshes them all after a
// change, here and in the app's other tabs.
export const PORTFOLIO_KEY = ["portfolio"] as const

export function invalidatePortfolio(queryClient: QueryClient): Promise<void> {
  announcePortfolioChange()
  return queryClient.invalidateQueries({ queryKey: PORTFOLIO_KEY })
}

// The server looks up a new security, and fetches the prices a backdated booking or a new benchmark
// needs, after it answers, and the API does not say when that is done. So the portfolio refreshes a
// few times while that usually finishes. One schedule runs at a time: a later save restarts it.
let lookupRefreshes: number[] = []
export function refreshAfterLookup(queryClient: QueryClient): void {
  for (const timer of lookupRefreshes) window.clearTimeout(timer)
  lookupRefreshes = [3_000, 10_000, 30_000].map((delay) => window.setTimeout(() => void invalidatePortfolio(queryClient), delay))
}

export const BOOKING_KIND_LABEL: Record<PortfolioTransactionKind, string> = {
  buy: t("Buy"),
  sell: t("Sell"),
  dividend: t("Dividend"),
  fee: t("Fee"),
  tax: t("Tax"),
  transfer_in: t("Shares transferred in"),
  transfer_out: t("Shares transferred out"),
  split: t("Split"),
}

export const INSTRUMENT_KIND_LABEL: Record<NonNullable<PortfolioInstrument["kind"]>, string> = {
  stock: t("Stock"),
  etf: "ETF",
  fund: t("Fund"),
  etc: "ETC",
  other: t("Other"),
}

// A security's name until symbol lookup finds one: its ISIN.
export function instrumentName(instrument: Pick<PortfolioInstrument, "name" | "isin">): string {
  return instrument.name ?? instrument.isin
}

// A security's palette slot (1–8), the same on every page; two securities may share one.
export function instrumentSlot(instrument: Pick<PortfolioInstrument, "id">): number {
  return ((instrument.id - 1) % 8) + 1
}

// The name of a depot, or of a booking's depot; a paper depot says so wherever it is named.
export function depotName(accounts: PortfolioAccount[] | undefined, accountId: number): string {
  const account = accounts?.find((entry) => entry.id === accountId)
  if (!account) return t("Depot")
  return account.kind === "paper" ? t("{name} (paper)", { name: account.name }) : account.name
}

// A booking's name in a list: its security, or for a fee or tax without one, its depot.
export function bookingTitle(booking: PortfolioTransaction, accounts: PortfolioAccount[] | undefined): string {
  return booking.instrument ? instrumentName(booking.instrument) : depotName(accounts, booking.account_id)
}

// The depot a new booking or import most likely goes to: `preferred` (such as the depot a list is
// filtered to) while it is active, else the latest booking's while it is an active real depot, else
// the first of those. A paper depot is only ever chosen on purpose.
export function likelyDepot(
  bookings: PortfolioTransaction[] | undefined,
  accounts: PortfolioAccount[] | undefined,
  preferred: number | null = null
): number | null {
  const active = (accounts ?? []).filter((account) => !account.archived_at)
  if (active.some((account) => account.id === preferred)) return preferred
  const real = active.filter((account) => account.kind === "real")
  const latest = bookings?.[0]?.account_id
  return real.find((account) => account.id === latest)?.id ?? real[0]?.id ?? null
}

// A holding's page, within one depot when given; else across the real depots.
export function holdingPath(instrumentId: number, depotId: number | null = null): string {
  return `/portfolio/holdings/${instrumentId}${depotId === null ? "" : `?depot=${depotId}`}`
}

// The depots the portfolio's figures cover, from the page's `depot` parameter: one depot (real or
// paper), or null for every real depot. An id that is not one of the user's depots counts as none.
export function useDepotScope(): { depotId: number | null; setDepotId: (id: number | null) => void } {
  const [searchParams, setSearchParams] = useSearchParams()
  const depots = useDepots()
  const requested = Number(searchParams.get("depot")) || null
  const depotId = depots.data?.some((depot) => depot.id === requested) ? requested : null
  const setDepotId = (id: number | null) => {
    const params = new URLSearchParams(searchParams)
    if (id === null) params.delete("depot")
    else params.set("depot", String(id))
    setSearchParams(params, { replace: true })
  }
  return { depotId, setDepotId }
}

// The query parameter that scopes an analytics request to one depot.
export function scopeParam(depotId: number | null): string {
  return depotId === null ? "" : `depot_id=${depotId}`
}

// Opens a holding, remembering the portfolio view it came from for the holding's breadcrumb.
export function useOpenHolding(): (path: string) => void {
  const navigate = useNavigate()
  const location = useLocation()
  return (path) => void navigate(path, { state: { from: `${location.pathname}${location.search}` } })
}

// The portfolio view a holding was opened from, such as the closed list, else `fallback`.
export function useHoldingParent(fallback = "/portfolio"): { label: string; to: string } {
  const from = (useLocation().state as { from?: unknown } | null)?.from
  return { label: t("Portfolio"), to: typeof from === "string" && from.startsWith("/portfolio") ? from : fallback }
}

export function useDepots() {
  return useQuery({
    queryKey: [...PORTFOLIO_KEY, "accounts"],
    queryFn: () => apiFetch<{ accounts: PortfolioAccount[] }>("/api/portfolio/accounts"),
    select: (data) => data.accounts,
  })
}

// The holdings of one depot, or of every real depot for null.
export function useHoldings(depotId: number | null = null) {
  return useQuery({
    queryKey: [...PORTFOLIO_KEY, "holdings", depotId],
    queryFn: () => apiFetch<PortfolioHoldings>(`/api/portfolio/holdings${depotId === null ? "" : `?${scopeParam(depotId)}`}`),
    // Another depot's holdings never stand in while these load.
    placeholderData: undefined,
  })
}

// Every booking, newest first; filtered by depot or security, or only the newest `limit`, when given.
export function useBookings(filter: { accountId?: number; instrumentId?: number; limit?: number } = {}) {
  const params = new URLSearchParams()
  if (filter.accountId !== undefined) params.set("account_id", String(filter.accountId))
  if (filter.instrumentId !== undefined) params.set("instrument_id", String(filter.instrumentId))
  if (filter.limit !== undefined) params.set("limit", String(filter.limit))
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

// Units of 10^-places as a field value that parseScaled reads back the same: "1234,5678".
export function decimalUnitsInput(units: number, places: number): string {
  const digits = String(units).padStart(places + 1, "0")
  const fraction = digits.slice(-places).replace(/0+$/, "")
  return fraction ? `${digits.slice(0, -places)},${fraction}` : digits.slice(0, -places)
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

// Names the day of a price change: "today", or the date of the latest price, such as before the
// market opens.
export function changeDay(priceDates: string[]): string {
  const latest = priceDates.reduce((last, date) => (date > last ? date : last), "")
  return !latest || latest === localIsoDate() ? t("today") : t("on {date}", { date: shortDateLabel(latest) })
}

// A decimal typed by the user as an integer of `places` decimal places, exactly: "238,15" with 6
// places is 238150000. With both marks, the last is the decimal mark and the other groups thousands
// ("1.234,56", "1,234.56"); a lone comma is a decimal mark, and so is a lone dot unless it reads as
// grouping ("1.500"), which is ambiguous and refused. None when the text is not a non-negative number
// or has more decimals than `places`.
export function parseScaled(raw: string, places: number): number | null {
  // \s covers the no-break spaces of grouped figures.
  let text = raw.replace(/[\s€]/g, "")
  const comma = text.lastIndexOf(",")
  const dot = text.lastIndexOf(".")
  if (comma >= 0 && dot > comma) text = text.replace(/,/g, "")
  else if (comma >= 0) text = text.replace(/\./g, "").replace(",", ".")
  else if (/^\d{1,3}(\.\d{3})+$/.test(text)) return null
  const match = /^(\d+)(?:\.(\d*))?$/.exec(text)
  if (!match) return null
  const fraction = match[2] ?? ""
  if (fraction.length > places) return null
  const scaled = Number(`${match[1]}${fraction.padEnd(places, "0")}`)
  return Number.isSafeInteger(scaled) ? scaled : null
}

// The comparison ETFs on offer. Each is accumulating, so its price includes its dividends.
export const BENCHMARK_PRESETS = [
  { isin: "IE00B4L5Y983", label: t("MSCI World (EUNL)") },
  { isin: "IE00B6R52259", label: t("MSCI ACWI (IUSQ)") },
  { isin: "IE00B5BMR087", label: t("S&P 500 (SXR8)") },
  { isin: "DE0005933931", label: t("DAX (EXS1)") },
  { isin: "IE00B53L3W79", label: t("EURO STOXX 50 (SXRT)") },
] as const

// The comparison security's name in a legend: its preset label, else its own name.
export function benchmarkName(instrument: Pick<PortfolioInstrument, "isin" | "name">): string {
  return BENCHMARK_PRESETS.find((preset) => preset.isin === instrument.isin)?.label ?? instrumentName(instrument)
}

// The user's portfolio preferences, such as the comparison ETF.
export function usePreferences() {
  return useQuery({
    queryKey: [...PORTFOLIO_KEY, "preferences"],
    queryFn: () => apiFetch<PortfolioPreferences>("/api/portfolio/preferences"),
  })
}

// Holdings without any price count as nothing in a total, so a figure that leaves them out says so.
export const unpricedText = (count: number) => count === 1 ? t("Excludes 1 unpriced holding") : t("Excludes {count} unpriced holdings", { count: formatCount(count) })

// What the ledger derives from the bank's holdings files and from sales of shares never booked.
// Derived entries are never stored or edited; a booking that explains one makes it go away.
export const DERIVED_LABEL: Record<PortfolioDerivedEntry["reason"], string> = {
  starting_balance: t("Starting balance"),
  not_in_history: t("Not in your history"),
  not_at_bank: t("No longer at the bank"),
  missing_shares: t("Shares missing before this sale"),
}

// The holdings files and derived entries of the given depots, one request per depot, so paper
// depots are covered too. Loading until every depot has answered.
export function useCorrections(depotIds: number[]): {
  snapshots: PortfolioSnapshot[]
  entries: PortfolioDerivedEntry[]
  isLoading: boolean
  isError: boolean
} {
  const queries = useQueries({
    queries: depotIds.flatMap((id) => [
      {
        queryKey: [...PORTFOLIO_KEY, "snapshots", id],
        queryFn: () => apiFetch<{ snapshots: PortfolioSnapshot[] }>(`/api/portfolio/accounts/${id}/snapshots`),
      },
      {
        queryKey: [...PORTFOLIO_KEY, "derived-entries", id],
        queryFn: () => apiFetch<{ entries: PortfolioDerivedEntry[] }>(`/api/portfolio/derived-entries?depot_id=${id}`),
      },
    ]),
  })
  const snapshots: PortfolioSnapshot[] = []
  const entries: PortfolioDerivedEntry[] = []
  for (const query of queries) {
    if (!query.data) continue
    if ("snapshots" in query.data) snapshots.push(...query.data.snapshots)
    else entries.push(...query.data.entries)
  }
  return {
    snapshots,
    entries,
    isLoading: queries.some((query) => query.isLoading),
    isError: queries.some((query) => query.isError),
  }
}

// The entries that ask for a booking: all but starting balances, which a holdings file explains.
export function missingBookings(entries: PortfolioDerivedEntry[]): PortfolioDerivedEntry[] {
  return entries.filter((entry) => entry.reason !== "starting_balance")
}

// A realized total leaves out sales of shares never booked, whose cost is unknown, and says so.
export const unknownCostText = (count: number) => count === 1 ? t("Leaves out 1 sale with unknown cost") : t("Leaves out {count} sales with unknown cost", { count: formatCount(count) })

export const salesCountText = (count: number) => count === 1 ? t("1 sale") : t("{count} sales", { count: formatCount(count) })
