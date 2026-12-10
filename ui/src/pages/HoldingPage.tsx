import { t } from "../i18n/messages"
import { Fragment, useState, type ReactNode } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { DotsThreeIcon } from "@phosphor-icons/react/DotsThree"
import { WarningIcon } from "@phosphor-icons/react/Warning"
import { useParams, useSearchParams } from "react-router-dom"
import { apiFetch, getApiErrorMessage, isApiErrorStatus } from "../app/api"
import type {
  PortfolioAccount,
  PortfolioDividends,
  PortfolioHolding,
  PortfolioInstrument,
  PortfolioInstrumentIntraday,
  PortfolioManualPrice,
  PortfolioPriceHistory,
  PortfolioRealizedGains,
  PortfolioTransaction,
  PortfolioUnpriced,
} from "../app/api-types"
import { formatAmount, formatClockTime, formatCount, formatPercent, formatPricePrivate, formatQuantity, formatShortDate } from "../app/format"
import {
  BOOKING_KIND_LABEL,
  DERIVED_LABEL,
  INSTRUMENT_KIND_LABEL,
  PORTFOLIO_KEY,
  changeDay,
  dayChangePercent,
  depotName,
  instrumentName,
  invalidatePortfolio,
  localIsoDate,
  unknownCostText,
  salesCountText,
  useBookings,
  useDepotScope,
  useDepots,
  useHoldingParent,
  useHoldings,
} from "../app/portfolio"
import { term } from "../app/terms"
import { shortDateLabel } from "../app/transactions"
import { Amount, Gain } from "../components/ui/Amount"
import { Button, IconButton, LinkButton } from "../components/ui/Button"
import { ChartCard, ChartTable, ChartTooltip, type LegendEntry } from "../components/ui/ChartCard"
import { CardRow, LineChart, type LineMarker } from "../components/ui/Charts"
import { DayBand } from "../components/ui/DayBand"
import { EmptyState, Status } from "../components/ui/EmptyState"
import { useIsDesktop } from "../components/ui/layout-state"
import { AmountCell, Cell, List, ListFooter, ListHead, Row, type Columns } from "../components/ui/LedgerRow"
import { Menu, MenuItem } from "../components/ui/Menu"
import { ErrorBody, LoadingBody, Panel, PanelError, ViewRow } from "../components/ui/Panel"
import { Property, PropertyList } from "../components/ui/PropertyList"
import { SegmentedControl } from "../components/ui/SegmentedControl"
import { SettingRow } from "../components/ui/SettingsShell"
import { MetricStrip, Sheet, SummaryCard, type Metric } from "../components/ui/Sheet"
import { showToast } from "../components/ui/toast-store"
import { confirmDialog } from "../components/confirm"
import { BookingDialog, type BookingDraft } from "./BookingDialog"
import { DepotScope } from "./DepotScope"
import { ManualPriceDialog, SymbolDialog } from "./HoldingDialogs"
import { RANGE_OPTIONS, dayAxis, formatPointTime, parseRange, rangeStart, thinned, timeAxis, type ChartRange } from "./portfolio-ranges"
import { Price } from "./Price"
import { HoldingNotes, HoldingTagProperties } from "./HoldingNotes"

// Fixed widths on phones too, so each column lines up with its heading. Phones keep three columns,
// which hold a full date and six-figure amounts at 375px. Acquired holds "Not in your history".
const LOT_COLUMNS: Columns = {
  columns: "136px minmax(0, 1fr) 72px 88px 88px 88px",
  mobileColumns: "minmax(0, 1fr) 96px 96px",
}
const SALE_COLUMNS: Columns = {
  columns: "minmax(84px, 1fr) 72px 88px 88px 88px 72px",
  mobileColumns: "minmax(0, 1fr) 96px 96px",
}
// A tight card and phones move shares × price under the type, so prices are never cut.
const BOOKING_COLUMNS: Columns = {
  columns: "96px 88px minmax(0, 1fr) auto",
  tightColumns: "96px minmax(0, 1fr) auto",
}
// Lots and bookings show this many at first; a savings plan adds a lot every month.
const ROWS_SHOWN = 3
const PRICE_ENTRY: LegendEntry = { key: "close", label: t("Price"), color: "var(--ink)", mark: "line" }
const COST_ENTRY: LegendEntry = { key: "cost", label: t("Average cost"), color: "var(--ink-3)", mark: "dash" }
const BOOKING_ENTRIES: LegendEntry[] = [
  { key: "buy", label: t("Buy"), color: "var(--ink)", mark: "dot" },
  { key: "sell", label: t("Sell"), color: "var(--ink)", mark: "ring" },
]

// What the shares held cost per share, in price micros: the cost of the open lots over their
// shares. From 1 € on it is rounded to the cent; below, it keeps the precision of a quote, so a
// sub-cent position is not shown above its cost.
function averageCostMicros(position: { cost_cents: number; quantity_e8: number } | undefined): number | null {
  if (!position || position.quantity_e8 <= 0) return null
  const micros = Math.round((position.cost_cents * 1e12) / position.quantity_e8)
  return micros >= 1_000_000 ? Math.round(micros / 10_000) * 10_000 : micros
}

// Shares × price of a booking, when it has both.
function bookingDetail(booking: PortfolioTransaction): ReactNode {
  if (booking.kind === "split" && booking.split_numerator && booking.split_denominator) {
    return `${booking.split_numerator}:${booking.split_denominator}`
  }
  if (booking.quantity_e8 === null) return null
  return booking.price_micros === null ? (
    formatQuantity(booking.quantity_e8)
  ) : (
    <>
      {formatQuantity(booking.quantity_e8)} × <Price micros={booking.price_micros} />
    </>
  )
}

// A booking's cash effect: money paid shows in ink, money received in the income tone.
function BookingAmount({ booking }: { booking: PortfolioTransaction }) {
  if (booking.net_cents === 0) return <Amount cents={0} tone="faint" />
  return booking.net_cents < 0 ? <Amount cents={-booking.net_cents} kind="expense" /> : <Amount cents={booking.net_cents} kind="income" />
}

type PricePlot = {
  labels: string[]
  ticks: number[]
  values: number[]
  dates: string[]
  pointLabel: (index: number) => string
  markers: LineMarker[]
  // The buy and sell bookings drawn at each point.
  bookingsAt: Map<number, PortfolioTransaction[]>
}

// Buys and sells on the line: at the close on or before a booking's day, or a day's first intraday
// point. A trade dated after today has no price yet and no place on the line.
function bookingIndexes(dates: string[], bookings: PortfolioTransaction[], intraday: boolean): Map<number, PortfolioTransaction[]> {
  const at = new Map<number, PortfolioTransaction[]>()
  const today = localIsoDate()
  for (const booking of bookings) {
    if ((booking.kind !== "buy" && booking.kind !== "sell") || booking.occurred_on > today) continue
    let index = -1
    if (intraday) index = dates.indexOf(booking.occurred_on)
    else {
      // The last close on or before the booking's day; none before the first.
      for (let candidate = 0; candidate < dates.length && dates[candidate] <= booking.occurred_on; candidate += 1) index = candidate
    }
    if (index < 0) continue
    at.set(index, [...(at.get(index) ?? []), booking])
  }
  return at
}

function pricePlot(
  range: ChartRange,
  history: PortfolioPriceHistory,
  intraday: PortfolioInstrumentIntraday | undefined,
  bookings: PortfolioTransaction[]
): PricePlot | null {
  if (intraday?.points.length) {
    const points = thinned(intraday.points)
    const days = points.map((point) => localIsoDate(new Date(point.at)))
    // A day's bookings sit at its first point.
    const firstOfDay = days.map((day, index) => (index === 0 || days[index - 1] !== day ? day : ""))
    const values = points.map((point) => point.price_micros)
    const booked = bookingIndexes(firstOfDay, bookings, true)
    return {
      ...timeAxis(points.map((point) => point.at)),
      values,
      dates: days,
      pointLabel: (index) => formatPointTime(points[index].at),
      bookingsAt: booked,
      markers: markersFor(booked, values),
    }
  }
  if (range === "1d") return null
  const start = rangeStart(range)
  const all = history.prices.filter((price) => !start || price.on >= start)
  // Thinning keeps each trade's close, so its marker and table row keep the trade's day.
  const tradeCloses = bookingIndexes(
    all.map((price) => price.on),
    bookings,
    false
  )
  const points = thinned(all, 600, (index) => tradeCloses.has(index))
  if (!points.length) return null
  const dates = points.map((point) => point.on)
  const values = points.map((point) => point.price_micros)
  const booked = bookingIndexes(dates, bookings, false)
  return {
    ...dayAxis(dates),
    values,
    dates,
    pointLabel: (index) => formatShortDate(dates[index]),
    bookingsAt: booked,
    markers: markersFor(booked, values),
  }
}

function markersFor(bookingsAt: Map<number, PortfolioTransaction[]>, values: number[]): LineMarker[] {
  return [...bookingsAt.entries()].flatMap(([index, booked]) =>
    (["buy", "sell"] as const)
      .filter((kind) => booked.some((booking) => booking.kind === kind))
      .map((kind) => ({ key: `${kind}-${index}`, index, value: values[index], group: kind, ring: kind === "sell" }))
  )
}

// The average cost per share held as a level beside the daily prices, in price micros. It leaves
// the chart while a split is pending, since the quotes then count other shares. It starts when the
// oldest share held was bought, and at the latest split booked so far in any depot (shares moved in
// keep their purchase date), before which the quotes count the old shares. A single point draws no
// line, so it leaves the chart.
function averageCostLevel(holding: PortfolioHolding | undefined, splitDays: string[], dates: string[]): Array<number | null> | null {
  const micros = holding && !holding.pending_split ? averageCostMicros(holding) : null
  if (!holding || micros === null) return null
  const firstLot = holding.accounts.flatMap((account) => account.lots.map((lot) => lot.acquired_on)).sort()[0] ?? ""
  const today = localIsoDate()
  const lastSplit = splitDays.filter((day) => day <= today).sort().at(-1) ?? ""
  const from = firstLot > lastSplit ? firstLot : lastSplit
  const level = dates.map((day) => (day >= from ? micros : null))
  return level.filter((value) => value !== null).length > 1 ? level : null
}

function PriceCard({
  instrumentId,
  holding,
  history,
  bookings,
  splitDays,
}: {
  instrumentId: number
  holding: PortfolioHolding | undefined
  history: PortfolioPriceHistory
  bookings: PortfolioTransaction[]
  // The days of the security's split bookings in every depot.
  splitDays: string[]
}) {
  const isDesktop = useIsDesktop()
  const [searchParams, setSearchParams] = useSearchParams()
  const range = parseRange(searchParams.get("range"), "1y")
  const intradayRange = range === "1d" ? "1d" : range === "1w" ? "5d" : null
  const intraday = useQuery({
    queryKey: [...PORTFOLIO_KEY, "instrument-intraday", instrumentId, intradayRange],
    queryFn: () => apiFetch<PortfolioInstrumentIntraday>(`/api/portfolio/instruments/${instrumentId}/intraday?range=${intradayRange}`),
    enabled: intradayRange !== null,
    // Another range's or security's prices never stand in while these load.
    placeholderData: undefined,
  })
  const plot = pricePlot(range, history, intradayRange ? intraday.data : undefined, bookings)
  const costValues = plot && !intradayRange ? averageCostLevel(holding, splitDays, plot.dates) : null
  const setRange = (next: ChartRange) => {
    const params = new URLSearchParams(searchParams)
    params.set("range", next)
    setSearchParams(params, { replace: true })
  }
  const price = holding?.price
  // The latest quote as quoted, like the chart, also once no shares are held. The holding's price is
  // in the shares held, which differ from the quote's after a split booked since; an intraday price
  // is never before one.
  const quoted = history.prices[history.prices.length - 1]
  const meta = price?.at ? (
    <>
      <Price micros={price.price_micros} /> {t("at")} {formatClockTime(price.at)}
    </>
  ) : quoted ? (
    <>
      <Price micros={quoted.price_micros} /> {t("on")} {shortDateLabel(quoted.on)}
    </>
  ) : undefined
  // A booking on a day without a price of its own, such as a Saturday, sits on the price before it
  // and names its own day.
  const bookingLabel = (booking: PortfolioTransaction, index: number) =>
    plot && booking.occurred_on !== plot.dates[index]
      ? t("{kind} on {date}", { kind: BOOKING_KIND_LABEL[booking.kind], date: shortDateLabel(booking.occurred_on) })
      : BOOKING_KIND_LABEL[booking.kind]
  const bookingsAt = (index: number) =>
    (plot?.bookingsAt.get(index) ?? []).map((booking, position) => (
      <Fragment key={booking.id}>
        {position ? ", " : null}
        {bookingLabel(booking, index)} {bookingDetail(booking)}
      </Fragment>
    ))
  // A security that never had a price has no range to choose.
  const neverPriced = !history.prices.length && !intraday.data?.points.length
  return (
    <ChartCard
      title={t("Price")}
      meta={meta}
      controls={
        neverPriced ? undefined : <SegmentedControl label={t("Range")} value={range} options={RANGE_OPTIONS} onChange={setRange} fullWidth={!isDesktop} />
      }
      controlsBelow
      // A buy or sell entry only for the markers the range draws.
      legend={[
        PRICE_ENTRY,
        ...(costValues ? [COST_ENTRY] : []),
        ...BOOKING_ENTRIES.filter((entry) => plot?.markers.some((marker) => marker.group === entry.key)),
      ]}
      empty={
        plot
          ? undefined
          : intradayRange && intraday.isLoading
            ? t("Loading…")
            : neverPriced
              ? t("No prices yet")
              : range === "1d"
                ? t("No prices today yet")
                : t("No prices in this range")
      }
      table={
        plot ? (
          <ChartTable
            label={t("Prices")}
            columns={costValues ? [t("Date"), t("Price"), t("Average cost"), t("Bookings")] : [t("Date"), t("Price"), t("Bookings")]}
            rows={plot.values.map((value, index) => ({
              key: String(index),
              cells: [
                plot.pointLabel(index),
                <Price micros={value} />,
                ...(costValues ? [costValues[index] === null ? "–" : <Price micros={costValues[index]} />] : []),
                plot.bookingsAt.has(index) ? bookingsAt(index) : "–",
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
            height={isDesktop ? 230 : 170}
            yAxis={isDesktop}
            formatY={(value) => formatAmount(Math.round(value / 10_000), "balance", value % 1_000_000 !== 0)}
            focus={focus}
            series={[
              { key: "close", values: plot.values },
              ...(costValues ? [{ key: "cost", values: costValues, color: "var(--ink-3)", dash: true }] : []),
            ]}
            markers={plot.markers}
            tooltip={(index) => (
              <ChartTooltip
                title={plot.pointLabel(index)}
                rows={[
                  { key: "close", label: t("Price"), value: <Price micros={plot.values[index]} />, color: "var(--ink)", mark: "line" },
                  ...(costValues?.[index] != null
                    ? [{ key: "cost", label: t("Average cost"), value: <Price micros={costValues[index]} />, color: "var(--ink-3)", mark: "dash" as const }]
                    : []),
                  ...(plot.bookingsAt.get(index) ?? []).map((booking) => ({
                    key: String(booking.id),
                    label: bookingLabel(booking, index),
                    value: bookingDetail(booking),
                    color: "var(--ink)",
                    mark: booking.kind === "sell" ? ("ring" as const) : ("dot" as const),
                  })),
                ]}
              />
            )}
          />
        ) : null
      }
    </ChartCard>
  )
}

function LotsCard({
  holding,
  unpriced,
  sales,
  bookings,
  depots,
  onOpenBooking,
}: {
  holding: PortfolioHolding | undefined
  unpriced: boolean
  sales: PortfolioRealizedGains["sales"]
  bookings: PortfolioTransaction[]
  depots: PortfolioAccount[] | undefined
  onOpenBooking: (booking: PortfolioTransaction) => void
}) {
  const lots = (holding?.accounts ?? [])
    .flatMap((account) => account.lots.map((lot, index) => ({ ...lot, key: `${account.account_id}-${index}`, accountId: account.account_id })))
    .sort((a, b) => a.acquired_on.localeCompare(b.acquired_on))
  const [expanded, setExpanded] = useState(false)
  const shownLots = expanded ? lots : lots.slice(0, ROWS_SHOWN)
  // An unpriced holding's lots wait for a price, which the page's warning asks for.
  if (unpriced && !sales.length) return null
  return (
    // An unpriced holding's lots wait for a price, so no count yet.
    <Sheet title={t("Lots")} meta={unpriced ? undefined : lots.length} body="flush">
      {lots.length ? (
        <List
          flat
          label={t("Lots")}
          // Inside the list, so the head stops sticking where the lots end, above the sales.
          head={
            <ListHead {...LOT_COLUMNS}>
              <span>{t("Acquired")}</span>
              <Cell hide="mobile">{t("Depot")}</Cell>
              <Cell align="right" hide="mobile">{t("Shares")}</Cell>
              <Cell align="right" hide="mobile">{t("Cost")}</Cell>
              <Cell align="right">{t("Value")}</Cell>
              <Cell align="right">{t("Unrealized")}</Cell>
            </ListHead>
          }
          footer={
            shownLots.length < lots.length ? (
              <ListFooter>
                <Button variant="ghost" size="small" onClick={() => setExpanded(true)}>{t("All {length} lots", { length: lots.length })}</Button>
              </ListFooter>
            ) : null
          }
        >
          {shownLots.map((lot) => (
            <Row key={lot.key} {...LOT_COLUMNS}>
              {/* Shares from the bank's holdings file have no purchase date of their own. */}
              <Cell>{lot.reason ? DERIVED_LABEL[lot.reason] : formatShortDate(lot.acquired_on)}</Cell>
              <Cell tone="muted" hide="mobile">
                {depotName(depots, lot.accountId)}
              </Cell>
              <Cell align="right" hide="mobile">
                {formatQuantity(lot.quantity_e8)}
              </Cell>
              <Cell align="right" hide="mobile">
                <Amount cents={lot.cost_cents} />
              </Cell>
              <Cell align="right">
                <Amount cents={lot.value_cents} />
              </Cell>
              <AmountCell>
                <Gain cents={lot.value_cents - lot.cost_cents} />
              </AmountCell>
            </Row>
          ))}
        </List>
      ) : unpriced ? null : (
        <EmptyState inline>{t("No open lots")}</EmptyState>
      )}
      {sales.length ? (
        <>
          <DayBand label={t("Realized")} end={sales.length} />
          {/* Phones leave out the cost, which is the proceeds less the gain; a sale opens its booking,
              which holds its shares and tax. */}
          <List
            flat
            label={t("Sales")}
            head={
              <ListHead {...SALE_COLUMNS}>
                <span>{t("Sold")}</span>
                <Cell align="right" hide="mobile">{t("Shares")}</Cell>
                <Cell align="right">{t("Proceeds")}</Cell>
                <Cell align="right" hide="mobile">{t("Cost")}</Cell>
                <Cell align="right">{t("Gain")}</Cell>
                <Cell align="right" hide="mobile">{t("Tax")}</Cell>
              </ListHead>
            }
          >
            {sales.map((sale) => {
              const booking = bookings.find((entry) => entry.id === sale.transaction_id)
              return (
                <Row
                  key={sale.transaction_id}
                  {...SALE_COLUMNS}
                  label={t("Sale {shortdate}", { shortdate: formatShortDate(sale.occurred_on) })}
                  onOpen={booking ? () => onOpenBooking(booking) : undefined}
                >
                  <Cell>{formatShortDate(sale.occurred_on)}</Cell>
                  <Cell align="right" hide="mobile">
                    {formatQuantity(sale.quantity_e8)}
                  </Cell>
                  <Cell align="right">
                    <Amount cents={sale.proceeds_cents} />
                  </Cell>
                  <Cell align="right" hide="mobile">
                    {sale.cost_cents === null ? "–" : <Amount cents={sale.cost_cents} />}
                  </Cell>
                  <Cell align="right">
                    {sale.gain_cents === null ? "–" : <Gain cents={sale.gain_cents} />}
                  </Cell>
                  <Cell align="right" hide="mobile">
                    <Amount cents={booking?.tax_cents ?? 0} />
                  </Cell>
                </Row>
              )
            })}
          </List>
        </>
      ) : null}
    </Sheet>
  )
}

function BookingsCard({
  instrumentId,
  depotId,
  bookings,
  onOpen,
}: {
  instrumentId: number
  depotId: number | null
  bookings: PortfolioTransaction[]
  onOpen: (booking: PortfolioTransaction) => void
}) {
  return (
    <Sheet title={t("Bookings")} meta={bookings.length} body="flush">
      {bookings.length ? (
        <List
          flat
          label={t("Bookings")}
          footer={
            bookings.length > ROWS_SHOWN ? (
              <ListFooter>
                <LinkButton
                  to={`/portfolio/activity?security=${instrumentId}${depotId === null ? "" : `&depot=${depotId}`}`}
                  variant="ghost"
                  size="small"
                >{t("All {length} bookings", { length: bookings.length })}</LinkButton>
              </ListFooter>
            ) : null
          }
        >
          {bookings.slice(0, ROWS_SHOWN).map((booking) => (
            <Row key={booking.id} {...BOOKING_COLUMNS} label={`${BOOKING_KIND_LABEL[booking.kind]} ${formatShortDate(booking.occurred_on)}`} onOpen={() => onOpen(booking)}>
              <Cell tone="muted">{formatShortDate(booking.occurred_on)}</Cell>
              <Cell detail={bookingDetail(booking)} detailOn="tight">
                {BOOKING_KIND_LABEL[booking.kind]}
              </Cell>
              <Cell tone="muted" hide="tight">
                {bookingDetail(booking)}
              </Cell>
              <AmountCell>
                <BookingAmount booking={booking} />
              </AmountCell>
            </Row>
          ))}
        </List>
      ) : (
        <EmptyState inline>{t("No bookings")}</EmptyState>
      )}
    </Sheet>
  )
}

const SYMBOL_STATUS: Record<PortfolioInstrument["symbol_status"], string> = {
  pending: t("Looking up"),
  resolved: "",
  unresolved: t("Not found"),
}

function SecurityCard({
  instrument,
  holding,
  totalCents,
  depots,
  manualPrices,
  onChangeSymbol,
}: {
  instrument: PortfolioInstrument
  holding: PortfolioHolding | undefined
  // The priced value of the depots shown, which the holding's share is of.
  totalCents: number
  depots: PortfolioAccount[] | undefined
  manualPrices: PortfolioManualPrice[]
  onChangeSymbol: () => void
}) {
  const queryClient = useQueryClient()
  const latestManual = manualPrices[0]
  const removeManual = useMutation({
    mutationFn: (priceDate: string) =>
      apiFetch(`/api/portfolio/instruments/${instrument.id}/manual-prices/${priceDate}`, { method: "DELETE" }),
    onSuccess: () => invalidatePortfolio(queryClient),
    onError: (failure) => showToast({ message: getApiErrorMessage(failure, t("Unable to remove the price.")) }),
  })
  return (
    <Sheet title={t("Security")}>
      <PropertyList>
        <Property label="ISIN">{instrument.isin}</Property>
        <Property {...term("Yahoo symbol")} editable>
          <span>
            {instrument.yahoo_symbol ?? SYMBOL_STATUS[instrument.symbol_status]}{" "}
            <Button variant="ghost" size="small" onClick={onChangeSymbol}>
              {instrument.yahoo_symbol ? t("Change") : t("Set symbol")}
            </Button>
          </span>
        </Property>
        <Property label={t("Kind")} empty={!instrument.kind}>
          {instrument.kind ? INSTRUMENT_KIND_LABEL[instrument.kind] : t("Unknown")}
        </Property>
        {holding ? (
          <>
            <Property label={holding.accounts.length > 1 ? t("Depots") : t("Depot")}>
              {holding.accounts.map((account) => depotName(depots, account.account_id)).join(", ")}
            </Property>
            {/* Phones leave share counts out of the lots, so the total is here. */}
            <Property label={t("Shares")}>{formatQuantity(holding.quantity_e8)}</Property>
            {/* As the Allocation legend gives it. */}
            <Property label={t("Share")}>{formatPercent(totalCents ? (holding.value_cents / totalCents) * 100 : 0, { share: true })}</Property>
          </>
        ) : null}
        {latestManual ? (
          <Property {...term("Own price")} editable>
            <span>
              <Price micros={latestManual.price_micros} /> {t("on")} {formatShortDate(latestManual.price_date)}{" "}
              <Button
                variant="ghost"
                size="small"
                disabled={removeManual.isPending}
                onClick={async () => {
                  const confirmed = await confirmDialog({
                    title: t("Remove this price?"),
                    description: t("Your price of {priceprivate} on {shortdate}.", { priceprivate: formatPricePrivate(latestManual.price_micros), shortdate: formatShortDate(latestManual.price_date) }),
                    confirmLabel: t("Remove"),
                  })
                  if (confirmed) removeManual.mutate(latestManual.price_date)
                }}
              >{t("Remove")}</Button>
            </span>
          </Property>
        ) : null}
        <HoldingTagProperties instrument={instrument} />
      </PropertyList>
      <HoldingNotes instrumentId={instrument.id} />
    </Sheet>
  )
}

// Value, Unrealized gain and Average cost; Dividends and Realized gain only once the scope has
// one, since most savings-plan positions have neither. A position sold off leads with those two.
function holdingMetrics(
  holding: PortfolioHolding | undefined,
  unpriced: PortfolioUnpriced | undefined,
  dividendsCents: number,
  dividendCount: number,
  sales: PortfolioRealizedGains["sales"]
): Metric[] {
  // Sales of shares never booked have an unknown cost; the total leaves them out and says so.
  const known = sales.filter((sale) => sale.gain_cents !== null)
  const realized = known.reduce((sum, sale) => sum + (sale.gain_cents ?? 0), 0)
  const unknown = sales.length - known.length
  const stale = holding?.price.stale
  const averageCost = averageCostMicros(holding ?? unpriced)
  const dayPercent = holding ? dayChangePercent(holding) : null
  const held: Metric[] = [
    {
      label: t("Value"),
      value: holding ? <Amount cents={holding.value_cents} /> : "–",
      detail: holding ? (
        stale ? (
          t("Price on {value}", { value: shortDateLabel(holding.price.on) })
        ) : holding.day_change_cents !== null ? (
          <>
            <Gain cents={holding.day_change_cents} /> {dayPercent !== null ? `${formatPercent(dayPercent, { signed: true, tenths: true })} ` : null}
            {changeDay([holding.price.on])}
          </>
        ) : undefined
      ) : unpriced ? undefined : (
        t("No shares held")
      ),
    },
    {
      ...term("Unrealized gain"),
      value: holding ? <Gain cents={holding.unrealized_gain_cents} /> : "–",
      detail: holding ? (
        <>
          {holding.unrealized_return !== null ? `${formatPercent(holding.unrealized_return * 100, { signed: true, tenths: true })} ` : null}
          {t("on ")}
          <Amount cents={holding.cost_cents} />
        </>
      ) : undefined,
    },
    ...(averageCost !== null
      ? [
          {
            ...term("Average cost"),
            value: <Price micros={averageCost} />,
            // While a split is pending the price counts other shares than the cost.
            detail:
              holding && !holding.pending_split ? (
                <>{t("Price")} <Price micros={holding.price.price_micros} />
                </>
              ) : undefined,
          },
        ]
      : []),
  ]
  const past: Metric[] = [
    ...(dividendCount
      ? [{ label: t("Dividends"), value: <Amount cents={dividendsCents} />, detail: dividendCount === 1 ? t("1 payment") : t("{count} payments", { count: formatCount(dividendCount) }) }]
      : []),
    ...(sales.length
      ? [
          {
            ...term("Realized gain"),
            value: known.length ? <Gain cents={realized} /> : "–",
            detail: unknown ? unknownCostText(unknown) : salesCountText(sales.length),
          },
        ]
      : []),
  ]
  return holding || unpriced || !past.length ? [...held, ...past] : past
}

type HoldingDialog = { kind: "booking"; booking?: PortfolioTransaction; draft?: BookingDraft } | { kind: "price" } | { kind: "symbol" } | null

// oxlint-disable-next-line complexity
function HoldingPage() {
  const isDesktop = useIsDesktop()
  const instrumentId = Number(useParams().instrumentId)
  const [dialog, setDialog] = useState<HoldingDialog>(null)
  const { depotId, setDepotId } = useDepotScope()
  const scope = depotId === null ? "" : `?depot_id=${depotId}`
  const crumbs = [useHoldingParent(depotId === null ? "/portfolio" : `/portfolio?depot=${depotId}`)]
  const history = useQuery({
    queryKey: [...PORTFOLIO_KEY, "prices", instrumentId],
    queryFn: () => apiFetch<PortfolioPriceHistory>(`/api/portfolio/instruments/${instrumentId}/prices`),
    enabled: Number.isInteger(instrumentId),
    // Another security's prices never stand in while these load.
    placeholderData: undefined,
    retry: (count, error) => !isApiErrorStatus(error, 404) && count < 2,
  })
  const holdings = useHoldings(depotId)
  const allBookings = useBookings({ instrumentId })
  const depots = useDepots()
  const realized = useQuery({
    queryKey: [...PORTFOLIO_KEY, "realized-gains", depotId],
    queryFn: () => apiFetch<PortfolioRealizedGains>(`/api/portfolio/realized-gains${scope}`),
    placeholderData: undefined,
  })
  const dividends = useQuery({
    queryKey: [...PORTFOLIO_KEY, "dividends", depotId],
    queryFn: () => apiFetch<PortfolioDividends>(`/api/portfolio/dividends${scope}`),
    placeholderData: undefined,
  })
  const manualPrices = useQuery({
    queryKey: [...PORTFOLIO_KEY, "manual-prices", instrumentId],
    queryFn: () => apiFetch<{ prices: PortfolioManualPrice[] }>(`/api/portfolio/instruments/${instrumentId}/manual-prices`),
    enabled: history.isSuccess,
    placeholderData: undefined,
  })

  // While one depot is chosen the page says so, and the pill's ✕ widens it to all depots.
  const scopeRow =
    depotId !== null && depots.data ? (
      <ViewRow>
        <DepotScope depots={depots.data} depotId={depotId} onChange={setDepotId} />
      </ViewRow>
    ) : undefined
  if (!Number.isInteger(instrumentId) || isApiErrorStatus(history.error, 404)) {
    return <PanelError title={t("Security")} parents={crumbs} message={t("This security is not in your portfolio.")} returnTo={crumbs[0]} />
  }
  const loading = history.isLoading || holdings.isLoading || allBookings.isLoading || depots.isLoading || realized.isLoading || dividends.isLoading
  if (loading) {
    return (
      <Panel title={t("Security")} parents={crumbs}>
        <LoadingBody label={t("Loading the holding…")} />
      </Panel>
    )
  }
  if (!history.data || !holdings.data || !allBookings.data || !depots.data || !realized.data || !dividends.data) {
    return (
      <Panel title={t("Security")} parents={crumbs} viewRow={scopeRow}>
        <ErrorBody message={t("Unable to load the holding.")} />
      </Panel>
    )
  }

  // The bookings the page's figures cover: the chosen depot's, or every real depot's.
  const paperIds = new Set((depots.data ?? []).filter((depot) => depot.kind === "paper").map((depot) => depot.id))
  const bookings = allBookings.data.filter((booking) => (depotId === null ? !paperIds.has(booking.account_id) : booking.account_id === depotId))
  const instrument = history.data.instrument
  const name = instrumentName(instrument)
  const holding = holdings.data.holdings.find((entry) => entry.instrument.id === instrumentId)
  const unpriced = holdings.data.unpriced.find((entry) => entry.instrument.id === instrumentId)
  const sales = realized.data.sales.filter((sale) => sale.instrument.id === instrumentId)
  const dividendsCents = dividends.data.instruments.find((entry) => entry.instrument.id === instrumentId)?.net_cents ?? 0
  const dividendCount = bookings.filter((booking) => booking.kind === "dividend").length
  const metrics = holdingMetrics(holding, unpriced, dividendsCents, dividendCount, sales)
  const split = holding?.pending_split
  const heldIn = (holding?.accounts ?? []).map((account) => account.account_id)
  // A new booking starts in an active depot that holds the security, else the likely one.
  const firstDepot = heldIn.find((id) => depots.data?.some((depot) => depot.id === id && !depot.archived_at))

  return (
    <Panel
      title={name}
      parents={crumbs}
      viewRow={scopeRow}
      actions={
        <Menu label={t("More actions")} trigger={<IconButton icon={DotsThreeIcon} label={t("More actions")} />}>
          <MenuItem onSelect={() => setDialog({ kind: "booking", draft: { isin: instrument.isin, account_id: firstDepot } })}>{t("Add booking")}</MenuItem>
          <MenuItem onSelect={() => setDialog({ kind: "price" })}>{t("Set price…")}</MenuItem>
          <MenuItem onSelect={() => setDialog({ kind: "symbol" })}>{t("Change symbol…")}</MenuItem>
        </Menu>
      }
    >
      {split ? (
        <Sheet body="flush">
          <SettingRow
            label={
              <Status icon={WarningIcon} wrap>{t("A {ratio} split on {shortdate} is not booked", { ratio: split.ratio, shortdate: formatShortDate(split.on) })}</Status>
            }
          >
            <Button
              variant="quiet"
              onClick={() => {
                const [numerator, denominator] = split.ratio.split(":").map(Number)
                setDialog({
                  kind: "booking",
                  draft: {
                    isin: instrument.isin,
                    account_id: split.account_ids[0] ?? null,
                    kind: "split",
                    occurred_on: split.on,
                    split_numerator: numerator,
                    split_denominator: denominator,
                  },
                })
              }}
            >{t("Book split")}</Button>
          </SettingRow>
        </Sheet>
      ) : null}
      {unpriced ? (
        <Sheet body="flush">
          <SettingRow
            label={
              <Status icon={WarningIcon} wrap>{t("No price for this security yet")}</Status>
            }
          >
            <Button variant="quiet" onClick={() => setDialog({ kind: "symbol" })}>
              {instrument.yahoo_symbol ? t("Change symbol") : t("Set symbol")}
            </Button>
            <Button variant="quiet" onClick={() => setDialog({ kind: "price" })}>{t("Set price")}</Button>
          </SettingRow>
        </Sheet>
      ) : null}
      {/* A sold-off position may have one figure, which needs no summary rows. */}
      {isDesktop || metrics.length === 1 ? (
        <MetricStrip metrics={metrics} />
      ) : (
        <SummaryCard lead={metrics[0]} metrics={metrics.slice(1)} details />
      )}
      <PriceCard
        instrumentId={instrumentId}
        holding={holding}
        history={history.data}
        bookings={bookings}
        splitDays={allBookings.data.filter((booking) => booking.kind === "split").map((booking) => booking.occurred_on)}
      />
      {/* Full width: six columns of lots and sales don't fit half of a laptop screen. */}
      <LotsCard
        holding={holding}
        unpriced={Boolean(unpriced)}
        sales={sales}
        bookings={bookings}
        depots={depots.data}
        onOpenBooking={(booking) => setDialog({ kind: "booking", booking })}
      />
      <CardRow>
        <BookingsCard instrumentId={instrumentId} depotId={depotId} bookings={bookings} onOpen={(booking) => setDialog({ kind: "booking", booking })} />
        <SecurityCard
          instrument={instrument}
          holding={holding}
          totalCents={holdings.data.value_cents}
          depots={depots.data}
          manualPrices={manualPrices.data?.prices ?? []}
          onChangeSymbol={() => setDialog({ kind: "symbol" })}
        />
      </CardRow>
      {dialog?.kind === "booking" ? <BookingDialog booking={dialog.booking} draft={dialog.draft} preferredDepot={depotId} onClose={() => setDialog(null)} /> : null}
      {dialog?.kind === "price" ? <ManualPriceDialog instrument={instrument} onClose={() => setDialog(null)} /> : null}
      {dialog?.kind === "symbol" ? <SymbolDialog instrument={instrument} onClose={() => setDialog(null)} /> : null}
    </Panel>
  )
}

export default HoldingPage
