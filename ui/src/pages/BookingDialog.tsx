import { t } from "../i18n/messages"
import { useId, useState, type ReactNode } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { PencilSimpleIcon } from "@phosphor-icons/react/PencilSimple"
import { TrashIcon } from "@phosphor-icons/react/Trash"
import { apiFetch, getApiErrorMessage } from "../app/api"
import type { PortfolioInstrument, PortfolioPriceOn, PortfolioTransaction, PortfolioTransactionIn, PortfolioTransactionKind } from "../app/api-types"
import { formatCount, formatQuantity, formatSigned } from "../app/format"
import {
  BOOKING_KIND_LABEL,
  PORTFOLIO_KEY,
  bookedInstruments,
  decimalUnitsInput,
  depotName,
  instrumentName,
  invalidatePortfolio,
  likelyDepot,
  localIsoDate,
  marketValueCents,
  parseScaled,
  watchPortfolioRefresh,
  useBookings,
  useDepots,
} from "../app/portfolio"
import { amountInput, parseAmountCents, parseSignedAmountCents } from "../app/transactions"
import { confirmDialog } from "../components/confirm"
import { Amount } from "../components/ui/Amount"
import { Button } from "../components/ui/Button"
import { Dialog } from "../components/ui/Dialog"
import { Status } from "../components/ui/EmptyState"
import { MenuItem, MenuSeparator } from "../components/ui/Menu"
import { Field, FieldError, FieldGrid, FieldPair, Select, TextArea, TextField } from "../components/ui/TextField"
import { useIsDesktop } from "../components/ui/layout-state"
import { Term } from "../components/ui/Term"
import { showToast } from "../components/ui/toast-store"
import { term } from "../app/terms"
import { DepotDialog } from "./DepotSettings"

export type BookingDraft = Partial<Omit<PortfolioTransactionIn, "account_id">> & { account_id?: number | null }

type Kind = PortfolioTransactionKind
type Rule = "required" | "optional" | "forbidden"

const SHAPES: Record<Kind, { quantity: Rule; price: Rule; split: boolean; carried: boolean }> = {
  buy: { quantity: "required", price: "required", split: false, carried: false },
  sell: { quantity: "required", price: "required", split: false, carried: false },
  dividend: { quantity: "optional", price: "optional", split: false, carried: false },
  fee: { quantity: "forbidden", price: "forbidden", split: false, carried: false },
  tax: { quantity: "forbidden", price: "forbidden", split: false, carried: false },
  transfer_in: { quantity: "required", price: "forbidden", split: false, carried: true },
  transfer_out: { quantity: "required", price: "forbidden", split: false, carried: false },
  split: { quantity: "forbidden", price: "forbidden", split: true, carried: false },
}
const KINDS = Object.keys(SHAPES) as Kind[]
const TRADE_AMOUNTS = new Set<Kind>(["buy", "sell", "dividend"])
const CASH = new Set<Kind>(["buy", "sell", "dividend", "fee", "tax"])
const SECURITY_OPTIONAL = new Set<Kind>(["fee", "tax"])

const NEW_DEPOT = "new"
const OTHER_ISIN = "other"
const SHARE_PLACES = 8
const PRICE_PLACES = 6
const RATIO = /^\s*(\d+)\s*[:/]\s*(\d+)\s*$/
const ISIN = /^[A-Z]{2}[A-Z0-9]{9}\d$/
const AMOUNT_ERROR = t("Enter an amount, such as 12,50.")

type Form = {
  isin: string
  shares: string
  price: string
  gross: string | null
  fee: string
  tax: string
  net: string | null
  ratio: string
  carriedCost: string
  acquired: string
  note: string
}
type FieldKey = "depot" | "date" | "security" | "shares" | "price" | "gross" | "fee" | "tax" | "net" | "ratio" | "carriedCost" | "acquired"
type Errors = Partial<Record<FieldKey, string>>
type Read<T> = { value: T; error?: string }

const centsText = (cents: number | null | undefined) => (cents ? amountInput(cents) : "")

function startForm(start: BookingDraft): Form {
  return {
    isin: start.isin ?? "",
    shares: start.quantity_e8 ? decimalUnitsInput(start.quantity_e8, SHARE_PLACES) : "",
    price: start.price_micros ? decimalUnitsInput(start.price_micros, PRICE_PLACES) : "",
    gross: start.gross_cents != null ? amountInput(start.gross_cents) : null,
    fee: centsText(start.fee_cents),
    tax: centsText(start.tax_cents),
    net: start.net_cents ? amountInput(Math.abs(start.net_cents)) : null,
    ratio: start.split_numerator && start.split_denominator ? `${start.split_numerator}:${start.split_denominator}` : "",
    carriedCost: start.carried_cost_cents != null ? amountInput(start.carried_cost_cents) : "",
    acquired: start.carried_acquired_on ?? "",
    note: start.note ?? "",
  }
}

function grossText(form: Form, kind: Kind): string {
  if (form.gross !== null && (form.gross.trim() || kind !== "dividend")) return form.gross
  const shares = parseScaled(form.shares, SHARE_PLACES)
  const price = parseScaled(form.price, PRICE_PLACES)
  if (shares && price) return amountInput(marketValueCents(shares, price))
  if (kind !== "dividend") return ""
  const net = parseAmountCents(form.net ?? "")
  if (!net) return ""
  return amountInput(net + (parseSignedAmountCents(form.tax) ?? 0) + (parseAmountCents(form.fee) ?? 0))
}

function netText(form: Form, kind: Kind, grossText: string): string {
  if (form.net !== null) return form.net
  const gross = TRADE_AMOUNTS.has(kind) ? parseAmountCents(grossText) : 0
  const fee = form.fee.trim() ? parseAmountCents(form.fee) : 0
  const tax = form.tax.trim() ? parseSignedAmountCents(form.tax) : 0
  if (gross === null || fee === null || tax === null) return ""
  const net = kind === "buy" || kind === "fee" ? gross + fee + tax : gross - fee - tax
  return net > 0 ? amountInput(net) : ""
}

function readDecimal(raw: string, places: number, rule: Rule, missing: string): Read<number | null> {
  if (rule === "forbidden" || (rule === "optional" && !raw.trim())) return { value: null }
  if (!raw.trim()) return { value: null, error: missing }
  const parsed = parseScaled(raw, places)
  return parsed ? { value: parsed } : { value: null, error: t("Enter a number above 0 with at most {places} decimals, such as 1,5.", { places }) }
}

function readAmount(raw: string, missing: string | null): Read<number> {
  if (!raw.trim()) return { value: 0, error: missing ?? undefined }
  const cents = parseAmountCents(raw)
  return cents === null ? { value: 0, error: AMOUNT_ERROR } : { value: cents }
}

function readTax(raw: string, required: boolean): Read<number> {
  if (!raw.trim()) return { value: 0, error: required ? t("Enter the tax.") : undefined }
  const cents = parseSignedAmountCents(raw)
  if (cents === null) return { value: 0, error: AMOUNT_ERROR }
  return required && cents === 0 ? { value: 0, error: t("Enter the tax.") } : { value: cents }
}

function readCash(kind: Kind, form: Form, grossText: string, netText: string) {
  if (!CASH.has(kind)) return { amounts: { gross_cents: 0, fee_cents: 0, tax_cents: 0, net_cents: 0 }, errors: {} }
  const gross = TRADE_AMOUNTS.has(kind) ? readAmount(grossText, null) : { value: 0 }
  const fee = kind === "tax" ? { value: 0 } : readAmount(form.fee, kind === "fee" ? t("Enter the fee.") : null)
  const tax = readTax(form.tax, kind === "tax")
  const net: Read<number> = kind === "tax" ? { value: -tax.value } : readAmount(netText, t("Enter the net amount."))
  const outgoing = kind === "buy" || kind === "fee"
  return {
    amounts: { gross_cents: gross.value, fee_cents: fee.value, tax_cents: tax.value, net_cents: outgoing ? -net.value : net.value },
    errors: { gross: gross.error, fee: fee.error, tax: tax.error, net: net.error },
  }
}

function TaxDirection({ form }: { form: Form }) {
  const tax = parseSignedAmountCents(form.tax)
  if (!tax) return null
  return tax > 0 ? (
    <Status>{t("Tax paid")} <Amount cents={tax} kind="expense" />
    </Status>
  ) : (
    <Status>{t("Tax refund")} <Amount cents={-tax} kind="income" />
    </Status>
  )
}

function readSplit(ratio: string): Read<[number, number] | null> {
  const match = RATIO.exec(ratio)
  if (!match || !Number(match[1]) || !Number(match[2])) return { value: null, error: t("Enter a ratio such as 4:1.") }
  if (Number(match[1]) === Number(match[2])) return { value: null, error: t("A split needs a ratio other than 1:1.") }
  return { value: [Number(match[1]), Number(match[2])] }
}

function readSecurity(kind: Kind, choice: string, isin: string, instruments: PortfolioInstrument[]): Read<string | null> {
  if (choice === OTHER_ISIN) {
    if (isin.trim()) return { value: isin.trim().toUpperCase() }
    return !instruments.length && SECURITY_OPTIONAL.has(kind) ? { value: null } : { value: null, error: t("Enter an ISIN.") }
  }
  if (choice) return { value: instruments.find((instrument) => String(instrument.id) === choice)?.isin ?? null }
  return SECURITY_OPTIONAL.has(kind) ? { value: null } : { value: null, error: t("Choose a security.") }
}

function readBooking(
  kind: Kind,
  accountId: number | null,
  date: string,
  security: Read<string | null>,
  form: Form,
  grossText: string,
  netText: string
): { payload: PortfolioTransactionIn | null; errors: Errors } {
  const shape = SHAPES[kind]
  const quantity = readDecimal(form.shares, SHARE_PLACES, shape.quantity, t("Enter the shares."))
  const price = readDecimal(form.price, PRICE_PLACES, shape.price, t("Enter the price."))
  const cash = readCash(kind, form, grossText, netText)
  const split: Read<[number, number] | null> = shape.split ? readSplit(form.ratio) : { value: null }
  const carriedCost: Read<number> = shape.carried ? readAmount(form.carriedCost, t("Enter the original cost.")) : { value: 0 }
  const acquired = shape.carried && !form.acquired ? t("Enter the date it was bought.") : undefined
  const errors: Errors = {
    depot: accountId === null ? t("Choose a depot.") : undefined,
    date: date ? undefined : t("Enter a date."),
    security: security.error,
    shares: quantity.error,
    price: price.error,
    ...cash.errors,
    ratio: split.error,
    carriedCost: carriedCost.error,
    acquired,
  }
  if (accountId === null || Object.values(errors).some(Boolean)) return { payload: null, errors }
  return {
    payload: {
      account_id: accountId,
      kind,
      occurred_on: date,
      isin: security.value,
      quantity_e8: quantity.value,
      price_micros: price.value,
      ...cash.amounts,
      split_numerator: split.value?.[0] ?? null,
      split_denominator: split.value?.[1] ?? null,
      carried_cost_cents: shape.carried ? carriedCost.value : null,
      carried_acquired_on: shape.carried ? form.acquired : null,
      note: form.note.trim() || null,
    },
    errors,
  }
}

export function BookingAmount({
  booking,
}: {
  booking: Pick<PortfolioTransaction, "kind" | "net_cents" | "quantity_e8"> &
    Partial<Pick<PortfolioTransaction, "split_numerator" | "split_denominator">>
}) {
  if (booking.net_cents < 0) return <Amount cents={-booking.net_cents} kind="expense" />
  if (booking.net_cents > 0) return <Amount cents={booking.net_cents} kind="income" />
  if (booking.kind === "split" && booking.split_numerator && booking.split_denominator) {
    return `${formatCount(booking.split_numerator)}:${formatCount(booking.split_denominator)}`
  }
  if (booking.quantity_e8) {
    return formatSigned(booking.kind === "transfer_out" ? -1 : 1, t("{quantity} shares", { quantity: formatQuantity(booking.quantity_e8) }))
  }
  return null
}

export function BookingMenuItems({ booking, onEdit }: { booking: PortfolioTransaction; onEdit: () => void }) {
  const queryClient = useQueryClient()
  const remove = async () => {
    if (!(await confirmDialog({ title: t("Delete this booking?"), description: t("This cannot be undone.") }))) return
    try {
      await apiFetch(`/api/portfolio/transactions/${booking.id}`, { method: "DELETE" })
    } catch (failure) {
      showToast({ message: getApiErrorMessage(failure, t("Unable to delete the booking.")) })
      return
    }
    await invalidatePortfolio(queryClient)
  }
  return (
    <>
      <MenuItem icon={PencilSimpleIcon} onSelect={onEdit}>{t("Edit")}</MenuItem>
      <MenuSeparator />
      <MenuItem icon={TrashIcon} danger onSelect={() => void remove()}>{t("Delete")}</MenuItem>
    </>
  )
}

function InputField({
  label,
  error,
  value,
  onChange,
  euro = false,
  inputMode = "decimal",
  type,
  placeholder,
  onBlur,
}: {
  label: ReactNode
  error?: string
  value: string
  onChange: (value: string) => void
  euro?: boolean
  inputMode?: "decimal" | "text"
  type?: "date"
  placeholder?: string
  onBlur?: () => void
}) {
  return (
    <Field label={label} error={error}>
      <TextField
        type={type}
        inputMode={type ? undefined : inputMode}
        autoComplete="off"
        suffix={euro ? "€" : undefined}
        placeholder={placeholder}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onBlur={onBlur}
      />
    </Field>
  )
}

function KindFields({
  kind,
  form,
  grossText,
  netText,
  errors,
  set,
  followNet,
}: {
  kind: Kind
  form: Form
  grossText: string
  netText: string
  errors: Errors
  set: (key: keyof Form, value: string) => void
  followNet: () => void
}) {
  const isDesktop = useIsDesktop()
  const shape = SHAPES[kind]
  const cash = CASH.has(kind)
  const shares =
    shape.quantity !== "forbidden" ? (
      <InputField label={t("Shares")} error={errors.shares} value={form.shares} onChange={(value) => set("shares", value)} />
    ) : null
  const price =
    shape.price !== "forbidden" ? (
      <InputField
        label={kind === "dividend" ? t("Per share") : t("Price")}
        euro
        error={errors.price}
        value={form.price}
        onChange={(value) => set("price", value)}
      />
    ) : null
  const gross = TRADE_AMOUNTS.has(kind) ? (
    <InputField
      label={<Term {...term("Gross")} />}
      euro
      error={errors.gross}
      value={grossText}
      onChange={(value) => set("gross", value)}
    />
  ) : null
  const fee =
    cash && kind !== "tax" ? (
      <InputField label={t("Fee")} euro error={errors.fee} value={form.fee} onChange={(value) => set("fee", value)} />
    ) : null
  const tax = cash ? (
    <InputField label={t("Tax")} euro error={errors.tax} value={form.tax} onChange={(value) => set("tax", value)} />
  ) : null
  const net =
    cash && kind !== "tax" ? (
      <InputField
        label={<Term {...term("Net")} />}
        euro
        error={errors.net}
        value={netText}
        onChange={(value) => set("net", value)}
        onBlur={() => {
          if (!netText.trim()) followNet()
        }}
      />
    ) : null
  return (
    <>
      <FieldPair>
        {shares}
        {price}
      </FieldPair>
      {isDesktop ? gross : null}
      <FieldPair>
        {fee}
        {tax}
      </FieldPair>
      <FieldPair>
        {isDesktop ? null : gross}
        {net}
      </FieldPair>
      {shape.split ? (
        <InputField
          label={t("Ratio")}
          inputMode="text"
          placeholder="4:1"
          error={errors.ratio}
          value={form.ratio}
          onChange={(value) => set("ratio", value)}
        />
      ) : null}
      {shape.carried ? (
        <FieldPair>
          <InputField
            label={<Term {...term("Original cost")} />}
            euro
            error={errors.carriedCost}
            value={form.carriedCost}
            onChange={(value) => set("carriedCost", value)}
          />
          <InputField
            label={<Term {...term("Originally bought")} />}
            type="date"
            error={errors.acquired}
            value={form.acquired}
            onChange={(value) => set("acquired", value)}
          />
        </FieldPair>
      ) : null}
    </>
  )
}

function MainFields({ type, date, depot, security }: Record<"type" | "date" | "depot" | "security", ReactNode>) {
  return useIsDesktop() ? (
    <>
      {type}
      {depot}
      {date}
      {security}
    </>
  ) : (
    <>
      <FieldPair>
        {type}
        {date}
      </FieldPair>
      {security}
      {depot}
    </>
  )
}

function bookingStart(booking: PortfolioTransaction | undefined, draft: BookingDraft | undefined): BookingDraft {
  return booking ? { ...booking, isin: booking.instrument?.isin ?? null } : (draft ?? {})
}

function securityChoice(isin: string | null | undefined, instruments: PortfolioInstrument[]): string {
  const known = instruments.find((instrument) => instrument.isin === isin)
  return known ? String(known.id) : isin ? OTHER_ISIN : ""
}

export function DepotField({
  accountId,
  error,
  onChange,
  onNew,
}: {
  accountId: number | null
  error?: string | null
  onChange: (id: number) => void
  onNew: () => void
}) {
  const depots = useDepots()
  const shown = (depots.data ?? []).filter((depot) => !depot.archived_at || depot.id === accountId)
  return (
    <Field label={t("Depot")} error={error}>
      <Select
        value={accountId ?? ""}
        onChange={(event) => {
          if (event.target.value === NEW_DEPOT) onNew()
          else onChange(Number(event.target.value))
        }}
      >
        {shown.some((depot) => depot.id === accountId) ? null : (
          <option value={accountId ?? ""} disabled>{t("No depot")}</option>
        )}
        {shown.map((depot) => (
          <option key={depot.id} value={depot.id}>
            {depotName(shown, depot.id)}
          </option>
        ))}
        <option value={NEW_DEPOT}>{t("New depot…")}</option>
      </Select>
    </Field>
  )
}

function SecurityField({
  kind,
  value,
  instruments,
  error,
  onChange,
}: {
  kind: Kind
  value: string
  instruments: PortfolioInstrument[]
  error?: string
  onChange: (value: string) => void
}) {
  return (
    <Field label={t("Security")} error={error}>
      <Select value={value} onChange={(event) => onChange(event.target.value)}>
        <option value="" disabled={!SECURITY_OPTIONAL.has(kind)}>
          {SECURITY_OPTIONAL.has(kind) ? t("No security") : ""}
        </option>
        {instruments.map((instrument) => (
          <option key={instrument.id} value={instrument.id}>
            {instrumentName(instrument)}
          </option>
        ))}
        <option value={OTHER_ISIN}>{t("Other ISIN…")}</option>
      </Select>
    </Field>
  )
}

function usePricePrefill(kind: Kind, date: string, isin: string, accountId: number | null, form: Form, typed: boolean): Form {
  const candidate = isin.trim().toUpperCase()
  const priceIsin = ISIN.test(candidate) ? candidate : null
  const params = new URLSearchParams({ isin: priceIsin ?? "", on: date })
  if (accountId !== null) params.set("depot_id", String(accountId))
  const priceOn = useQuery({
    queryKey: [...PORTFOLIO_KEY, "price-on", priceIsin, date, accountId],
    queryFn: () => apiFetch<PortfolioPriceOn>(`/api/portfolio/price-on?${params.toString()}`),
    enabled: !typed && priceIsin !== null && Boolean(date) && (kind === "buy" || kind === "sell"),
    placeholderData: undefined,
  })
  if (typed || (kind !== "buy" && kind !== "sell")) return form
  return { ...form, price: priceOn.data?.price ? decimalUnitsInput(priceOn.data.price.price_micros, PRICE_PLACES) : "" }
}

export function BookingDialog({
  booking,
  draft,
  preferredDepot = null,
  onClose,
}: {
  booking?: PortfolioTransaction
  draft?: BookingDraft
  preferredDepot?: number | null
  onClose: () => void
}) {
  const queryClient = useQueryClient()
  const formId = useId()
  const depots = useDepots()
  const bookings = useBookings()
  const instruments = bookedInstruments(bookings.data)
  const start = bookingStart(booking, draft)
  const [kind, setKind] = useState<Kind>(start.kind ?? "buy")
  const [date, setDate] = useState(start.occurred_on ?? localIsoDate())
  const [form, setForm] = useState(() => startForm(start))
  const [errors, setErrors] = useState<Errors>({})
  const [addingDepot, setAddingDepot] = useState(false)

  const [chosenAccount, setAccountId] = useState<number | null | undefined>(start.account_id)
  const accountId = chosenAccount === undefined ? likelyDepot(bookings.data, depots.data, preferredDepot) : chosenAccount
  const [chosenSecurity, setSecurity] = useState<string | null>(null)
  const security = instruments.length ? (chosenSecurity ?? securityChoice(start.isin, instruments)) : OTHER_ISIN

  const [priceTyped, setPriceTyped] = useState(Boolean(booking) || Boolean(start.price_micros))
  const shown = usePricePrefill(
    kind,
    date,
    security === OTHER_ISIN ? form.isin : (instruments.find((instrument) => String(instrument.id) === security)?.isin ?? ""),
    accountId,
    form,
    priceTyped
  )

  const gross = grossText(shown, kind)
  const net = netText(shown, kind, gross)

  const save = useMutation({
    mutationFn: (payload: PortfolioTransactionIn) =>
      apiFetch<PortfolioTransaction>(booking ? `/api/portfolio/transactions/${booking.id}` : "/api/portfolio/transactions", {
        method: booking ? "PUT" : "POST",
        body: JSON.stringify(payload),
      }),
    onSuccess: async (saved) => {
      await invalidatePortfolio(queryClient)
      const moved = saved.occurred_on !== booking?.occurred_on || saved.instrument?.id !== booking?.instrument?.id
      if (saved.instrument && (saved.instrument.symbol_status === "pending" || moved)) watchPortfolioRefresh(queryClient)
      onClose()
    },
  })
  const remove = useMutation({
    mutationFn: () => apiFetch(`/api/portfolio/transactions/${booking?.id}`, { method: "DELETE" }),
    onSuccess: async () => {
      await invalidatePortfolio(queryClient)
      onClose()
    },
  })
  const pending = save.isPending || remove.isPending
  const failure = save.error ?? remove.error

  const set = (key: keyof Form, value: string) => {
    if (key === "price") setPriceTyped(true)
    if (key === "isin") setSecurity(OTHER_ISIN)
    setForm((current) => ({ ...current, [key]: value }))
    setErrors((current) => ({ ...current, [key === "isin" ? "security" : key]: undefined }))
  }
  const submit = () => {
    if (pending) return
    const submitted = net.trim() ? net : netText({ ...shown, net: null }, kind, gross)
    const read = readBooking(kind, accountId, date, readSecurity(kind, security, form.isin, instruments), shown, gross, submitted)
    setErrors(read.errors)
    remove.reset()
    if (read.payload) save.mutate(read.payload)
  }
  const deleteBooking = async () => {
    if (!(await confirmDialog({ title: t("Delete this booking?"), description: t("This cannot be undone.") }))) return
    setErrors({})
    save.reset()
    remove.mutate()
  }

  const typeField = (
    <Field label={t("Type")}>
      <Select
        value={kind}
        onChange={(event) => {
          setKind(event.target.value as Kind)
          setErrors({})
        }}
      >
        {KINDS.map((option) => (
          <option key={option} value={option}>
            {BOOKING_KIND_LABEL[option]}
          </option>
        ))}
      </Select>
    </Field>
  )
  const depotField = (
    <DepotField
      accountId={accountId}
      error={errors.depot}
      onChange={(id) => {
        setAccountId(id)
        setErrors((current) => ({ ...current, depot: undefined }))
      }}
      onNew={() => setAddingDepot(true)}
    />
  )
  const dateField = (
    <InputField
      label={t("Date")}
      type="date"
      error={errors.date}
      value={date}
      onChange={(value) => {
        setDate(value)
        setErrors((current) => ({ ...current, date: undefined }))
      }}
    />
  )
  const securityField = (
    <>
      {instruments.length ? (
        <SecurityField
          kind={kind}
          value={security}
          instruments={instruments}
          error={security === OTHER_ISIN ? undefined : errors.security}
          onChange={(value) => {
            setSecurity(value)
            setErrors((current) => ({ ...current, security: undefined }))
          }}
        />
      ) : null}
      {security === OTHER_ISIN ? (
        <InputField
          label="ISIN"
          inputMode="text"
          placeholder="IE00B4L5Y983"
          error={errors.security}
          value={form.isin}
          onChange={(value) => set("isin", value)}
        />
      ) : null}
    </>
  )

  const title = booking ? t("Edit booking") : kind === "split" ? t("Book split") : t("Add booking")

  return (
    <>
      <Dialog
        open
        onOpenChange={(next) => {
          if (!next && !pending) onClose()
        }}
        title={title}
        footerStart={
          booking ? (
            <Button variant="danger" disabled={pending} onClick={() => void deleteBooking()}>{t("Delete")}</Button>
          ) : undefined
        }
        footer={
          <>
            <Button variant="ghost" disabled={pending} onClick={onClose}>{t("Cancel")}</Button>
            <Button variant="primary" type="submit" form={formId} disabled={pending} aria-busy={save.isPending || undefined}>
              {booking ? t("Save") : title}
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
            <MainFields type={typeField} date={dateField} depot={depotField} security={securityField} />
            <KindFields
              kind={kind}
              form={shown}
              grossText={gross}
              netText={net}
              errors={errors}
              set={set}
              followNet={() => setForm((current) => ({ ...current, net: null }))}
            />
            <Field label={t("Note")}>
              <TextArea rows={2} maxLength={2000} value={form.note} onChange={(event) => set("note", event.target.value)} />
            </Field>
          </FieldGrid>
          {kind === "tax" ? <TaxDirection form={form} /> : null}
        </form>
        {failure ? <FieldError>{getApiErrorMessage(failure, t("Unable to save the booking."))}</FieldError> : null}
      </Dialog>
      {addingDepot ? (
        <DepotDialog
          depot={null}
          onClose={() => setAddingDepot(false)}
          onSaved={(saved) => {
            setAccountId(saved.id)
            setErrors((current) => ({ ...current, depot: undefined }))
          }}
        />
      ) : null}
    </>
  )
}
