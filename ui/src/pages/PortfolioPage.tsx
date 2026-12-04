import { useMemo, useState, type ReactNode } from "react"
import { useQuery } from "@tanstack/react-query"
import { BankIcon } from "@phosphor-icons/react/Bank"
import { ChartPieSliceIcon } from "@phosphor-icons/react/ChartPieSlice"
import { EyeIcon } from "@phosphor-icons/react/Eye"
import { EyeSlashIcon } from "@phosphor-icons/react/EyeSlash"
import { useNavigate, useSearchParams } from "react-router-dom"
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
import { formatCount, formatPercent, formatPricePrivate, formatQuantity, formatShortDate } from "../app/format"
import {
  INSTRUMENT_KIND_LABEL,
  PORTFOLIO_KEY,
  changeDay,
  dayChangePercent,
  depotName,
  holdingPath,
  instrumentName,
  useBookings,
  useDepotScope,
  useDepots,
  useHoldings,
} from "../app/portfolio"
import { setPrivacy, usePrivacy } from "../app/privacy"
import { shortDateLabel } from "../app/transactions"
import { Amount, Gain, PercentChange } from "../components/ui/Amount"
import { IconButton, JumpLink, LinkButton } from "../components/ui/Button"
import { InstrumentGlyph } from "../components/ui/CategoryGlyph"
import { ChartCard, ChartTable, ChartTooltip, type LegendEntry } from "../components/ui/ChartCard"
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
import { SortMenu, type SortDirection, type SortKey } from "../components/ui/SortMenu"
import { categoryColor } from "../components/ui/tokens"
import { RANGE_OPTIONS, dayAxis, parseRange, rangeBase, rangeStart, thinned, timeAxis, type ChartRange } from "./portfolio-ranges"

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
}

function intradayPlot(points: PortfolioIntraday["points"]): Plot {
  return {
    ...timeAxis(points.map((point) => point.at)),
    values: points.map((point) => point.value_cents),
    invested: null,
    pointLabel: (index) => DATE_TIME.format(new Date(points[index].at)),
  }
}

function dailyPlot(points: PortfolioPerformance["points"]): Plot {
  return {
    ...dayAxis(points.map((point) => point.date)),
    values: points.map((point) => point.value_cents),
    invested: points.map((point) => point.invested_cents),
    pointLabel: (index) => FULL_DATE.format(new Date(`${points[index].date}T00:00:00Z`)),
  }
}

// The change over the range: today's price change for 1D, else the gain since the range's base day.
function ChangeLine({
  range,
  start,
  holdings,
  performance,
}: {
  range: ChartRange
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
  const since = performance.start === start ? rangeBase(range) : performance.start
  return (
    <>
      <Gain cents={performance.gain_cents} />
      {/* None while no money was invested in the range. */}
      <> · {performance.ttwror !== null ? formatPercent(performance.ttwror * 100, { signed: true, tenths: true }) : "–"}</>
      {since ? <> since {formatShortDate(since)}</> : null}
    </>
  )
}

const UNPRICED_ANCHOR = "portfolio-unpriced"

// Holdings without any price count as nothing in a total, so a figure that leaves them out says so
// and links to them.
function UnpricedNote({ count, onJump }: { count: number; onJump: () => void }) {
  return (
    <JumpLink target={UNPRICED_ANCHOR} onJump={onJump}>
      Without {count === 1 ? "1 unpriced holding" : `${formatCount(count)} unpriced holdings`}
    </JumpLink>
  )
}

// A value of only unpriced holdings is unknown, not zero.
function ValueTotal({ holdings }: { holdings: PortfolioHoldings }) {
  return !holdings.holdings.length && holdings.unpriced.length ? "–" : <Amount cents={holdings.value_cents} />
}

// A point's value; today's, of a portfolio held only unpriced, is unknown like the total.
function PointValue({ values, index, holdings }: { values: number[]; index: number; holdings: PortfolioHoldings }) {
  return index === values.length - 1 && !holdings.holdings.length && holdings.unpriced.length ? "–" : <Amount cents={values[index]} />
}

const VALUE_LEGEND: LegendEntry[] = [
  { key: "value", label: "Value", color: "var(--ink)", mark: "line" },
  { key: "invested", label: "Invested", color: "var(--ink-3)", mark: "line" },
]

function ValueCard({
  holdings,
  depotId,
  range,
  onRange,
  note,
}: {
  holdings: PortfolioHoldings
  depotId: number | null
  range: ChartRange
  onRange: (range: ChartRange) => void
  note: ReactNode
}) {
  const isDesktop = useIsDesktop()
  const start = rangeStart(range)
  const intradayRange = range === "1d" ? "1d" : range === "1w" ? "5d" : null
  const intraday = useQuery({
    queryKey: [...PORTFOLIO_KEY, "intraday", intradayRange, depotId],
    queryFn: () => apiFetch<PortfolioIntraday>(`/api/portfolio/intraday?${query({ range: intradayRange, depot_id: depotId })}`),
    enabled: intradayRange !== null,
    // Another range's values never stand in while this one loads.
    placeholderData: undefined,
  })
  const performance = useQuery({
    queryKey: [...PORTFOLIO_KEY, "performance", start, depotId],
    queryFn: () => apiFetch<PortfolioPerformance>(`/api/portfolio/performance?${query({ start, depot_id: depotId })}`),
    enabled: range !== "1d",
    placeholderData: undefined,
  })

  // 1W falls back to daily values when there are no intraday points, such as after a restart.
  const intradayPoints = intradayRange ? intraday.data?.points : undefined
  const plot = intradayPoints?.length
    ? intradayPlot(thinned(intradayPoints))
    : range !== "1d" && performance.data
      ? dailyPlot(thinned(performance.data.points))
      : null
  const source = range === "1d" ? intraday : intradayPoints?.length ? intraday : performance
  const waiting = intraday.isLoading || (range !== "1d" && performance.isLoading)
  const empty = plot?.values.length
    ? undefined
    : waiting
      ? "Loading…"
      : source.isError
        ? "Values are unavailable"
        : range === "1d"
          ? "No prices today yet"
          : "No values in this range"

  const total = <ValueTotal holdings={holdings} />
  const pointValue = (index: number) => <PointValue values={plot?.values ?? []} index={index} holdings={holdings} />
  const detail = <ChangeLine range={range} start={start} holdings={holdings} performance={performance.data} />
  return (
    <ChartCard
      title="Value"
      meta={isDesktop ? total : undefined}
      controls={<SegmentedControl label="Range" value={range} options={RANGE_OPTIONS} onChange={onRange} fullWidth={!isDesktop} />}
      controlsBelow
      lead={isDesktop ? { detail, note } : { value: total, detail, note }}
      legend={plot?.invested ? VALUE_LEGEND : []}
      empty={empty}
      table={
        plot ? (
          <ChartTable
            label="Portfolio value"
            columns={plot.invested ? ["Date", "Value", "Invested"] : ["Time", "Value"]}
            rows={plot.values.map((_, index) => ({
              key: String(index),
              cells: [
                plot.pointLabel(index),
                pointValue(index),
                ...(plot.invested ? [<Amount cents={plot.invested[index]} />] : []),
              ],
            }))}
          />
        ) : null
      }
    >
      {(focus) =>
        plot ? (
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
  const navigate = useNavigate()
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
          onSelect={by === "holding" ? (entry) => entry.key !== "other" && navigate(holdingPath(Number(entry.key), depotId)) : undefined}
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
  const navigate = useNavigate()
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
            onOpen={() => navigate(holdingPath(position.instrument.id, depotId))}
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
  const navigate = useNavigate()
  const [sort, setSort] = useState<{ field: SortField; direction: SortDirection }>({ field: "value", direction: "desc" })
  const sorted = useMemo(() => sortHoldings(holdings.holdings, sort.field, sort.direction), [holdings.holdings, sort])
  const count = holdings.holdings.length + holdings.unpriced.length
  // Loaded only once Closed is chosen.
  const realized = useQuery({
    queryKey: [...PORTFOLIO_KEY, "realized-gains", depotId],
    queryFn: () => apiFetch<PortfolioRealizedGains>(`/api/portfolio/realized-gains?${query({ depot_id: depotId })}`),
    enabled: view === "closed",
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
                  onOpen={() => navigate(holdingPath(holding.instrument.id, depotId))}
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
                onOpen={() => navigate(holdingPath(entry.instrument.id, depotId))}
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

function NetWorthCard({ onJump }: { onJump: () => void }) {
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
            cells: [dateLabel(index), ...lines.map((line) => <Amount key={line.key} cents={line.value(index)} />)],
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
                value: <Amount cents={line.value(index)} />,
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
    <ViewRow>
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
    </ViewRow>
  )
}

function PortfolioPage() {
  const isDesktop = useIsDesktop()
  const hidden = usePrivacy()
  const modules = useModules()
  const [searchParams, setSearchParams] = useSearchParams()
  const range = parseRange(searchParams.get("range"), "1y")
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
  if (holdings.error || !holdings.data || bookings.error || !bookings.data) {
    return (
      <Panel title="Portfolio" actions={privacyToggle}>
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

  const setParam = (key: string, next: string | null) => {
    const params = new URLSearchParams(searchParams)
    if (next === null) params.delete(key)
    else params.set(key, next)
    setSearchParams(params, { replace: true })
  }
  const setRange = (next: ChartRange) => setParam("range", next)
  // Kept in the URL, so Back from a closed position returns to the closed list.
  const holdingsView: HoldingsView = searchParams.get("holdings") === "closed" ? "closed" : "open"
  const setHoldingsView = (next: HoldingsView) => setParam("holdings", next === "closed" ? next : null)
  const showUnpriced = () => setHoldingsView("open")
  const unpricedCount = holdings.data.unpriced.length
  const note = unpricedCount ? <UnpricedNote count={unpricedCount} onJump={showUnpriced} /> : undefined
  const value = <ValueCard holdings={holdings.data} depotId={depotId} range={range} onRange={setRange} note={note} />
  const allocation = <AllocationCard holdings={holdings.data} depots={depots.data} depotId={depotId} note={note} />
  return (
    <Panel
      title="Portfolio"
      actions={privacyToggle}
      viewRow={depots.data && depots.data.length > 1 ? <DepotScope depots={depots.data} depotId={depotId} onChange={setDepotId} /> : undefined}
    >
      {isDesktop ? (
        <CardRow>
          {value}
          {allocation}
        </CardRow>
      ) : (
        <>
          {value}
          {allocation}
        </>
      )}
      <HoldingsCard holdings={holdings.data} depots={depots.data} depotId={depotId} view={holdingsView} onView={setHoldingsView} />
      {/* Net worth always counts every real depot, so it shows only while the page does too. */}
      {modules.expenses && depotId === null ? <NetWorthCard onJump={showUnpriced} /> : null}
    </Panel>
  )
}

export default PortfolioPage
