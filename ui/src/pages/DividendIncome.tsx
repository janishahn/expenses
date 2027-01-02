import { t } from "../i18n/messages"
import { useNavigate } from "react-router-dom"
import type { PortfolioDividendIncome } from "../app/api-types"
import { formatDateRange, formatPercent } from "../app/format"
import { holdingPath, instrumentName } from "../app/portfolio"
import { Amount } from "../components/ui/Amount"
import { InstrumentGlyph } from "../components/ui/CategoryGlyph"
import { Cell, List, ListHead, Row, type Columns } from "../components/ui/LedgerRow"
import { Sheet } from "../components/ui/Sheet"

const COLUMNS: Columns = {
  columns: "18px minmax(0, 1fr) 170px 170px 80px 110px",
  mobileColumns: "18px minmax(0, 1fr) auto",
}
const TOTAL_COLUMNS: Columns = { columns: "minmax(0, 1fr) 170px 170px 80px 110px", mobileColumns: "minmax(0, 1fr) auto" }
const yieldText = (ratio: number | null) => (ratio != null ? formatPercent(ratio * 100, { tenths: true }) : "–")

const DAY = 86_400_000

export function DividendIncome({ data, depotId }: { data: PortfolioDividendIncome; depotId: number | null }) {
  const navigate = useNavigate()
  if (!data.gross_cents && !data.holdings.length) return null
  const sold = data.gross_cents - data.holdings.reduce((sum, holding) => sum + holding.received_gross_cents, 0)
  const from = new Date(Date.parse(`${data.start}T00:00:00Z`) + DAY).toISOString().slice(0, 10)
  return (
    <Sheet title={t("Dividend income")} meta={formatDateRange(from, data.end)} body="flush">
      <ListHead {...COLUMNS}>
        <span />
        <span>{t("Security")}</span>
        <Cell align="right" hide="mobile">{t("Last 12 months, gross")}</Cell>
        <Cell align="right">{t("Next 12 months, estimate")}</Cell>
        <Cell align="right" hide="mobile">{t("Yield")}</Cell>
        <Cell align="right" hide="mobile">{t("Yield on cost")}</Cell>
      </ListHead>
      <List flat label={t("Dividend income")}>
        {data.holdings.map((holding) => (
          <Row
            key={holding.instrument.id}
            {...COLUMNS}
            label={instrumentName(holding.instrument)}
            onOpen={() => navigate(holdingPath(holding.instrument.id, depotId))}
          >
            <InstrumentGlyph instrument={holding.instrument} />
            <Cell strong>{instrumentName(holding.instrument)}</Cell>
            <Cell align="right" hide="mobile">
              <Amount cents={holding.received_gross_cents} />
            </Cell>
            <Cell align="right">
              <Amount cents={holding.projected_gross_cents} />
            </Cell>
            <Cell align="right" tone="muted" hide="mobile">
              {yieldText(holding.dividend_yield)}
            </Cell>
            <Cell align="right" tone="muted" hide="mobile">
              {yieldText(holding.yield_on_cost)}
            </Cell>
          </Row>
        ))}
        {sold ? (
          <Row {...TOTAL_COLUMNS}>
            <Cell tone="muted">{t("Securities no longer held")}</Cell>
            <Cell align="right" hide="mobile">
              <Amount cents={sold} />
            </Cell>
            <Cell align="right" tone="muted">
              –
            </Cell>
            <Cell hide="mobile" />
            <Cell hide="mobile" />
          </Row>
        ) : null}
        <Row {...TOTAL_COLUMNS}>
          <Cell strong>{t("Total before tax")}</Cell>
          <Cell align="right" hide="mobile">
            <Amount cents={data.gross_cents} />
          </Cell>
          <Cell align="right">
            <Amount cents={data.projected_gross_cents} />
          </Cell>
          <Cell hide="mobile" />
          <Cell hide="mobile" />
        </Row>
      </List>
    </Sheet>
  )
}
