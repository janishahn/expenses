import { Fragment, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { EyeIcon } from "@phosphor-icons/react/Eye"
import { EyeSlashIcon } from "@phosphor-icons/react/EyeSlash"
import { useSearchParams } from "react-router-dom"
import { apiFetch } from "../app/api"
import type { PortfolioAccount, PortfolioDividendIncome, PortfolioDividends, PortfolioFeesTaxes, PortfolioInstrument, PortfolioTransaction } from "../app/api-types"
import { formatAmount, formatComparisonWindow, formatCount } from "../app/format"
import { setPrivacy, usePrivacy } from "../app/privacy"
import { term } from "../app/terms"
import { PORTFOLIO_KEY, depotName, instrumentName, localIsoDate, useBookings, useDepots } from "../app/portfolio"
import { shortDateLabel } from "../app/transactions"
import { Amount } from "../components/ui/Amount"
import { Button, IconButton } from "../components/ui/Button"
import { InstrumentGlyph } from "../components/ui/CategoryGlyph"
import { ChartCard, ChartTable, ChartTooltip, type LegendEntry } from "../components/ui/ChartCard"
import { ColumnChart, type ColumnSeries } from "../components/ui/Charts"
import { DayBand } from "../components/ui/DayBand"
import { EmptyState } from "../components/ui/EmptyState"
import { useIsDesktop } from "../components/ui/layout-state"
import { AmountCell, Cell, List, Row, type Columns } from "../components/ui/LedgerRow"
import { ErrorBody, LoadingBody, Panel, ViewRow } from "../components/ui/Panel"
import { WeekStepper } from "../components/ui/PeriodControl"
import { SegmentedControl } from "../components/ui/SegmentedControl"
import { MetricStrip, Sheet, SummaryCard, type Metric } from "../components/ui/Sheet"
import { categoryColor } from "../components/ui/tokens"
import { buildSearchParams } from "../lib/searchParams"
import { BookingDialog, BookingMenuItems, type BookingDraft } from "./BookingDialog"
import { DividendIncome } from "./DividendIncome"

type Grouping = "month" | "year"

// Charts name the seven largest securities and fold the rest into Other.
const NAMED = 7
const SHORT_MONTH = new Intl.DateTimeFormat("en-US", { month: "short", timeZone: "UTC" })
const LONG_MONTH = new Intl.DateTimeFormat("en-US", { month: "long", timeZone: "UTC" })
const MONTHS = Array.from({ length: 12 }, (_, index) => new Date(Date.UTC(2000, index, 1)))
const PAYMENT_COLUMNS: Columns = {
  columns: "18px minmax(0, 1fr) 120px 64px 120px 120px",
  mobileColumns: "18px minmax(0, 1fr) auto",
}

const amountTick = (cents: number) => formatAmount(cents, "balance", false)

// The same window a year earlier: all of the previous year, or as many days of it while this one runs.
// The years the stepper reaches: from the first with data through this one, or a later one that
// holds a booked payment.
function yearBounds(thisYear: number, dividends: PortfolioDividends | undefined, feesTaxes: PortfolioFeesTaxes | undefined) {
  const years = [thisYear, ...(dividends?.months ?? []).map((month) => month.year), ...(feesTaxes?.years ?? []).map((entry) => entry.year)]
  return { firstYear: Math.min(...years), lastYear: Math.max(...years) }
}

function previousWindow(year: number, today: string): { start: string; end: string } {
  const start = `${year - 1}-01-01`
  if (year !== Number(today.slice(0, 4))) return { start, end: `${year - 1}-12-31` }
  const end = new Date(Date.UTC(year - 1, Number(today.slice(5, 7)) - 1, Number(today.slice(8, 10))))
  // 29 Feb has no day a year earlier; the window ends on 28 Feb.
  if (end.getUTCMonth() !== Number(today.slice(5, 7)) - 1) end.setUTCDate(0)
  return { start, end: end.toISOString().slice(0, 10) }
}

type Breakdown = {
  keys: number[]
  labels: string[]
  shortLabels?: string[]
  // From the API, so the chart's columns and the table's totals are the server's figures.
  totals: number[]
  partial?: number
  // Every security that paid in the range, largest first, with its amount per period.
  rows: Array<{ instrument: PortfolioInstrument; values: number[]; total: number }>
}

// Dividends per period and security. The per-security amounts come from the dividend bookings, which
// are the bookings the API sums into its months.
function breakdown(
  grouping: Grouping,
  year: number,
  today: string,
  months: PortfolioDividends["months"],
  dividends: PortfolioTransaction[]
): Breakdown {
  const thisYear = Number(today.slice(0, 4))
  const firstYear = Math.min(...months.map((month) => month.year), thisYear)
  // Through the last year with a payment, so one booked for a later year has its own column.
  const lastYear = Math.max(...months.map((month) => month.year), thisYear)
  const keys =
    grouping === "month"
      ? MONTHS.map((_, index) => index + 1)
      : Array.from({ length: lastYear - firstYear + 1 }, (_, index) => firstYear + index)
  const keyOf = (date: string) => (grouping === "month" ? Number(date.slice(5, 7)) : Number(date.slice(0, 4)))
  const inRange = (date: string) => grouping === "year" || date.startsWith(String(year))
  const totals = keys.map((key) =>
    months
      .filter((month) => (grouping === "month" ? month.year === year && month.month === key : month.year === key))
      .reduce((sum, month) => sum + month.net_cents, 0)
  )
  const bySecurity = new Map<number, { instrument: PortfolioInstrument; values: number[]; total: number }>()
  for (const booking of dividends) {
    if (!booking.instrument || !inRange(booking.occurred_on)) continue
    const entry = bySecurity.get(booking.instrument.id) ?? { instrument: booking.instrument, values: keys.map(() => 0), total: 0 }
    entry.values[keys.indexOf(keyOf(booking.occurred_on))] += booking.net_cents
    entry.total += booking.net_cents
    bySecurity.set(booking.instrument.id, entry)
  }
  const currentKey = grouping === "month" ? (year === thisYear ? Number(today.slice(5, 7)) : null) : thisYear
  const partial = currentKey === null ? -1 : keys.indexOf(currentKey)
  return {
    keys,
    labels: grouping === "month" ? MONTHS.map((month) => SHORT_MONTH.format(month)) : keys.map(String),
    shortLabels: grouping === "month" ? MONTHS.map((month) => SHORT_MONTH.format(month).slice(0, 1)) : undefined,
    totals,
    partial: partial >= 0 ? partial : undefined,
    rows: [...bySecurity.values()].sort((a, b) => b.total - a.total),
  }
}

function DividendChart({
  grouping,
  onGrouping,
  year,
  data,
}: {
  grouping: Grouping
  onGrouping: (grouping: Grouping) => void
  year: number
  data: Breakdown
}) {
  const named = data.rows.slice(0, NAMED)
  const rest = data.rows.slice(NAMED)
  // Named securities take palette slots by size, so they never share a color.
  const color = (row: (typeof named)[number]) => categoryColor(named.indexOf(row) + 1)
  const other = data.keys.map((_, index) => rest.reduce((sum, row) => sum + row.values[index], 0))
  const legend: LegendEntry[] = [
    ...named.map((row) => ({ key: String(row.instrument.id), label: instrumentName(row.instrument), color: color(row) })),
    ...(rest.length ? [{ key: "other", label: "Other", color: categoryColor(null) }] : []),
    // An empty period in progress draws no outline, so the legend leaves it out.
    ...(data.partial !== undefined && data.totals[data.partial]
      ? [{ key: "partial", label: "In progress", color: "var(--ink-2)", mark: "partial" as const }]
      : []),
  ]
  // Series stack top to bottom: Other on top, the largest at the base.
  const series: ColumnSeries[] = [
    ...(rest.length ? [{ key: "other", values: other, color: categoryColor(null) }] : []),
    ...[...named].reverse().map((row) => ({
      key: String(row.instrument.id),
      values: row.values,
      color: color(row),
    })),
  ]
  const periodTitle = (index: number) =>
    `${grouping === "month" ? `${data.labels[index]} ${year}` : data.labels[index]}${index === data.partial ? " so far" : ""}`
  return (
    <ChartCard
      title={grouping === "month" ? "By month" : "By year"}
      controls={
        <SegmentedControl
          label="Group by"
          value={grouping}
          options={[
            { value: "month", label: "Month" },
            { value: "year", label: "Year" },
          ]}
          onChange={onGrouping}
        />
      }
      legend={legend}
      empty={data.rows.length ? undefined : grouping === "month" ? `No dividends in ${year}` : "No dividends yet"}
      table={
        <ChartTable
          label={grouping === "month" ? `Dividends by month in ${year}` : "Dividends by year"}
          columns={["Security", ...data.labels, "Total"]}
          rows={[
            ...data.rows.map((row) => ({
              key: String(row.instrument.id),
              cells: [
                instrumentName(row.instrument),
                ...row.values.map((value) => (value ? <Amount cents={value} /> : "–")),
                <Amount cents={row.total} />,
              ],
            })),
            {
              key: "total",
              cells: ["Total", ...data.totals.map((total) => (total ? <Amount cents={total} /> : "–")), <Amount cents={data.totals.reduce((sum, total) => sum + total, 0)} />],
            },
          ]}
        />
      }
    >
      {(focus) => (
        <ColumnChart
          labels={data.labels}
          shortLabels={data.shortLabels}
          series={series}
          formatY={amountTick}
          focus={focus}
          partial={data.partial}
          tooltip={(index) => (
            <ChartTooltip
              title={periodTitle(index)}
              rows={[
                ...named
                  .filter((row) => row.values[index])
                  .map((row) => ({
                    key: String(row.instrument.id),
                    label: instrumentName(row.instrument),
                    value: <Amount cents={row.values[index]} />,
                    color: color(row),
                  })),
                ...(other[index] ? [{ key: "other", label: "Other", value: <Amount cents={other[index]} />, color: categoryColor(null) }] : []),
                { key: "total", label: "Total", value: <Amount cents={data.totals[index]} /> },
              ]}
            />
          )}
        />
      )}
    </ChartCard>
  )
}

// The year's dividends newest first, by month with each month's total.
function Payments({
  year,
  payments,
  accounts,
  onOpen,
  onAdd,
}: {
  year: number
  payments: PortfolioTransaction[]
  accounts: PortfolioAccount[] | undefined
  onOpen: (booking: PortfolioTransaction) => void
  onAdd: () => void
}) {
  const months: Array<{ month: string; rows: PortfolioTransaction[] }> = []
  for (const booking of payments) {
    const month = booking.occurred_on.slice(0, 7)
    const last = months[months.length - 1]
    if (last?.month === month) last.rows.push(booking)
    else months.push({ month, rows: [booking] })
  }
  return (
    <Sheet title="Payments" meta={payments.length ? formatCount(payments.length) : undefined} body="flush">
      {payments.length ? (
        <List flat label="Payments">
          {months.map((group) => (
            <Fragment key={group.month}>
              <DayBand
                label={LONG_MONTH.format(new Date(`${group.month}-01T00:00:00Z`))}
                end={<Amount cents={group.rows.reduce((sum, row) => sum + row.net_cents, 0)} kind="signed" />}
              />
              {group.rows.map((booking) => {
                const title = booking.instrument ? instrumentName(booking.instrument) : depotName(accounts, booking.account_id)
                return (
                  <Row
                    key={booking.id}
                    {...PAYMENT_COLUMNS}
                    label={title}
                    onOpen={() => onOpen(booking)}
                    contextMenu={<BookingMenuItems booking={booking} onEdit={() => onOpen(booking)} />}
                  >
                    {booking.instrument ? <InstrumentGlyph instrument={booking.instrument} /> : <span />}
                    <Cell strong>{title}</Cell>
                    <Cell tone="muted" hide="mobile">
                      {depotName(accounts, booking.account_id)}
                    </Cell>
                    <Cell tone="muted" hide="mobile">
                      {shortDateLabel(booking.occurred_on)}
                    </Cell>
                    <Cell align="right" tone="faint" hide="mobile">
                      {booking.tax_cents ? (
                        <>
                          Tax <Amount cents={booking.tax_cents} />
                        </>
                      ) : null}
                    </Cell>
                    <AmountCell>
                      <Amount cents={booking.net_cents} kind="income" />
                    </AmountCell>
                  </Row>
                )
              })}
            </Fragment>
          ))}
        </List>
      ) : (
        <EmptyState
          inline
          action={
            <Button variant="quiet" onClick={onAdd}>
              Add dividend
            </Button>
          }
        >
          No dividends in {year}
        </EmptyState>
      )}
    </Sheet>
  )
}

function DividendsPage() {
  const isDesktop = useIsDesktop()
  const hidden = usePrivacy()
  const [searchParams, setSearchParams] = useSearchParams()
  const [grouping, setGrouping] = useState<Grouping>("month")
  const [editing, setEditing] = useState<{ booking?: PortfolioTransaction; draft?: BookingDraft } | null>(null)
  const dividends = useQuery({
    queryKey: [...PORTFOLIO_KEY, "dividends"],
    queryFn: () => apiFetch<PortfolioDividends>("/api/portfolio/dividends"),
  })
  const feesTaxes = useQuery({
    queryKey: [...PORTFOLIO_KEY, "fees-and-taxes"],
    queryFn: () => apiFetch<PortfolioFeesTaxes>("/api/portfolio/fees-and-taxes"),
  })
  const income = useQuery({
    queryKey: [...PORTFOLIO_KEY, "dividend-income"],
    queryFn: () => apiFetch<PortfolioDividendIncome>("/api/portfolio/dividend-income"),
  })
  const bookings = useBookings()
  const depots = useDepots()

  const today = localIsoDate()
  const thisYear = Number(today.slice(0, 4))
  const { firstYear, lastYear } = yearBounds(thisYear, dividends.data, feesTaxes.data)
  const year = Math.min(Math.max(Number(searchParams.get("year")) || thisYear, firstYear), lastYear)

  const privacyToggle = (
    <IconButton icon={hidden ? EyeIcon : EyeSlashIcon} label={hidden ? "Show amounts" : "Hide amounts"} aria-pressed={hidden} onClick={() => setPrivacy(!hidden)} />
  )
  const viewRow = (
    <ViewRow>
      <WeekStepper
        unit="year"
        label={String(year)}
        previousDisabled={year <= firstYear}
        nextDisabled={year >= lastYear}
        onStep={(direction) => setSearchParams(buildSearchParams(searchParams, { year: String(year + direction) }), { replace: true })}
      />
    </ViewRow>
  )
  if (dividends.isLoading || feesTaxes.isLoading || income.isLoading || bookings.isLoading || depots.isLoading) {
    return (
      <Panel title="Dividends" actions={privacyToggle} viewRow={viewRow}>
        <LoadingBody label="Loading dividends…" />
      </Panel>
    )
  }
  if (!dividends.data || !feesTaxes.data || !bookings.data || !depots.data) {
    return (
      <Panel title="Dividends" actions={privacyToggle} viewRow={viewRow}>
        <ErrorBody message="Unable to load dividends." />
      </Panel>
    )
  }

  // The real depots' bookings, as the server's totals count them.
  const real = new Set(depots.data.filter((depot) => depot.kind === "real").map((depot) => depot.id))
  const realBookings = bookings.data.filter((booking) => real.has(booking.account_id))
  const inYear = realBookings.filter((booking) => booking.occurred_on.startsWith(String(year)))
  const allDividends = realBookings.filter((booking) => booking.kind === "dividend")
  const yearMonths = dividends.data.months.filter((month) => month.year === year)
  const net = yearMonths.reduce((sum, month) => sum + month.net_cents, 0)
  const compared = previousWindow(year, today)
  const netBetween = (start: string, end: string) =>
    allDividends.filter((booking) => booking.occurred_on >= start && booking.occurred_on <= end).reduce((sum, booking) => sum + booking.net_cents, 0)
  const previous = netBetween(compared.start, compared.end)
  // The change compares equal windows, so a payment booked ahead of today stays out of it.
  const current = netBetween(`${year}-01-01`, year === Number(today.slice(0, 4)) ? today : `${year}-12-31`)
  const dividendsMetric: Metric = {
    ...term("Dividends"),
    value: <Amount cents={net} />,
    // Nothing in either window has no change to show.
    detail:
      current || previous ? (
        <>
          <Amount cents={current - previous} kind="signed" decimals={false} /> vs{" "}
          {/* A whole year names just the year, as a whole month names just the month. */}
          {compared.start.endsWith("-01-01") && compared.end.endsWith("-12-31")
            ? compared.start.slice(0, 4)
            : formatComparisonWindow(compared.start, compared.end, year)}
        </>
      ) : undefined,
  }
  // The tax taken from the year's dividends only; the year's other taxes are on Year summary. A
  // dividend booked without its gross counts as net plus tax and fee, as the server's estimates do.
  const yearDividends = inYear.filter((booking) => booking.kind === "dividend")
  const dividendTax = yearDividends.reduce((sum, booking) => sum + booking.tax_cents, 0)
  const gross = yearDividends.reduce(
    (sum, booking) => sum + (booking.gross_cents === 0 && booking.net_cents > 0 ? booking.net_cents + booking.tax_cents + booking.fee_cents : booking.gross_cents),
    0
  )
  const grossMetric: Metric = {
    ...term("Gross dividends"),
    value: <Amount cents={gross} />,
    detail: (
      <>
        Tax <Amount cents={dividendTax} />
      </>
    ),
  }
  // From today, whatever year the stepper shows.
  const estimateMetric: Metric = {
    ...term("Next 12 months, estimate"),
    value: income.data ? <Amount cents={income.data.projected_gross_cents} /> : "–",
    detail: income.data ? "Before tax" : "Unavailable",
  }

  return (
    <Panel title="Dividends" actions={privacyToggle} viewRow={viewRow}>
      {isDesktop ? (
        <MetricStrip metrics={[dividendsMetric, grossMetric, estimateMetric]} />
      ) : (
        <SummaryCard lead={dividendsMetric} metrics={[grossMetric, estimateMetric]} />
      )}
      <DividendChart
        grouping={grouping}
        onGrouping={setGrouping}
        year={year}
        data={breakdown(grouping, year, today, dividends.data.months, allDividends)}
      />
      {income.data ? <DividendIncome data={income.data} /> : null}
      <Payments
        year={year}
        payments={yearDividends}
        accounts={depots.data}
        onOpen={(booking) => setEditing({ booking })}
        onAdd={() => setEditing({ draft: { kind: "dividend", occurred_on: year === thisYear ? today : `${year}-12-31` } })}
      />
      {editing ? <BookingDialog booking={editing.booking} draft={editing.draft} onClose={() => setEditing(null)} /> : null}
    </Panel>
  )
}

export default DividendsPage
