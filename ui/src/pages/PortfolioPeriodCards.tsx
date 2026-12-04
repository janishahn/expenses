import { useState, type ReactNode } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { apiFetch, getApiErrorMessage } from "../app/api"
import type { PortfolioInstrument, PortfolioPerformance, PortfolioPreferences, PortfolioReturns } from "../app/api-types"
import { formatDateRange, formatPercent } from "../app/format"
import { BENCHMARK_PRESETS, PORTFOLIO_KEY, invalidatePortfolio, refreshAfterLookup } from "../app/portfolio"
import { Amount, Gain, PercentChange } from "../components/ui/Amount"
import { Button } from "../components/ui/Button"
import { Dialog } from "../components/ui/Dialog"
import { EmptyState } from "../components/ui/EmptyState"
import { AmountCell, Cell, List, ListFooter, ListHead, Row, type Columns } from "../components/ui/LedgerRow"
import { Property, PropertyList } from "../components/ui/PropertyList"
import { SegmentedControl } from "../components/ui/SegmentedControl"
import { Sheet } from "../components/ui/Sheet"
import { Field, FieldError, FieldGrid, Select, TextField } from "../components/ui/TextField"

const MONTH_YEAR = new Intl.DateTimeFormat("en-US", { month: "short", year: "numeric", timeZone: "UTC" })
const RETURN_COLUMNS: Columns = { columns: "minmax(0, 1fr) 128px 88px", mobileColumns: "minmax(0, 1fr) auto 76px" }
// Months show this many at first; the rest on request.
const MONTHS_SHOWN = 12

const percent = (ratio: number | null) => (ratio === null ? "–" : formatPercent(ratio * 100, { signed: true, tenths: true }))

// The range's figures exactly: what the depot held at its start and end, the money added between,
// the gain, and its returns. Both returns are after taxes and fees. `note` follows the figures;
// `metaNote` is plain text beside the dates.
export function PeriodCard({
  performance,
  failed,
  closingUnknown,
  note,
  metaNote,
}: {
  performance: PortfolioPerformance | undefined
  failed: boolean
  // Today's value of a portfolio held only unpriced is unknown, as the Value card's.
  closingUnknown: boolean
  note?: ReactNode
  metaNote?: string
}) {
  if (!performance) {
    return (
      <Sheet title="Period">
        <EmptyState inline>{failed ? "Figures are unavailable" : "Loading…"}</EmptyState>
      </Sheet>
    )
  }
  const drawdown =
    performance.max_drawdown !== null && performance.max_drawdown_from && performance.max_drawdown_to
      ? `${percent(performance.max_drawdown)} · ${formatDateRange(performance.max_drawdown_from, performance.max_drawdown_to)}`
      : "–"
  return (
    <Sheet title="Period" meta={[formatDateRange(performance.start, performance.end), metaNote].filter(Boolean).join(" · ")}>
      <PropertyList>
        <Property label="Opening value">
          <Amount cents={performance.start_value_cents} />
        </Property>
        <Property label="Money added">
          <Amount cents={performance.flow_cents} kind="signed" />
        </Property>
        <Property label="Gain">
          <Gain cents={performance.gain_cents} />
        </Property>
        <Property label="Closing value" strong>
          {closingUnknown ? "–" : <Amount cents={performance.end_value_cents} />}
        </Property>
        <Property label="Return">{`${percent(performance.ttwror)} time-weighted, after taxes and fees`}</Property>
        <Property label="IRR">
          {performance.irr === null ? "–" : `${percent(performance.irr)}${performance.irr_annualized ? " a year" : ""}`}
        </Property>
        <Property label="Max drawdown">{drawdown}</Property>
      </PropertyList>
      {note}
    </Sheet>
  )
}

type Period = PortfolioReturns["months"][number]

function periodLabel(period: Period): string {
  return period.month === null ? String(period.year) : MONTH_YEAR.format(new Date(Date.UTC(period.year, period.month - 1, 1)))
}

// Gain and time-weighted return per month or year, newest first. The latest period is in progress.
export function ReturnsCard({ depotId }: { depotId: number | null }) {
  const [by, setBy] = useState<"month" | "year">("month")
  const [expanded, setExpanded] = useState(false)
  const returns = useQuery({
    queryKey: [...PORTFOLIO_KEY, "returns", depotId],
    queryFn: () => apiFetch<PortfolioReturns>(`/api/portfolio/returns${depotId === null ? "" : `?depot_id=${depotId}`}`),
    placeholderData: undefined,
  })
  const periods = [...((by === "month" ? returns.data?.months : returns.data?.years) ?? [])].reverse()
  const shown = by === "month" && !expanded ? periods.slice(0, MONTHS_SHOWN) : periods
  return (
    <Sheet
      title="Returns"
      actions={
        <SegmentedControl
          label="Returns by"
          value={by}
          options={[
            { value: "month", label: "Month" },
            { value: "year", label: "Year" },
          ]}
          onChange={setBy}
        />
      }
      body="flush"
    >
      {returns.isLoading ? (
        <EmptyState inline>Loading…</EmptyState>
      ) : !returns.data ? (
        <EmptyState inline>Returns are unavailable</EmptyState>
      ) : !periods.length ? (
        <EmptyState inline>No returns yet</EmptyState>
      ) : (
        <>
          <ListHead {...RETURN_COLUMNS}>
            <span>{by === "month" ? "Month" : "Year"}</span>
            <Cell align="right">Gain</Cell>
            <Cell align="right">Return</Cell>
          </ListHead>
          <List
            flat
            label={by === "month" ? "Returns by month" : "Returns by year"}
            footer={
              shown.length < periods.length ? (
                <ListFooter>
                  <Button variant="ghost" size="small" onClick={() => setExpanded(true)}>
                    All {periods.length} months
                  </Button>
                </ListFooter>
              ) : null
            }
          >
            {shown.map((period, index) => (
              <Row key={`${period.year}-${period.month}`} {...RETURN_COLUMNS}>
                <Cell>{index === 0 ? `${periodLabel(period)} · in progress` : periodLabel(period)}</Cell>
                <Cell align="right">
                  <Gain cents={period.gain_cents} />
                </Cell>
                <AmountCell>{period.ttwror === null ? "–" : <PercentChange percent={period.ttwror * 100} />}</AmountCell>
              </Row>
            ))}
          </List>
        </>
      )}
    </Sheet>
  )
}

const OTHER = "other"

// Picks the ETF the value chart compares with, or none. The server fetches its prices back to the
// first booking after it answers.
export function CompareDialog({ current, onClose }: { current: PortfolioInstrument | null; onClose: () => void }) {
  const queryClient = useQueryClient()
  const known = BENCHMARK_PRESETS.some((preset) => preset.isin === current?.isin)
  const [choice, setChoice] = useState<string>(current ? (known ? current.isin : OTHER) : "")
  const [isin, setIsin] = useState(current && !known ? current.isin : "")
  const [isinError, setIsinError] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: (benchmark: string | null) =>
      apiFetch<PortfolioPreferences>("/api/portfolio/preferences", { method: "PUT", body: JSON.stringify({ benchmark_isin: benchmark }) }),
    onSuccess: async (saved) => {
      await invalidatePortfolio(queryClient)
      if (saved.benchmark) refreshAfterLookup(queryClient)
      onClose()
    },
  })
  const submit = () => {
    if (choice === OTHER && !isin.trim()) {
      setIsinError("Enter an ISIN.")
      return
    }
    save.mutate(choice === OTHER ? isin.trim().toUpperCase() : choice || null)
  }
  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (!next && !save.isPending) onClose()
      }}
      title="Compare with"
      size="narrow"
      footer={
        <>
          <Button variant="ghost" disabled={save.isPending} onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" disabled={save.isPending} onClick={submit}>
            Save
          </Button>
        </>
      }
    >
      <FieldGrid narrow>
        <Field label="ETF">
          <Select value={choice} onChange={(event) => setChoice(event.target.value)}>
            <option value="">None</option>
            {BENCHMARK_PRESETS.map((preset) => (
              <option key={preset.isin} value={preset.isin}>
                {preset.label}
              </option>
            ))}
            <option value={OTHER}>Other ISIN…</option>
          </Select>
        </Field>
        {choice === OTHER ? (
          <Field label="ISIN" error={isinError}>
            <TextField
              inputMode="text"
              autoComplete="off"
              placeholder="IE00B4L5Y983"
              value={isin}
              onChange={(event) => {
                setIsin(event.target.value)
                setIsinError(null)
              }}
            />
          </Field>
        ) : null}
      </FieldGrid>
      {save.error ? <FieldError>{getApiErrorMessage(save.error, "Unable to save the comparison.")}</FieldError> : null}
    </Dialog>
  )
}
