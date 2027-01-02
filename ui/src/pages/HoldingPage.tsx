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
import { formatAmountTick, formatClockTime, formatCount, formatPercent, formatPricePrivate, formatQuantity, formatShortDate } from "../app/format"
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
import { CardRow, ChartLoading, LineChart, type LineMarker } from "../components/ui/Charts"
import { DayBand } from "../components/ui/DayBand"
import { EmptyState, Status } from "../components/ui/EmptyState"
import { useIsDesktop } from "../components/ui/layout-state"
import { AmountCell, Cell, List, ListFooter, ListHead, Row, type Columns } from "../components/ui/LedgerRow"
import { Menu, MenuItem } from "../components/ui/Menu"
import { ErrorBody, LoadingBody, Panel, PanelError, ViewRow } from "../components/ui/Panel"
import { Property, PropertyList } from "../components/ui/PropertyList"
import { ChartRangeControl } from "../components/ui/SegmentedControl"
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

const LOT_COLUMNS: Columns = {
  columns: "136px minmax(0, 1fr) 72px 88px 88px 88px",
  mobileColumns: "minmax(0, 1fr) 96px 96px",
}
const SALE_COLUMNS: Columns = {
  columns: "minmax(84px, 1fr) 72px 88px 88px 88px 72px",
  mobileColumns: "minmax(0, 1fr) 96px 96px",
}
const BOOKING_COLUMNS: Columns = {
  columns: "96px 88px minmax(0, 1fr) auto",
  tightColumns: "96px minmax(0, 1fr) auto",
}
const ROWS_SHOWN = 3
const PRICE_ENTRY: LegendEntry = { key: "close", label: t("Price"), color: "var(--ink)", mark: "line" }
const COST_ENTRY: LegendEntry = { key: "cost", label: t("Average cost"), color: "var(--ink-3)", mark: "dash" }
const BOOKING_ENTRIES: LegendEntry[] = [
  { key: "buy", label: t("Buy"), color: "var(--ink)", mark: "dot" },
  { key: "sell", label: t("Sell"), color: "var(--ink)", mark: "ring" },
]

function averageCostMicros(position: { cost_cents: number; quantity_e8: number } | undefined): number | null {
  if (!position || position.quantity_e8 <= 0) return null
  const micros = Math.round((position.cost_cents * 1e12) / position.quantity_e8)
  return micros >= 1_000_000 ? Math.round(micros / 10_000) * 10_000 : micros
}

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
  bookingsAt: Map<number, PortfolioTransaction[]>
}

function bookingIndexes(dates: string[], bookings: PortfolioTransaction[], intraday: boolean): Map<number, PortfolioTransaction[]> {
  const at = new Map<number, PortfolioTransaction[]>()
  const today = localIsoDate()
  for (const booking of bookings) {
    if ((booking.kind !== "buy" && booking.kind !== "sell") || booking.occurred_on > today) continue
    const index = intraday ? dates.indexOf(booking.occurred_on) : closeOnOrBefore(dates, booking.occurred_on)
    if (index < 0) continue
    const existing = at.get(index)
    if (existing) existing.push(booking)
    else at.set(index, [booking])
  }
  return at
}

function closeOnOrBefore(dates: string[], day: string): number {
  let low = 0
  let high = dates.length
  while (low < high) {
    const mid = Math.floor((low + high) / 2)
    if (dates[mid] <= day) low = mid + 1
    else high = mid
  }
  return low - 1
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

function averageCostLevelMicros(holding: PortfolioHolding | undefined, splitDays: string[], dates: string[]): Array<number | null> | null {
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
    placeholderData: undefined,
  })
  const loading = intraday.isLoading
  const height = isDesktop ? 230 : 170
  const plot = loading ? null : pricePlot(range, history, intradayRange ? intraday.data : undefined, bookings)
  const costValues = plot && !intradayRange ? averageCostLevelMicros(holding, splitDays, plot.dates) : null
  const setRange = (next: ChartRange) => {
    const params = new URLSearchParams(searchParams)
    params.set("range", next)
    setSearchParams(params, { replace: true })
  }
  const price = holding?.price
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
  const neverPriced = !history.prices.length && !intraday.data?.points.length
  const empty =
    plot || loading ? undefined : neverPriced ? t("No prices yet") : range === "1d" ? t("No prices today yet") : t("No prices in this range")
  const keepsFrame = loading || (intradayRange !== null && !neverPriced)
  return (
    <ChartCard
      title={t("Price")}
      meta={meta}
      controls={neverPriced ? undefined : <ChartRangeControl value={range} options={RANGE_OPTIONS} onChange={setRange} />}
      controlsBelow
      legend={[
        PRICE_ENTRY,
        ...(costValues ? [COST_ENTRY] : []),
        ...BOOKING_ENTRIES.filter((entry) => plot?.markers.some((marker) => marker.group === entry.key)),
      ]}
      empty={keepsFrame ? undefined : empty}
      table={() => (
        keepsFrame && !plot ? (
          <ChartLoading height={height} text={empty} />
        ) : plot ? (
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
      )}
    >
      {(focus) =>
        keepsFrame && !plot ? (
          <ChartLoading height={height} text={empty} />
        ) : plot ? (
          <LineChart
            labels={plot.labels}
            ticks={plot.ticks}
            height={height}
            formatY={(value) => formatAmountTick(value / 10_000)}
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
  if (unpriced && !sales.length) return null
  return (
    <Sheet title={t("Lots")} meta={unpriced ? undefined : lots.length} body="flush">
      {lots.length ? (
        <List
          flat
          label={t("Lots")}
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
            <Property label={t("Shares")}>{formatQuantity(holding.quantity_e8)}</Property>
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

function holdingMetrics(
  holding: PortfolioHolding | undefined,
  unpriced: PortfolioUnpriced | undefined,
  dividendsCents: number,
  dividendCount: number,
  sales: PortfolioRealizedGains["sales"]
): Metric[] {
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

function PendingSplitSheet({
  split,
  isin,
  onBook,
}: {
  split: NonNullable<PortfolioHolding["pending_split"]>
  isin: string
  onBook: (draft: BookingDraft) => void
}) {
  return (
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
            onBook({
              isin,
              account_id: split.account_ids[0] ?? null,
              kind: "split",
              occurred_on: split.on,
              split_numerator: numerator,
              split_denominator: denominator,
            })
          }}
        >{t("Book split")}</Button>
      </SettingRow>
    </Sheet>
  )
}

function UnpricedSheet({ instrument, onOpen }: { instrument: PortfolioInstrument; onOpen: (kind: "price" | "symbol") => void }) {
  return (
    <Sheet body="flush">
      <SettingRow
        label={
          <Status icon={WarningIcon} wrap>{t("No price for this security yet")}</Status>
        }
      >
        <Button variant="quiet" onClick={() => onOpen("symbol")}>
          {instrument.yahoo_symbol ? t("Change symbol") : t("Set symbol")}
        </Button>
        <Button variant="quiet" onClick={() => onOpen("price")}>{t("Set price")}</Button>
      </SettingRow>
    </Sheet>
  )
}

function HoldingMetrics({ metrics }: { metrics: Metric[] }) {
  const isDesktop = useIsDesktop()
  return isDesktop || metrics.length === 1 ? (
    <MetricStrip metrics={metrics} />
  ) : (
    <SummaryCard lead={metrics[0]} metrics={metrics.slice(1)} details />
  )
}

function HoldingDialogs({
  dialog,
  instrument,
  depotId,
  onClose,
}: {
  dialog: HoldingDialog
  instrument: PortfolioInstrument
  depotId: number | null
  onClose: () => void
}) {
  return (
    <>
      {dialog?.kind === "booking" ? <BookingDialog booking={dialog.booking} draft={dialog.draft} preferredDepot={depotId} onClose={onClose} /> : null}
      {dialog?.kind === "price" ? <ManualPriceDialog instrument={instrument} onClose={onClose} /> : null}
      {dialog?.kind === "symbol" ? <SymbolDialog instrument={instrument} onClose={onClose} /> : null}
    </>
  )
}

function HoldingPage() {
  const instrumentId = Number(useParams().instrumentId)
  const [dialog, setDialog] = useState<HoldingDialog>(null)
  const { depotId, setDepotId } = useDepotScope()
  const scope = depotId === null ? "" : `?depot_id=${depotId}`
  const crumbs = [useHoldingParent(depotId === null ? "/portfolio" : `/portfolio?depot=${depotId}`)]
  const history = useQuery({
    queryKey: [...PORTFOLIO_KEY, "prices", instrumentId],
    queryFn: () => apiFetch<PortfolioPriceHistory>(`/api/portfolio/instruments/${instrumentId}/prices`),
    enabled: Number.isInteger(instrumentId),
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

  const scopeRow =
    depotId !== null && depots.data ? (
      <ViewRow>
        <DepotScope depots={depots.data} depotId={depotId} onChange={setDepotId} />
      </ViewRow>
    ) : undefined
  if (!Number.isInteger(instrumentId) || isApiErrorStatus(history.error, 404)) {
    return <PanelError title={t("Security")} parents={crumbs} message={t("This security is not in your portfolio.")} returnTo={crumbs[0]} />
  }
  const loading = [history, holdings, allBookings, depots, realized, dividends].some((query) => query.isLoading)
  if (loading) {
    return (
      <Panel title={t("Security")} parents={crumbs} viewRow={scopeRow}>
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
      {split ? <PendingSplitSheet split={split} isin={instrument.isin} onBook={(draft) => setDialog({ kind: "booking", draft })} /> : null}
      {unpriced ? <UnpricedSheet instrument={instrument} onOpen={(kind) => setDialog({ kind })} /> : null}
      <HoldingMetrics metrics={metrics} />
      <PriceCard
        instrumentId={instrumentId}
        holding={holding}
        history={history.data}
        bookings={bookings}
        splitDays={allBookings.data.filter((booking) => booking.kind === "split").map((booking) => booking.occurred_on)}
      />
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
      <HoldingDialogs dialog={dialog} instrument={instrument} depotId={depotId} onClose={() => setDialog(null)} />
    </Panel>
  )
}

export default HoldingPage
