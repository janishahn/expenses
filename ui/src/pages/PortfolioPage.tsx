import { t } from "../i18n/messages"
import { useMemo, useState, type ReactNode } from "react"
import { useQuery, type UseQueryResult } from "@tanstack/react-query"
import { ChartPieSliceIcon } from "@phosphor-icons/react/ChartPieSlice"
import { EyeIcon } from "@phosphor-icons/react/Eye"
import { EyeSlashIcon } from "@phosphor-icons/react/EyeSlash"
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
import { formatCount, formatFromTo, formatPercent, formatQuantity, formatShortDate, formatUnbrokenDate } from "../app/format"
import {
  INSTRUMENT_KIND_LABEL,
  PORTFOLIO_KEY,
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
import { CardRow, Donut, LineChart, type DonutItem } from "../components/ui/Charts"
import { DayBand } from "../components/ui/DayBand"
import { EmptyState, Status } from "../components/ui/EmptyState"
import { useIsDesktop } from "../components/ui/layout-state"
import { AmountCell, AmountPrefix, Cell, HeadToggle, List, ListHead, Row, type Columns } from "../components/ui/LedgerRow"
import { ErrorBody, LoadingBody, Panel, ViewRow } from "../components/ui/Panel"
import { SegmentedControl } from "../components/ui/SegmentedControl"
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

// A chosen depot drops the Depot column, which would repeat it on every row; 1D drops the range's
// gain, which is the day's change.
function holdingColumns(allDepots: boolean, withRange: boolean): Columns {
  const range = withRange ? " 96px" : ""
  return {
    columns: `18px minmax(100px, 1fr)${allDepots ? " minmax(0, 120px)" : ""} 88px 112px 68px${range} 112px 120px`,
    narrowColumns: `18px minmax(0, 1fr) 112px 68px${range} 112px 120px`,
    // The value keeps one width, so the head's switch stays over its figures.
    mobileColumns: "18px minmax(0, 1fr) auto minmax(96px, auto)",
  }
}


type GainUnit = "percent" | "euro"
type ValueShows = "value" | "share"

// A per-browser reading preference, like dismissed missing bookings: the first option until the
// second is chosen.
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
    try {
      window.localStorage.setItem(key, next)
    } catch {
      // Storage can be unavailable (private windows); the choice still applies until reload.
    }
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
// The range's gain sorts under the range's name ("1Y"); 1D has none.
function sortKeys(rangeLabel: string | null): Array<SortKey<SortField>> {
  return [
    { key: "value", label: t("Value"), directions: BY_SIZE, defaultDirection: "desc" },
    { key: "today", label: t("Day"), directions: BY_SIZE, defaultDirection: "desc" },
    ...(rangeLabel ? [{ key: "range" as const, label: rangeLabel, directions: BY_SIZE, defaultDirection: "desc" as const }] : []),
    { key: "unrealized", label: t("Unrealized"), directions: BY_SIZE, defaultDirection: "desc" },
    { key: "name", label: t("Name"), directions: { asc: t("A to Z"), desc: t("Z to A") }, defaultDirection: "asc" },
  ]
}

// Kinds take fixed palette slots so the allocation by kind keeps its colors; unknown kinds are gray.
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
  // Invested capital for daily values; intraday points have none.
  invested: number[] | null
  pointLabel: (index: number) => string
  // Each point's day, in the browser's time zone.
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

// The page's headline figures: the value now, today's change, the unrealized gain on the cost, and
// the gain over the chosen range with its time-weighted return. 1D leaves out the range's gain:
// a day of daily closes would contradict today's change beside it.
function Headline({
  range,
  since,
  holdings,
  performance,
  note,
}: {
  range: ValueRange
  // The day the range's gain counts from; none for a custom window.
  since: string | null
  holdings: PortfolioHoldings
  performance: UseQueryResult<PortfolioPerformance>
  note: ReactNode
}) {
  const isDesktop = useIsDesktop()
  // The percent's base is what the counted holdings were worth at the previous close: those priced on
  // the change's day with a change to show, as the change itself counts them.
  const before = holdings.holdings
    .filter((holding) => holding.price.on === holdings.day_change_on && holding.day_change_cents !== null)
    .reduce((sum, holding) => sum + holding.value_cents - (holding.day_change_cents ?? 0), 0)
  const value: Metric = { label: t("Value"), value: <ValueTotal holdings={holdings} />, detail: note }
  const today: Metric = {
    label: t("Today"),
    // No earlier price to compare with.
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
        {/* None while no money was invested in the range. */}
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

// A value of only unpriced holdings is unknown, not zero.
function ValueTotal({ holdings }: { holdings: PortfolioHoldings }) {
  return !holdings.holdings.length && holdings.unpriced.length ? "–" : <Amount cents={holdings.value_cents} />
}

// On the holdings' day, a portfolio held only unpriced is unknown like the total.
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

// The value's gap to the money invested, shaded where the value is above it and where below; a
// legend entry only for a side the range reaches.
function valueLegend(values: number[], invested: number[]): LegendEntry[] {
  return [
    ...VALUE_LEGEND,
    ...(values.some((value, index) => value > invested[index]) ? [ABOVE_ENTRY] : []),
    ...(values.some((value, index) => value < invested[index]) ? [BELOW_ENTRY] : []),
  ]
}
const BENCHMARK_COLOR = "var(--cat-1)"

// The portfolio's time-weighted return per day beside the comparison ETF's price change since the
// same start; the ETF holds its last price over days it has none.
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
    // None while the range never held priced shares, as the period's return.
    portfolio: points.map((point) => (performance.ttwror === null ? null : point.ttwror * 100)),
    benchmark,
    pointLabel: (index: number) => formatShortDate(points[index].date),
  }
}

const percentOrDash = (value: number | null | undefined) => (value == null ? "–" : formatPercent(value, { signed: true, tenths: true }))

// The value chart as returns: the portfolio's beside the comparison ETF's, both in percent.
function ReturnChart({ performance, focus, height }: { performance: PortfolioPerformance; focus: ChartFocus; height: number }) {
  const plot = returnPlot(performance)
  const name = performance.benchmark ? benchmarkName(performance.benchmark.instrument) : null
  return (
    <LineChart
      labels={plot.labels}
      ticks={plot.ticks}
      height={height}
      zero
      focus={focus}
      // A single day draws no line, so its point shows.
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

function returnTable(performance: PortfolioPerformance) {
  const plot = returnPlot(performance)
  const name = performance.benchmark ? benchmarkName(performance.benchmark.instrument) : null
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

const CHART_OPTIONS = (range: ValueRange) =>
  [
    { value: "value", label: t("Value") },
    // A day has no closes to draw a return from.
    { value: "return", label: t("Return"), disabled: range === "1d" },
  ] as const

// oxlint-disable-next-line complexity
function ValueCard({
  holdings,
  depotId,
  range,
  performance,
  asReturn: wantsReturn,
  onRange,
  onAsReturn,
  compare,
}: {
  holdings: PortfolioHoldings
  depotId: number | null
  range: ValueRange
  performance: UseQueryResult<PortfolioPerformance>
  asReturn: boolean
  onRange: (range: ValueRange) => void
  onAsReturn: (asReturn: boolean) => void
  // Sets the comparison, at the end of the return's legend.
  compare: ReactNode
}) {
  const isDesktop = useIsDesktop()
  // The choice stays in the URL over 1D, so a longer range shows the return again.
  const asReturn = wantsReturn && range !== "1d"
  const intradayRange = asReturn ? null : range === "1d" ? "1d" : range === "1w" ? "5d" : null
  const intraday = useQuery({
    queryKey: [...PORTFOLIO_KEY, "intraday", intradayRange, depotId],
    queryFn: () => apiFetch<PortfolioIntraday>(`/api/portfolio/intraday?${query({ range: intradayRange, depot_id: depotId })}`),
    enabled: intradayRange !== null,
    // Another range's values never stand in while this one loads.
    placeholderData: undefined,
  })

  // 1W falls back to daily values when there are no intraday points, such as after a restart.
  const intradayPoints = intradayRange ? intraday.data?.points : undefined
  const daily = performance.data && range !== "1d" ? performance.data : null
  const plot = intradayPoints?.length ? intradayPlot(thinned(intradayPoints)) : daily && !asReturn ? dailyPlot(thinned(daily.points)) : null
  const source = intradayRange === "1d" || intradayPoints?.length ? intraday : performance
  const waiting = intraday.isLoading || performance.isLoading
  // A range that never held priced shares has no return; a comparison alone still draws.
  const points = asReturn
    ? daily && (daily.ttwror !== null || daily.benchmark?.points.length)
      ? daily.points.length
      : 0
    : (plot?.values.length ?? 0)
  const empty = points
    ? undefined
    : asReturn && daily
      ? t("No return in this range")
      : waiting
      ? t("Loading…")
      : source.isError
        ? t("Values are unavailable")
        : range === "1d"
          ? t("No prices today yet")
          : t("No values in this range")

  const pointValue = (index: number) => (plot ? <PointValue plot={plot} index={index} holdings={holdings} /> : null)
  const benchmark = daily?.benchmark ? benchmarkName(daily.benchmark.instrument) : null
  const legend: LegendEntry[] = asReturn
    ? [
        { key: "portfolio", label: <Term {...term("Time-weighted return")} />, color: "var(--ink)", mark: "line" },
        ...(benchmark
          ? [{ key: "benchmark", label: <Term label={t("{benchmark}, price", { benchmark })} definition={TERMS.Comparison} />, color: BENCHMARK_COLOR, mark: "line" as const }]
          : []),
      ]
    : plot?.invested
      ? valueLegend(plot.values, plot.invested)
      : []
  // The returns at the range's end, which the chart draws without an axis.
  const benchmarkEnd = asReturn && daily && benchmark ? returnPlot(daily).benchmark.at(-1) : null
  // The money invested at the range's end, as the invested line draws it; beside the title on
  // desktop, under it on phones, where the title row has no room.
  const invested = !asReturn && plot?.invested?.length ? <>{t("Invested")} <Amount cents={plot.invested[plot.invested.length - 1]} /></> : null
  const lead =
    asReturn && daily && points
      ? {
          value: daily.ttwror === null ? "–" : signedPercent(daily.ttwror * 100),
          detail: benchmark !== null && benchmarkEnd != null ? t("against {change} for {benchmark}, price", { change: signedPercent(benchmarkEnd), benchmark }) : undefined,
        }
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
      controls={<SegmentedControl label={t("Range")} value={range} options={VALUE_RANGE_OPTIONS} onChange={onRange} fullWidth={!isDesktop} />}
      controlsBelow
      legend={legend}
      // The comparison is set where it shows.
      legendAction={asReturn ? compare : undefined}
      empty={empty}
      table={
        asReturn && daily ? (
          returnTable(daily)
        ) : plot ? (
          <ChartTable
            label={t("Portfolio value")}
            columns={plot.invested ? [t("Date"), t("Value"), t("Invested")] : [t("Time"), t("Value")]}
            rows={plot.values.map((_, index) => ({
              key: String(index),
              cells: [plot.pointLabel(index), pointValue(index), ...(plot.invested ? [<Amount cents={plot.invested[index]} />] : [])],
            }))}
          />
        ) : null
      }
    >
      {(focus) =>
        asReturn && daily ? (
          <ReturnChart performance={daily} focus={focus} height={isDesktop ? 200 : 160} />
        ) : plot ? (
          <LineChart
            labels={plot.labels}
            ticks={plot.ticks}
            height={isDesktop ? 200 : 160}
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
  // One chosen depot would draw a single full ring by depot.
  const byOptions = depotId === null ? (["holding", "kind", "depot"] as const) : (["holding", "kind"] as const)
  const by = depotId !== null && chosenBy === "depot" ? "holding" : chosenBy
  const total = holdings.value_cents
  const share = (value: number) => formatPercent(total ? (value / total) * 100 : 0, { share: true })
  type Slice = { key: string; label: string; value: number; slot: number | null }
  // A paper depot's CFDs, after their fees, as one slice; a loss beyond their margins draws none.
  const cfdValue = (holdings.cfds ?? []).reduce((sum, cfd) => sum + (cfd.value_cents ?? 0), 0) - (holdings.cfd_fees_cents ?? 0)
  const cfdSlice = cfdValue > 0 ? [{ key: CFD_SLICE, label: t("CFDs"), value: cfdValue }] : []
  // Holdings and depots take palette slots by size, so the named slices never share a color.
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
  // The chart names the seven largest holdings and folds the rest; the table keeps every one.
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
      table={
        <ChartTable
          label={{ holding: t("Allocation by holding"), kind: t("Allocation by kind"), depot: t("Allocation by depot") }[by]}
          columns={[byLabel[by], t("Value"), t("Share")]}
          rows={slices.map((slice) => ({ key: slice.key, cells: [slice.label, <Amount cents={slice.value} />, share(slice.value)] }))}
        />
      }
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
  // None for a change that shows as "–"; those stay last in either direction.
  const value = (holding: PortfolioHolding): number | string | null =>
    field === "name"
      ? instrumentName(holding.instrument).toLocaleLowerCase()
      : field === "today"
        ? dayChangePercent(holding)
        : field === "range"
          ? (rangeGains.get(holding.instrument.id) ?? null)
          : field === "unrealized"
          ? // By the figure the column shows.
            unit === "euro"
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
  // None once any of its sales has an unknown cost.
  gainCents: number | null
}

// Securities sold off in every depot, with their realized gain, the latest sale first. A position
// that only left by a transfer out has no sale and is not one.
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
  if (closed === "loading") return <EmptyState inline>{t("Loading…")}</EmptyState>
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
        {closed.map((position) => (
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

// Why an unpriced security has no price: its Yahoo symbol is still being looked up, none was found,
// or one was found without prices yet.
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
  // Each head switches what its column shows, so a cell holds one figure.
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
  // Each holding's gain over the range; 1D has only the day's change.
  const rangeLabel = range === "1d" ? null : (VALUE_RANGE_OPTIONS.find((option) => option.value === range)?.label ?? null)
  const rangeGains = useMemo(
    () => new Map((performance?.holding_gains ?? []).map((entry) => [entry.instrument_id, entry.gain_cents])),
    [performance]
  )
  const field = sort.field === "range" && !rangeLabel ? "value" : sort.field
  // A phone row has room for one change: the day's or the range's when sorted by it, else the gain on the cost.
  const phoneShows = field === "today" || field === "range" ? field : "unrealized"
  const sorted = useMemo(() => sortHoldings(holdings.holdings, field, sort.direction, rangeGains, unit), [holdings.holdings, field, sort.direction, rangeGains, unit])
  const count = holdings.holdings.length + holdings.unpriced.length
  // Each holding's share of the priced value, as in the Allocation legend.
  const weight = (cents: number) => formatPercent(holdings.value_cents ? (cents / holdings.value_cents) * 100 : 0, { share: true })
  const rangeGain = (holding: PortfolioHolding) => {
    const gain = rangeGains.get(holding.instrument.id)
    return gain === undefined ? "–" : <Gain cents={gain} />
  }
  // Loaded only once Closed is chosen.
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
      // The Unpriced band counts its own.
      meta={view === "open" ? holdings.holdings.length : Array.isArray(closed) ? closed.length : undefined}
      actions={
        <>
          {/* Before the control, so leaving Open never moves it. */}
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
              {/* Where its price would be, what holds it up. */}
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

// A request's query string, leaving out what is null.
function query(params: Record<string, string | number | null>): string {
  return new URLSearchParams(
    Object.entries(params).flatMap(([key, value]) => (value === null ? [] : [[key, String(value)]]))
  ).toString()
}

const DISMISSED_GAPS_KEY = "ew.portfolio.dismissedGaps"

// Dismissed missing bookings are a per-browser preference, like hidden dashboard cards.
function readDismissedGaps(): number[] {
  try {
    const stored: unknown = JSON.parse(window.localStorage.getItem(DISMISSED_GAPS_KEY) ?? "[]")
    return Array.isArray(stored) ? stored.filter((id): id is number => typeof id === "number") : []
  } catch {
    return []
  }
}

function storeDismissedGaps(ids: number[]) {
  try {
    window.localStorage.setItem(DISMISSED_GAPS_KEY, JSON.stringify(ids))
  } catch {
    // Storage can be unavailable (private windows); the choice still applies until reload.
  }
}

// The count of entries a missing booking would explain, with the way to them on Activity, for the
// end of the view row. The figures already follow the bank, so it stays quiet, and Dismiss hides it
// until a new gap appears; Activity keeps listing them all.
function useMissingNote(depots: PortfolioAccount[], depotId: number | null): ReactNode {
  const navigate = useNavigate()
  const [dismissed, setDismissed] = useState(readDismissedGaps)
  const ids = depotId !== null ? [depotId] : depots.filter((depot) => depot.kind === "real").map((depot) => depot.id)
  const missing = missingBookings(useCorrections(ids).entries)
  const count = missing.filter((entry) => !dismissed.includes(entry.id)).length
  if (!count) return null
  const dismiss = () => {
    const next = [...new Set([...dismissed, ...missing.map((entry) => entry.id)])]
    storeDismissedGaps(next)
    setDismissed(next)
  }
  return (
    <>
      <Status>{count === 1 ? t("1 missing booking") : t("{count} missing bookings", { count: formatCount(count) })}</Status>
      <Button variant="ghost" size="small" onClick={dismiss}>{t("Dismiss")}</Button>
      <Button variant="ghost" size="small" onClick={() => navigate(`/portfolio/activity${depotId === null ? "" : `?depot=${depotId}`}`)}>{t("Review")}</Button>
    </>
  )
}

// Two cards side by side on desktop; stacked on phones.
function Pair({ children }: { children: ReactNode }) {
  return useIsDesktop() ? <CardRow>{children}</CardRow> : children
}

// A custom window's first and last day; the last defaults to today.
// Each edit writes both dates as shown, so one never moves the other.
function WindowFields({ start, end, onChange }: { start: string | null; end: string | null; onChange: (changes: Record<string, string | null>) => void }) {
  const today = localIsoDate()
  return (
    <>
      <TextField
        type="date"
        aria-label={t("From")}
        value={start ?? ""}
        max={end ?? today}
        onChange={(event) => onChange({ from: event.target.value || null, to: end })}
      />
      <TextField
        type="date"
        aria-label={t("To")}
        value={end ?? today}
        min={start ?? undefined}
        max={today}
        onChange={(event) => onChange({ from: start, to: event.target.value && event.target.value < today ? event.target.value : null })}
      />
    </>
  )
}

function PortfolioPage() {
  const hidden = usePrivacy()
  const depots = useDepots()
  const { depotId, setDepotId } = useDepotScope()
  const holdings = useHoldings(depotId)
  // Only whether there are any.
  const bookings = useBookings({ limit: 1 })
  const [adding, setAdding] = useState(false)
  const isDesktop = useIsDesktop()
  const openImport = useOpenImport()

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
  if (depots.isLoading || holdings.isLoading || bookings.isLoading) {
    return (
      <Panel title={t("Portfolio")} actions={privacyToggle}>
        <LoadingBody label={t("Loading portfolio…")} />
      </Panel>
    )
  }
  // Without the depots, a chosen depot cannot be told from the real ones.
  if (!depots.data || holdings.error || !holdings.data || bookings.error || !bookings.data) {
    // A chosen depot that fails to load can still be left.
    const scope =
      depots.data && depotId !== null ? (
        <ViewRow>
          <DepotScope depots={depots.data} depotId={depotId} onChange={setDepotId} />
        </ViewRow>
      ) : undefined
    return (
      <Panel title={t("Portfolio")} actions={privacyToggle} viewRow={scope}>
        <ErrorBody message={t("Unable to load the portfolio.")} />
      </Panel>
    )
  }
  // A depot from the bank's holdings file alone holds shares without any booking.
  // Only before anything is booked anywhere; a chosen depot keeps its picker.
  if (depotId === null && !bookings.data.length && !holdings.data.holdings.length && !holdings.data.unpriced.length) {
    // Nothing to hide yet, so no privacy toggle. A paper depot, as one from a holdings file alone,
    // is reachable only through the scope.
    const paperScope = depots.data.some((depot) => depot.kind === "paper") ? (
      <ViewRow>
        <DepotScope depots={depots.data} depotId={depotId} onChange={setDepotId} />
      </ViewRow>
    ) : undefined
    return (
      <Panel title={t("Portfolio")} viewRow={paperScope}>
        <EmptyState
          icon={ChartPieSliceIcon}
          action={
            <>
              {/* Dropped or chosen files open the import with their preview. */}
              <PortfolioImportDrop />
              <Button onClick={() => setAdding(true)}>{t("Add booking")}</Button>
            </>
          }
        >{t("No bookings yet")}</EmptyState>
        {adding ? <BookingDialog onClose={() => setAdding(false)} /> : null}
      </Panel>
    )
  }

  return (
    <Overview
      holdings={holdings.data}
      depots={depots.data ?? []}
      depotId={depotId}
      onDepot={setDepotId}
      actions={
        <>
          {importButton}
          {privacyToggle}
        </>
      }
    />
  )
}

// The missing bookings end the view row; a phone gives them a row of their own, so neither the
// date fields nor Review leave the screen.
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

// A paper depot's CFDs, when one is chosen.
function PaperCfds({ depots, depotId }: { depots: PortfolioAccount[]; depotId: number | null }) {
  const depot = depots.find((entry) => entry.id === depotId)
  return depot?.kind === "paper" ? <CfdsCard depotId={depot.id} /> : null
}

// The page once its holdings have loaded: the headline figures, the range's values, allocation,
// holdings, tags, the range's own figures and the returns.
function Overview({
  holdings: data,
  depots,
  depotId,
  onDepot,
  actions,
}: {
  holdings: PortfolioHoldings
  depots: PortfolioAccount[]
  depotId: number | null
  onDepot: (id: number | null) => void
  actions: ReactNode
}) {
  const [searchParams, setSearchParams] = useSearchParams()
  const rangeParam = searchParams.get("range")
  const range = VALUE_RANGE_OPTIONS.find((option) => option.value === rangeParam)?.value ?? "1y"
  const { start, end } = valueWindow(range, searchParams.get("from"), searchParams.get("to"))
  const asReturn = searchParams.get("chart") === "return"
  const [comparing, setComparing] = useState(false)
  // The range's daily values and figures, for the value chart, the gain and the period.
  const performance = useQuery({
    queryKey: [...PORTFOLIO_KEY, "performance", start, end, depotId],
    queryFn: () => apiFetch<PortfolioPerformance>(`/api/portfolio/performance?${query({ start, end, depot_id: depotId })}`),
    // Another range's values never stand in while this one loads.
    placeholderData: undefined,
  })
  const preferences = usePreferences()

  const setParam = (key: string, next: string | null) => {
    const params = new URLSearchParams(searchParams)
    if (next === null) params.delete(key)
    else params.set(key, next)
    setSearchParams(params, { replace: true })
  }
  const setParams = (changes: Record<string, string | null>) => {
    const params = new URLSearchParams(searchParams)
    for (const [key, next] of Object.entries(changes)) {
      if (next === null) params.delete(key)
      else params.set(key, next)
    }
    setSearchParams(params, { replace: true })
  }
  // A custom window starts as the range shown before it.
  const setRange = (next: ValueRange) =>
    setParams({ range: next, from: next === "custom" ? (start ?? performance.data?.start ?? null) : null, to: null })
  // Kept in the URL, so Back from a closed position returns to the closed list.
  const holdingsView: HoldingsView = searchParams.get("holdings") === "closed" ? "closed" : "open"
  const setHoldingsView = (next: HoldingsView) => setParam("holdings", next === "closed" ? next : null)
  const showUnpriced = () => setHoldingsView("open")
  const unpricedCount = data.unpriced.length
  // Said once, under the value: every total on the page leaves the same holdings out.
  const note = unpricedCount ? <UnpricedNote count={unpricedCount} onJump={showUnpriced} /> : undefined
  const performanceUnpriced = performance.data?.unpriced.length ?? 0
  const since = performance.data ? sinceDay(range, start, performance.data.start) : null
  const period = (
    <PeriodCard
      performance={performance.data}
      since={since}
      failed={performance.isError}
      // A past window may have left out other holdings than today's.
      note={end !== null && performanceUnpriced ? unpricedText(performanceUnpriced) : undefined}
    />
  )
  // A sole paper depot is reachable only through the scope.
  const chooseDepot = depots.length > 1 || depotId !== null || depots.some((depot) => depot.kind === "paper")
  const missingNote = useMissingNote(depots, depotId)
  const isDesktop = useIsDesktop()
  const scope =
    chooseDepot || range === "custom" ? (
      <>
        {chooseDepot ? <DepotScope depots={depots} depotId={depotId} onChange={onDepot} /> : null}
        {range === "custom" ? <WindowFields start={start} end={end} onChange={setParams} /> : null}
      </>
    ) : null
  const viewRow = scope || missingNote ? overviewViewRow(scope, missingNote, isDesktop) : undefined
  return (
    <Panel title={t("Portfolio")} actions={actions} viewRow={viewRow}>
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
          compare={<CompareMenu current={preferences.data?.benchmark ?? null} onOther={() => setComparing(true)} />}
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
      {/* 1D's change is today's change in the headline; a period of daily closes would contradict it. */}
      {range === "1d" ? (
        <ReturnsCard depotId={depotId} />
      ) : (
        <Pair>
          {period}
          <ReturnsCard depotId={depotId} />
        </Pair>
      )}
      {comparing ? <CompareDialog current={preferences.data?.benchmark ?? null} onClose={() => setComparing(false)} /> : null}
    </Panel>
  )
}

export default PortfolioPage
