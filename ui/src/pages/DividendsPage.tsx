import { formatLocale, t } from "../i18n/messages"
import { Fragment, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { EyeIcon } from "@phosphor-icons/react/Eye"
import { EyeSlashIcon } from "@phosphor-icons/react/EyeSlash"
import { useSearchParams } from "react-router-dom"
import { apiFetch } from "../app/api"
import type { PortfolioAccount, PortfolioDividendIncome, PortfolioDividends, PortfolioFeesTaxes, PortfolioInstrument, PortfolioTransaction } from "../app/api-types"
import { formatAmountTick, formatComparisonWindow, formatCount } from "../app/format"
import { setPrivacy, usePrivacy } from "../app/privacy"
import { term } from "../app/terms"
import { PORTFOLIO_KEY, depotName, instrumentName, localIsoDate, useBookings, useDepotScope, useDepots } from "../app/portfolio"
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
import { ErrorBody, LoadingBody, ViewRow } from "../components/ui/Panel"
import { WeekStepper } from "../components/ui/PeriodControl"
import { SegmentedControl } from "../components/ui/SegmentedControl"
import { MetricStrip, Sheet, SummaryCard, type Metric } from "../components/ui/Sheet"
import { categoryColor } from "../components/ui/tokens"
import { buildSearchParams } from "../lib/searchParams"
import { BookingDialog, BookingMenuItems, type BookingDraft } from "./BookingDialog"
import { PhoneDepotScope } from "./DepotScope"
import { DividendIncome } from "./DividendIncome"
import { PortfolioPanel } from "./PortfolioPanel"

type Grouping = "month" | "year"

const NAMED = 7
const SHORT_MONTH = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short", timeZone: "UTC" })
const LONG_MONTH = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "long", timeZone: "UTC" })
const MONTHS = Array.from({ length: 12 }, (_, index) => new Date(Date.UTC(2000, index, 1)))
const PAYMENT_COLUMNS: Columns = {
  columns: "18px minmax(0, 1fr) 120px 64px 120px 120px",
  mobileColumns: "18px minmax(0, 1fr) auto",
}

function yearBounds(thisYear: number, requested: number, dividends: PortfolioDividends | undefined, feesTaxes: PortfolioFeesTaxes | undefined) {
  const years = [thisYear, ...(dividends?.months ?? []).map((month) => month.year), ...(feesTaxes?.years ?? []).map((entry) => entry.year)]
  const [firstYear, lastYear] = [Math.min(...years), Math.max(...years)]
  return { firstYear, lastYear, year: dividends && feesTaxes ? Math.min(Math.max(requested, firstYear), lastYear) : requested }
}

function previousWindow(year: number, today: string): { start: string; end: string } {
  const start = `${year - 1}-01-01`
  if (year !== Number(today.slice(0, 4))) return { start, end: `${year - 1}-12-31` }
  const end = new Date(Date.UTC(year - 1, Number(today.slice(5, 7)) - 1, Number(today.slice(8, 10))))
  if (end.getUTCMonth() !== Number(today.slice(5, 7)) - 1) end.setUTCDate(0)
  return { start, end: end.toISOString().slice(0, 10) }
}

type Breakdown = {
  keys: number[]
  labels: string[]
  shortLabels?: string[]
  totals: number[]
  partial?: number
  rows: Array<{ instrument: PortfolioInstrument; values: number[]; total: number }>
}

function breakdown(
  grouping: Grouping,
  year: number,
  today: string,
  months: PortfolioDividends["months"],
  dividends: PortfolioTransaction[]
): Breakdown {
  const thisYear = Number(today.slice(0, 4))
  const firstYear = Math.min(...months.map((month) => month.year), thisYear)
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
  const color = (row: (typeof named)[number]) => categoryColor(named.indexOf(row) + 1)
  const other = data.keys.map((_, index) => rest.reduce((sum, row) => sum + row.values[index], 0))
  const legend: LegendEntry[] = [
    ...named.map((row) => ({ key: String(row.instrument.id), label: instrumentName(row.instrument), color: color(row) })),
    ...(rest.length ? [{ key: "other", label: t("Other"), color: categoryColor(null) }] : []),
    ...(data.partial !== undefined && data.totals[data.partial]
      ? [{ key: "partial", label: t("In progress"), color: "var(--ink-2)", mark: "partial" as const }]
      : []),
  ]
  const series: ColumnSeries[] = [
    ...(rest.length ? [{ key: "other", values: other, color: categoryColor(null) }] : []),
    ...[...named].reverse().map((row) => ({
      key: String(row.instrument.id),
      values: row.values,
      color: color(row),
    })),
  ]
  const periodTitle = (index: number) =>
    `${grouping === "month" ? `${data.labels[index]} ${year}` : data.labels[index]}${index === data.partial ? t(" so far") : ""}`
  return (
    <ChartCard
      title={grouping === "month" ? t("By month") : t("By year")}
      controls={
        <SegmentedControl
          label={t("Group by")}
          value={grouping}
          options={[
            { value: "month", label: t("Month") },
            { value: "year", label: t("Year") },
          ]}
          onChange={onGrouping}
        />
      }
      legend={legend}
      empty={data.rows.length ? undefined : grouping === "month" ? t("No dividends in {year}", { year }) : t("No dividends yet")}
      table={
        <ChartTable
          label={grouping === "month" ? t("Dividends by month in {year}", { year }) : t("Dividends by year")}
          columns={[t("Security"), ...data.labels, t("Total")]}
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
              cells: [t("Total"), ...data.totals.map((total) => (total ? <Amount cents={total} /> : "–")), <Amount cents={data.totals.reduce((sum, total) => sum + total, 0)} />],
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
          formatY={formatAmountTick}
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
                ...(other[index] ? [{ key: "other", label: t("Other"), value: <Amount cents={other[index]} />, color: categoryColor(null) }] : []),
                { key: "total", label: t("Total"), value: <Amount cents={data.totals[index]} /> },
              ]}
            />
          )}
        />
      )}
    </ChartCard>
  )
}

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
    <Sheet title={t("Payments")} meta={payments.length ? formatCount(payments.length) : undefined} body="flush">
      {payments.length ? (
        <List flat label={t("Payments")}>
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
                        <>{t("Tax")} <Amount cents={booking.tax_cents} />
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
            <Button variant="quiet" onClick={onAdd}>{t("Add dividend")}</Button>
          }
        >{t("No dividends in {year}", { year })}</EmptyState>
      )}
    </Sheet>
  )
}

function useDividendReports(depotId: number | null) {
  const scope = depotId === null ? "" : `?depot_id=${depotId}`
  const dividends = useQuery({
    queryKey: [...PORTFOLIO_KEY, "dividends", depotId],
    queryFn: () => apiFetch<PortfolioDividends>(`/api/portfolio/dividends${scope}`),
    placeholderData: undefined,
  })
  const feesTaxes = useQuery({
    queryKey: [...PORTFOLIO_KEY, "fees-and-taxes", depotId],
    queryFn: () => apiFetch<PortfolioFeesTaxes>(`/api/portfolio/fees-and-taxes${scope}`),
    placeholderData: undefined,
  })
  const income = useQuery({
    queryKey: [...PORTFOLIO_KEY, "dividend-income", depotId],
    queryFn: () => apiFetch<PortfolioDividendIncome>(`/api/portfolio/dividend-income${scope}`),
    placeholderData: undefined,
  })
  return { dividends, feesTaxes, income }
}

function DividendsPage() {
  const isDesktop = useIsDesktop()
  const hidden = usePrivacy()
  const [searchParams, setSearchParams] = useSearchParams()
  const [grouping, setGrouping] = useState<Grouping>("month")
  const [editing, setEditing] = useState<{ booking?: PortfolioTransaction; draft?: BookingDraft } | null>(null)
  const depots = useDepots()
  const { depotId, setDepotId } = useDepotScope()
  const { dividends, feesTaxes, income } = useDividendReports(depotId)
  const bookings = useBookings()

  const today = localIsoDate()
  const thisYear = Number(today.slice(0, 4))
  const { firstYear, lastYear, year } = yearBounds(thisYear, Number(searchParams.get("year")) || thisYear, dividends.data, feesTaxes.data)

  const privacyToggle = (
    <IconButton icon={hidden ? EyeIcon : EyeSlashIcon} label={hidden ? t("Show amounts") : t("Hide amounts")} aria-pressed={hidden} onClick={() => setPrivacy(!hidden)} />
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
      <PhoneDepotScope depots={depots.data} depotId={depotId} onChange={setDepotId} />
    </ViewRow>
  )
  if (dividends.isLoading || feesTaxes.isLoading || bookings.isLoading || depots.isLoading) {
    return (
      <PortfolioPanel title={t("Dividends")} actions={privacyToggle} viewRow={viewRow}>
        <LoadingBody label={t("Loading dividends…")} />
      </PortfolioPanel>
    )
  }
  if (!dividends.data || !feesTaxes.data || !bookings.data || !depots.data) {
    return (
      <PortfolioPanel title={t("Dividends")} actions={privacyToggle} viewRow={viewRow}>
        <ErrorBody message={t("Unable to load dividends.")} />
      </PortfolioPanel>
    )
  }

  const counted = new Set(depots.data.filter((depot) => (depotId === null ? depot.kind === "real" : depot.id === depotId)).map((depot) => depot.id))
  const countedBookings = bookings.data.filter((booking) => counted.has(booking.account_id))
  const inYear = countedBookings.filter((booking) => booking.occurred_on.startsWith(String(year)))
  const allDividends = countedBookings.filter((booking) => booking.kind === "dividend")
  const yearMonths = dividends.data.months.filter((month) => month.year === year)
  const net = yearMonths.reduce((sum, month) => sum + month.net_cents, 0)
  const compared = previousWindow(year, today)
  const netBetween = (start: string, end: string) =>
    allDividends.filter((booking) => booking.occurred_on >= start && booking.occurred_on <= end).reduce((sum, booking) => sum + booking.net_cents, 0)
  const previous = netBetween(compared.start, compared.end)
  const current = netBetween(`${year}-01-01`, year === Number(today.slice(0, 4)) ? today : `${year}-12-31`)
  const dividendsMetric: Metric = {
    label: t("Dividends"),
    value: <Amount cents={net} />,
    detail:
      current || previous ? (
        <>
          <Amount cents={current - previous} kind="signed" decimals={false} /> {t("vs")}{" "}
          {compared.start.endsWith("-01-01") && compared.end.endsWith("-12-31")
            ? compared.start.slice(0, 4)
            : formatComparisonWindow(compared.start, compared.end, year)}
        </>
      ) : undefined,
  }
  const yearDividends = inYear.filter((booking) => booking.kind === "dividend")
  const dividendTax = yearMonths.reduce((sum, month) => sum + month.tax_cents, 0)
  const grossMetric: Metric = {
    ...term("Gross dividends"),
    value: <Amount cents={yearMonths.reduce((sum, month) => sum + month.gross_cents, 0)} />,
    detail: (
      <>{t("Tax")} <Amount cents={dividendTax} />
      </>
    ),
  }
  const estimateMetric: Metric = {
    ...term("Next 12 months, estimate"),
    value: income.data ? <Amount cents={income.data.projected_gross_cents} /> : "–",
    detail: income.data || income.isLoading ? undefined : t("Unavailable"),
  }

  return (
    <PortfolioPanel title={t("Dividends")} actions={privacyToggle} viewRow={viewRow}>
      {isDesktop ? (
        <MetricStrip metrics={[dividendsMetric, grossMetric, estimateMetric]} />
      ) : (
        <SummaryCard lead={dividendsMetric} metrics={[grossMetric, estimateMetric]} details />
      )}
      <DividendChart
        grouping={grouping}
        onGrouping={setGrouping}
        year={year}
        data={breakdown(grouping, year, today, dividends.data.months, allDividends)}
      />
      {income.data ? <DividendIncome data={income.data} depotId={depotId} /> : null}
      <Payments
        year={year}
        payments={yearDividends}
        accounts={depots.data}
        onOpen={(booking) => setEditing({ booking })}
        onAdd={() => setEditing({ draft: { kind: "dividend", occurred_on: year === thisYear ? today : `${year}-12-31` } })}
      />
      {editing ? <BookingDialog booking={editing.booking} draft={editing.draft} preferredDepot={depotId} onClose={() => setEditing(null)} /> : null}
    </PortfolioPanel>
  )
}

export default DividendsPage
