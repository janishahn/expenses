import { t } from "../i18n/messages"
import { useId, useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { apiFetch, getApiErrorMessage } from "../app/api"
import type { PortfolioInstrument, PortfolioManualPrice } from "../app/api-types"
import { invalidatePortfolio, localIsoDate, parseScaled } from "../app/portfolio"
import { Button } from "../components/ui/Button"
import { Dialog } from "../components/ui/Dialog"
import { Field, FieldError, FieldGrid, TextField } from "../components/ui/TextField"

// The user's own price for a date, for a security without a working listing or to correct one.
export function ManualPriceDialog({ instrument, onClose }: { instrument: PortfolioInstrument; onClose: () => void }) {
  const queryClient = useQueryClient()
  const formId = useId()
  const [date, setDate] = useState(localIsoDate())
  const [price, setPrice] = useState("")
  const [priceError, setPriceError] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: (priceMicros: number) =>
      apiFetch<PortfolioManualPrice>(`/api/portfolio/instruments/${instrument.id}/manual-prices`, {
        method: "PUT",
        body: JSON.stringify({ price_date: date, price_micros: priceMicros }),
      }),
    onSuccess: async () => {
      await invalidatePortfolio(queryClient)
      onClose()
    },
  })
  const submit = () => {
    const micros = parseScaled(price, 6)
    if (micros === null || micros <= 0) {
      setPriceError(t("Enter a price above 0, such as 238,15."))
      return
    }
    save.mutate(micros)
  }
  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (!next && !save.isPending) onClose()
      }}
      title={t("Set price")}
      size="narrow"
      footer={
        <>
          <Button variant="ghost" disabled={save.isPending} onClick={onClose}>{t("Cancel")}</Button>
          <Button variant="primary" type="submit" form={formId} disabled={save.isPending || !date}>{t("Set price")}</Button>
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
        <FieldGrid narrow>
          <Field label={t("Date")}>
            <TextField type="date" required value={date} max={localIsoDate()} onChange={(event) => setDate(event.target.value)} />
          </Field>
          <Field label={t("Price")} error={priceError}>
            <TextField
              autoFocus
              inputMode="decimal"
              value={price}
              placeholder="238,15"
              onChange={(event) => {
                setPrice(event.target.value)
                setPriceError(null)
              }}
            />
          </Field>
        </FieldGrid>
      </form>
      {save.error ? <FieldError>{getApiErrorMessage(save.error, t("Unable to save the price."))}</FieldError> : null}
    </Dialog>
  )
}

// The Yahoo listing a security's prices come from. It is shared by everyone holding the security.
export function SymbolDialog({ instrument, onClose }: { instrument: PortfolioInstrument; onClose: () => void }) {
  const queryClient = useQueryClient()
  const formId = useId()
  const [symbol, setSymbol] = useState(instrument.yahoo_symbol ?? "")
  const save = useMutation({
    mutationFn: () =>
      apiFetch<PortfolioInstrument>("/api/portfolio/instruments", {
        method: "POST",
        body: JSON.stringify({ isin: instrument.isin, yahoo_symbol: symbol.trim() }),
      }),
    onSuccess: async () => {
      await invalidatePortfolio(queryClient)
      onClose()
    },
  })
  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (!next && !save.isPending) onClose()
      }}
      title={t("Change symbol")}
      size="narrow"
      warning={t("The symbol and its prices change for everyone who holds this security.")}
      footer={
        <>
          <Button variant="ghost" disabled={save.isPending} onClick={onClose}>{t("Cancel")}</Button>
          <Button variant="primary" type="submit" form={formId} disabled={save.isPending || !symbol.trim()}>
            {save.isPending ? t("Checking…") : t("Change symbol")}
          </Button>
        </>
      }
    >
      <form
        id={formId}
        noValidate
        onSubmit={(event) => {
          event.preventDefault()
          if (symbol.trim()) save.mutate()
        }}
      >
        <FieldGrid narrow>
          <Field label={t("Yahoo symbol")}>
            <TextField
              autoFocus
              maxLength={32}
              autoCapitalize="characters"
              autoCorrect="off"
              spellCheck={false}
              placeholder={t("EXS1.DE")}
              value={symbol}
              onChange={(event) => setSymbol(event.target.value)}
            />
          </Field>
        </FieldGrid>
      </form>
      {save.error ? <FieldError>{getApiErrorMessage(save.error, t("Unable to change the symbol."))}</FieldError> : null}
    </Dialog>
  )
}
