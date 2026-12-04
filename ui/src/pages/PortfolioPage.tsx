import { useMemo, useState, type ReactNode } from "react"
import { useQuery, type UseQueryResult } from "@tanstack/react-query"
import { BankIcon } from "@phosphor-icons/react/Bank"
import { ChartPieSliceIcon } from "@phosphor-icons/react/ChartPieSlice"
import { EyeIcon } from "@phosphor-icons/react/Eye"
import { EyeSlashIcon } from "@phosphor-icons/react/EyeSlash"
import { useSearchParams } from "react-router-dom"
import { apiFetch } from "../app/api"
import type {
  PortfolioAccount,
  PortfolioHolding,
  PortfolioHoldings,
  PortfolioInstrument,
  PortfolioIntraday,
  PortfolioNetWorth,
  PortfolioPerformance,
  PortfolioRealizedGains,
  PortfolioUnpriced,
} from "../app/api-types"
import { useModules } from "../app/auth"
import { formatCount, formatDateRange, formatPercent, formatPricePrivate, formatQuantity, formatShortDate } from "../app/format"
import {
  INSTRUMENT_KIND_LABEL,
  PORTFOLIO_KEY,
  changeDay,
  dayChangePercent,
  depotName,
  holdingPath,
  instrumentName,
  benchmarkName,
  localIsoDate,
  useBookings,
  useDepotScope,
  useDepots,
  useHoldings,
  usePreferences,
  useOpenHolding,
} from "../app/portfolio"
import { setPrivacy, usePrivacy } from "../app/privacy"
import { shortDateLabel } from "../app/transactions"
import { Amount, Gain, PercentChange } from "../components/ui/Amount"
import { IconButton, JumpLink, LinkButton } from "../components/ui/Button"
import { InstrumentGlyph } from "../components/ui/CategoryGlyph"
import { ChartCard, ChartTable, ChartTooltip, type ChartFocus, type LegendEntry } from "../components/ui/ChartCard"
import { CardRow, Donut, LineChart, type DonutItem } from "../components/ui/Charts"
import { DayBand } from "../components/ui/DayBand"
import { EmptyState } from "../components/ui/EmptyState"
import { useIsDesktop } from "../components/ui/layout-state"
import { AmountCell, AmountPrefix, Cell, List, ListHead, Row, type Columns } from "../components/ui/LedgerRow"
import { Menu, MenuItem } from "../components/ui/Menu"
import { ErrorBody, LoadingBody, Panel, ViewRow } from "../components/ui/Panel"
import { Pill } from "../components/ui/Pill"
import { SegmentedControl } from "../components/ui/SegmentedControl"
import { Sheet } from "../components/ui/Sheet"
import { TextField } from "../components/ui/TextField"
import { SortMenu, type SortDirection, type SortKey } from "../components/ui/SortMenu"
import { categoryColor } from "../components/ui/tokens"
import { CompareDialog, PeriodCard, ReturnsCard } from "./PortfolioPeriodCards"
import { VALUE_RANGE_OPTIONS, dayAxis, rangeBase, thinned, timeAxis, valueWindow, type ValueRange } from "./portfolio-ranges"
import { TagAllocation } from "./TagAllocation"

const HOLDING_COLUMNS: Columns = {
  columns: "18px minmax(160px, 1fr) minmax(0, 140px) 104px 128px 76px 128px 128px",
  narrowColumns: "18px minmax(0, 1fr) 128px 76px 128px 128px",
  mobileColumns: "18px minmax(0, 1fr) auto auto",
}
const CLOSED_COLUMNS: Columns = {
  columns: "18px minmax(160px, 1fr) minmax(0, 140px) 104px 128px",
  narrowColumns: "18px minmax(0, 1fr) 104px 128px",
  mobileColumns: "18px minmax(0, 1fr) auto",
}

const FULL_DATE = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" })
const DATE_TIME = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })

type SortField = "value" | "name" | "today" | "unrealized"
const SORT_KEYS: ReadonlyArray<SortKey<SortField>> = [
  { key: "value", label: "Value", directions: { asc: "Lowest first", desc: "Highest first" }, defaultDirection: "desc" },
  { key: "today", label: "Day", directions: { asc: "Lowest first", desc: "Highest first" }, defaultDirection: "desc" },
  { key: "unrealized", label: "Unrealized", directions: { asc: "Lowest first", desc: "Highest first" }, defaultDirection: "desc" },
  { key: "name", label: "Name", directions: { asc: "A to Z", desc: "Z to A" }, defaultDirection: "asc" },
]

// Kinds take fixed palette slots so the allocation by kind keeps its colors; unknown kinds are gray.
const KIND_SLOT: Record<string, number> = { etf: 1, stock: 3, fund: 6, etc: 5 }

type AllocationBy = "holding" | "kind" | "depot"

function depotsLabel(holding: PortfolioHolding | PortfolioUnpriced, depots: PortfolioAccount[] | undefined): string {
  if ("accounts" in holding) {
    return holding.accounts.length > 1 ? `${holding.accounts.length} depots` : depotName(depots, holding.accounts[0].account_id)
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
    pointLabel: (index) => DATE_TIME.format(new Date(points[index].at)),
    dates: points.map((point) => localIsoDate(new Date(point.at))),
  }
}

function dailyPlot(points: PortfolioPerformance["points"]): Plot {
  return {
    ...dayAxis(points.map((point) => point.date)),
    values: points.map((point) => point.value_cents),
    invested: points.map((point) => point.invested_cents),
    pointLabel: (index) => FULL_DATE.format(new Date(`${points[index].date}T00:00:00Z`)),
    dates: points.map((point) => point.date),
  }
}

// The change over the range: today's price change for 1D, else the gain since the range's base day,
// or across a custom window.
function ChangeLine({
  range,
  start,
  holdings,
  performance,
}: {
  range: ValueRange
  start: string | null
  holdings: PortfolioHoldings
  performance: PortfolioPerformance | undefined
}) {
  if (range === "1d") {
    // No earlier price to compare with.
    if (!holdings.day_change_on) return "–"
    const before = holdings.value_cents - holdings.day_change_cents
    return (
      <>
        <Gain cents={holdings.day_change_cents} />
        {before > 0 ? <> · {formatPercent((holdings.day_change_cents / before) * 100, { signed: true, tenths: true })}</> : null}{" "}
        {changeDay(holdings.day_change_on ? [holdings.day_change_on] : [])}
      </>
    )
  }
  if (!performance) return null
  const since = range === "custom" ? null : performance.start === start ? rangeBase(range) : performance.start
  return (
    <>
      <Gain cents={performance.gain_cents} />
      {/* None while no money was invested in the range. */}
      <> · {performance.ttwror !== null ? formatPercent(performance.ttwror * 100, { signed: true, tenths: true }) : "–"}</>
      {range === "custom" ? <> · {formatDateRange(performance.start, performance.end)}</> : since ? <> since {formatShortDate(since)}</> : null}
    </>
  )
}

const UNPRICED_ANCHOR = "portfolio-unpriced"

// Holdings without any price count as nothing in a total, so a figure that leaves them out says so
// and links to them.
const unpricedText = (count: number) => `Without ${count === 1 ? "1 unpriced holding" : `${formatCount(count)} unpriced holdings`}`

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
  { key: "value", label: "Value", color: "var(--ink)", mark: "line" },
  { key: "invested", label: "Invested", color: "var(--ink-3)", mark: "line" },
]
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
    pointLabel: (index: number) => FULL_DATE.format(new Date(`${points[index].date}T00:00:00Z`)),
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
            { key: "portfolio", label: "Portfolio", value: percentOrDash(plot.portfolio[index]), color: "var(--ink)", mark: "line" },
            ...(name ? [{ key: "benchmark", label: `${name}, price`, value: percentOrDash(plot.benchmark[index]), color: BENCHMARK_COLOR, mark: "line" as const }] : []),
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
      label="Portfolio return"
      columns={["Date", "Portfolio", ...(name ? [`${name}, price`] : [])]}
      rows={plot.portfolio.map((value, index) => ({
        key: String(index),
        cells: [plot.pointLabel(index), percentOrDash(value), ...(name ? [percentOrDash(plot.benchmark[index])] : [])],
      }))}
    />
  )
}

// oxlint-disable-next-line complexity
function ValueCard({
  holdings,
  depotId,
  range,
  start,
  performance,
  asReturn,
  onRange,
  onAsReturn,
  onCompare,
  note,
}: {
  holdings: PortfolioHoldings
  depotId: number | null
  range: ValueRange
  start: string | null
  performance: UseQueryResult<PortfolioPerformance>
  asReturn: boolean
  onRange: (range: ValueRange) => void
  onAsReturn: (asReturn: boolean) => void
  onCompare: () => void
  note: ReactNode
}) {
  const isDesktop = useIsDesktop()
  const intradayRange = asReturn ? null : range === "1d" ? "1d" : range === "1w" ? "5d" : null
  const intraday = useQuery({
    queryKey: [...PORTFOLIO_KEY, "intraday", intradayRange, depotId],
    queryFn: () => apiFetch<PortfolioIntraday>(`/api/portfolio/intraday?${query({ range: intradayRange, depot_id: depotId })}`),
    enabled: intradayRange !== null,
    // Another range's values never stand in while this one loads.
    placeholderData: undefined,
  })

  // 1W falls back to daily values when there are no intraday points, such as after a restart; 1D
  // has none but as a return.
  const intradayPoints = intradayRange ? intraday.data?.points : undefined
  const daily = performance.data && (asReturn || range !== "1d") ? performance.data : null
  const plot = intradayPoints?.length ? intradayPlot(thinned(intradayPoints)) : daily && !asReturn ? dailyPlot(thinned(daily.points)) : null
  const source = intradayRange === "1d" || intradayPoints?.length ? intraday : performance
  const waiting = intraday.isLoading || performance.isLoading
  const points = asReturn ? (daily?.points.length ?? 0) : (plot?.values.length ?? 0)
  const empty = points
    ? undefined
    : waiting
      ? "Loading…"
      : source.isError
        ? "Values are unavailable"
        : range === "1d" && !asReturn
          ? "No prices today yet"
          : "No values in this range"

  const total = <ValueTotal holdings={holdings} />
  const pointValue = (index: number) => (plot ? <PointValue plot={plot} index={index} holdings={holdings} /> : null)
  const detail = <ChangeLine range={range} start={start} holdings={holdings} performance={performance.data} />
  const benchmark = daily?.benchmark ? benchmarkName(daily.benchmark.instrument) : null
  const legend: LegendEntry[] = asReturn
    ? [
        { key: "portfolio", label: "Portfolio", color: "var(--ink)", mark: "line" },
        ...(benchmark ? [{ key: "benchmark", label: `${benchmark}, price`, color: BENCHMARK_COLOR, mark: "line" as const }] : []),
      ]
    : plot?.invested
      ? VALUE_LEGEND
      : []
  return (
    <ChartCard
      title="Value"
      meta={isDesktop ? total : undefined}
      controls={<SegmentedControl label="Range" value={range} options={VALUE_RANGE_OPTIONS} onChange={onRange} fullWidth={!isDesktop} />}
      controlsBelow
      lead={isDesktop ? { detail, note } : { value: total, detail, note }}
      legend={legend}
      empty={empty}
      menu={
        <>
          <MenuItem checked={asReturn} onSelect={() => onAsReturn(!asReturn)}>
            Show as return
          </MenuItem>
          <MenuItem onSelect={onCompare}>Compare with…</MenuItem>
        </>
      }
      table={
        asReturn && daily ? (
          returnTable(daily)
        ) : plot ? (
          <ChartTable
            label="Portfolio value"
            columns={plot.invested ? ["Date", "Value", "Invested"] : ["Time", "Value"]}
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
            tooltip={(index) => (
              <ChartTooltip
                title={plot.pointLabel(index)}
                rows={[
                  { key: "value", label: "Value", value: pointValue(index), color: "var(--ink)", mark: "line" },
                  ...(plot.invested
                    ? [{ key: "invested", label: "Invested", value: <Amount cents={plot.invested[index]} />, color: "var(--ink-3)", mark: "line" as const }]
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
  note,
}: {
  holdings: PortfolioHoldings
  depots: PortfolioAccount[] | undefined
  depotId: number | null
  note: ReactNode
}) {
  const openHolding = useOpenHolding()
  const isDesktop = useIsDesktop()
  const [by, setBy] = useState<AllocationBy>("holding")
  const total = holdings.value_cents
  const share = (value: number) => formatPercent(total ? (value / total) * 100 : 0, { share: true })
  type Slice = { key: string; label: string; value: number; slot: number | null }
  // Holdings and depots take palette slots by size, so the named slices never share a color.
  const slices: Slice[] =
    by === "holding"
      ? [...holdings.holdings]
          .sort((a, b) => b.value_cents - a.value_cents)
          .map((holding, index) => ({
            key: String(holding.instrument.id),
            label: instrumentName(holding.instrument),
            value: holding.value_cents,
            slot: index + 1,
          }))
      : by === "kind"
        ? holdings.kinds.map((entry) => ({
            key: entry.kind ?? "unknown",
            label: entry.kind ? INSTRUMENT_KIND_LABEL[entry.kind] : "Unknown",
            value: entry.value_cents,
            slot: entry.kind ? (KIND_SLOT[entry.kind] ?? null) : null,
          }))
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
      ? [...slices.slice(0, 7), { key: "other", label: "Other", value: slices.slice(7).reduce((sum, slice) => sum + slice.value, 0), slot: null }]
      : slices
  const items: DonutItem[] = shown.map((slice) => ({
    key: slice.key,
    label: slice.label,
    value: slice.value,
    color: categoryColor(slice.slot),
    amount: <Amount cents={slice.value} />,
    share: share(slice.value),
  }))
  const byLabel = { holding: "Holding", kind: "Kind", depot: "Depot" }
  return (
    <ChartCard
      title="Allocation"
      controls={
        <SegmentedControl
          label="Allocation by"
          value={by}
          options={(["holding", "kind", "depot"] as const).map((value) => ({ value, label: byLabel[value] }))}
          onChange={setBy}
        />
      }
      lead={note ? { note } : undefined}
      empty={total > 0 ? undefined : "No priced holdings"}
      table={
        <ChartTable
          label={`Allocation by ${byLabel[by].toLowerCase()}`}
          columns={[byLabel[by], "Value", "Share"]}
          rows={slices.map((slice) => ({ key: slice.key, cells: [slice.label, <Amount cents={slice.value} />, share(slice.value)] }))}
        />
      }
    >
      {(focus) => (
        <Donut
          focus={focus}
          items={items}
          center={<Amount cents={total} decimals={false} />}
          centerLabel={isDesktop ? "Value" : undefined}
          compact={!isDesktop}
          tooltip={(entry) => <ChartTooltip rows={[{ key: entry.key, label: entry.label, value: entry.amount, color: entry.color }]} actionLabel="Holding" />}
          onSelect={by === "holding" ? (entry) => entry.key !== "other" && openHolding(holdingPath(Number(entry.key), depotId)) : undefined}
        />
      )}
    </ChartCard>
  )
}

function sortHoldings(holdings: PortfolioHolding[], field: SortField, direction: SortDirection): PortfolioHolding[] {
  const value = (holding: PortfolioHolding): number | string =>
    field === "name"
      ? instrumentName(holding.instrument).toLocaleLowerCase()
      : field === "today"
        ? (dayChangePercent(holding) ?? -Infinity)
        : field === "unrealized"
          ? holding.unrealized_gain_cents
          : holding.value_cents
  const sign = direction === "asc" ? 1 : -1
  return [...holdings].sort((a, b) => {
    const left = value(a)
    const right = value(b)
    return (left < right ? -1 : left > right ? 1 : 0) * sign
  })
}

type ClosedPosition = {
  instrument: PortfolioInstrument
  accountIds: number[]
  lastSold: string
  gainCents: number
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
    entry.gainCents += sale.gain_cents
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
  if (closed === "loading") return <EmptyState inline>Loading…</EmptyState>
  if (!closed) return <EmptyState inline>Closed positions are unavailable</EmptyState>
  if (!closed.length) return <EmptyState inline>No closed positions</EmptyState>
  return (
    <>
      <ListHead {...CLOSED_COLUMNS}>
        <span />
        <span>Security</span>
        <Cell hide="narrow">Depot</Cell>
        <Cell align="right" hide="mobile">
          Sold
        </Cell>
        <Cell align="right">Realized gain</Cell>
      </ListHead>
      <List flat label="Closed positions">
        {closed.map((position) => (
          <Row
            key={position.instrument.id}
            {...CLOSED_COLUMNS}
            label={instrumentName(position.instrument)}
            onOpen={() => openHolding(holdingPath(position.instrument.id, depotId))}
          >
            <InstrumentGlyph instrument={position.instrument} />
            <Cell>{instrumentName(position.instrument)}</Cell>
            <Cell tone="muted" hide="narrow">
              {position.accountIds.length > 1 ? `${position.accountIds.length} depots` : depotName(depots, position.accountIds[0])}
            </Cell>
            <Cell align="right" tone="muted" hide="mobile">
              {formatShortDate(position.lastSold)}
            </Cell>
            <AmountCell>
              <Gain cents={position.gainCents} />
            </AmountCell>
          </Row>
        ))}
      </List>
    </>
  )
}

export type HoldingsView = "open" | "closed"

function HoldingsCard({
  holdings,
  depots,
  depotId,
  view,
  onView,
}: {
  holdings: PortfolioHoldings
  depots: PortfolioAccount[] | undefined
  depotId: number | null
  view: HoldingsView
  onView: (view: HoldingsView) => void
}) {
  const openHolding = useOpenHolding()
  const [sort, setSort] = useState<{ field: SortField; direction: SortDirection }>({ field: "value", direction: "desc" })
  const sorted = useMemo(() => sortHoldings(holdings.holdings, sort.field, sort.direction), [holdings.holdings, sort])
  const count = holdings.holdings.length + holdings.unpriced.length
  // Loaded only once Closed is chosen.
  const realized = useQuery({
    queryKey: [...PORTFOLIO_KEY, "realized-gains", depotId],
    queryFn: () => apiFetch<PortfolioRealizedGains>(`/api/portfolio/realized-gains?${query({ depot_id: depotId })}`),
    enabled: view === "closed",
    placeholderData: undefined,
  })
  const closed = realized.isLoading ? "loading" : realized.data ? closedPositions(realized.data.sales, holdings) : undefined
  return (
    <Sheet
      title="Holdings"
      meta={view === "open" ? count : Array.isArray(closed) ? closed.length : undefined}
      actions={
        <>
          <SegmentedControl
            label="Positions"
            value={view}
            options={[
              { value: "open", label: "Open" },
              { value: "closed", label: "Closed" },
            ]}
            onChange={onView}
          />
          {view === "open" ? (
            <SortMenu keys={SORT_KEYS} value={sort.field} direction={sort.direction} onChange={(field, direction) => setSort({ field, direction })} />
          ) : null}
        </>
      }
      body="flush"
    >
      {view === "closed" ? (
        <ClosedList closed={closed} depots={depots} depotId={depotId} />
      ) : count ? (
        <>
          <ListHead {...HOLDING_COLUMNS}>
            <span />
            <span>Security</span>
            <Cell hide="narrow">Depot</Cell>
            <Cell align="right" hide="narrow">
              Shares
            </Cell>
            <Cell align="right" hide="mobile">
              Price
            </Cell>
            <Cell align="right">Day</Cell>
            <Cell align="right" hide="mobile">
              Unrealized
            </Cell>
            <Cell align="right">Value</Cell>
          </ListHead>
          <List flat label="Holdings">
            {sorted.map((holding) => {
              const change = dayChangePercent(holding)
              return (
                <Row
                  key={holding.instrument.id}
                  {...HOLDING_COLUMNS}
                  label={instrumentName(holding.instrument)}
                  onOpen={() => openHolding(holdingPath(holding.instrument.id, depotId))}
                >
                  <InstrumentGlyph instrument={holding.instrument} />
                  <Cell>{instrumentName(holding.instrument)}</Cell>
                  <Cell tone="muted" hide="narrow">
                    {depotsLabel(holding, depots)}
                  </Cell>
                  <Cell align="right" hide="narrow">
                    {formatQuantity(holding.quantity_e8)}
                  </Cell>
                  <Cell align="right" hide="mobile">
                    {holding.price.stale ? <AmountPrefix>{shortDateLabel(holding.price.on)}</AmountPrefix> : null}
                    {formatPricePrivate(holding.price.price_micros)}
                  </Cell>
                  <Cell align="right">{change === null ? "–" : <PercentChange percent={change} />}</Cell>
                  <Cell align="right" hide="mobile">
                    <Gain cents={holding.unrealized_gain_cents} />
                  </Cell>
                  <AmountCell>
                    <Amount cents={holding.value_cents} />
                  </AmountCell>
                </Row>
              )
            })}
            {holdings.unpriced.length ? <DayBand label="Unpriced" end={holdings.unpriced.length} anchor={UNPRICED_ANCHOR} /> : null}
            {holdings.unpriced.map((entry) => (
              <Row
                key={entry.instrument.id}
                {...HOLDING_COLUMNS}
                label={instrumentName(entry.instrument)}
                onOpen={() => openHolding(holdingPath(entry.instrument.id, depotId))}
              >
                <InstrumentGlyph instrument={entry.instrument} />
                <Cell>{instrumentName(entry.instrument)}</Cell>
                <Cell tone="muted" hide="narrow" />
                <Cell align="right" hide="narrow">
                  {formatQuantity(entry.quantity_e8)}
                </Cell>
                <Cell align="right" tone="faint" hide="mobile">
                  –
                </Cell>
                <Cell align="right" tone="faint">
                  –
                </Cell>
                <Cell align="right" tone="faint" hide="mobile">
                  –
                </Cell>
                <Cell align="right" tone="faint">
                  –
                </Cell>
              </Row>
            ))}
          </List>
        </>
      ) : (
        <EmptyState inline>No open positions</EmptyState>
      )}
    </Sheet>
  )
}

function NetWorthCard({ holdings, onJump }: { holdings: PortfolioHoldings; onJump: () => void }) {
  const isDesktop = useIsDesktop()
  const netWorth = useQuery({
    queryKey: [...PORTFOLIO_KEY, "net-worth"],
    queryFn: () => apiFetch<PortfolioNetWorth>("/api/portfolio/net-worth"),
  })
  const points = thinned(netWorth.data?.points ?? [])
  const axis = dayAxis(points.map((point) => point.date))
  const last = points[points.length - 1]
  // Holdings without any price count as nothing, so say they are missing.
  const unpriced = netWorth.data?.unpriced.length ?? 0
  const lines = [
    { key: "total", label: "Net worth", color: "var(--ink)", value: (index: number) => points[index].total_cents },
    { key: "portfolio", label: "Portfolio", color: "var(--cat-1)", value: (index: number) => points[index].portfolio_cents },
    { key: "balance", label: "Balance", color: "var(--cat-5)", value: (index: number) => points[index].balance_cents },
  ]
  const dateLabel = (index: number) => FULL_DATE.format(new Date(`${points[index].date}T00:00:00Z`))
  const lineValue = (line: (typeof lines)[number], index: number) =>
    line.key === "portfolio" && unknownOn(points[index].date, holdings) ? "–" : <Amount cents={line.value(index)} />
  return (
    <ChartCard
      title="Net worth"
      meta={last ? <><Amount cents={last.total_cents} decimals={false} /> today</> : undefined}
      lead={unpriced ? { note: <UnpricedNote count={unpriced} onJump={onJump} /> } : undefined}
      legend={lines.map((line) => ({ key: line.key, label: line.label, color: line.color, mark: "line" as const }))}
      empty={netWorth.isLoading ? "Loading…" : netWorth.isError ? "Net worth is unavailable" : points.length ? undefined : "No bookings yet"}
      table={
        <ChartTable
          label="Net worth"
          columns={["Date", ...lines.map((line) => line.label)]}
          rows={points.map((_, index) => ({
            key: String(index),
            cells: [dateLabel(index), ...lines.map((line) => lineValue(line, index))],
          }))}
        />
      }
    >
      {(focus) => (
        <LineChart
          labels={axis.labels}
          ticks={axis.ticks}
          height={isDesktop ? 180 : 140}
          focus={focus}
          series={lines.map((line) => ({ key: line.key, values: points.map((_, index) => line.value(index)), color: line.color }))}
          tooltip={(index) => (
            <ChartTooltip
              title={dateLabel(index)}
              rows={lines.map((line) => ({
                key: line.key,
                label: line.label,
                value: lineValue(line, index),
                color: line.color,
                mark: "line" as const,
              }))}
            />
          )}
        />
      )}
    </ChartCard>
  )
}

// A request's query string, leaving out what is null.
function query(params: Record<string, string | number | null>): string {
  return new URLSearchParams(
    Object.entries(params).flatMap(([key, value]) => (value === null ? [] : [[key, String(value)]]))
  ).toString()
}

// Which depots the page's figures cover: every real depot, or one depot, real or virtual.
function DepotScope({ depots, depotId, onChange }: { depots: PortfolioAccount[]; depotId: number | null; onChange: (id: number | null) => void }) {
  const ordered = [...depots].sort((a, b) => Number(a.kind === "virtual") - Number(b.kind === "virtual") || Number(Boolean(a.archived_at)) - Number(Boolean(b.archived_at)))
  const all = depots.some((depot) => depot.kind === "virtual") ? "All real depots" : "All depots"
  return (
    <Menu
      label="Depot"
      align="start"
      trigger={
        <Pill icon={BankIcon} set={depotId !== null} onClear={depotId !== null ? () => onChange(null) : undefined} clearLabel={`Show ${all.toLowerCase()}`}>
          {depotId === null ? all : depotName(depots, depotId)}
        </Pill>
      }
    >
      <MenuItem checked={depotId === null} onSelect={() => onChange(null)}>
        {all}
      </MenuItem>
      {ordered.map((depot) => (
        <MenuItem key={depot.id} checked={depotId === depot.id} onSelect={() => onChange(depot.id)}>
          {depotName(depots, depot.id)}
        </MenuItem>
      ))}
    </Menu>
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
        aria-label="From"
        value={start ?? ""}
        max={end ?? today}
        onChange={(event) => onChange({ from: event.target.value || null, to: end })}
      />
      <TextField
        type="date"
        aria-label="To"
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

  const privacyToggle = (
    <IconButton
      icon={hidden ? EyeIcon : EyeSlashIcon}
      label={hidden ? "Show amounts" : "Hide amounts"}
      aria-pressed={hidden}
      onClick={() => setPrivacy(!hidden)}
    />
  )
  if (depots.isLoading || holdings.isLoading || bookings.isLoading) {
    return (
      <Panel title="Portfolio" actions={privacyToggle}>
        <LoadingBody label="Loading portfolio…" />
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
      <Panel title="Portfolio" actions={privacyToggle} viewRow={scope}>
        <ErrorBody message="Unable to load the portfolio." />
      </Panel>
    )
  }
  if (!bookings.data.length) {
    return (
      <Panel title="Portfolio" actions={privacyToggle}>
        <EmptyState
          icon={ChartPieSliceIcon}
          action={
            <LinkButton to="/portfolio/activity" variant="primary">
              Open Activity
            </LinkButton>
          }
        >
          No bookings yet.
        </EmptyState>
      </Panel>
    )
  }

  return <Overview holdings={holdings.data} depots={depots.data ?? []} depotId={depotId} onDepot={setDepotId} actions={privacyToggle} />
}

// The page once its holdings have loaded: the range's value and figures, allocation, holdings,
// returns and net worth.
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
  const modules = useModules()
  const [searchParams, setSearchParams] = useSearchParams()
  const rangeParam = searchParams.get("range")
  const range = VALUE_RANGE_OPTIONS.find((option) => option.value === rangeParam)?.value ?? "1y"
  const { start, end } = valueWindow(range, searchParams.get("from"), searchParams.get("to"))
  const asReturn = searchParams.get("chart") === "return"
  const [comparing, setComparing] = useState(false)
  // The range's daily values and figures, for the value chart and the period's summary.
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
  const note = unpricedCount ? <UnpricedNote count={unpricedCount} onJump={showUnpriced} /> : undefined
  const value = (
    <ValueCard
      holdings={data}
      depotId={depotId}
      range={range}
      start={start}
      performance={performance}
      asReturn={asReturn}
      onRange={setRange}
      onAsReturn={(next) => setParam("chart", next ? "return" : null)}
      onCompare={() => setComparing(true)}
      note={note}
    />
  )
  const performanceUnpriced = performance.data?.unpriced.length ?? 0
  const period = (
    <PeriodCard
      performance={performance.data}
      failed={performance.isError}
      closingUnknown={end === null && !data.holdings.length && data.unpriced.length > 0}
      // A past window's unpriced holdings may differ from today's Unpriced band, so only today's link to it.
      note={!performanceUnpriced ? undefined : end === null ? <UnpricedNote count={performanceUnpriced} onJump={showUnpriced} /> : unpricedText(performanceUnpriced)}
    />
  )
  // A sole virtual depot is reachable only through the scope.
  const chooseDepot = depots.length > 1 || depotId !== null || depots.some((depot) => depot.kind === "virtual")
  const viewRow =
    chooseDepot || range === "custom" ? (
      <ViewRow>
        {chooseDepot ? <DepotScope depots={depots} depotId={depotId} onChange={onDepot} /> : null}
        {range === "custom" ? <WindowFields start={start} end={end} onChange={setParams} /> : null}
      </ViewRow>
    ) : undefined
  const allocation = <AllocationCard holdings={data} depots={depots} depotId={depotId} note={note} />
  return (
    <Panel
      title="Portfolio"
      actions={actions}
      viewRow={viewRow}
    >
      <Pair>
        {value}
        {allocation}
      </Pair>
      <HoldingsCard holdings={data} depots={depots} depotId={depotId} view={holdingsView} onView={setHoldingsView} />
      {depotId === null ? <TagAllocation /> : null}
      {/* 1D's change is the holdings' day change in the Value header; a period of daily closes
          would contradict it. */}
      {range === "1d" ? (
        <ReturnsCard depotId={depotId} />
      ) : (
        <Pair>
          {period}
          <ReturnsCard depotId={depotId} />
        </Pair>
      )}
      {/* Net worth always counts every real depot, so it shows only while the page does too. */}
      {modules.expenses && depotId === null ? <NetWorthCard holdings={data} onJump={showUnpriced} /> : null}
      {comparing ? <CompareDialog current={preferences.data?.benchmark ?? null} onClose={() => setComparing(false)} /> : null}
    </Panel>
  )
}

export default PortfolioPage
