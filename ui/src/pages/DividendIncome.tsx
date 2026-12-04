import { useQuery } from "@tanstack/react-query"
import { useNavigate } from "react-router-dom"
import { apiFetch } from "../app/api"
import type { PortfolioDividendIncome } from "../app/api-types"
import { formatDateRange, formatPercent } from "../app/format"
import { PORTFOLIO_KEY, holdingPath, instrumentName } from "../app/portfolio"
import { Amount } from "../components/ui/Amount"
import { InstrumentGlyph } from "../components/ui/CategoryGlyph"
import { AmountCell, Cell, List, ListHead, Row, type Columns } from "../components/ui/LedgerRow"
import { Sheet } from "../components/ui/Sheet"

const COLUMNS: Columns = {
  columns: "18px minmax(0, 1fr) 140px 110px 170px",
  mobileColumns: "18px minmax(0, 1fr) auto",
}
const TOTAL_COLUMNS: Columns = { columns: "minmax(0, 1fr) 140px 110px 170px", mobileColumns: "minmax(0, 1fr) auto" }

const DAY = 86_400_000

// The last 12 months' dividends before tax, and the next 12 months at the same rate per share for
// the shares held now: an estimate from the broker's bookings, not a forecast of payouts.
export function DividendIncome() {
  const navigate = useNavigate()
  const income = useQuery({
    queryKey: [...PORTFOLIO_KEY, "dividend-income"],
    queryFn: () => apiFetch<PortfolioDividendIncome>("/api/portfolio/dividend-income"),
  })
  const data = income.data
  if (!data || (!data.gross_cents && !data.holdings.length)) return null
  // The window starts the day after `start`.
  const sold = data.gross_cents - data.holdings.reduce((sum, holding) => sum + holding.received_gross_cents, 0)
  const from = new Date(Date.parse(`${data.start}T00:00:00Z`) + DAY).toISOString().slice(0, 10)
  return (
    <Sheet title="Dividend income" meta={formatDateRange(from, data.end)} body="flush">
      <ListHead {...COLUMNS}>
        <span />
        <span>Security</span>
        <Cell align="right" hide="mobile">
          Last 12 months
        </Cell>
        <Cell align="right" hide="mobile">
          Yield on cost
        </Cell>
        <Cell align="right">Next 12 months, estimate</Cell>
      </ListHead>
      <List flat label="Dividend income">
        {data.holdings.map((holding) => (
          <Row
            key={holding.instrument.id}
            {...COLUMNS}
            label={instrumentName(holding.instrument)}
            onOpen={() => navigate(holdingPath(holding.instrument.id))}
          >
            <InstrumentGlyph instrument={holding.instrument} />
            <Cell strong>{instrumentName(holding.instrument)}</Cell>
            <Cell align="right" hide="mobile">
              <Amount cents={holding.received_gross_cents} />
            </Cell>
            <Cell align="right" tone="muted" hide="mobile">
              {holding.yield_on_cost != null ? formatPercent(holding.yield_on_cost * 100, { tenths: true }) : "–"}
            </Cell>
            <AmountCell>
              <Amount cents={holding.projected_gross_cents} />
            </AmountCell>
          </Row>
        ))}
        {sold ? (
          <Row {...TOTAL_COLUMNS}>
            <Cell tone="muted">Securities no longer held</Cell>
            <Cell align="right" hide="mobile">
              <Amount cents={sold} />
            </Cell>
            <Cell hide="mobile" />
            <Cell align="right" tone="muted">
              –
            </Cell>
          </Row>
        ) : null}
        <Row {...TOTAL_COLUMNS}>
          <Cell strong>Total before tax</Cell>
          <Cell align="right" hide="mobile">
            <Amount cents={data.gross_cents} />
          </Cell>
          <Cell hide="mobile" />
          <AmountCell>
            <Amount cents={data.projected_gross_cents} />
          </AmountCell>
        </Row>
      </List>
    </Sheet>
  )
}
