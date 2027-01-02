import { t } from "../i18n/messages"
import { useMemo, useState, type ReactNode } from "react"
import { useQuery, type UseQueryResult } from "@tanstack/react-query"
import { ChartPieSliceIcon } from "@phosphor-icons/react/ChartPieSlice"
import { EyeIcon } from "@phosphor-icons/react/Eye"
import { EyeSlashIcon } from "@phosphor-icons/react/EyeSlash"
import { PlusIcon } from "@phosphor-icons/react/Plus"
import { UploadSimpleIcon } from "@phosphor-icons/react/UploadSimple"
import { useNavigate, useSearchParams } from "react-router-dom"
import { apiFetch } from "../app/api"
import type {
  PortfolioAccount,
  PortfolioHolding,
  PortfolioHoldings,
  PortfolioInstrument,
  PortfolioIntraday,
  PortfolioPerformance,
  PortfolioRealizedGains,
  PortfolioUnpriced,
} from "../app/api-types"
import { formatAmountTick, formatCount, formatFromTo, formatPercent, formatPercentTick, formatQuantity, formatShortDate, formatUnbrokenDate } from "../app/format"
import {
  INSTRUMENT_KIND_LABEL,
  PORTFOLIO_KEY,
  canChooseDepot,
  changeDay,
  unpricedText,
  dayChangePercent,
  depotName,
  holdingPath,
  instrumentName,
  benchmarkName,
  localIsoDate,
  missingBookings,
  useBookings,
  useCorrections,
  useDepotScope,
  useDepots,
  useHoldings,
  usePreferences,
  useOpenHolding,
} from "../app/portfolio"
import { setPrivacy, usePrivacy } from "../app/privacy"
import { TERMS, term } from "../app/terms"
import { shortDateLabel } from "../app/transactions"
import { Amount, Gain, PercentChange } from "../components/ui/Amount"
import { Button, IconButton, JumpLink } from "../components/ui/Button"
import { InstrumentGlyph } from "../components/ui/CategoryGlyph"
import { ChartCard, ChartTable, ChartTooltip, type ChartFocus, type LegendEntry } from "../components/ui/ChartCard"
import { CardRow, ChartLoading, Donut, LineChart, type DonutItem } from "../components/ui/Charts"
import { DayBand } from "../components/ui/DayBand"
import { EmptyState, Status } from "../components/ui/EmptyState"
import { useIsDesktop } from "../components/ui/layout-state"
import { AmountCell, AmountPrefix, Cell, HeadToggle, List, ListHead, Row, type Columns } from "../components/ui/LedgerRow"
import { ErrorBody, LoadingBody, ViewRow } from "../components/ui/Panel"
import { ChartRangeControl, SegmentedControl } from "../components/ui/SegmentedControl"
import { MetricStrip, Sheet, SummaryCard, type Metric } from "../components/ui/Sheet"
import { Term } from "../components/ui/Term"
import { TextField } from "../components/ui/TextField"
import { SortMenu, type SortDirection, type SortKey } from "../components/ui/SortMenu"
import { categoryColor } from "../components/ui/tokens"
import { BookingDialog } from "./BookingDialog"
import { CfdsCard } from "./CfdsCard"
import { DepotScope } from "./DepotScope"
import { PortfolioImportDrop } from "./PortfolioImportDrop"
import { useOpenImport } from "./portfolio-import"
import { CompareDialog, CompareMenu, PeriodCard, ReturnsCard } from "./PortfolioPeriodCards"
import { VALUE_RANGE_OPTIONS, dayAxis, formatPointTime, sinceDay, thinned, timeAxis, valueWindow, type ValueRange } from "./portfolio-ranges"
import { Price } from "./Price"
import { TagAllocation } from "./TagAllocation"
import { trySetStorageItem } from "../lib/storage"
import { PortfolioPanel } from "./PortfolioPanel"

function holdingColumns(allDepots: boolean, withRange: boolean): Columns {
  const range = withRange ? " 96px" : ""
  return {
    columns: `18px minmax(100px, 1fr)${allDepots ? " minmax(0, 120px)" : ""} 88px 112px 68px${range} 112px 120px`,
    narrowColumns: `18px minmax(0, 1fr) 112px 68px${range} 112px 120px`,
    mobileColumns: "18px minmax(0, 1fr) auto minmax(96px, auto)",
  }
}


type GainUnit = "percent" | "euro"
type ValueShows = "value" | "share"

function useStoredToggle<T extends string>(key: string, first: T, second: T): [T, () => void] {
  const [value, setValue] = useState<T>(() => {
    try {
      return window.localStorage.getItem(key) === second ? second : first
    } catch {
      return first
    }
  })
  const toggle = () => {
    const next = value === first ? second : first
    trySetStorageItem("localStorage", key, next)
    setValue(next)
  }
  return [value, toggle]
}
const CLOSED_COLUMNS: Columns = {
  columns: "18px minmax(160px, 1fr) minmax(0, 140px) 104px 128px",
  narrowColumns: "18px minmax(0, 1fr) 104px 128px",
  mobileColumns: "18px minmax(0, 1fr) auto",
}
const CLOSED_COLUMNS_ONE_DEPOT: Columns = { ...CLOSED_COLUMNS, columns: "18px minmax(160px, 1fr) 104px 128px" }

type SortField = "value" | "name" | "today" | "range" | "unrealized"
const BY_SIZE = { asc: t("Lowest first"), desc: t("Highest first") }
function sortKeys(rangeLabel: string | null): Array<SortKey<SortField>> {
  return [
    { key: "value", label: t("Value"), directions: BY_SIZE, defaultDirection: "desc" },
    { key: "today", label: t("Day"), directions: BY_SIZE, defaultDirection: "desc" },
    ...(rangeLabel ? [{ key: "range" as const, label: rangeLabel, directions: BY_SIZE, defaultDirection: "desc" as const }] : []),
    { key: "unrealized", label: t("Unrealized"), directions: BY_SIZE, defaultDirection: "desc" },
    { key: "name", label: t("Name"), directions: { asc: t("A to Z"), desc: t("Z to A") }, defaultDirection: "asc" },
  ]
}

const KIND_SLOT: Record<string, number> = { etf: 1, stock: 3, fund: 6, etc: 5, cfd: 4 }
const CFD_SLICE = "cfds"

type AllocationBy = "holding" | "kind" | "depot"

function depotsLabel(holding: PortfolioHolding | PortfolioUnpriced, depots: PortfolioAccount[] | undefined): string {
  if ("accounts" in holding) {
    return holding.accounts.length > 1 ? t("{count} depots", { count: formatCount(holding.accounts.length) }) : depotName(depots, holding.accounts[0].account_id)
  }
  return ""
}

type Plot = {
  labels: string[]
  ticks: number[]
  values: number[]
  invested: number[] | null
  pointLabel: (index: number) => string
  dates: string[]
}

function intradayPlot(points: PortfolioIntraday["points"]): Plot {
  return {
    ...timeAxis(points.map((point) => point.at)),
    values: points.map((point) => point.value_cents),
    invested: null,
    pointLabel: (index) => formatPointTime(points[index].at),
    dates: points.map((point) => localIsoDate(new Date(point.at))),
  }
}

function dailyPlot(points: PortfolioPerformance["points"]): Plot {
  return {
    ...dayAxis(points.map((point) => point.date)),
    values: points.map((point) => point.value_cents),
    invested: points.map((point) => point.invested_cents),
    pointLabel: (index) => formatShortDate(points[index].date),
    dates: points.map((point) => point.date),
  }
}

const signedPercent = (percent: number) => formatPercent(percent, { signed: true, tenths: true })

function Headline({
  range,
  since,
  holdings,
  performance,
  note,
}: {
  range: ValueRange
  since: string | null
  holdings: PortfolioHoldings
  performance: UseQueryResult<PortfolioPerformance>
  note: ReactNode
}) {
  const isDesktop = useIsDesktop()
  const before = holdings.holdings
    .filter((holding) => holding.price.on === holdings.day_change_on && holding.day_change_cents !== null)
    .reduce((sum, holding) => sum + holding.value_cents - (holding.day_change_cents ?? 0), 0)
  const value: Metric = { label: t("Value"), value: <ValueTotal holdings={holdings} />, detail: note }
  const today: Metric = {
    label: t("Today"),
    value: holdings.day_change_on ? <Gain cents={holdings.day_change_cents} /> : "–",
    detail: holdings.day_change_on ? (
      <>
        {before > 0 ? `${signedPercent((holdings.day_change_cents / before) * 100)} ` : null}
        {changeDay([holdings.day_change_on])}
      </>
    ) : undefined,
  }
  const unrealized: Metric = {
    ...term("Unrealized gain"),
    value: holdings.holdings.length ? <Gain cents={holdings.unrealized_gain_cents} /> : "–",
    detail: holdings.cost_cents > 0 ? (
      <>
        {signedPercent((holdings.unrealized_gain_cents / holdings.cost_cents) * 100)} {t("on")} <Amount cents={holdings.cost_cents} />
      </>
    ) : undefined,
  }
  const data = performance.data
  const gain: Metric = {
    ...term("Gain"),
    value: data ? <Gain cents={data.gain_cents} /> : "–",
    detail: data ? (
      <>
        {data.ttwror !== null ? `${signedPercent(data.ttwror * 100)} ` : null}
        {since ? t("since {date}", { date: formatUnbrokenDate(since) }) : formatFromTo(data.start, data.end)}
      </>
    ) : performance.isError ? (
      t("Unavailable")
    ) : (
      t("Loading…")
    ),
  }
  const rest = range === "1d" ? [today, unrealized] : [today, unrealized, gain]
  return isDesktop ? <MetricStrip metrics={[value, ...rest]} /> : <SummaryCard lead={value} metrics={rest} details />
}

const UNPRICED_ANCHOR = "portfolio-unpriced"

function UnpricedNote({ count, onJump }: { count: number; onJump: () => void }) {
  return (
    <JumpLink target={UNPRICED_ANCHOR} onJump={onJump}>
      {unpricedText(count)}
    </JumpLink>
  )
}

function ValueTotal({ holdings }: { holdings: PortfolioHoldings }) {
  return !holdings.holdings.length && holdings.unpriced.length ? "–" : <Amount cents={holdings.value_cents} />
}

function unknownOn(date: string, holdings: PortfolioHoldings): boolean {
  return date === holdings.as_of && !holdings.holdings.length && holdings.unpriced.length > 0
}

function PointValue({ plot, index, holdings }: { plot: Plot; index: number; holdings: PortfolioHoldings }) {
  return unknownOn(plot.dates[index], holdings) ? "–" : <Amount cents={plot.values[index]} />
}

const VALUE_LEGEND: LegendEntry[] = [
  { key: "value", label: t("Value"), color: "var(--ink)", mark: "line" },
  { key: "invested", label: <Term {...term("Invested")} />, color: "var(--ink-3)", mark: "line" },
]
const ABOVE_ENTRY: LegendEntry = { key: "above", label: t("Above invested"), color: "var(--saved)", mark: "area" }
const BELOW_ENTRY: LegendEntry = { key: "below", label: t("Below invested"), color: "var(--overspent)", mark: "area" }

function valueLegend(plot: Plot | null, loading: boolean): LegendEntry[] {
  if (!plot?.invested) return loading ? [...VALUE_LEGEND, ABOVE_ENTRY] : []
  const { values, invested } = plot
  return [
    ...VALUE_LEGEND,
    ...(values.some((value, index) => value > invested[index]) ? [ABOVE_ENTRY] : []),
    ...(values.some((value, index) => value < invested[index]) ? [BELOW_ENTRY] : []),
  ]
}

function investedText(plot: Plot | null, loading: boolean): ReactNode {
  if (loading) return <>{t("Invested")} –</>
  return plot?.invested?.length ? <>{t("Invested")} <Amount cents={plot.invested[plot.invested.length - 1]} /></> : null
}

const BENCHMARK_COLOR = "var(--cat-1)"

function returnPlot(performance: PortfolioPerformance) {
  const points = thinned(performance.points)
  const byDate = new Map((performance.benchmark?.points ?? []).map((point) => [point.date, point.ttwror]))
  let last: number | null = null
  const benchmark = points.map((point) => {
    last = byDate.get(point.date) ?? last
    return last === null ? null : last * 100
  })
  return {
    ...dayAxis(points.map((point) => point.date)),
    portfolio: points.map((point) => (performance.ttwror === null ? null : point.ttwror * 100)),
    benchmark,
    pointLabel: (index: number) => formatShortDate(points[index].date),
  }
}

const percentOrDash = (value: number | null | undefined) => (value == null ? "–" : formatPercent(value, { signed: true, tenths: true }))

type ReturnPlot = ReturnType<typeof returnPlot>

function ReturnChart({ plot, name, focus, height }: { plot: ReturnPlot; name: string | null; focus: ChartFocus; height: number }) {
  return (
    <LineChart
      formatY={formatPercentTick}
      labels={plot.labels}
      ticks={plot.ticks}
      height={height}
      zero
      focus={focus}
      idle={plot.portfolio.length === 1 ? 0 : undefined}
      series={[
        { key: "portfolio", values: plot.portfolio },
        ...(name ? [{ key: "benchmark", values: plot.benchmark, color: BENCHMARK_COLOR }] : []),
      ]}
      tooltip={(index) => (
        <ChartTooltip
          title={plot.pointLabel(index)}
          rows={[
            { key: "portfolio", label: t("Time-weighted return"), value: percentOrDash(plot.portfolio[index]), color: "var(--ink)", mark: "line" },
            ...(name ? [{ key: "benchmark", label: t("{benchmark}, price", { benchmark: name }), value: percentOrDash(plot.benchmark[index]), color: BENCHMARK_COLOR, mark: "line" as const }] : []),
          ]}
        />
      )}
    />
  )
}

function returnTable(plot: ReturnPlot, name: string | null) {
  return (
    <ChartTable
      label={t("Portfolio return")}
      columns={[t("Date"), t("Time-weighted return"), ...(name ? [t("{benchmark}, price", { benchmark: name })] : [])]}
      rows={plot.portfolio.map((value, index) => ({
        key: String(index),
        cells: [plot.pointLabel(index), percentOrDash(value), ...(name ? [percentOrDash(plot.benchmark[index])] : [])],
      }))}
    />
  )
}

function valueTable(plot: Plot, pointValue: (index: number) => ReactNode) {
  return (
    <ChartTable
      label={t("Portfolio value")}
      columns={plot.invested ? [t("Date"), t("Value"), t("Invested")] : [t("Time"), t("Value")]}
      rows={plot.values.map((_, index) => ({
        key: String(index),
        cells: [plot.pointLabel(index), pointValue(index), ...(plot.invested ? [<Amount cents={plot.invested[index]} />] : [])],
      }))}
    />
  )
}

function intradayRangeFor(asReturn: boolean, range: ValueRange): "1d" | "5d" | null {
  if (asReturn) return null
  if (range === "1d") return "1d"
  return range === "1w" ? "5d" : null
}

function returnPointCount(daily: PortfolioPerformance | null): number {
  return daily && (daily.ttwror !== null || daily.benchmark?.points.length) ? daily.points.length : 0
}

function valueEmptyText(showsReturn: boolean, failed: boolean, range: ValueRange): string {
  if (showsReturn) return t("No return in this range")
  if (failed) return t("Values are unavailable")
  return range === "1d" ? t("No prices today yet") : t("No values in this range")
}

function returnLegend(benchmark: string | null): LegendEntry[] {
  return [
    { key: "portfolio", label: <Term {...term("Time-weighted return")} />, color: "var(--ink)", mark: "line" },
    ...(benchmark
      ? [{ key: "benchmark", label: <Term label={t("{benchmark}, price", { benchmark })} definition={TERMS.Comparison} />, color: BENCHMARK_COLOR, mark: "line" as const }]
      : []),
  ]
}

function returnLead(daily: PortfolioPerformance | null, benchmark: string | null, plot: ReturnPlot | null) {
  const benchmarkEnd = plot?.benchmark.at(-1)
  return {
    value: daily === null || daily.ttwror === null ? "–" : signedPercent(daily.ttwror * 100),
    detail: !plot ? t("Loading…") : benchmark !== null && benchmarkEnd != null ? t("against {change} for {benchmark}, price", { change: signedPercent(benchmarkEnd), benchmark }) : undefined,
  }
}

function valueChartData(
  range: ValueRange,
  asReturn: boolean,
  intradayRange: "1d" | "5d" | null,
  intraday: UseQueryResult<PortfolioIntraday>,
  performance: UseQueryResult<PortfolioPerformance>,
) {
  const intradayPoints = intradayRange ? intraday.data?.points : undefined
  const daily = performance.data && range !== "1d" ? performance.data : null
  const plot = intradayPoints?.length
    ? intradayPlot(thinned(intradayPoints))
    : daily && !asReturn && !intraday.isLoading
      ? dailyPlot(thinned(daily.points))
      : null
  const source = intradayRange === "1d" || intradayPoints?.length ? intraday : performance
  const points = asReturn ? returnPointCount(daily) : (plot?.values.length ?? 0)
  const loading = !points && (intraday.isLoading || (range !== "1d" && performance.isLoading))
  const empty = points || loading ? undefined : valueEmptyText(asReturn && daily !== null, source.isError, range)
  return { daily, plot, points, loading, empty }
}

const CHART_OPTIONS = (range: ValueRange) =>
  [
    { value: "value", label: t("Value") },
    { value: "return", label: t("Return"), disabled: range === "1d" },
  ] as const

function ValueCard({
  holdings,
  depotId,
  range,
  performance,
  asReturn: wantsReturn,
  onRange,
  onAsReturn,
  comparison,
  compare,
}: {
  holdings: PortfolioHoldings
  depotId: number | null
  range: ValueRange
  performance: UseQueryResult<PortfolioPerformance>
  asReturn: boolean
  onRange: (range: ValueRange) => void
  onAsReturn: (asReturn: boolean) => void
  comparison: PortfolioInstrument | null
  compare: ReactNode
}) {
  const isDesktop = useIsDesktop()
  const asReturn = wantsReturn && range !== "1d"
  const intradayRange = intradayRangeFor(asReturn, range)
  const intraday = useQuery({
    queryKey: [...PORTFOLIO_KEY, "intraday", intradayRange, depotId],
    queryFn: () => apiFetch<PortfolioIntraday>(`/api/portfolio/intraday?${query({ range: intradayRange, depot_id: depotId })}`),
    enabled: intradayRange !== null,
    placeholderData: undefined,
  })

  const { daily, plot, points, loading, empty } = valueChartData(range, asReturn, intradayRange, intraday, performance)
  const height = isDesktop ? 200 : 160
  const loadingDaily = loading && !intradayRange
  const framed = loading || (intradayRange !== null && empty !== undefined)

  const pointValue = (index: number) => (plot ? <PointValue plot={plot} index={index} holdings={holdings} /> : null)
  const returns = asReturn && daily ? returnPlot(daily) : null
  const compared = daily ? daily.benchmark?.instrument : comparison
  const benchmark = compared ? benchmarkName(compared) : null
  const legend = asReturn ? returnLegend(benchmark) : valueLegend(plot, loadingDaily)
  const invested = asReturn ? null : investedText(plot, loadingDaily)
  const lead =
    asReturn && (loading || (daily && points))
      ? returnLead(daily, benchmark, returns)
      : invested && !isDesktop
        ? { note: invested }
        : undefined
  return (
    <ChartCard
      title={t("Value")}
      meta={isDesktop && invested ? invested : undefined}
      lead={lead}
      view={
        <SegmentedControl
          label={t("Chart")}
          value={asReturn ? "return" : "value"}
          options={CHART_OPTIONS(range)}
          onChange={(next) => onAsReturn(next === "return")}
        />
      }
      controls={<ChartRangeControl value={range} options={VALUE_RANGE_OPTIONS} onChange={onRange} />}
      controlsBelow
      legend={legend}
      legendAction={asReturn ? compare : undefined}
      empty={intradayRange ? undefined : empty}
      loading={framed ? <ChartLoading height={height} text={empty} /> : undefined}
      table={() => (returns ? returnTable(returns, benchmark) : plot ? valueTable(plot, pointValue) : null)}
    >
      {(focus) =>
        returns ? (
          <ReturnChart plot={returns} name={benchmark} focus={focus} height={height} />
        ) : plot ? (
          <LineChart
            formatY={formatAmountTick}
            labels={plot.labels}
            ticks={plot.ticks}
            height={height}
            focus={focus}
            series={[
              { key: "value", values: plot.values },
              ...(plot.invested ? [{ key: "invested", values: plot.invested, color: "var(--ink-3)", width: 1.25, step: true }] : []),
            ]}
            bands={
              plot.invested
                ? [
                    { key: "above", lo: plot.invested, hi: plot.values, fill: "var(--saved)", clip: "above", stepLo: true },
                    { key: "below", lo: plot.invested, hi: plot.values, fill: "var(--overspent)", clip: "below", stepLo: true },
                  ]
                : undefined
            }
            tooltip={(index) => (
              <ChartTooltip
                title={plot.pointLabel(index)}
                rows={[
                  { key: "value", label: t("Value"), value: pointValue(index), color: "var(--ink)", mark: "line" },
                  ...(plot.invested
                    ? [{ key: "invested", label: t("Invested"), value: <Amount cents={plot.invested[index]} />, color: "var(--ink-3)", mark: "line" as const }]
                    : []),
                ]}
              />
            )}
          />
        ) : null
      }
    </ChartCard>
  )
}

function AllocationCard({
  holdings,
  depots,
  depotId,
}: {
  holdings: PortfolioHoldings
  depots: PortfolioAccount[] | undefined
  depotId: number | null
}) {
  const openHolding = useOpenHolding()
  const isDesktop = useIsDesktop()
  const [chosenBy, setBy] = useState<AllocationBy>("holding")
  const byOptions = depotId === null ? (["holding", "kind", "depot"] as const) : (["holding", "kind"] as const)
  const by = depotId !== null && chosenBy === "depot" ? "holding" : chosenBy
  const total = holdings.value_cents
  const share = (value: number) => formatPercent(total ? (value / total) * 100 : 0, { share: true })
  type Slice = { key: string; label: string; value: number; slot: number | null }
  const cfdValue = (holdings.cfds ?? []).reduce((sum, cfd) => sum + (cfd.value_cents ?? 0), 0) - (holdings.cfd_fees_cents ?? 0)
  const cfdSlice = cfdValue > 0 ? [{ key: CFD_SLICE, label: t("CFDs"), value: cfdValue }] : []
  const slices: Slice[] =
    by === "holding"
      ? [
          ...holdings.holdings.map((holding) => ({
            key: String(holding.instrument.id),
            label: instrumentName(holding.instrument),
            value: holding.value_cents,
          })),
          ...cfdSlice,
        ]
          .sort((a, b) => b.value - a.value)
          .map((slice, index) => ({ ...slice, slot: index + 1 }))
      : by === "kind"
        ? [
            ...holdings.kinds.map((entry) => ({
              key: entry.kind ?? "unknown",
              label: entry.kind ? INSTRUMENT_KIND_LABEL[entry.kind] : t("Unknown"),
              value: entry.value_cents,
              slot: entry.kind ? (KIND_SLOT[entry.kind] ?? null) : null,
            })),
            ...cfdSlice.map((slice) => ({ ...slice, slot: KIND_SLOT.cfd })),
          ].sort((a, b) => b.value - a.value)
        : [...holdings.accounts]
            .sort((a, b) => b.value_cents - a.value_cents)
            .map((entry, index) => ({
              key: String(entry.account_id),
              label: depotName(depots, entry.account_id),
              value: entry.value_cents,
              slot: (index % 8) + 1,
            }))
  const shown: Slice[] =
    by === "holding" && slices.length > 7
      ? [...slices.slice(0, 7), { key: "other", label: t("Other"), value: slices.slice(7).reduce((sum, slice) => sum + slice.value, 0), slot: null }]
      : slices
  const items: DonutItem[] = shown.map((slice) => ({
    key: slice.key,
    label: slice.label,
    value: slice.value,
    color: categoryColor(slice.slot),
    amount: <Amount cents={slice.value} />,
    share: share(slice.value),
  }))
  const byLabel = { holding: t("Holding"), kind: t("Kind"), depot: t("Depot") }
  return (
    <ChartCard
      title={t("Allocation")}
      controls={
        <SegmentedControl
          label={t("Allocation by")}
          value={by}
          options={byOptions.map((value) => ({ value, label: byLabel[value] }))}
          onChange={setBy}
        />
      }
      empty={total > 0 ? undefined : t("No priced holdings")}
      table={() => (
        <ChartTable
          label={{ holding: t("Allocation by holding"), kind: t("Allocation by kind"), depot: t("Allocation by depot") }[by]}
          columns={[byLabel[by], t("Value"), t("Share")]}
          rows={slices.map((slice) => ({ key: slice.key, cells: [slice.label, <Amount cents={slice.value} />, share(slice.value)] }))}
        />
      )}
    >
      {(focus) => (
        <Donut
          focus={focus}
          items={items}
          center={<Amount cents={total} decimals={false} />}
          centerLabel={isDesktop ? t("Value") : undefined}
          compact={!isDesktop}
          tooltip={(entry) => <ChartTooltip rows={[{ key: entry.key, label: entry.label, value: entry.amount, color: entry.color }]} actionLabel={t("Holding")} />}
          onSelect={
            by === "holding"
              ? (entry) => entry.key !== "other" && entry.key !== CFD_SLICE && openHolding(holdingPath(Number(entry.key), depotId))
              : undefined
          }
        />
      )}
    </ChartCard>
  )
}

function sortHoldings(
  holdings: PortfolioHolding[],
  field: SortField,
  direction: SortDirection,
  rangeGains: Map<number, number>,
  unit: GainUnit
): PortfolioHolding[] {
  const value = (holding: PortfolioHolding): number | string | null =>
    field === "name"
      ? instrumentName(holding.instrument).toLocaleLowerCase()
      : field === "today"
        ? dayChangePercent(holding)
        : field === "range"
          ? (rangeGains.get(holding.instrument.id) ?? null)
          : field === "unrealized"
          ? unit === "euro"
            ? holding.unrealized_gain_cents
            : holding.unrealized_return
          : holding.value_cents
  const sign = direction === "asc" ? 1 : -1
  return [...holdings].sort((a, b) => {
    const left = value(a)
    const right = value(b)
    if (left === null || right === null) return Number(left === null) - Number(right === null)
    return (left < right ? -1 : left > right ? 1 : 0) * sign
  })
}

type ClosedPosition = {
  instrument: PortfolioInstrument
  accountIds: number[]
  lastSold: string
  gainCents: number | null
}

function closedPositions(sales: PortfolioRealizedGains["sales"], holdings: PortfolioHoldings): ClosedPosition[] {
  const open = new Set([...holdings.holdings, ...holdings.unpriced].map((entry) => entry.instrument.id))
  const byId = new Map<number, ClosedPosition>()
  for (const sale of sales) {
    if (open.has(sale.instrument.id)) continue
    const entry = byId.get(sale.instrument.id) ?? { instrument: sale.instrument, accountIds: [], lastSold: sale.occurred_on, gainCents: 0 }
    if (!entry.accountIds.includes(sale.account_id)) entry.accountIds.push(sale.account_id)
    if (sale.occurred_on > entry.lastSold) entry.lastSold = sale.occurred_on
    entry.gainCents = entry.gainCents === null || sale.gain_cents === null ? null : entry.gainCents + sale.gain_cents
    byId.set(sale.instrument.id, entry)
  }
  return [...byId.values()].sort((a, b) => b.lastSold.localeCompare(a.lastSold))
}

function ClosedList({
  closed,
  depots,
  depotId,
}: {
  closed: ClosedPosition[] | undefined | "loading"
  depots: PortfolioAccount[] | undefined
  depotId: number | null
}) {
  const openHolding = useOpenHolding()
  if (!closed) return <EmptyState inline>{t("Closed positions are unavailable")}</EmptyState>
  if (!closed.length) return <EmptyState inline>{t("No closed positions")}</EmptyState>
  const columns = depotId === null ? CLOSED_COLUMNS : CLOSED_COLUMNS_ONE_DEPOT
  return (
    <>
      <ListHead {...columns}>
        <span />
        <span>{t("Security")}</span>
        {depotId === null ? <Cell hide="narrow">{t("Depot")}</Cell> : null}
        <Cell align="right" hide="mobile">{t("Sold")}</Cell>
        <Cell align="right">{t("Realized gain")}</Cell>
      </ListHead>
      <List flat label={t("Closed positions")}>
        {closed === "loading" ? (
          <Row {...columns}>
            <span />
            <Cell tone="muted">{t("Loading…")}</Cell>
          </Row>
        ) : closed.map((position) => (
          <Row
            key={position.instrument.id}
            {...columns}
            label={instrumentName(position.instrument)}
            onOpen={() => openHolding(holdingPath(position.instrument.id, depotId))}
          >
            <InstrumentGlyph instrument={position.instrument} />
            <Cell>{instrumentName(position.instrument)}</Cell>
            {depotId === null ? (
              <Cell tone="muted" hide="narrow">
                {position.accountIds.length > 1 ? t("{count} depots", { count: formatCount(position.accountIds.length) }) : depotName(depots, position.accountIds[0])}
              </Cell>
            ) : null}
            <Cell align="right" tone="muted" hide="mobile">
              {formatShortDate(position.lastSold)}
            </Cell>
            <AmountCell>{position.gainCents === null ? "–" : <Gain cents={position.gainCents} />}</AmountCell>
          </Row>
        ))}
      </List>
    </>
  )
}

export type HoldingsView = "open" | "closed"

const SYMBOL_STATE: Record<PortfolioInstrument["symbol_status"], string> = {
  pending: t("Looking up"),
  unresolved: t("No symbol"),
  resolved: "–",
}

function HoldingsCard({
  holdings,
  depots,
  depotId,
  view,
  onView,
  range,
  performance,
}: {
  holdings: PortfolioHoldings
  depots: PortfolioAccount[] | undefined
  depotId: number | null
  view: HoldingsView
  onView: (view: HoldingsView) => void
  range: ValueRange
  performance: PortfolioPerformance | undefined
}) {
  const openHolding = useOpenHolding()
  const isDesktop = useIsDesktop()
  const [unit, toggleUnit] = useStoredToggle<GainUnit>("ew.portfolio.unrealizedUnit", "percent", "euro")
  const [valueShows, toggleValueShows] = useStoredToggle<ValueShows>("ew.portfolio.valueShows", "value", "share")
  const unrealizedHead = (hide?: "mobile") => (
    <HeadToggle
      hide={hide}
      label={unit === "euro" ? t("Unrealized in euros, show in percent") : t("Unrealized in percent, show in euros")}
      onToggle={toggleUnit}
    >
      {t("Unrealized")}
    </HeadToggle>
  )
  const unrealizedFigure = (holding: PortfolioHolding) =>
    unit === "euro" ? (
      <Gain cents={holding.unrealized_gain_cents} />
    ) : holding.unrealized_return === null ? (
      "–"
    ) : (
      <PercentChange percent={holding.unrealized_return * 100} />
    )
  const [sort, setSort] = useState<{ field: SortField; direction: SortDirection }>({ field: "value", direction: "desc" })
  const rangeLabel = range === "1d" ? null : (VALUE_RANGE_OPTIONS.find((option) => option.value === range)?.label ?? null)
  const rangeGains = useMemo(
    () => new Map((performance?.holding_gains ?? []).map((entry) => [entry.instrument_id, entry.gain_cents])),
    [performance]
  )
  const field = sort.field === "range" && !rangeLabel ? "value" : sort.field
  const phoneShows = field === "today" || field === "range" ? field : "unrealized"
  const sorted = useMemo(() => sortHoldings(holdings.holdings, field, sort.direction, rangeGains, unit), [holdings.holdings, field, sort.direction, rangeGains, unit])
  const count = holdings.holdings.length + holdings.unpriced.length
  const weight = (cents: number) => formatPercent(holdings.value_cents ? (cents / holdings.value_cents) * 100 : 0, { share: true })
  const rangeGain = (holding: PortfolioHolding) => {
    const gain = rangeGains.get(holding.instrument.id)
    return gain === undefined ? "–" : <Gain cents={gain} />
  }
  const realized = useQuery({
    queryKey: [...PORTFOLIO_KEY, "realized-gains", depotId],
    queryFn: () => apiFetch<PortfolioRealizedGains>(`/api/portfolio/realized-gains?${query({ depot_id: depotId })}`),
    enabled: view === "closed",
    placeholderData: undefined,
  })
  const closed = realized.isLoading ? "loading" : realized.data ? closedPositions(realized.data.sales, holdings) : undefined
  const columns = holdingColumns(depotId === null, rangeLabel !== null)
  const depotCell = (children: ReactNode) =>
    depotId === null ? (
      <Cell tone="muted" hide="narrow">
        {children}
      </Cell>
    ) : null
  return (
    <Sheet
      title={t("Holdings")}
      meta={view === "open" ? holdings.holdings.length : Array.isArray(closed) ? closed.length : undefined}
      actions={
        <>
          {view === "open" ? (
            <SortMenu keys={sortKeys(rangeLabel)} value={field} direction={sort.direction} onChange={(next, direction) => setSort({ field: next, direction })} />
          ) : null}
          <SegmentedControl
            label={t("Positions")}
            value={view}
            options={[
              { value: "open", label: t("Open") },
              { value: "closed", label: t("Closed") },
            ]}
            onChange={onView}
          />
        </>
      }
      body="flush"
    >
      {view === "closed" ? (
        <ClosedList closed={closed} depots={depots} depotId={depotId} />
      ) : count ? (
        <List
          flat
          label={t("Holdings")}
          head={
              <ListHead {...columns} controls>
                <span />
                <Cell>{t("Security")}</Cell>
                {depotId === null ? <Cell hide="narrow">{t("Depot")}</Cell> : null}
                <Cell align="right" hide="narrow">{t("Shares")}</Cell>
                <Cell align="right" hide="mobile">{t("Price")}</Cell>
                {isDesktop || phoneShows === "today" ? (
                  <Cell align="right">{t("Day")}</Cell>
                ) : phoneShows === "range" ? (
                  <Cell align="right">{rangeLabel}</Cell>
                ) : (
                  unrealizedHead()
                )}
                {rangeLabel ? (
                  <Cell align="right" hide="mobile">
                    {rangeLabel}
                  </Cell>
                ) : null}
                {unrealizedHead("mobile")}
                <HeadToggle label={valueShows === "share" ? t("Share, show value") : t("Value, show share")} onToggle={toggleValueShows}>
                  {valueShows === "share" ? t("Share") : t("Value")}
                </HeadToggle>
              </ListHead>
          }
        >
          {sorted.map((holding) => {
            const change = dayChangePercent(holding)
            return (
              <Row
                key={holding.instrument.id}
                {...columns}
                label={instrumentName(holding.instrument)}
                onOpen={() => openHolding(holdingPath(holding.instrument.id, depotId))}
              >
                <InstrumentGlyph instrument={holding.instrument} />
                <Cell>{instrumentName(holding.instrument)}</Cell>
                {depotCell(depotsLabel(holding, depots))}
                <Cell align="right" hide="narrow">
                  {formatQuantity(holding.quantity_e8)}
                </Cell>
                <Cell align="right" hide="mobile">
                  {holding.price.stale ? <AmountPrefix>{shortDateLabel(holding.price.on)}</AmountPrefix> : null}
                  <Price micros={holding.price.price_micros} />
                </Cell>
                <Cell align="right">
                  {isDesktop || phoneShows === "today" ? (
                    change === null ? "–" : <PercentChange percent={change} />
                  ) : phoneShows === "range" ? (
                    rangeGain(holding)
                  ) : (
                    unrealizedFigure(holding)
                  )}
                </Cell>
                {rangeLabel ? (
                  <Cell align="right" hide="mobile">
                    {rangeGain(holding)}
                  </Cell>
                ) : null}
                <Cell align="right" hide="mobile">
                  {unrealizedFigure(holding)}
                </Cell>
                <AmountCell>{valueShows === "share" ? weight(holding.value_cents) : <Amount cents={holding.value_cents} />}</AmountCell>
              </Row>
            )
          })}
          {holdings.unpriced.length ? <DayBand label={t("Unpriced")} end={holdings.unpriced.length} anchor={UNPRICED_ANCHOR} /> : null}
          {holdings.unpriced.map((entry) => (
            <Row
              key={entry.instrument.id}
              {...columns}
              label={instrumentName(entry.instrument)}
              onOpen={() => openHolding(holdingPath(entry.instrument.id, depotId))}
            >
              <InstrumentGlyph instrument={entry.instrument} />
              <Cell>{instrumentName(entry.instrument)}</Cell>
              {depotCell(null)}
              <Cell align="right" hide="narrow">
                {formatQuantity(entry.quantity_e8)}
              </Cell>
              <Cell align="right" tone="muted" hide="mobile">
                {SYMBOL_STATE[entry.instrument.symbol_status]}
              </Cell>
              <Cell align="right" tone={isDesktop ? "faint" : "muted"}>
                {isDesktop ? "–" : SYMBOL_STATE[entry.instrument.symbol_status]}
              </Cell>
              {rangeLabel ? (
                <Cell align="right" tone="faint" hide="mobile">
                  –
                </Cell>
              ) : null}
              <Cell align="right" tone="faint" hide="mobile">
                –
              </Cell>
              <Cell align="right" tone="faint">
                –
              </Cell>
            </Row>
          ))}
        </List>
      ) : (
        <EmptyState inline>{t("No open positions")}</EmptyState>
      )}
    </Sheet>
  )
}

function query(params: Record<string, string | number | null>): string {
  return new URLSearchParams(
    Object.entries(params).flatMap(([key, value]) => (value === null ? [] : [[key, String(value)]]))
  ).toString()
}

const DISMISSED_GAPS_KEY = "ew.portfolio.dismissedGaps"

function readDismissedGaps(): number[] {
  try {
    const stored: unknown = JSON.parse(window.localStorage.getItem(DISMISSED_GAPS_KEY) ?? "[]")
    return Array.isArray(stored) ? stored.filter((id): id is number => typeof id === "number") : []
  } catch {
    return []
  }
}

function storeDismissedGaps(ids: number[]) {
  trySetStorageItem("localStorage", DISMISSED_GAPS_KEY, JSON.stringify(ids))
}

function useMissingNote(depots: PortfolioAccount[], depotId: number | null): { note: ReactNode; isLoading: boolean } {
  const navigate = useNavigate()
  const [dismissed, setDismissed] = useState(readDismissedGaps)
  const ids = depotId !== null ? [depotId] : depots.filter((depot) => depot.kind === "real").map((depot) => depot.id)
  const { entries, entriesLoading: isLoading } = useCorrections(ids)
  const missing = missingBookings(entries)
  const count = missing.filter((entry) => !dismissed.includes(entry.id)).length
  if (!count) return { note: null, isLoading }
  const dismiss = () => {
    const next = [...new Set([...dismissed, ...missing.map((entry) => entry.id)])]
    storeDismissedGaps(next)
    setDismissed(next)
  }
  const note = (
    <>
      <Status>{count === 1 ? t("1 missing booking") : t("{count} missing bookings", { count: formatCount(count) })}</Status>
      <Button variant="ghost" size="small" onClick={dismiss}>{t("Dismiss")}</Button>
      <Button variant="ghost" size="small" onClick={() => navigate(`/portfolio/activity${depotId === null ? "" : `?depot=${depotId}`}`)}>{t("Review")}</Button>
    </>
  )
  return { note, isLoading }
}

function Pair({ children }: { children: ReactNode }) {
  return useIsDesktop() ? <CardRow>{children}</CardRow> : children
}

function WindowFields({ start, end, onChange }: { start: string | null; end: string | null; onChange: (changes: Record<string, string | null>) => void }) {
  const today = localIsoDate()
  return (
    <>
      <TextField
        type="date"
        aria-label={t("From")}
        value={start ?? ""}
        max={end ?? today}
        onChange={(event) => onChange({ from: event.target.value || null })}
      />
      <TextField
        type="date"
        aria-label={t("To")}
        value={end ?? today}
        min={start ?? undefined}
        max={today}
        onChange={(event) => onChange({ to: event.target.value && event.target.value < today ? event.target.value : null })}
      />
    </>
  )
}

function useValueWindow() {
  const [searchParams, setSearchParams] = useSearchParams()
  const rangeParam = searchParams.get("range")
  const range = VALUE_RANGE_OPTIONS.find((option) => option.value === rangeParam)?.value ?? "1y"
  const { start, end } = valueWindow(range, searchParams.get("from"), searchParams.get("to"))
  const setParams = (changes: Record<string, string | null>) => {
    const params = new URLSearchParams(window.location.search)
    for (const [key, next] of Object.entries(changes)) {
      if (next === null) params.delete(key)
      else params.set(key, next)
    }
    setSearchParams(params, { replace: true })
  }
  return { searchParams, range, start, end, setParams }
}

function useOverviewRow(depots: PortfolioAccount[] | undefined, depotId: number | null, onDepot: (id: number | null) => void) {
  const isDesktop = useIsDesktop()
  const { range, start, end, setParams } = useValueWindow()
  const missing = useMissingNote(depots ?? [], depotId)
  if (!depots) return { viewRow: undefined, rowPending: false }
  const setWindow = (changes: Record<string, string | null>) => {
    const current = new URLSearchParams(window.location.search)
    const shown = valueWindow("custom", current.get("from"), current.get("to"))
    setParams({ from: shown.start, to: shown.end, ...changes })
  }
  const chooseDepot = !isDesktop && canChooseDepot(depots, depotId)
  const scope =
    chooseDepot || range === "custom" ? (
      <>
        {chooseDepot ? <DepotScope depots={depots} depotId={depotId} onChange={onDepot} /> : null}
        {range === "custom" ? <WindowFields start={start} end={end} onChange={setWindow} /> : null}
      </>
    ) : null
  return {
    viewRow: scope || missing.note ? overviewViewRow(scope, missing.note, isDesktop) : undefined,
    rowPending: missing.isLoading && (!isDesktop || !scope),
  }
}

function PortfolioPage() {
  const { depotId } = useDepotScope()
  const [adding, setAdding] = useState(false)
  return (
    <>
      <PortfolioContent onAdd={() => setAdding(true)} />
      {adding ? <BookingDialog preferredDepot={depotId} onClose={() => setAdding(false)} /> : null}
    </>
  )
}

function PortfolioContent({ onAdd }: { onAdd: () => void }) {
  const hidden = usePrivacy()
  const depots = useDepots()
  const { depotId, setDepotId } = useDepotScope()
  const holdings = useHoldings(depotId)
  const bookings = useBookings({ limit: 1 })
  const isDesktop = useIsDesktop()
  const openImport = useOpenImport()
  const { viewRow, rowPending } = useOverviewRow(depots.data, depotId, setDepotId)
  const [shownDepot, setShownDepot] = useState<number | null>()
  const loading = depots.isLoading || holdings.isLoading || bookings.isLoading || (rowPending && shownDepot !== depotId)
  if (!loading && shownDepot !== depotId) setShownDepot(depotId)

  const importButton = isDesktop ? (
    <Button variant="quiet" icon={UploadSimpleIcon} onClick={() => openImport()}>{t("Import")}</Button>
  ) : (
    <IconButton icon={UploadSimpleIcon} label={t("Import")} onClick={() => openImport()} />
  )
  const privacyToggle = (
    <IconButton
      icon={hidden ? EyeIcon : EyeSlashIcon}
      label={hidden ? t("Show amounts") : t("Hide amounts")}
      aria-pressed={hidden}
      onClick={() => setPrivacy(!hidden)}
    />
  )
  const actions = (
    <>
      {privacyToggle}
      {importButton}
      <Button variant="primary" icon={PlusIcon} aria-label={t("Add booking")} onClick={onAdd}>{isDesktop ? t("Add booking") : t("Add")}</Button>
    </>
  )
  if (loading) {
    return (
      <PortfolioPanel title={t("Portfolio")} actions={actions} viewRow={shownDepot === undefined ? undefined : viewRow}>
        <LoadingBody label={t("Loading portfolio…")} />
      </PortfolioPanel>
    )
  }
  if (!depots.data || holdings.error || !holdings.data || bookings.error || !bookings.data) {
    return (
      <PortfolioPanel title={t("Portfolio")} actions={actions} viewRow={viewRow}>
        <ErrorBody message={t("Unable to load the portfolio.")} />
      </PortfolioPanel>
    )
  }
  if (depotId === null && !bookings.data.length && !holdings.data.holdings.length && !holdings.data.unpriced.length) {
    const paperScope = !isDesktop && depots.data.some((depot) => depot.kind === "paper") ? (
      <ViewRow>
        <DepotScope depots={depots.data} depotId={depotId} onChange={setDepotId} />
      </ViewRow>
    ) : undefined
    return (
      <PortfolioPanel title={t("Portfolio")} viewRow={paperScope}>
        <EmptyState
          icon={ChartPieSliceIcon}
          action={
            <>
              <PortfolioImportDrop />
              <Button onClick={onAdd}>{t("Add booking")}</Button>
            </>
          }
        >{t("No bookings yet")}</EmptyState>
      </PortfolioPanel>
    )
  }

  return (
    <Overview
      holdings={holdings.data}
      depots={depots.data}
      depotId={depotId}
      actions={actions}
      viewRow={viewRow}
    />
  )
}

function overviewViewRow(scope: ReactNode, missingNote: ReactNode, isDesktop: boolean) {
  return isDesktop ? (
    <ViewRow end={missingNote}>{scope}</ViewRow>
  ) : (
    <>
      {scope ? <ViewRow>{scope}</ViewRow> : null}
      {missingNote ? <ViewRow>{missingNote}</ViewRow> : null}
    </>
  )
}

function PaperCfds({ depots, depotId }: { depots: PortfolioAccount[]; depotId: number | null }) {
  const depot = depots.find((entry) => entry.id === depotId)
  return depot?.kind === "paper" ? <CfdsCard depotId={depot.id} /> : null
}

function Overview({
  holdings: data,
  depots,
  depotId,
  actions,
  viewRow,
}: {
  holdings: PortfolioHoldings
  depots: PortfolioAccount[]
  depotId: number | null
  actions: ReactNode
  viewRow: ReactNode
}) {
  const { searchParams, range, start, end, setParams } = useValueWindow()
  const asReturn = searchParams.get("chart") === "return"
  const [comparing, setComparing] = useState(false)
  const performance = useQuery({
    queryKey: [...PORTFOLIO_KEY, "performance", start, end, depotId],
    queryFn: () => apiFetch<PortfolioPerformance>(`/api/portfolio/performance?${query({ start, end, depot_id: depotId })}`),
    placeholderData: undefined,
  })
  const comparison = usePreferences().data?.benchmark ?? null

  const setParam = (key: string, next: string | null) => setParams({ [key]: next })
  const setRange = (next: ValueRange) => {
    if (next === range) return
    setParams({ range: next, from: next === "custom" ? (start ?? performance.data?.start ?? null) : null, to: null })
  }
  const holdingsView: HoldingsView = searchParams.get("holdings") === "closed" ? "closed" : "open"
  const setHoldingsView = (next: HoldingsView) => setParam("holdings", next === "closed" ? next : null)
  const showUnpriced = () => setHoldingsView("open")
  const unpricedCount = data.unpriced.length
  const note = unpricedCount ? <UnpricedNote count={unpricedCount} onJump={showUnpriced} /> : undefined
  const performanceUnpriced = performance.data?.unpriced.length ?? 0
  const since = performance.data ? sinceDay(range, start, performance.data.start) : null
  const period = (
    <PeriodCard
      performance={performance.data}
      since={since}
      failed={performance.isError}
      comparison={comparison}
      note={end !== null && performanceUnpriced ? unpricedText(performanceUnpriced) : undefined}
    />
  )
  return (
    <PortfolioPanel title={t("Portfolio")} actions={actions} viewRow={viewRow}>
      <Headline range={range} since={since} holdings={data} performance={performance} note={note} />
      <Pair>
        <ValueCard
          holdings={data}
          depotId={depotId}
          range={range}
          performance={performance}
          asReturn={asReturn}
          onRange={setRange}
          onAsReturn={(next) => setParam("chart", next ? "return" : null)}
          comparison={comparison}
          compare={<CompareMenu current={comparison} onOther={() => setComparing(true)} />}
        />
        <AllocationCard holdings={data} depots={depots} depotId={depotId} />
      </Pair>
      <HoldingsCard
        holdings={data}
        depots={depots}
        depotId={depotId}
        view={holdingsView}
        onView={setHoldingsView}
        range={range}
        performance={performance.data}
      />
      <PaperCfds depots={depots} depotId={depotId} />
      {depotId === null ? <TagAllocation holdings={data} /> : null}
      {range === "1d" ? (
        <ReturnsCard depotId={depotId} />
      ) : (
        <Pair>
          {period}
          <ReturnsCard depotId={depotId} />
        </Pair>
      )}
      {comparing ? <CompareDialog current={comparison} onClose={() => setComparing(false)} /> : null}
    </PortfolioPanel>
  )
}

export default PortfolioPage
