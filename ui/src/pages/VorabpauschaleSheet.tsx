import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { useNavigate } from "react-router-dom"
import { apiFetch } from "../app/api"
import type { PortfolioAccount, PortfolioInstrument, PortfolioVorabpauschale } from "../app/api-types"
import { formatCount, formatPercent, formatPricePrivate, formatQuantity, formatRate, formatShortDate } from "../app/format"
import { INSTRUMENT_KIND_LABEL, PORTFOLIO_KEY, depotName, holdingPath, instrumentName, useDepots } from "../app/portfolio"
import { fundTypeLabel } from "../app/portfolio-reports"
import { TERMS } from "../app/terms"
import { Amount } from "../components/ui/Amount"
import { Button } from "../components/ui/Button"
import { InstrumentGlyph } from "../components/ui/CategoryGlyph"
import { DayBand } from "../components/ui/DayBand"
import { EmptyState } from "../components/ui/EmptyState"
import { AmountCell, Cell, List, ListHead, Row, type Columns } from "../components/ui/LedgerRow"
import { ErrorBody, LoadingBody } from "../components/ui/Panel"
import { Property, PropertyList } from "../components/ui/PropertyList"
import { Sheet } from "../components/ui/Sheet"

// The booked column shows once the year is over.
const COLUMNS: Columns = {
  columns: "18px minmax(0, 1fr) 120px 90px 190px 150px 56px 110px 150px",
  narrowColumns: "18px minmax(0, 1fr) 110px 110px",
  mobileColumns: "18px minmax(0, 1fr) auto",
}
const BOOKED_COLUMNS: Columns = {
  columns: "18px minmax(0, 1fr) 120px 90px 190px 150px 56px 110px 150px 110px",
  narrowColumns: "18px minmax(0, 1fr) 110px 110px",
  mobileColumns: "18px minmax(0, 1fr) auto",
}
const OTHER_COLUMNS: Columns = { columns: "18px minmax(0, 1fr) 120px", mobileColumns: "18px minmax(0, 1fr)" }

const MISSING_REASON = {
  no_first_price: "No price at the start of the year",
  no_last_price: "No price at the end of the year",
  split_not_booked: "A split in the year is not booked here",
}

// The estimate for one year: what the depots likely owe in January of the next.
export function VorabpauschaleSheet({ year }: { year: number }) {
  const navigate = useNavigate()
  const depots = useDepots()
  const estimate = useQuery({
    queryKey: [...PORTFOLIO_KEY, "vorabpauschale", year],
    queryFn: () => apiFetch<PortfolioVorabpauschale>(`/api/portfolio/vorabpauschale?year=${year}`),
    // Another year's figures never stand in while these load.
    placeholderData: undefined,
  })
  const open = (instrument: PortfolioInstrument) => navigate(holdingPath(instrument.id))
  const data = estimate.data
  const title = "Vorabpauschale estimate"
  if (estimate.isLoading) {
    return (
      <Sheet title={title}>
        <LoadingBody label="Loading the estimate…" />
      </Sheet>
    )
  }
  if (!data) {
    return (
      <Sheet title={title}>
        <ErrorBody message="Unable to load the estimate." />
      </Sheet>
    )
  }
  if (data.basiszins == null) {
    return (
      <Sheet title={title}>
        <EmptyState inline>No Basiszins for {year}</EmptyState>
      </Sheet>
    )
  }
  const booked = !data.running
  const columns = booked ? BOOKED_COLUMNS : COLUMNS
  // The latest price the running estimate uses.
  const pricedOn = data.rows.map((row) => row.last_price.on).sort().at(-1)
  const nothing = !data.rows.length && !data.missing.length && !data.unclassified.length
  return (
    <>
      <Sheet title={title} meta={data.running && pricedOn ? `Prices of ${formatShortDate(pricedOn)}` : undefined}>
        <PropertyList wide>
          <Property label="Basiszins" definition={TERMS.Basiszins}>{formatRate(data.basiszins)}</Property>
          <Property label="Vorabpauschale" definition={TERMS.Vorabpauschale}>
            <Amount cents={data.vorabpauschale_cents} />
          </Property>
          <Property label="Taxable" definition={TERMS.Taxable}>
            <Amount cents={data.taxable_cents} />
          </Property>
          <Property label="Tax before allowance" definition={TERMS["Tax before allowance"]} strong>
            <span>
              <Amount cents={data.tax_cents} /> at {formatRate(data.tax_rate)}
            </span>
          </Property>
          {booked ? (
            <Property label="Booked tax" definition={TERMS["Booked tax"]} empty={!data.booked_tax_cents}>
              {data.booked_tax_cents ? <Amount cents={data.booked_tax_cents} /> : `None in ${year + 1}`}
            </Property>
          ) : null}
          <Property label="Debited" definition={TERMS.Debited}>January {year + 1}</Property>
        </PropertyList>
        {nothing ? <EmptyState inline>No funds held at the end of {year}</EmptyState> : null}
      </Sheet>
      {nothing ? null : <FundRows data={data} columns={columns} booked={booked} depots={depots.data} onOpen={open} />}
    </>
  )
}

function FundRows({
  data,
  columns,
  booked,
  depots,
  onOpen: open,
}: {
  data: PortfolioVorabpauschale
  columns: Columns
  booked: boolean
  depots: PortfolioAccount[] | undefined
  onOpen: (instrument: PortfolioInstrument) => void
}) {
  // The funds start folded behind a header button; the bands that ask for an action stay in view.
  const [expanded, setExpanded] = useState(false)
  const funds = new Set(data.rows.map((row) => row.instrument.id)).size
  return (
    <Sheet
      title="Vorabpauschale by fund"
      actions={
        data.rows.length ? (
          <Button variant="ghost" size="small" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
            {expanded ? "Hide funds" : `Show ${formatCount(funds)} ${funds === 1 ? "fund" : "funds"}`}
          </Button>
        ) : null
      }
      body="flush"
    >
      {expanded && data.rows.length ? (
        <>
          <ListHead {...columns}>
            <span />
            <span>Fund</span>
            <Cell hide="narrow">Depot</Cell>
            <Cell align="right" hide="narrow">
              Shares
            </Cell>
            <Cell align="right" hide="narrow">
              Prices
            </Cell>
            <Cell hide="narrow">Fund type</Cell>
            <Cell align="right" hide="narrow">
              Exempt
            </Cell>
            <Cell align="right" hide="mobile">
              Vorabpauschale
            </Cell>
            <Cell align="right">Tax before allowance</Cell>
            {booked ? (
              <Cell align="right" hide="narrow">
                Booked tax
              </Cell>
            ) : null}
          </ListHead>
          <List flat label="Vorabpauschale by fund">
            {data.rows.map((row) => (
              <Row
                key={`${row.account_id}-${row.instrument.id}`}
                {...columns}
                label={instrumentName(row.instrument)}
                onOpen={() => open(row.instrument)}
              >
                <InstrumentGlyph instrument={row.instrument} />
                <Cell strong>{instrumentName(row.instrument)}</Cell>
                <Cell tone="muted" hide="narrow">
                  {depotName(depots, row.account_id)}
                </Cell>
                <Cell align="right" hide="narrow">
                  {formatQuantity(row.quantity_e8)}
                </Cell>
                <Cell align="right" tone="muted" hide="narrow">
                  {formatPricePrivate(row.first_price.price_micros)} → {formatPricePrivate(row.last_price.price_micros)}
                </Cell>
                <Cell tone="muted" hide="narrow">
                  {row.fund_type_assumed ? `${fundTypeLabel(row.fund_type)}, assumed` : fundTypeLabel(row.fund_type)}
                </Cell>
                <Cell align="right" tone="muted" hide="narrow">
                  {formatPercent(row.partial_exemption_bp / 100)}
                </Cell>
                <Cell align="right" hide="mobile">
                  <Amount cents={row.vorabpauschale_cents} />
                </Cell>
                <AmountCell>
                  <Amount cents={row.tax_cents} />
                </AmountCell>
                {booked ? (
                  <Cell align="right" hide="narrow">
                    {row.booked_tax_cents != null ? <Amount cents={row.booked_tax_cents} /> : "–"}
                  </Cell>
                ) : null}
              </Row>
            ))}
          </List>
        </>
      ) : null}
      {data.missing.length ? (
        <>
          <DayBand label="Not estimated" count={data.missing.length} />
          <List flat label="Funds without prices">
            {data.missing.map((row) => (
              <Row
                key={`${row.account_id}-${row.instrument.id}`}
                {...OTHER_COLUMNS}
                label={instrumentName(row.instrument)}
                onOpen={() => open(row.instrument)}
              >
                <InstrumentGlyph instrument={row.instrument} />
                <Cell strong>{instrumentName(row.instrument)}</Cell>
                <Cell tone="muted" hide="mobile">
                  {MISSING_REASON[row.reason]}
                </Cell>
              </Row>
            ))}
          </List>
        </>
      ) : null}
      {data.unclassified.length ? (
        <>
          <DayBand label="Set a fund type" count={data.unclassified.length} />
          <List flat label="Funds without a fund type">
            {data.unclassified.map((instrument) => (
              <Row key={instrument.id} {...OTHER_COLUMNS} label={instrumentName(instrument)} onOpen={() => open(instrument)}>
                <InstrumentGlyph instrument={instrument} />
                <Cell strong>{instrumentName(instrument)}</Cell>
                <Cell tone="muted" hide="mobile">
                  {instrument.kind ? INSTRUMENT_KIND_LABEL[instrument.kind] : "Unknown kind"}
                </Cell>
              </Row>
            ))}
          </List>
        </>
      ) : null}
    </Sheet>
  )
}
