import { t } from "../i18n/messages"
import { queryOptions, useQueries, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query"
import { useLocation, useNavigate, useSearchParams } from "react-router-dom"
import { apiFetch, isApiErrorStatus } from "./api"
import { formatCount } from "./format"
import { announcePortfolioChange, shortDateLabel } from "./transactions"
import type {
  PortfolioAccount,
  PortfolioDerivedEntry,
  PortfolioNetWorth,
  PortfolioPreferences,
  PortfolioRefreshStatus,
  PortfolioHolding,
  PortfolioHoldings,
  PortfolioInstrument,
  PortfolioSnapshot,
  PortfolioTransaction,
  PortfolioTransactionKind,
} from "./api-types"

export const PORTFOLIO_KEY = ["portfolio"] as const

export function invalidatePortfolio(queryClient: QueryClient): Promise<void> {
  announcePortfolioChange()
  return queryClient.invalidateQueries({ queryKey: PORTFOLIO_KEY })
}

const REFRESH_KEY = ["portfolio-refresh"] as const
const REFRESH_FAILURES_BEFORE_GIVING_UP = 5

type PortfolioRefreshWatch = PortfolioRefreshStatus & { failedPolls: number }

export function watchPortfolioRefresh(queryClient: QueryClient): void {
  queryClient.setQueryData<PortfolioRefreshWatch>(REFRESH_KEY, { refreshing: true, failedPolls: 0 })
  void queryClient.invalidateQueries({ queryKey: REFRESH_KEY })
}

export function usePortfolioRefresh(enabled: boolean): void {
  const queryClient = useQueryClient()
  useQuery({
    queryKey: REFRESH_KEY,
    queryFn: async (): Promise<PortfolioRefreshWatch> => {
      const previous = queryClient.getQueryData<PortfolioRefreshWatch>(REFRESH_KEY)
      let status: PortfolioRefreshStatus
      try {
        status = await apiFetch<PortfolioRefreshStatus>("/api/portfolio/refresh-status")
      } catch (error) {
        if (isApiErrorStatus(error, 401)) throw error
        const failedPolls = (previous?.failedPolls ?? 0) + 1
        if (failedPolls < REFRESH_FAILURES_BEFORE_GIVING_UP) return { refreshing: previous?.refreshing ?? false, failedPolls }
        status = { refreshing: false }
      }
      if (!status.refreshing && previous?.refreshing) void invalidatePortfolio(queryClient)
      return { ...status, failedPolls: 0 }
    },
    retry: false,
    enabled,
    refetchInterval: (query) => (query.state.status !== "error" && query.state.data?.refreshing ? 2_000 : false),
  })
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

export function instrumentName(instrument: Pick<PortfolioInstrument, "name" | "isin">): string {
  return instrument.name ?? instrument.isin
}

export function instrumentSlot(instrument: Pick<PortfolioInstrument, "id">): number {
  return ((instrument.id - 1) % 8) + 1
}

export function depotName(accounts: PortfolioAccount[] | undefined, accountId: number): string {
  const account = accounts?.find((entry) => entry.id === accountId)
  if (!account) return t("Depot")
  return account.kind === "paper" ? t("{name} (paper)", { name: account.name }) : account.name
}

export function bookingTitle(booking: PortfolioTransaction, accounts: PortfolioAccount[] | undefined): string {
  return booking.instrument ? instrumentName(booking.instrument) : depotName(accounts, booking.account_id)
}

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

export function sortedDepots(depots: PortfolioAccount[]): PortfolioAccount[] {
  const rank = (depot: PortfolioAccount) => (depot.kind === "paper" ? 2 : 0) + (depot.archived_at ? 1 : 0)
  return [...depots].sort((a, b) => rank(a) - rank(b))
}

export function canChooseDepot(depots: PortfolioAccount[], depotId: number | null): boolean {
  return depots.length > 1 || depotId !== null || depots.some((depot) => depot.kind === "paper")
}

export function holdingPath(instrumentId: number, depotId: number | null = null): string {
  return `/portfolio/holdings/${instrumentId}${depotId === null ? "" : `?depot=${depotId}`}`
}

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

export function scopeParam(depotId: number | null): string {
  return depotId === null ? "" : `depot_id=${depotId}`
}

export function useOpenHolding(): (path: string) => void {
  const navigate = useNavigate()
  const location = useLocation()
  return (path) => void navigate(path, { state: { from: `${location.pathname}${location.search}` } })
}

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

export function useHoldings(depotId: number | null = null) {
  return useQuery({
    queryKey: [...PORTFOLIO_KEY, "holdings", depotId],
    queryFn: () => apiFetch<PortfolioHoldings>(`/api/portfolio/holdings${depotId === null ? "" : `?${scopeParam(depotId)}`}`),
    placeholderData: undefined,
  })
}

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

export function bookedInstruments(bookings: PortfolioTransaction[] | undefined): PortfolioInstrument[] {
  const byId = new Map<number, PortfolioInstrument>()
  for (const booking of bookings ?? []) {
    if (booking.instrument) byId.set(booking.instrument.id, booking.instrument)
  }
  return [...byId.values()].sort((a, b) => instrumentName(a).localeCompare(instrumentName(b)))
}

export function decimalUnitsInput(units: number, places: number): string {
  const digits = String(units).padStart(places + 1, "0")
  const fraction = digits.slice(-places).replace(/0+$/, "")
  return fraction ? `${digits.slice(0, -places)},${fraction}` : digits.slice(0, -places)
}

export function marketValueCents(quantityE8: number, priceMicros: number): number {
  return Number((BigInt(quantityE8) * BigInt(priceMicros) + 500_000_000_000n) / 1_000_000_000_000n)
}

export function localIsoDate(date = new Date()): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`
}

export function dayChangePercent(holding: Pick<PortfolioHolding, "value_cents" | "day_change_cents" | "price">): number | null {
  if (holding.day_change_cents === null || holding.price.stale) return null
  const before = holding.value_cents - holding.day_change_cents
  return before > 0 ? (holding.day_change_cents / before) * 100 : null
}

export function changeDay(priceDates: string[]): string {
  const latest = priceDates.reduce((last, date) => (date > last ? date : last), "")
  return !latest || latest === localIsoDate() ? t("today") : t("on {date}", { date: shortDateLabel(latest) })
}

export function parseScaled(raw: string, places: number): number | null {
  let text = raw.replace(/[\s€]/g, "")
  const comma = text.lastIndexOf(",")
  const dot = text.lastIndexOf(".")
  if (comma >= 0 && dot >= 0) {
    if (dot > comma) {
      if (!/^\d{1,3}(,\d{3})+\.\d*$/.test(text)) return null
      text = text.replace(/,/g, "")
    } else {
      if (!/^\d{1,3}(\.\d{3})+,\d*$/.test(text)) return null
      text = text.replace(/\./g, "").replace(",", ".")
    }
  } else if (comma >= 0) text = text.replace(",", ".")
  else if (/^\d{1,3}(\.\d{3})+$/.test(text)) return null
  const match = /^(\d+)(?:\.(\d*))?$/.exec(text)
  if (!match) return null
  const fraction = match[2] ?? ""
  if (fraction.length > places) return null
  const scaled = Number(`${match[1]}${fraction.padEnd(places, "0")}`)
  return Number.isSafeInteger(scaled) ? scaled : null
}

export const BENCHMARK_PRESETS = [
  { isin: "IE00B4L5Y983", label: t("MSCI World (EUNL)") },
  { isin: "IE00B6R52259", label: t("MSCI ACWI (IUSQ)") },
  { isin: "IE00B5BMR087", label: t("S&P 500 (SXR8)") },
  { isin: "DE0005933931", label: t("DAX (EXS1)") },
  { isin: "IE00B53L3W79", label: t("EURO STOXX 50 (SXRT)") },
] as const

export function benchmarkName(instrument: Pick<PortfolioInstrument, "isin" | "name">): string {
  return BENCHMARK_PRESETS.find((preset) => preset.isin === instrument.isin)?.label ?? instrumentName(instrument)
}

export const netWorthQuery = queryOptions({
  queryKey: [...PORTFOLIO_KEY, "net-worth"],
  queryFn: () => apiFetch<PortfolioNetWorth>("/api/portfolio/net-worth"),
})

export function usePreferences() {
  return useQuery({
    queryKey: [...PORTFOLIO_KEY, "preferences"],
    queryFn: () => apiFetch<PortfolioPreferences>("/api/portfolio/preferences"),
  })
}

export const unpricedText = (count: number) => count === 1 ? t("Excludes 1 unpriced holding") : t("Excludes {count} unpriced holdings", { count: formatCount(count) })

export const DERIVED_LABEL: Record<PortfolioDerivedEntry["reason"], string> = {
  starting_balance: t("Starting balance"),
  not_in_history: t("Not in your history"),
  not_at_bank: t("No longer at the bank"),
  missing_shares: t("Shares missing before this sale"),
}

export function useCorrections(depotIds: number[]): {
  snapshots: PortfolioSnapshot[]
  entries: PortfolioDerivedEntry[]
  isLoading: boolean
  entriesLoading: boolean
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
    entriesLoading: queries.some((query, index) => index % 2 === 1 && query.isLoading),
    isError: queries.some((query) => query.isError),
  }
}

export function missingBookings(entries: PortfolioDerivedEntry[]): PortfolioDerivedEntry[] {
  return entries.filter((entry) => entry.reason !== "starting_balance")
}

export const unknownCostText = (count: number) => count === 1 ? t("Leaves out 1 sale with unknown cost") : t("Leaves out {count} sales with unknown cost", { count: formatCount(count) })

export const salesCountText = (count: number) => count === 1 ? t("1 sale") : t("{count} sales", { count: formatCount(count) })
