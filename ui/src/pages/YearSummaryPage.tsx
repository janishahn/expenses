import { useQuery } from "@tanstack/react-query"
import { DotsThreeIcon } from "@phosphor-icons/react/DotsThree"
import { DownloadSimpleIcon } from "@phosphor-icons/react/DownloadSimple"
import { EyeIcon } from "@phosphor-icons/react/Eye"
import { EyeSlashIcon } from "@phosphor-icons/react/EyeSlash"
import { useNavigate, useSearchParams } from "react-router-dom"
import { apiFetch } from "../app/api"
import type { PortfolioReturns, PortfolioYearSummary } from "../app/api-types"
import { formatCount, formatDateRange } from "../app/format"
import { setPrivacy, usePrivacy } from "../app/privacy"
import { TERMS, term } from "../app/terms"
import { INSTRUMENT_KIND_LABEL, PORTFOLIO_KEY, holdingPath, instrumentName, localIsoDate, unknownCostText } from "../app/portfolio"
import { Amount, Gain, PercentChange } from "../components/ui/Amount"
import { IconButton } from "../components/ui/Button"
import { InstrumentGlyph } from "../components/ui/CategoryGlyph"
import { CardRow } from "../components/ui/Charts"
import { EmptyState } from "../components/ui/EmptyState"
import { useIsDesktop } from "../components/ui/layout-state"
import { AmountCell, Cell, List, ListHead, Row, type Columns } from "../components/ui/LedgerRow"
import { Menu, MenuItem } from "../components/ui/Menu"
import { ErrorBody, LoadingBody, Panel, ViewRow } from "../components/ui/Panel"
import { WeekStepper } from "../components/ui/PeriodControl"
import { Property, PropertyList } from "../components/ui/PropertyList"
import { MetricStrip, Sheet, SummaryCard, type Metric } from "../components/ui/Sheet"
import { buildSearchParams } from "../lib/searchParams"
import { VorabpauschaleSheet } from "./VorabpauschaleSheet"

const KIND_COLUMNS: Columns = {
  columns: "minmax(0, 1fr) 64px 140px 140px 140px",
  mobileColumns: "minmax(0, 1fr) auto auto",
}
const CLOSED_COLUMNS: Columns = {
  columns: "18px minmax(0, 1fr) 200px 120px 120px 120px 120px",
  narrowColumns: "18px minmax(0, 1fr) 120px 120px 120px",
  mobileColumns: "18px minmax(0, 1fr) auto",
}

const plural = (count: number, word: string) => `${formatCount(count)} ${word}${count === 1 ? "" : "s"}`

function ByKind({ summary }: { summary: PortfolioYearSummary }) {
  return (
    <Sheet title="By kind" body="flush">
      {summary.kinds.length ? (
        <>
          <ListHead {...KIND_COLUMNS}>
            <span>Kind</span>
            <Cell align="right" hide="mobile">
              Sales
            </Cell>
            <Cell align="right">Realized gain</Cell>
            <Cell align="right" hide="mobile">
              Dividends, gross
            </Cell>
            <Cell align="right">Dividends</Cell>
          </ListHead>
          <List flat label="By kind">
            {summary.kinds.map((totals) => (
              <Row key={totals.kind ?? "unknown"} {...KIND_COLUMNS}>
                <Cell strong>{totals.kind ? INSTRUMENT_KIND_LABEL[totals.kind] : "Unknown kind"}</Cell>
                <Cell align="right" tone="muted" hide="mobile">
                  {formatCount(totals.sales)}
                </Cell>
                <Cell align="right">
                  {/* Only sales of shares never booked: no known cost to total. */}
                  {totals.sales && totals.unknown_cost_sales === totals.sales ? "–" : <Gain cents={totals.realized_gain_cents} />}
                </Cell>
                <Cell align="right" hide="mobile">
                  <Amount cents={totals.dividends_gross_cents} tone="muted" />
                </Cell>
                <AmountCell>
                  <Amount cents={totals.dividends_net_cents} kind={totals.dividends_net_cents ? "income" : "balance"} />
                </AmountCell>
              </Row>
            ))}
          </List>
        </>
      ) : (
        <EmptyState inline>No sales or dividends in {summary.year}</EmptyState>
      )}
    </Sheet>
  )
}

// The lines add up to the total; a refund is negative, as in the bookings. A Vorabpauschale booked in
// January is the one for the year before.
function Taxes({ summary }: { summary: PortfolioYearSummary }) {
  const { taxes } = summary
  const lines: Array<[string, number]> = [
    ["On sales", taxes.on_sales_cents],
    ["On dividends", taxes.on_dividends_cents],
    ["On purchases", taxes.on_purchases_cents],
    [`Vorabpauschale for ${summary.year - 1}`, taxes.vorabpauschale_cents],
    ["Other tax", taxes.other_cents],
    ["Refunds", taxes.refunds_cents],
  ]
  return (
    <Sheet title="Taxes">
      <PropertyList wide keepRows>
        {lines
          .filter(([label, cents]) => cents || label === "On sales" || label === "On dividends")
          .map(([label, cents]) => (
            <Property key={label} label={label}>
              <Amount cents={cents} kind={cents < 0 ? "signed" : "balance"} />
            </Property>
          ))}
        <Property label="Total" strong>
          <Amount cents={taxes.total_cents} kind={taxes.total_cents < 0 ? "signed" : "balance"} />
        </Property>
      </PropertyList>
    </Sheet>
  )
}

// What the real depots were worth at the year's first counted day and at its end (31 Dec, or today),
// and the money paid in between; the strip's Gain is the rest.
function YearValue({ value }: { value: NonNullable<PortfolioYearSummary["value"]> }) {
  return (
    <Sheet title="Value" meta={formatDateRange(value.start_on, value.end_on)}>
      <PropertyList wide keepRows>
        <Property label="Opening value">
          <Amount cents={value.start_value_cents} />
        </Property>
        <Property label="Net invested" definition={TERMS["Net invested"]}>
          <Amount cents={value.net_invested_cents} kind="signed" />
        </Property>
        <Property label="Closing value">
          <Amount cents={value.end_value_cents} />
        </Property>
      </PropertyList>
    </Sheet>
  )
}

// Fees on trades are already in the realized gains, in the cost or the proceeds. The funds' running
// costs follow the total as an estimate from their TER: the fund prices already contain them.
function Fees({ summary }: { summary: PortfolioYearSummary }) {
  const { fees } = summary
  const lines: Array<[string, number]> = [
    ["On purchases", fees.on_purchases_cents],
    ["On sales", fees.on_sales_cents],
    ["On dividends", fees.on_dividends_cents],
    ["Depot fees", fees.standalone_cents],
  ]
  return (
    <Sheet title="Fees">
      <PropertyList wide keepRows>
        {lines
          .filter(([label, cents]) => cents || label === "On purchases" || label === "On sales")
          .map(([label, cents]) => (
            <Property key={label} label={label}>
              <Amount cents={cents} />
            </Property>
          ))}
        <Property label="Total" strong>
          <Amount cents={fees.total_cents} />
        </Property>
        {summary.fund_costs_cents !== null ? (
          <Property label="Fund costs, estimate" definition={TERMS.TER}>
            <Amount cents={summary.fund_costs_cents} tone="muted" />
          </Property>
        ) : null}
      </PropertyList>
    </Sheet>
  )
}

function ClosedPositions({ summary }: { summary: PortfolioYearSummary }) {
  const navigate = useNavigate()
  return (
    <Sheet title="Closed positions" meta={summary.closed.length ? "Whole time held" : undefined} body="flush">
      {summary.closed.length ? (
        <>
          <ListHead {...CLOSED_COLUMNS}>
            <span />
            <span>Security</span>
            <Cell hide="narrow">Held</Cell>
            <Cell align="right" hide="mobile">
              Realized gain
            </Cell>
            <Cell align="right" hide="narrow">
              Dividends
            </Cell>
            <Cell align="right" hide="mobile">
              Tax on sales
            </Cell>
            <Cell align="right">Result</Cell>
          </ListHead>
          <List flat label="Closed positions">
            {summary.closed.map((position) => (
              <Row
                key={`${position.instrument.id}-${position.closed_on}`}
                {...CLOSED_COLUMNS}
                label={instrumentName(position.instrument)}
                onOpen={() => navigate(holdingPath(position.instrument.id))}
              >
                <InstrumentGlyph instrument={position.instrument} />
                <Cell strong>{instrumentName(position.instrument)}</Cell>
                <Cell tone="muted" hide="narrow">
                  {formatDateRange(position.opened_on, position.closed_on)}
                </Cell>
                <Cell align="right" hide="mobile">
                  {position.realized_gain_cents === null ? "–" : <Gain cents={position.realized_gain_cents} />}
                </Cell>
                <Cell align="right" hide="narrow">
                  <Amount cents={position.dividends_net_cents} tone="muted" />
                </Cell>
                <Cell align="right" hide="mobile">
                  <Amount cents={position.taxes_cents} kind={position.taxes_cents < 0 ? "signed" : "balance"} tone="muted" />
                </Cell>
                <AmountCell>
                  {position.result_cents === null ? "–" : <Gain cents={position.result_cents} />}
                </AmountCell>
              </Row>
            ))}
          </List>
        </>
      ) : (
        <EmptyState inline>No positions closed in {summary.year}</EmptyState>
      )}
    </Sheet>
  )
}

function YearSummaryPage() {
  const isDesktop = useIsDesktop()
  const hidden = usePrivacy()
  const [searchParams, setSearchParams] = useSearchParams()
  const thisYear = Number(localIsoDate().slice(0, 4))
  const requested = Number(searchParams.get("year")) || thisYear
  // The year's gain from the same per-year returns as the Portfolio page's Returns card.
  const returns = useQuery({
    queryKey: [...PORTFOLIO_KEY, "returns", null],
    queryFn: () => apiFetch<PortfolioReturns>("/api/portfolio/returns"),
  })
  const summary = useQuery({
    queryKey: [...PORTFOLIO_KEY, "year-summary", requested],
    queryFn: () => apiFetch<PortfolioYearSummary>(`/api/portfolio/year-summary?year=${requested}`),
    // Another year's figures never stand in while these load.
    placeholderData: undefined,
  })
  const years = summary.data?.years ?? []
  const firstYear = Math.min(thisYear, ...years)
  const lastYear = Math.max(thisYear, ...years)
  const year = requested
  const exportCsv = (table: "bookings" | "closed") => window.location.assign(`/api/portfolio/year-summary.csv?year=${year}&table=${table}`)

  const actions = (
    <>
      <IconButton icon={hidden ? EyeIcon : EyeSlashIcon} label={hidden ? "Show amounts" : "Hide amounts"} aria-pressed={hidden} onClick={() => setPrivacy(!hidden)} />
      <Menu label="More actions" trigger={<IconButton icon={DotsThreeIcon} label="More actions" />}>
        <MenuItem icon={DownloadSimpleIcon} onSelect={() => exportCsv("bookings")}>
          Export bookings CSV
        </MenuItem>
        <MenuItem icon={DownloadSimpleIcon} onSelect={() => exportCsv("closed")}>
          Export closed positions CSV
        </MenuItem>
      </Menu>
    </>
  )
  const viewRow = (
    <ViewRow>
      <WeekStepper
        unit="year"
        label={String(year)}
        previousDisabled={year <= firstYear}
        nextDisabled={year >= lastYear}
        onStep={(direction) => setSearchParams(buildSearchParams(searchParams, { year: String(year + direction) }), { replace: true })}
      />
    </ViewRow>
  )
  if (summary.isLoading) {
    return (
      <Panel title="Year summary" actions={actions} viewRow={viewRow}>
        <LoadingBody label="Loading the year…" />
      </Panel>
    )
  }
  if (!summary.data) {
    return (
      <Panel title="Year summary" actions={actions} viewRow={viewRow}>
        <ErrorBody message="Unable to load the year summary." />
      </Panel>
    )
  }
  const data = summary.data
  const sales = data.kinds.reduce((sum, totals) => sum + totals.sales, 0)
  const period = returns.data?.years.find((entry) => entry.year === data.year)
  // The value section's gain, so its figures add up on screen; the same series as the returns.
  const gainCents = data.value?.gain_cents ?? period?.gain_cents
  const gain: Metric = {
    ...term("Gain"),
    value: gainCents !== undefined ? <Gain cents={gainCents} /> : "–",
    // A year without a row has no gain to show; a failed request says so.
    detail:
      period?.ttwror != null ? (
        <>
          <PercentChange percent={period.ttwror * 100} /> return{data.year === thisYear ? " so far" : ""}
        </>
      ) : returns.data || returns.isLoading ? undefined : (
        "Unavailable"
      ),
  }
  const realized: Metric = {
    ...term("Realized gain"),
    value: sales && data.unknown_cost_sales === sales ? "–" : <Gain cents={data.realized_gain_cents} />,
    detail: data.unknown_cost_sales ? unknownCostText(data.unknown_cost_sales) : plural(sales, "sale"),
  }
  const dividends: Metric = {
    label: "Dividends",
    value: <Amount cents={data.dividends_net_cents} />,
    detail: data.dividends_tax_cents ? (
      <>
        Tax <Amount cents={data.dividends_tax_cents} />
      </>
    ) : undefined,
  }
  const taxes: Metric = { label: "Taxes", value: <Amount cents={data.taxes.total_cents} kind={data.taxes.total_cents < 0 ? "signed" : "balance"} /> }

  return (
    <Panel title="Year summary" actions={actions} viewRow={viewRow}>
      {isDesktop ? <MetricStrip metrics={[gain, realized, dividends, taxes]} /> : <SummaryCard lead={gain} metrics={[realized, dividends, taxes]} details />}
      {data.value ? <YearValue value={data.value} /> : null}
      <ByKind summary={data} />
      <ClosedPositions summary={data} />
      <CardRow>
        <Taxes summary={data} />
        <Fees summary={data} />
      </CardRow>
      <VorabpauschaleSheet year={data.year} />
    </Panel>
  )
}

export default YearSummaryPage
