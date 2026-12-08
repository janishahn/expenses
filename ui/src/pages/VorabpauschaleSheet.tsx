import { t } from "../i18n/messages"
import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { useNavigate } from "react-router-dom"
import { apiFetch } from "../app/api"
import type { PortfolioAccount, PortfolioInstrument, PortfolioVorabpauschale } from "../app/api-types"
import { formatCount, formatPercent, formatQuantity, formatRate, formatShortDate } from "../app/format"
import { INSTRUMENT_KIND_LABEL, PORTFOLIO_KEY, depotName, holdingPath, instrumentName, useDepots } from "../app/portfolio"
import { fundTypeLabel } from "../app/portfolio-reports"
import { term } from "../app/terms"
import { Amount } from "../components/ui/Amount"
import { Button } from "../components/ui/Button"
import { InstrumentGlyph } from "../components/ui/CategoryGlyph"
import { DayBand } from "../components/ui/DayBand"
import { EmptyState } from "../components/ui/EmptyState"
import { AmountCell, Cell, List, ListHead, Row, type Columns } from "../components/ui/LedgerRow"
import { ErrorBody, LoadingBody } from "../components/ui/Panel"
import { Property, PropertyList } from "../components/ui/PropertyList"
import { Sheet } from "../components/ui/Sheet"
import { Price } from "./Price"

// The booked column shows once the year is over.
const COLUMNS: Columns = {
  columns: "18px minmax(0, 1fr) 96px 72px 170px 150px 56px 100px 140px",
  narrowColumns: "18px minmax(0, 1fr) 110px 110px",
  mobileColumns: "18px minmax(0, 1fr) auto",
}
const BOOKED_COLUMNS: Columns = {
  columns: "18px minmax(0, 1fr) 96px 72px 170px 150px 56px 100px 140px 100px",
  narrowColumns: "18px minmax(0, 1fr) 110px 110px",
  mobileColumns: "18px minmax(0, 1fr) auto",
}
const OTHER_COLUMNS: Columns = { columns: "18px minmax(0, 1fr) 120px", mobileColumns: "18px minmax(0, 1fr)" }

const MISSING_REASON = {
  no_first_price: t("No price at the start of the year"),
  no_last_price: t("No price at the end of the year"),
  split_not_booked: t("A split in the year is not booked here"),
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
  const title = t("Vorabpauschale estimate")
  if (estimate.isLoading) {
    return (
      <Sheet title={title}>
        <LoadingBody label={t("Loading the estimate…")} />
      </Sheet>
    )
  }
  if (!data) {
    return (
      <Sheet title={title}>
        <ErrorBody message={t("Unable to load the estimate.")} />
      </Sheet>
    )
  }
  if (data.basiszins == null) {
    return (
      <Sheet title={title}>
        <EmptyState inline>{t("No Basiszins for {year}", { year })}</EmptyState>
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
      <Sheet title={title} meta={data.running && pricedOn ? t("Prices of {shortdate}", { shortdate: formatShortDate(pricedOn) }) : undefined}>
        <PropertyList wide keepRows>
          <Property {...term("Basiszins")}>{formatRate(data.basiszins)}</Property>
          <Property {...term("Vorabpauschale")}>
            <Amount cents={data.vorabpauschale_cents} />
          </Property>
          <Property {...term("Taxable")}>
            <Amount cents={data.taxable_cents} />
          </Property>
          <Property {...term("Tax before allowance")} strong>
            <span>
              <Amount cents={data.tax_cents} /> {t("at")} {formatRate(data.tax_rate)}
            </span>
          </Property>
          {booked ? (
            <Property {...term("Booked tax")} empty={!data.booked_tax_cents}>
              {data.booked_tax_cents ? <Amount cents={data.booked_tax_cents} /> : t("None in {value}", { value: year + 1 })}
            </Property>
          ) : null}
          <Property label={t("Debited")}>{t("January {value}", { value: year + 1 })}</Property>
        </PropertyList>
        {nothing ? <EmptyState inline>{t("No funds held at the end of {year}", { year })}</EmptyState> : null}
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
      title={t("Vorabpauschale by fund")}
      actions={
        data.rows.length ? (
          <Button variant="ghost" size="small" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
            {expanded ? t("Hide funds") : funds === 1 ? t("Show 1 fund") : t("Show {count} funds", { count: formatCount(funds) })}
          </Button>
        ) : null
      }
      body="flush"
    >
      {expanded && data.rows.length ? (
        <>
          <ListHead {...columns}>
            <span />
            <span>{t("Fund")}</span>
            <Cell hide="narrow">{t("Depot")}</Cell>
            <Cell align="right" hide="narrow">{t("Shares")}</Cell>
            <Cell align="right" hide="narrow">{t("Prices")}</Cell>
            <Cell hide="narrow">{t("Fund type")}</Cell>
            <Cell align="right" hide="narrow">{t("Exempt")}</Cell>
            <Cell align="right" hide="mobile">{t("Vorabpauschale")}</Cell>
            <Cell align="right">{t("Tax before allowance")}</Cell>
            {booked ? (
              <Cell align="right" hide="narrow">{t("Booked tax")}</Cell>
            ) : null}
          </ListHead>
          <List flat label={t("Vorabpauschale by fund")}>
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
                  <Price micros={row.first_price.price_micros} /> → <Price micros={row.last_price.price_micros} />
                </Cell>
                <Cell tone="muted" hide="narrow">
                  {row.fund_type_assumed ? t("{fundType}, assumed", { fundType: fundTypeLabel(row.fund_type) }) : fundTypeLabel(row.fund_type)}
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
          <DayBand label={t("Not estimated")} count={data.missing.length} />
          <List flat label={t("Funds without prices")}>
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
          <DayBand label={t("Set a fund type")} count={data.unclassified.length} />
          <List flat label={t("Funds without a fund type")}>
            {data.unclassified.map((instrument) => (
              <Row key={instrument.id} {...OTHER_COLUMNS} label={instrumentName(instrument)} onOpen={() => open(instrument)}>
                <InstrumentGlyph instrument={instrument} />
                <Cell strong>{instrumentName(instrument)}</Cell>
                <Cell tone="muted" hide="mobile">
                  {instrument.kind ? INSTRUMENT_KIND_LABEL[instrument.kind] : t("Unknown kind")}
                </Cell>
              </Row>
            ))}
          </List>
        </>
      ) : null}
    </Sheet>
  )
}
