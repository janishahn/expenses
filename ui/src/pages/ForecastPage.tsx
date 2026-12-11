import { formatLocale, t } from "../i18n/messages"
import { categoryLabel } from "../app/categories"
import { useQuery } from "@tanstack/react-query"
import { FlaskIcon } from "@phosphor-icons/react/Flask"
import { InfoIcon } from "@phosphor-icons/react/Info"
import { WarningIcon } from "@phosphor-icons/react/Warning"
import { useSearchParams } from "react-router-dom"
import { apiFetch } from "../app/api"
import type { components } from "../app/api-schema"
import type { CategoriesResponse } from "../app/api-types"
import { RANGE_LABEL, formatAmount } from "../app/format"
import { useCategoryColors } from "../app/category-colors"
import { Amount, AmountRange } from "../components/ui/Amount"
import { IconButton, LinkButton } from "../components/ui/Button"
import { CategoryGlyph } from "../components/ui/CategoryGlyph"
import { ChartCard, ChartTable, ChartTooltip, type LegendEntry } from "../components/ui/ChartCard"
import { LineChart } from "../components/ui/Charts"
import { EmptyState, Status } from "../components/ui/EmptyState"
import { useIsDesktop } from "../components/ui/layout-state"
import { AmountCell, Cell, List, ListHead, Row, type Columns } from "../components/ui/LedgerRow"
import { ErrorBody, LoadingBody, Panel, ViewRow } from "../components/ui/Panel"
import { Peek, PeekHeadline, PeekLayout, PeekSection } from "../components/ui/Peek"
import { Popover } from "../components/ui/Popover"
import { Property, PropertyList } from "../components/ui/PropertyList"
import { SegmentedControl } from "../components/ui/SegmentedControl"
import { MetricStrip, type Metric } from "../components/ui/Sheet"
import { buildSearchParams } from "../lib/searchParams"

type ForecastMonth = components["schemas"]["ForecastMonthOut"]

type ForecastResponse = components["schemas"]["ForecastResponseOut"]

type Horizon = "3" | "6" | "12"
type Mode = "recurring" | "full"

const SHORT_MONTH = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short", timeZone: "UTC" })
const MONTH_YEAR = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short", year: "numeric", timeZone: "UTC" })
const MONTH_LONG = new Intl.DateTimeFormat(formatLocale("en-GB"), { month: "long", year: "numeric", timeZone: "UTC" })

const OUTLOOK_COLUMNS: Columns = {
  columns: "minmax(0, 1fr) 130px 130px 140px 180px",
  narrowColumns: "minmax(0, 1fr) 140px",
}
const OUTLOOK_COLUMNS_NO_RANGE: Columns = {
  columns: "minmax(0, 1fr) 130px 130px 140px",
  narrowColumns: "minmax(0, 1fr) 140px",
}
const ITEM_COLUMNS = "18px minmax(0, 1fr) auto"

function monthDate(month: string): Date {
  return new Date(`${month}-01T00:00:00Z`)
}

function monthAt(months: ForecastMonth[], count: number): string {
  return count === 0 ? t("This month") : MONTH_YEAR.format(monthDate(months[count - 1].month))
}

function forecastParams(searchParams: URLSearchParams): { horizon: Horizon; mode: Mode } {
  const horizonParam = searchParams.get("horizon")
  const horizon: Horizon = horizonParam === "3" || horizonParam === "12" ? horizonParam : "6"
  const mode: Mode = searchParams.get("mode")?.toLowerCase() === "recurring" ? "recurring" : "full"
  return { horizon, mode }
}

function ForecastViewRow({
  horizon,
  mode,
  onChange,
}: {
  horizon: Horizon
  mode: Mode
  onChange: (values: Record<string, string | null>) => void
}) {
  const isDesktop = useIsDesktop()
  return (
    <ViewRow>
      <SegmentedControl
        label={t("Forecast horizon")}
        value={horizon}
        options={[
          { value: "3", label: isDesktop ? t("3 months") : "3M" },
          { value: "6", label: isDesktop ? t("6 months") : "6M" },
          { value: "12", label: isDesktop ? t("12 months") : "12M" },
        ]}
        onChange={(next) => onChange({ horizon: next, peek: null })}
      />
      <SegmentedControl
        label={t("Forecast model")}
        value={mode}
        options={[
          { value: "recurring", label: t("Recurring only") },
          { value: "full", label: t("With estimates") },
        ]}
        onChange={(next) => onChange({ mode: next })}
      />
    </ViewRow>
  )
}

function balanceMetric(summary: ForecastResponse["summary"], last: ForecastMonth | undefined, horizon: Horizon): Metric {
  return {
    label: last ? t("Balance in {value}", { value: MONTH_YEAR.format(monthDate(last.month)) }) : t("Balance"),
    value: <Amount cents={summary.projected_balance_cents} decimals={false} />,
    detail:
      summary.projected_balance_p10_cents !== null && summary.projected_balance_p90_cents !== null ? (
        <>
          {RANGE_LABEL} <AmountRange low={summary.projected_balance_p10_cents} high={summary.projected_balance_p90_cents} />
        </>
      ) : (
        t("after {horizon} months", { horizon })
      ),
  }
}

function forecastModelNote(model: ForecastResponse["model"]): string {
  const count = model.history_months
  const history = (count === 1 ? t("{count} month", { count: count }) : t("{count} months", { count: count }))
  return model.method === "recurring_only"
    ? t("Recurring commitments only.")
    : model.method === "seasonal_average"
      ? t("Seasonal average based on {history} of data.", { history })
      : t("Recent average based on {history} of data.", { history })
}

function belowZeroMetric(data: ForecastResponse): Metric {
  const { months, summary } = data
  if (data.start_balance_cents < 0) return { label: t("Below zero"), value: t("Today") }
  if (summary.months_until_negative !== null) {
    return { label: t("Below zero"), value: monthAt(months, summary.months_until_negative), detail: t("likely") }
  }
  if (summary.risk_months_until_negative !== null) {
    const riskMonth = summary.risk_months_until_negative
    return {
      label: t("Below zero"),
      value: t("Not expected"),
      detail: riskMonth === 0
        ? t("possible this month within the {range}", { range: RANGE_LABEL })
        : t("possible in {month} within the {range}", { month: monthAt(months, riskMonth), range: RANGE_LABEL }),
    }
  }
  return { label: t("Below zero"), value: t("Not expected") }
}

function ForecastMonthPeek({
  row,
  mode,
  categoryColors,
  iconFor,
  onClose,
}: {
  row: ForecastMonth
  mode: Mode
  categoryColors: (categoryId: number | null | undefined) => number | null
  iconFor: Map<number, string | null>
  onClose: () => void
}) {
  return (
    <Peek parent={t("Forecast")} title={MONTH_LONG.format(monthDate(row.month))} onClose={onClose}>
      <PeekHeadline title={MONTH_LONG.format(monthDate(row.month))} figure={<Amount cents={row.end_balance_cents} />} />
      <PropertyList>
        {row.end_balance_p10_cents !== null && row.end_balance_p90_cents !== null ? (
          <Property label={RANGE_LABEL}>
            <AmountRange low={row.end_balance_p10_cents} high={row.end_balance_p90_cents} />
          </Property>
        ) : null}
        <Property label={t("Lowest")}>
          <Amount cents={row.minimum_balance_cents} tone={row.minimum_balance_cents < 0 ? "over" : undefined} />
        </Property>
        <Property label={t("Income")}>
          <Amount cents={row.projected_income_cents} kind="income" />
        </Property>
        <Property label={t("Expenses")}>
          <Amount cents={row.projected_expenses_cents} kind="expense" />
        </Property>
        <Property label={t("Net")}>
          <Amount cents={row.projected_net_cents} kind="signed" />
        </Property>
      </PropertyList>
      <PeekSection title={t("Recurring")}>
        {row.breakdown.recurring_rules.length ? (
          <List flat label={t("Recurring")}>
            {row.breakdown.recurring_rules.map((rule, index) => (
              <Row key={`${rule.rule_id}-${index}`} columns={ITEM_COLUMNS}>
                <CategoryGlyph
                  color={categoryColors(rule.category_id)}
                  icon={rule.category_id === null ? null : iconFor.get(rule.category_id)}
                  name={rule.category_name ?? rule.name}
                />
                <Cell>{rule.name}</Cell>
                <AmountCell>
                  <Amount cents={rule.amount_cents} kind={rule.type === "income" ? "income" : "expense"} />
                </AmountCell>
              </Row>
            ))}
          </List>
        ) : (
          <EmptyState inline>{t("None")}</EmptyState>
        )}
      </PeekSection>
      {mode === "full" ? (
        <PeekSection title={t("Estimated")}>
          {row.breakdown.variable_estimates.length || row.breakdown.variable_income_estimates.length ? (
            <List flat label={t("Estimated")}>
              {row.breakdown.variable_income_estimates.map((entry) => (
                <Row key={`income-${entry.category_id}`} columns={ITEM_COLUMNS}>
                  <CategoryGlyph color={categoryColors(entry.category_id)} icon={entry.icon} name={entry.name} />
                  <Cell>{categoryLabel(entry.name)}</Cell>
                  <AmountCell>
                    <Amount cents={entry.amount_cents} kind="income" />
                  </AmountCell>
                </Row>
              ))}
              {row.breakdown.variable_estimates.map((entry) => (
                <Row key={`expense-${entry.category_id}`} columns={ITEM_COLUMNS}>
                  <CategoryGlyph color={categoryColors(entry.category_id)} icon={entry.icon} name={entry.name} />
                  <Cell>{categoryLabel(entry.name)}</Cell>
                  <AmountCell>
                    <Amount cents={entry.amount_cents} kind="expense" />
                  </AmountCell>
                </Row>
              ))}
            </List>
          ) : (
            <EmptyState inline>{t("None")}</EmptyState>
          )}
        </PeekSection>
      ) : null}
      <PeekSection title={t("One-time")}>
        {row.breakdown.one_time_events.length ? (
          <List flat label={t("One-time")}>
            {row.breakdown.one_time_events.map((event, index) => (
              <Row key={`${event.name}-${index}`} columns={ITEM_COLUMNS}>
                <span />
                <Cell>{event.name}</Cell>
                <AmountCell>
                  <Amount cents={event.amount_cents} kind={event.type === "income" ? "income" : "expense"} />
                </AmountCell>
              </Row>
            ))}
          </List>
        ) : (
          <EmptyState inline>{t("None")}</EmptyState>
        )}
      </PeekSection>
    </Peek>
  )
}

function ForecastPage() {
  const categoryColors = useCategoryColors()
  const isDesktop = useIsDesktop()
  const [searchParams, setSearchParams] = useSearchParams()
  const { horizon, mode } = forecastParams(searchParams)
  const peekMonth = searchParams.get("peek")

  const forecast = useQuery({
    queryKey: ["forecast", Number(horizon), mode],
    queryFn: () => apiFetch<ForecastResponse>(`/api/forecast?horizon=${horizon}&mode=${mode}`),
  })
  const recurringReference = useQuery({
    queryKey: ["forecast", Number(horizon), "recurring-reference"],
    queryFn: () => apiFetch<ForecastResponse>(`/api/forecast?horizon=${horizon}&mode=recurring`),
    enabled: mode === "full",
  })
  const categories = useQuery({
    queryKey: ["categories", "options"],
    queryFn: () => apiFetch<CategoriesResponse>("/api/categories/options"),
  })

  const update = (values: Record<string, string | null>) => setSearchParams(buildSearchParams(searchParams, values))
  const actions = (
    <LinkButton variant="ghost" icon={FlaskIcon} to={`/scenarios?horizon=${horizon}&mode=${mode}`}>{t("What If")}</LinkButton>
  )
  const viewRow = <ForecastViewRow horizon={horizon} mode={mode} onChange={update} />
  if (forecast.isLoading) {
    return (
      <Panel title={t("Forecast")} actions={actions} viewRow={viewRow}>
        <LoadingBody label={t("Loading forecast…")} />
      </Panel>
    )
  }
  if (forecast.error || !forecast.data) {
    return (
      <Panel title={t("Forecast")} actions={actions} viewRow={viewRow}>
        <ErrorBody message={t("Unable to load forecast.")} />
      </Panel>
    )
  }
  const data = forecast.data

  const closePeek = () => setSearchParams(buildSearchParams(searchParams, { peek: null }), { replace: true })
  const iconFor = new Map((categories.data?.categories ?? []).map((category) => [category.id, category.icon]))

  const months = data.months
  const last = months[months.length - 1]
  const summary = data.summary
  const interval =
    mode === "full" &&
    data.model.prediction_interval_available &&
    months.every((row) => row.end_balance_p10_cents !== null && row.end_balance_p90_cents !== null)
  const reference = mode === "full" ? recurringReference.data : undefined
  const outlookColumns = interval ? OUTLOOK_COLUMNS : OUTLOOK_COLUMNS_NO_RANGE

  const labels = [
    t("Today"),
    ...months.map((row, index) =>
      (isDesktop && (index === 0 || row.month.endsWith("-01")) ? MONTH_YEAR : SHORT_MONTH).format(monthDate(row.month))
    ),
  ]
  const expected = [data.start_balance_cents, ...months.map((row) => row.end_balance_cents)]
  const recurringOnly = reference ? [data.start_balance_cents, ...reference.months.map((row) => row.end_balance_cents)] : null
  const low = [data.start_balance_cents, ...months.map((row) => row.end_balance_p10_cents)]
  const high = [data.start_balance_cents, ...months.map((row) => row.end_balance_p90_cents)]

  const modelNote = forecastModelNote(data.model)
  const belowZero = belowZeroMetric(data)

  const metrics: Metric[] = [
    balanceMetric(summary, last, horizon),
    {
      label: t("Average monthly net"),
      value: (
        <Amount
          cents={summary.average_monthly_net_cents}
          kind="signed"
          decimals={false}
          tone={summary.average_monthly_net_cents >= 0 ? "income" : undefined}
        />
      ),
    },
    belowZero,
  ]

  const legend: LegendEntry[] = [
    { key: "expected", label: mode === "full" ? t("Likely") : t("Recurring only"), color: "var(--ink)", mark: "line" },
    ...(recurringOnly ? [{ key: "recurring", label: t("Recurring only"), color: "var(--ink-3)", mark: "line" as const }] : []),
    ...(interval ? [{ key: "range", label: RANGE_LABEL, color: "var(--band)", mark: "area" as const }] : []),
  ]

  const peekRow = months.find((row) => row.month === peekMonth)
  const peek = peekRow ? (
    <ForecastMonthPeek row={peekRow} mode={mode} categoryColors={categoryColors} iconFor={iconFor} onClose={closePeek} />
  ) : null

  return (
    <Panel
      title={t("Forecast")}
      layout="fill"
      peekOpen={peek !== null}
      actions={actions}
      viewRow={viewRow}
    >
      <PeekLayout
        scroll
        peek={peek}
        main={
          <>
            <MetricStrip metrics={metrics} />
            <ChartCard
              title={t("Balance")}
              controls={
                <Popover note align="end" label={t("Forecast model")} trigger={<IconButton icon={InfoIcon} label={t("Forecast model")} />}>
                  {modelNote}
                </Popover>
              }
              lead={
                data.current_month_net_cents
                  ? {
                      note: (
                        <>{t("Includes")} <Amount cents={data.current_month_net_cents} kind="signed" /> {t("still expected this month")}</>
                      ),
                    }
                  : undefined
              }
              legend={legend}
              table={
                <ChartTable
                  label={t("Projected balance by month")}
                  columns={[t("Month"), mode === "full" ? t("Likely") : t("Balance"), ...(interval ? [RANGE_LABEL] : []), ...(recurringOnly ? [t("Recurring only")] : [])]}
                  rows={labels.map((_, index) => ({
                    key: String(index),
                    cells: [
                      index === 0 ? t("Today") : MONTH_YEAR.format(monthDate(months[index - 1].month)),
                      <Amount cents={expected[index]} />,
                      ...(interval
                        ? [
                            index === 0 ? (
                              "–"
                            ) : (
                              <>
                                <Amount cents={low[index] as number} /> {t("to")} <Amount cents={high[index] as number} />
                              </>
                            ),
                          ]
                        : []),
                      ...(recurringOnly ? [<Amount cents={recurringOnly[index]} />] : []),
                    ],
                  }))}
                />
              }
            >
              {(focus) => (
                <LineChart
                  labels={labels}
                  height={220}
                  yAxis
                  formatY={(cents) => formatAmount(cents, "balance", false)}
                  xEvery={isDesktop || labels.length <= 7 ? 1 : 2}
                  mark={0}
                  idle={0}
                  focus={focus}
                  series={[
                    ...(recurringOnly ? [{ key: "recurring", values: recurringOnly, color: "var(--ink-3)", width: 1.25 }] : []),
                    { key: "expected", values: expected },
                  ]}
                  bands={interval ? [{ key: "range", lo: low, hi: high }] : []}
                  tooltip={(index) =>
                    index === 0 ? (
                      <ChartTooltip title={t("Today")} rows={[{ key: "balance", label: t("Balance"), value: <Amount cents={expected[0]} /> }]} />
                    ) : (
                      <ChartTooltip
                        title={MONTH_YEAR.format(monthDate(months[index - 1].month))}
                        rows={[
                          {
                            key: "expected",
                            label: mode === "full" ? t("Likely") : t("Balance"),
                            value: <Amount cents={expected[index]} />,
                            color: "var(--ink)",
                            mark: "line",
                          },
                          ...(interval
                            ? [
                                {
                                  key: "range",
                                  label: RANGE_LABEL,
                                  value: <AmountRange low={low[index] as number} high={high[index] as number} />,
                                  color: "var(--band)",
                                  mark: "area" as const,
                                },
                              ]
                            : []),
                          ...(recurringOnly
                            ? [
                                {
                                  key: "recurring",
                                  label: t("Recurring only"),
                                  value: <Amount cents={recurringOnly[index]} />,
                                  color: "var(--ink-3)",
                                  mark: "line" as const,
                                },
                              ]
                            : []),
                        ]}
                      />
                    )
                  }
                />
              )}
            </ChartCard>
            <List scroll={false} label={t("Monthly outlook")}>
              <ListHead {...outlookColumns}>
                <span>{t("Month")}</span>
                <Cell align="right" hide="narrow">{t("Income")}</Cell>
                <Cell align="right" hide="narrow">
                  Expenses
                </Cell>
                <Cell align="right">{t("End balance")}</Cell>
                {interval ? (
                  <Cell align="right" hide="narrow">
                    {RANGE_LABEL}
                  </Cell>
                ) : null}
              </ListHead>
              {months.map((row) => (
                <Row
                  key={row.month}
                  {...outlookColumns}
                  label={MONTH_LONG.format(monthDate(row.month))}
                  selected={row.month === peekMonth}
                  onOpen={() => update({ peek: row.month })}
                >
                  <Cell strong>
                    {MONTH_YEAR.format(monthDate(row.month))}
                    {row.crosses_negative ? (
                      <>
                        {" "}
                        <Status icon={WarningIcon} tone="bad">{t("Dips below zero")}</Status>
                      </>
                    ) : null}
                  </Cell>
                  <Cell align="right" hide="narrow">
                    <Amount cents={row.projected_income_cents} kind="income" decimals={false} />
                  </Cell>
                  <Cell align="right" hide="narrow">
                    <Amount cents={row.projected_expenses_cents} kind="expense" decimals={false} />
                  </Cell>
                  <Cell align="right" strong>
                    <Amount cents={row.end_balance_cents} decimals={false} tone={row.end_balance_cents < 0 ? "over" : undefined} />
                  </Cell>
                  {interval ? (
                    <Cell align="right" tone="muted" hide="narrow">
                      {row.end_balance_p10_cents !== null && row.end_balance_p90_cents !== null ? (
                        <AmountRange low={row.end_balance_p10_cents} high={row.end_balance_p90_cents} />
                      ) : null}
                    </Cell>
                  ) : null}
                </Row>
              ))}
            </List>
          </>
        }
      />
    </Panel>
  )
}

export default ForecastPage
