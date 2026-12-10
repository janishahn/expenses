import { t } from "../i18n/messages"
import { useId, useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { apiFetch, getApiErrorMessage } from "../app/api"
import type { PortfolioCfd, PortfolioCfdFee, PortfolioCfds, PortfolioMarketSeriesLookup } from "../app/api-types"
import { formatAmountInput, formatPrice, formatQuantity, formatShortDate } from "../app/format"
import { PORTFOLIO_KEY, invalidatePortfolio, localIsoDate, parseScaled } from "../app/portfolio"
import { shortDateLabel } from "../app/transactions"
import { confirmDialog } from "../components/confirm"
import { Amount, Gain, PercentChange } from "../components/ui/Amount"
import { PlusIcon } from "@phosphor-icons/react/Plus"
import { Button, IconButton } from "../components/ui/Button"
import { DayBand } from "../components/ui/DayBand"
import { Dialog } from "../components/ui/Dialog"
import { EmptyState } from "../components/ui/EmptyState"
import { useIsDesktop } from "../components/ui/layout-state"
import { AmountCell, AmountPrefix, Cell, List, ListHead, Row, type Columns } from "../components/ui/LedgerRow"
import { MenuItem } from "../components/ui/Menu"
import { SegmentedControl } from "../components/ui/SegmentedControl"
import { Sheet } from "../components/ui/Sheet"
import { Switch } from "../components/ui/Switch"
import { Field, FieldError, FieldGrid, Select, TextField } from "../components/ui/TextField"
import { Price } from "./Price"

const COLUMNS: Columns = {
  columns: "minmax(120px, 1fr) 88px 96px 120px 120px 112px 72px 120px",
  narrowColumns: "minmax(0, 1fr) 88px 120px 112px 120px",
  mobileColumns: "minmax(0, 1fr) auto auto minmax(88px, auto)",
}

const FEE_COLUMNS: Columns = {
  columns: "minmax(120px, 1fr) 120px 120px",
  narrowColumns: "minmax(0, 1fr) 120px 120px",
  mobileColumns: "minmax(0, 1fr) auto minmax(88px, auto)",
}

// Currencies a margin can be kept in; each needs a rate to euros on Yahoo.
const MARGIN_CURRENCIES = ["USD", "EUR", "GBP", "CHF"]

function cfdName(cfd: PortfolioCfd | PortfolioCfdFee): string {
  return cfd.series.name ?? cfd.series.symbol
}

// "Long 2×", "Short 2×": the direction and the exposure at opening over the margin.
function positionLabel(cfd: PortfolioCfd): string {
  const direction = cfd.direction === "long" ? t("Long") : t("Short")
  if (cfd.leverage === null || cfd.leverage === undefined) return direction
  const leverage = String(Math.round(cfd.leverage * 10) / 10).replace(".", ",")
  return `${direction} ${leverage}×`
}

// The result over the margin, as a broker shows it.
function resultPercent(cfd: PortfolioCfd): number | null {
  if (cfd.gain_cents == null || !cfd.margin_eur_cents) return null
  return (cfd.gain_cents / cfd.margin_eur_cents) * 100
}

type CfdView = "open" | "closed"

// A paper depot's CFDs below its holdings: each position with its result and value, and the depot's
// CFD fees, which lower its value.
export function CfdsCard({ depotId }: { depotId: number }) {
  const [view, setView] = useState<CfdView>("open")
  const [editing, setEditing] = useState<PortfolioCfd | "new" | null>(null)
  const [fee, setFee] = useState<PortfolioCfdFee | "new" | null>(null)
  const isDesktop = useIsDesktop()
  const cfds = useQuery({
    queryKey: [...PORTFOLIO_KEY, "cfds", depotId],
    queryFn: () => apiFetch<PortfolioCfds>(`/api/portfolio/accounts/${depotId}/cfds`),
  })
  const shown = (cfds.data?.cfds ?? []).filter((cfd) => (view === "open") === (cfd.closed_on == null))
  const fees = cfds.data?.fees ?? []
  const feeTotal = fees.reduce((sum, entry) => sum + entry.amount_cents, 0)
  return (
    <Sheet
      title={t("CFDs")}
      meta={cfds.data ? shown.length : undefined}
      actions={
        <>
          <SegmentedControl
            label={t("CFDs")}
            value={view}
            options={[
              { value: "open", label: t("Open") },
              { value: "closed", label: t("Closed") },
            ]}
            onChange={setView}
          />
          {/* A phone's header has room for the control and an icon. */}
          {isDesktop ? (
            <Button onClick={() => setEditing("new")}>{t("Add CFD")}</Button>
          ) : (
            <IconButton icon={PlusIcon} label={t("Add CFD")} onClick={() => setEditing("new")} />
          )}
        </>
      }
      menu={
        cfds.data?.cfds.length ? (
          <MenuItem onSelect={() => setFee("new")}>{t("Add fee…")}</MenuItem>
        ) : undefined
      }
      body="flush"
    >
      {cfds.isLoading ? (
        <EmptyState inline>{t("Loading…")}</EmptyState>
      ) : cfds.isError ? (
        <EmptyState inline>{t("CFDs are unavailable")}</EmptyState>
      ) : !shown.length && !(view === "open" && fees.length) ? (
        <EmptyState inline>{view === "open" ? t("No open CFDs") : t("No closed CFDs")}</EmptyState>
      ) : (
        <List
          flat
          label={t("CFDs")}
          head={
            <ListHead {...COLUMNS}>
              <Cell>{t("Underlying")}</Cell>
              <Cell>{t("Position")}</Cell>
              <Cell align="right" hide="narrow">{t("Units")}</Cell>
              <Cell align="right" hide="narrow">{t("Opened at")}</Cell>
              <Cell align="right" hide="mobile">{view === "open" ? t("Price") : t("Closed at")}</Cell>
              <Cell align="right" hide="mobile">{t("Result")}</Cell>
              <Cell align="right">%</Cell>
              <Cell align="right">{t("Value")}</Cell>
            </ListHead>
          }
        >
          {shown.map((cfd) => {
            const percent = resultPercent(cfd)
            return (
              <Row key={cfd.id} {...COLUMNS} label={cfdName(cfd)} onOpen={() => setEditing(cfd)}>
                <Cell>{cfdName(cfd)}</Cell>
                <Cell tone="muted">{positionLabel(cfd)}</Cell>
                <Cell align="right" hide="narrow">
                  {formatQuantity(cfd.units_e8)}
                </Cell>
                <Cell align="right" hide="narrow">
                  <Price micros={cfd.open_price_micros} currency={cfd.series.currency} />
                </Cell>
                <Cell align="right" hide="mobile">
                  {cfd.price_micros == null || cfd.price_on == null ? (
                    "–"
                  ) : (
                    <>
                      {cfd.price_stale ? <AmountPrefix>{shortDateLabel(cfd.price_on)}</AmountPrefix> : null}
                      <Price micros={cfd.price_micros} currency={cfd.series.currency} />
                    </>
                  )}
                </Cell>
                <Cell align="right" hide="mobile">
                  {cfd.gain_cents == null ? "–" : <Gain cents={cfd.gain_cents} />}
                </Cell>
                <Cell align="right">{percent === null ? "–" : <PercentChange percent={percent} />}</Cell>
                <AmountCell>{cfd.value_cents == null ? "–" : <Amount cents={cfd.value_cents} />}</AmountCell>
              </Row>
            )
          })}
          {view === "open" && fees.length ? (
            <>
              <DayBand label={t("Fees")} end={<Amount cents={-feeTotal} />} />
              {fees.map((entry) => (
                <Row key={`fee-${entry.id}`} {...FEE_COLUMNS} label={cfdName(entry)} onOpen={() => setFee(entry)}>
                  <Cell>{cfdName(entry)}</Cell>
                  <Cell align="right" tone="muted">
                    {formatShortDate(entry.charged_on)}
                  </Cell>
                  <AmountCell>
                    <Amount cents={-entry.amount_cents} />
                  </AmountCell>
                </Row>
              ))}
            </>
          ) : null}
        </List>
      )}
      {editing ? (
        <CfdDialog depotId={depotId} cfd={editing === "new" ? null : editing} onClose={() => setEditing(null)} />
      ) : null}
      {fee ? (
        <CfdFeeDialog depotId={depotId} cfds={cfds.data?.cfds ?? []} fee={fee === "new" ? null : fee} onClose={() => setFee(null)} />
      ) : null}
    </Sheet>
  )
}

function priceInput(micros: number | null | undefined): string {
  return micros == null ? "" : formatPrice(micros).replace(/\s*\S+$/, "")
}

type CfdForm = {
  symbol: string
  direction: "long" | "short"
  units: string
  openPrice: string
  openedOn: string
  margin: string
  marginCurrency: string
  closed: boolean
  closedOn: string
  closePrice: string
}

function initialForm(cfd: PortfolioCfd | null): CfdForm {
  return {
    symbol: cfd?.series.symbol ?? "",
    direction: cfd?.direction ?? "long",
    units: cfd ? formatQuantity(cfd.units_e8) : "",
    openPrice: priceInput(cfd?.open_price_micros),
    openedOn: cfd?.opened_on ?? localIsoDate(),
    margin: cfd ? formatAmountInput(cfd.margin_cents) : "",
    marginCurrency: cfd?.margin_currency ?? "USD",
    closed: cfd?.closed_on != null,
    closedOn: cfd?.closed_on ?? localIsoDate(),
    closePrice: priceInput(cfd?.close_price_micros),
  }
}

// The request body, or the fields' errors.
function readForm(form: CfdForm, depotId: number, note: string | null): { body: Record<string, unknown> } | { errors: Record<string, string> } {
  const unitsE8 = parseScaled(form.units, 8)
  const openMicros = parseScaled(form.openPrice, 6)
  const marginCents = parseScaled(form.margin, 2)
  const closeMicros = form.closed ? parseScaled(form.closePrice, 6) : null
  const errors: Record<string, string> = {}
  if (!form.symbol.trim()) errors.symbol = t("Enter a Yahoo symbol, such as BTC-USD.")
  if (unitsE8 === null || unitsE8 <= 0) errors.units = t("Enter the units above 0, such as 9,72167.")
  if (openMicros === null || openMicros <= 0) errors.openPrice = t("Enter a price above 0, such as 238,15.")
  if (marginCents === null || marginCents <= 0) errors.margin = t("Enter the margin above 0, such as 1 000,00.")
  if (form.closed && (closeMicros === null || closeMicros <= 0)) errors.closePrice = t("Enter a price above 0, such as 238,15.")
  if (Object.keys(errors).length) return { errors }
  return {
    body: {
      account_id: depotId,
      symbol: form.symbol.trim(),
      direction: form.direction,
      units_e8: unitsE8,
      open_price_micros: openMicros,
      opened_on: form.openedOn,
      margin_cents: marginCents,
      margin_currency: form.marginCurrency,
      closed_on: form.closed ? form.closedOn : null,
      close_price_micros: closeMicros,
      note,
    },
  }
}

// Add a CFD, or change, close or remove one, with the figures the broker shows.
function CfdDialog({ depotId, cfd, onClose }: { depotId: number; cfd: PortfolioCfd | null; onClose: () => void }) {
  const queryClient = useQueryClient()
  const formId = useId()
  const [form, setForm] = useState(() => initialForm(cfd))
  const set = <K extends keyof CfdForm>(key: K, value: CfdForm[K]) => setForm((current) => ({ ...current, [key]: value }))
  const [errors, setErrors] = useState<Record<string, string>>({})
  // The underlying as Yahoo knows it, checked once a new symbol is entered; an edited CFD's own
  // symbol needs no lookup.
  const [checked, setChecked] = useState("")
  const lookup = useQuery({
    queryKey: [...PORTFOLIO_KEY, "cfd-lookup", checked],
    queryFn: () => apiFetch<PortfolioMarketSeriesLookup>(`/api/portfolio/cfd-underlyings/lookup?symbol=${encodeURIComponent(checked)}`),
    enabled: checked.trim().length > 0,
    retry: false,
  })
  const currency = lookup.data?.currency ?? cfd?.series.currency
  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      apiFetch<PortfolioCfd>(cfd ? `/api/portfolio/cfds/${cfd.id}` : "/api/portfolio/cfds", {
        method: cfd ? "PUT" : "POST",
        body: JSON.stringify(body),
      }),
    onSuccess: async () => {
      await invalidatePortfolio(queryClient)
      onClose()
    },
  })
  const remove = useMutation({
    mutationFn: () => apiFetch(`/api/portfolio/cfds/${cfd?.id}`, { method: "DELETE" }),
    onSuccess: async () => {
      await invalidatePortfolio(queryClient)
      onClose()
    },
  })
  const busy = save.isPending || remove.isPending
  const submit = () => {
    const read = readForm(form, depotId, cfd?.note ?? null)
    setErrors("errors" in read ? read.errors : {})
    if ("body" in read) save.mutate(read.body)
  }
  const deleteCfd = async () => {
    const confirmed = await confirmDialog({
      title: t("Delete this CFD?"),
      confirmLabel: t("Delete"),
      tone: "danger",
    })
    if (confirmed) remove.mutate()
  }
  const inCurrency = (label: string) => (currency ? `${label} (${currency})` : label)
  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (!next && !busy) onClose()
      }}
      title={cfd ? t("Edit CFD") : t("Add CFD")}
      footer={
        <>
          {cfd ? (
            <Button variant="danger" disabled={busy} onClick={deleteCfd}>
              {t("Delete")}
            </Button>
          ) : null}
          <Button variant="ghost" disabled={busy} onClick={onClose}>
            {t("Cancel")}
          </Button>
          <Button variant="primary" type="submit" form={formId} disabled={busy}>
            {save.isPending ? t("Checking…") : t("Save")}
          </Button>
        </>
      }
    >
      <form
        id={formId}
        noValidate
        onSubmit={(event) => {
          event.preventDefault()
          submit()
        }}
      >
        <FieldGrid>
          <Field
            label={t("Yahoo symbol")}
            error={
              errors.symbol ??
              (lookup.isError ? getApiErrorMessage(lookup.error, t("Yahoo has no recent price for this symbol.")) : null)
            }
          >
            <TextField
              autoFocus={!cfd}
              maxLength={32}
              autoCapitalize="characters"
              autoCorrect="off"
              spellCheck={false}
              placeholder={t("BTC-USD")}
              value={form.symbol}
              onChange={(event) => set("symbol", event.target.value)}
              onBlur={() => {
                const symbol = form.symbol.trim().toUpperCase()
                setChecked(symbol === cfd?.series.symbol ? "" : symbol)
              }}
            />
          </Field>
          <Field label={t("Underlying")}>
            <TextField
              readOnly
              tabIndex={-1}
              value={
                lookup.data
                  ? `${lookup.data.name ?? lookup.data.symbol}, ${formatPrice(lookup.data.price_micros, lookup.data.currency)}`
                  : lookup.isFetching
                    ? t("Looking up")
                    : cfd && !checked
                      ? `${cfdName(cfd)}${cfd.price_micros == null ? "" : `, ${formatPrice(cfd.price_micros, cfd.series.currency)}`}`
                      : ""
              }
            />
          </Field>
          <Field label={t("Position")}>
            <SegmentedControl
              label={t("Position")}
              fullWidth
              value={form.direction}
              options={[
                { value: "long", label: t("Long") },
                { value: "short", label: t("Short") },
              ]}
              onChange={(next) => set("direction", next)}
            />
          </Field>
          <Field label={t("Units")} error={errors.units}>
            <TextField inputMode="decimal" value={form.units} placeholder="9,72167" onChange={(event) => set("units", event.target.value)} />
          </Field>
          <Field label={inCurrency(t("Opening price"))} error={errors.openPrice}>
            <TextField inputMode="decimal" value={form.openPrice} placeholder="411,45" onChange={(event) => set("openPrice", event.target.value)} />
          </Field>
          <Field label={t("Opened on")}>
            <TextField type="date" required value={form.openedOn} max={localIsoDate()} onChange={(event) => set("openedOn", event.target.value)} />
          </Field>
          <Field label={t("Margin")} error={errors.margin}>
            <TextField inputMode="decimal" value={form.margin} placeholder="1 999,98" onChange={(event) => set("margin", event.target.value)} />
          </Field>
          <Field label={t("Margin currency")}>
            <Select value={form.marginCurrency} onChange={(event) => set("marginCurrency", event.target.value)}>
              {[...new Set([...MARGIN_CURRENCIES, form.marginCurrency])].map((code) => (
                <option key={code} value={code}>
                  {code}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t("Closed")}>
            <Switch checked={form.closed} onCheckedChange={(next) => set("closed", next)} label={t("Closed")} />
          </Field>
          {form.closed ? (
            <>
              <Field label={t("Closed on")}>
                <TextField type="date" required value={form.closedOn} min={form.openedOn} max={localIsoDate()} onChange={(event) => set("closedOn", event.target.value)} />
              </Field>
              <Field label={inCurrency(t("Close price"))} error={errors.closePrice}>
                <TextField inputMode="decimal" value={form.closePrice} placeholder="444,98" onChange={(event) => set("closePrice", event.target.value)} />
              </Field>
            </>
          ) : null}
        </FieldGrid>
      </form>
      {save.error ? <FieldError>{getApiErrorMessage(save.error, t("Unable to save the CFD."))}</FieldError> : null}
      {remove.error ? <FieldError>{getApiErrorMessage(remove.error, t("Unable to delete the CFD."))}</FieldError> : null}
    </Dialog>
  )
}

// A charge on the depot's CFDs of one underlying, such as overnight financing, as the broker
// reports it. A booked fee can only be removed.
function CfdFeeDialog({
  depotId,
  cfds,
  fee,
  onClose,
}: {
  depotId: number
  cfds: PortfolioCfd[]
  fee: PortfolioCfdFee | null
  onClose: () => void
}) {
  const queryClient = useQueryClient()
  const formId = useId()
  const underlyings = [...new Map(cfds.map((cfd) => [cfd.series.symbol, cfd])).values()]
  const [symbol, setSymbol] = useState(fee?.series.symbol ?? underlyings[0]?.series.symbol ?? "")
  const [chargedOn, setChargedOn] = useState(fee?.charged_on ?? localIsoDate())
  const [amount, setAmount] = useState(fee ? formatAmountInput(fee.amount_cents) : "")
  const [amountError, setAmountError] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: (amountCents: number) =>
      apiFetch<PortfolioCfdFee>("/api/portfolio/cfd-fees", {
        method: "POST",
        body: JSON.stringify({ account_id: depotId, symbol, charged_on: chargedOn, amount_cents: amountCents }),
      }),
    onSuccess: async () => {
      await invalidatePortfolio(queryClient)
      onClose()
    },
  })
  const remove = useMutation({
    mutationFn: () => apiFetch(`/api/portfolio/cfd-fees/${fee?.id}`, { method: "DELETE" }),
    onSuccess: async () => {
      await invalidatePortfolio(queryClient)
      onClose()
    },
  })
  const busy = save.isPending || remove.isPending
  const submit = () => {
    const cents = parseScaled(amount, 2)
    if (cents === null || cents <= 0) {
      setAmountError(t("Enter the fee above 0, such as 27,78."))
      return
    }
    save.mutate(cents)
  }
  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (!next && !busy) onClose()
      }}
      title={fee ? t("CFD fee") : t("Add fee")}
      size="narrow"
      footer={
        fee ? (
          <>
            <Button variant="ghost" disabled={busy} onClick={onClose}>
              {t("Cancel")}
            </Button>
            <Button variant="danger" disabled={busy} onClick={() => remove.mutate()}>
              {t("Delete")}
            </Button>
          </>
        ) : (
          <>
            <Button variant="ghost" disabled={busy} onClick={onClose}>
              {t("Cancel")}
            </Button>
            <Button variant="primary" type="submit" form={formId} disabled={busy || !symbol}>
              {t("Add fee")}
            </Button>
          </>
        )
      }
    >
      <form
        id={formId}
        noValidate
        onSubmit={(event) => {
          event.preventDefault()
          submit()
        }}
      >
        <FieldGrid narrow>
          <Field label={t("Underlying")}>
            <Select value={symbol} disabled={fee !== null} onChange={(event) => setSymbol(event.target.value)}>
              {(fee ? [fee] : underlyings).map((entry) => (
                <option key={entry.series.symbol} value={entry.series.symbol}>
                  {cfdName(entry)}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t("Date")}>
            <TextField type="date" required readOnly={fee !== null} value={chargedOn} max={localIsoDate()} onChange={(event) => setChargedOn(event.target.value)} />
          </Field>
          <Field label={t("Amount (EUR)")} error={amountError}>
            <TextField
              autoFocus={!fee}
              readOnly={fee !== null}
              inputMode="decimal"
              value={amount}
              placeholder="27,78"
              onChange={(event) => {
                setAmount(event.target.value)
                setAmountError(null)
              }}
            />
          </Field>
        </FieldGrid>
      </form>
      {save.error ? <FieldError>{getApiErrorMessage(save.error, t("Unable to save the fee."))}</FieldError> : null}
      {remove.error ? <FieldError>{getApiErrorMessage(remove.error, t("Unable to delete the fee."))}</FieldError> : null}
    </Dialog>
  )
}
