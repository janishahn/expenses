import { useMemo, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { ArrowRightIcon } from "@phosphor-icons/react/ArrowRight"
import { FunnelIcon } from "@phosphor-icons/react/Funnel"
import { PackageIcon } from "@phosphor-icons/react/Package"
import { useNavigate, useSearchParams } from "react-router-dom"
import { apiFetch } from "../app/api"
import type { components } from "../app/api-schema"
import { formatAmount, formatPercent } from "../app/format"
import { dayLabel } from "../app/transactions"
import { useCategoryColors } from "../app/category-colors"
import { TagFilterOptions, type TagMode } from "../components/TagFilterOptions"
import { Amount } from "../components/ui/Amount"
import { IconButton } from "../components/ui/Button"
import { CategoryGlyph } from "../components/ui/CategoryGlyph"
import { ChartCard, ChartTable, ChartTooltip, TableLink, type LegendEntry } from "../components/ui/ChartCard"
import { CardRow, ChartLoading, ChartWithAside, ColumnChart, LineChart, WeekdayBars } from "../components/ui/Charts"
import { BudgetGrid, DayCalendar, MonthGrid, type BudgetGridRow, type CalendarLevel, type MonthGridRow } from "../components/ui/Grids"
import { useIsDesktop } from "../components/ui/layout-state"
import { ErrorBody, LoadingBody, Panel, ViewRow } from "../components/ui/Panel"
import { PeriodControl } from "../components/ui/PeriodControl"
import { periodFromSearch, writePeriodToSearch, type PeriodSelection } from "../components/ui/period"
import { Pill } from "../components/ui/Pill"
import { Popover } from "../components/ui/Popover"
import { SegmentedControl } from "../components/ui/SegmentedControl"
import { MetricStrip, type Metric } from "../components/ui/Sheet"
import { TagChip } from "../components/ui/TagChip"
import { categoryColor } from "../components/ui/tokens"
import { buildSearchParams } from "../lib/searchParams"
import { canonicalizeTagScope, parseTagIds, serializeTagIds } from "../lib/tagFilters"

type InsightsResponse = components["schemas"]["InsightsResponseOut"]

type GridKind = "expense" | "income" | "tag"

type MonthGridResponse = {
  months: string[]
  current_month: string
  rows: Array<{ id: number | null; name: string; icon: string | null; values_cents: number[] }>
}

type RecurringSplitResponse = {
  months: string[]
  rows: Array<{ month: string; recurring_cents: number; other_cents: number }>
}

type DayCalendarResponse = {
  start: string
  end: string
  days: Array<{ date: string; amount_cents: number }>
  weekday_avg_cents: number[]
  weekend_share: number
}

type BudgetHistoryResponse = {
  months: string[]
  current_month: string
  rows: Array<{
    category_id: number | null
    name: string
    icon: string | null
    cells: Array<{ month: string; budget_cents: number | null; spent_cents: number }>
  }>
}

const DEFAULT_PERIOD: PeriodSelection = { slug: "all" }
const SHORT_MONTH = new Intl.DateTimeFormat("en-US", { month: "short", timeZone: "UTC" })
const MONTH_YEAR = new Intl.DateTimeFormat("en-US", { month: "short", year: "numeric", timeZone: "UTC" })
const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
const DAY_LEVELS = ["None", "Under 25 €", "25–60 €", "60–120 €", "120 € or more"]
const DAY_MS = 24 * 60 * 60 * 1000
// While the data loads, the charts keep their size: the split legend's entries, and a year of empty days.
const SPLIT_LOADING_LEGEND: LegendEntry[] = [
  { key: "recurring", label: "Recurring", color: "var(--rec)" },
  { key: "other", label: "Other", color: "var(--ink-2)" },
]
const LOADING_DAYS: null[] = Array.from({ length: 53 * 7 }, () => null)
const LOADING_WEEKDAYS = [0, 0, 0, 0, 0, 0, 0]

function monthDate(month: string): Date {
  return new Date(`${month}-01T00:00:00Z`)
}

// The ledger scoped to a chart slice, with Insights as the way back.
function ledgerUrl(range: { start: string; end: string }, scope?: { key: "category" | "tags"; id: number }): string {
  const params = new URLSearchParams({ period: "custom", start: range.start, end: range.end })
  if (scope) params.set(scope.key, String(scope.id))
  params.set("from", "insights")
  return `/transactions?${params.toString()}`
}

function monthBounds(month: string): { start: string; end: string } {
  const start = monthDate(month)
  const end = new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth() + 1, 0))
  return { start: `${month}-01`, end: end.toISOString().slice(0, 10) }
}

// Grid column heads: the year only where it changes, so the first and current October differ.
function monthLabels(months: string[]): string[] {
  return months.map((month, index) => {
    const date = monthDate(month)
    return index === 0 || date.getUTCMonth() === 0 ? MONTH_YEAR.format(date) : SHORT_MONTH.format(date)
  })
}

// Chart axes have less room: month names for a year or so, month and year for longer spans.
function axisLabels(months: string[]): string[] {
  const format = months.length > 13 ? MONTH_YEAR : SHORT_MONTH
  return months.map((month) => format.format(monthDate(month)))
}

function dayLevel(cents: number): CalendarLevel {
  return cents <= 0 ? 0 : cents < 2500 ? 1 : cents < 6000 ? 2 : cents < 12000 ? 3 : 4
}

function sum(values: number[]): number {
  return values.reduce((total, value) => total + value, 0)
}

// oxlint-disable-next-line complexity
function InsightsPage() {
  const categoryColors = useCategoryColors()
  const navigate = useNavigate()
  const isDesktop = useIsDesktop()
  const [searchParams, setSearchParams] = useSearchParams()
  const [gridKind, setGridKind] = useState<GridKind>("expense")
  const [emptyTagMode, setEmptyTagMode] = useState<TagMode>("include")
  const [now] = useState(() => new Date())

  const period = periodFromSearch(searchParams, DEFAULT_PERIOD)
  const includedTagIds = parseTagIds(searchParams, ["tag", "tags"])
  const excludedTagIds = parseTagIds(searchParams, ["exclude_tags"])
  const tagMode: TagMode = excludedTagIds.length ? "exclude" : includedTagIds.length ? "include" : emptyTagMode
  const tagIds = tagMode === "exclude" ? excludedTagIds : includedTagIds
  // Spread durables counts each durable's cost per day of its life instead of on its purchase date.
  const spread = searchParams.get("spread_durables") === "true"
  const spreadParam = spread ? "spread_durables=true" : ""
  const queryString = useMemo(() => {
    const params = canonicalizeTagScope(searchParams)
    if (!params.get("period")) params.set("period", "all")
    params.delete("type")
    return params.toString()
  }, [searchParams])

  const insights = useQuery({
    queryKey: ["insights", queryString],
    queryFn: () => apiFetch<InsightsResponse>(`/api/insights?${queryString}`),
  })
  const split = useQuery({
    queryKey: ["insights", "recurring-split", spread],
    queryFn: () => apiFetch<RecurringSplitResponse>(`/api/insights/recurring-split?${spreadParam}`),
  })
  const grid = useQuery({
    queryKey: ["insights", "month-grid", gridKind, spread],
    queryFn: () => apiFetch<MonthGridResponse>(`/api/insights/month-grid?kind=${gridKind}&${spreadParam}`),
  })
  const calendar = useQuery({
    queryKey: ["insights", "day-calendar", spread],
    queryFn: () => apiFetch<DayCalendarResponse>(`/api/insights/day-calendar?${spreadParam}`),
  })
  const budgets = useQuery({
    queryKey: ["insights", "budget-history"],
    queryFn: () => apiFetch<BudgetHistoryResponse>("/api/insights/budget-history"),
  })

  const setPeriod = (next: PeriodSelection) => setSearchParams(writePeriodToSearch(searchParams, next))
  const periodControl = <PeriodControl value={period} onChange={setPeriod} loading={insights.isPlaceholderData} />
  // The period control stays, so a period that fails to load can be left.
  if (insights.isLoading) {
    return (
      <Panel title="Insights" viewRow={<ViewRow>{periodControl}</ViewRow>}>
        <LoadingBody label="Loading insights…" />
      </Panel>
    )
  }
  if (insights.error || !insights.data) {
    return (
      <Panel title="Insights" viewRow={<ViewRow>{periodControl}</ViewRow>}>
        <ErrorBody message="Unable to load insights." />
      </Panel>
    )
  }
  const data = insights.data
  const setTagFilter = (mode: TagMode, ids: number[]) => {
    setEmptyTagMode(mode)
    setSearchParams(
      buildSearchParams(searchParams, {
        tag: null,
        tags: mode === "include" ? serializeTagIds(ids) : null,
        exclude_tags: mode === "exclude" ? serializeTagIds(ids) : null,
      })
    )
  }
  // Chart marks open the ledger scoped to their slice, with Insights as the way back.
  const openLedger = (range: { start: string; end: string }, scope?: { key: "category" | "tags"; id: number }) => {
    navigate(ledgerUrl(range, scope))
  }
  const amountTick = (cents: number) => formatAmount(cents, "balance", false)

  // Strip and the income and expenses chart follow the period and Filter.
  const series = data.series
  const income = data.income_cents
  const spent = data.expense_cents
  const saved = income - spent
  const recurring = data.recurring_cents
  const seriesMonths = series.map((point) => `${point.year}-${String(point.month).padStart(2, "0")}`)
  // Across more than a year, the axis names the first month and then each January by its year.
  const longSeries = seriesMonths.length > 13
  const seriesLabels = longSeries
    ? seriesMonths.map((month, index) => (index > 0 && month.endsWith("-01") ? month.slice(0, 4) : MONTH_YEAR.format(monthDate(month))))
    : axisLabels(seriesMonths)
  const thisMonth = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`
  const seriesPartial = seriesMonths[seriesMonths.length - 1] === thisMonth ? seriesMonths.length - 1 : undefined
  const flowIncome = series.map((point) => point.income_cents)
  const flowExpenses = series.map((point) => point.expense_cents)

  const metrics: Metric[] = [
    { label: "Income", value: <Amount cents={income} /> },
    {
      label: "Spent",
      value: <Amount cents={spent} />,
      // The average covers full months only; the month in progress would lower it.
      detail:
        data.average_monthly_expense_cents != null ? (
          <>
            <Amount cents={data.average_monthly_expense_cents} /> per month over {data.full_month_count}{" "}
            {data.full_month_count === 1 ? "full month" : "full months"}
          </>
        ) : undefined,
    },
    {
      label: "Saved",
      value: <Amount cents={saved} tone={saved > 0 ? "income" : undefined} />,
      detail: income > 0 ? `${formatPercent(100 * saved / income)} of income` : undefined,
    },
    {
      label: "Recurring",
      value: spent ? formatPercent(100 * recurring / spent) : "–",
      detail: "of spending",
    },
  ]

  const flowLegend: LegendEntry[] = [
    { key: "income", label: "Income", color: "var(--income)", mark: "line" },
    { key: "expenses", label: "Expenses", color: "var(--ink)", mark: "line" },
    { key: "saved", label: "Saved", color: "var(--saved)", mark: "area" },
  ]
  if (series.some((point, index) => index !== seriesPartial && point.expense_cents > point.income_cents)) {
    flowLegend.push({ key: "overspent", label: "Overspent", color: "var(--overspent)", mark: "area" })
  }
  if (seriesPartial !== undefined) flowLegend.push({ key: "partial", label: "In progress", color: "var(--ink-2)", mark: "dash" })
  const flowEmpty = series.every((point) => !point.income_cents && !point.expense_cents)
  const flowEvery = isDesktop ? 1 : 3
  const flowTicks = longSeries ? seriesMonths.flatMap((month, index) => (index === 0 || month.endsWith("-01") ? [index] : [])) : undefined

  // Rolling windows: the last 12 full months and the month in progress.
  // Months before the records start take no slot.
  const splitStart = Math.max(0, (split.data?.rows ?? []).findIndex((row) => row.recurring_cents + row.other_cents > 0))
  const splitRows = (split.data?.rows ?? []).slice(splitStart)
  const splitLabels = axisLabels(splitRows.map((row) => row.month))
  const splitShort = splitRows.map((row) => SHORT_MONTH.format(monthDate(row.month)).slice(0, 1))
  const splitPartial = splitRows.at(-1)?.month === thisMonth ? splitRows.length - 1 : undefined
  const splitLegend: LegendEntry[] = [
    ...(splitRows.some((row) => row.recurring_cents) ? [{ key: "recurring", label: "Recurring", color: "var(--rec)" }] : []),
    ...(splitRows.some((row) => row.other_cents) ? [{ key: "other", label: "Other", color: "var(--ink-2)" }] : []),
    ...(splitPartial !== undefined ? [{ key: "partial", label: "In progress", color: "var(--ink-2)", mark: "partial" as const }] : []),
  ]

  const gridMonths = grid.data?.months ?? []
  const gridLabels = monthLabels(gridMonths)
  const gridShort = gridMonths.map((month) => SHORT_MONTH.format(monthDate(month)).slice(0, 1))
  const lastFull = gridMonths.length > 1 ? gridMonths[gridMonths.length - 2] : null
  const gridRows: MonthGridRow[] = (grid.data?.rows ?? []).map((row) => {
    const full = row.values_cents.slice(0, -1)
    const average = sum(full) / (full.length || 1)
    const regular = full.filter((value) => value > 0).length >= 6
    return {
      key: String(row.id),
      label:
        gridKind === "tag" ? (
          <TagChip>{row.name}</TagChip>
        ) : (
          <>
            <CategoryGlyph color={categoryColors(row.id)} icon={row.icon} name={row.name} inline />
            {row.name}
          </>
        ),
      values: row.values_cents,
      color: gridKind === "tag" ? "var(--ink-2)" : categoryColor(categoryColors(row.id)),
      total: <Amount cents={sum(row.values_cents)} decimals={false} />,
      change: regular && average ? formatPercent((100 * (full[full.length - 1] - average)) / average, { signed: true }) : "–",
      selectable: row.id != null,
    }
  })
  const gridChangeLabel = lastFull ? `${SHORT_MONTH.format(monthDate(lastFull))} vs avg` : undefined
  const gridNames = new Map((grid.data?.rows ?? []).map((row) => [String(row.id), row]))

  const days = (() => {
    if (!calendar.data) return null
    const start = new Date(`${calendar.data.start}T00:00:00Z`)
    const end = new Date(`${calendar.data.end}T00:00:00Z`)
    const offset = (start.getUTCDay() + 6) % 7
    const first = new Date(start.getTime() - offset * DAY_MS)
    const count = Math.ceil((offset + Math.round((end.getTime() - start.getTime()) / DAY_MS) + 1) / 7) * 7
    const amounts = new Map(calendar.data.days.map((day) => [day.date, day.amount_cents]))
    const dates = Array.from({ length: count }, (_, index) => new Date(first.getTime() + index * DAY_MS))
    const months: Array<{ week: number; label: string }> = []
    dates.forEach((date, index) => {
      if (date.getUTCDate() === 1 && date >= start) months.push({ week: Math.floor(index / 7), label: SHORT_MONTH.format(date) })
    })
    return {
      dates,
      months,
      amounts: dates.map((date) => amounts.get(date.toISOString().slice(0, 10)) ?? 0),
      levels: dates.map((date) =>
        date < start || date > end ? null : dayLevel(amounts.get(date.toISOString().slice(0, 10)) ?? 0)
      ),
    }
  })()

  const budgetMonths = budgets.data?.months ?? []
  const budgetSources = new Map((budgets.data?.rows ?? []).map((row) => [String(row.category_id), row]))
  const budgetRows: BudgetGridRow[] = (budgets.data?.rows ?? []).map((row) => {
      const full = row.cells.slice(0, -1).filter((cell) => cell.budget_cents !== null)
      const within = full.filter((cell) => cell.spent_cents <= (cell.budget_cents as number)).length
      return {
        key: String(row.category_id),
        label: (
          <>
            {row.category_id === null ? null : <CategoryGlyph color={categoryColors(row.category_id)} icon={row.icon} name={row.name} inline />}
            {row.name}
          </>
        ),
        cells: row.cells.map((cell) => ({
          state: cell.budget_cents === null ? "none" : cell.spent_cents > cell.budget_cents ? "over" : "within",
          current: cell.month === budgets.data?.current_month,
        })),
        total: `${within} of ${full.length}`,
      }
    })

  return (
    <Panel
      title="Insights"
      viewRow={
        <ViewRow
          end={
            <Popover
              form
              label="Filter"
              align="end"
              trigger={
                <Pill
                  icon={FunnelIcon}
                  set={tagIds.length > 0}
                  count={tagIds.length}
                  aria-label={tagIds.length ? `Filter, ${tagIds.length} tag${tagIds.length === 1 ? "" : "s"}` : "Filter"}
                >
                  Filter
                </Pill>
              }
            >
              <TagFilterOptions tags={data.tags} mode={tagMode} ids={tagIds} onChange={setTagFilter} />
            </Popover>
          }
        >
          {periodControl}
          <Pill
            icon={PackageIcon}
            set={spread}
            aria-pressed={spread}
            onClick={() => setSearchParams(buildSearchParams(searchParams, { spread_durables: spread ? null : "true" }))}
          >
            Spread durables
          </Pill>
        </ViewRow>
      }
    >
      <MetricStrip metrics={metrics} />
      <CardRow>
        <ChartCard
          title="Income and expenses"
          meta={income > 0 ? `${formatPercent(100 * Math.abs(saved) / income)} ${saved < 0 ? "overspent" : "saved"}` : undefined}
          legend={flowLegend}
          // A single month draws no line; the strip holds its figures.
          empty={flowEmpty ? "No transactions in this period" : series.length < 2 ? "Choose a longer period to compare months" : undefined}
          table={
            <ChartTable
              label="Income and expenses by month"
              columns={["Month", "Income", "Expenses", "Saved"]}
              rows={series.map((point, index) => ({
                key: seriesMonths[index],
                cells: [
                  <TableLink to={ledgerUrl(monthBounds(seriesMonths[index]))}>{MONTH_YEAR.format(monthDate(seriesMonths[index]))}</TableLink>,
                  <Amount cents={point.income_cents} />,
                  <Amount cents={point.expense_cents} />,
                  <Amount cents={point.income_cents - point.expense_cents} />,
                ],
              }))}
            />
          }
        >
          {(focus) => (
            <LineChart
              labels={seriesLabels}
              height={150}
              yAxis
              zero
              formatY={amountTick}
              xEvery={flowEvery}
              ticks={flowTicks}
              partial={seriesPartial}
              focus={focus}
              series={[
                { key: "income", values: flowIncome, color: "var(--income)" },
                { key: "expenses", values: flowExpenses },
              ]}
              bands={[
                { key: "saved", lo: flowExpenses, hi: flowIncome, fill: "var(--saved)", clip: "above" },
                { key: "overspent", lo: flowExpenses, hi: flowIncome, fill: "var(--overspent)", clip: "below" },
              ]}
              onSelect={(index) => openLedger(monthBounds(seriesMonths[index]))}
              tooltip={(index) => {
                const point = series[index]
                const pointSaved = point.income_cents - point.expense_cents
                const share = point.income_cents > 0 ? ` (${formatPercent(100 * Math.abs(pointSaved) / point.income_cents)})` : ""
                return (
                  <ChartTooltip
                    title={`${MONTH_YEAR.format(monthDate(seriesMonths[index]))}${index === seriesPartial ? " so far" : ""}`}
                    rows={[
                      { key: "income", label: "Income", value: <Amount cents={point.income_cents} />, color: "var(--income)", mark: "line" },
                      { key: "expenses", label: "Expenses", value: <Amount cents={point.expense_cents} />, color: "var(--ink)", mark: "line" },
                      {
                        key: "saved",
                        label: `${pointSaved < 0 ? "Overspent" : "Saved"}${share}`,
                        value: <Amount cents={Math.abs(pointSaved)} />,
                      },
                    ]}
                  />
                )
              }}
            />
          )}
        </ChartCard>
        <ChartCard
          title="Recurring and other spending"
          meta="last 12 months"
          legend={split.data ? splitLegend : SPLIT_LOADING_LEGEND}
          empty={split.isError ? "Recurring spending is unavailable" : undefined}
          table={
            <ChartTable
              label="Recurring and other spending by month"
              columns={["Month", "Recurring", "Other"]}
              rows={splitRows.map((row) => ({
                key: row.month,
                cells: [
                  <TableLink to={ledgerUrl(monthBounds(row.month))}>{MONTH_YEAR.format(monthDate(row.month))}</TableLink>,
                  <Amount cents={row.recurring_cents} />,
                  <Amount cents={row.other_cents} />,
                ],
              }))}
            />
          }
        >
          {(focus) =>
            split.data ? (
              <ColumnChart
                labels={splitLabels}
                shortLabels={splitShort}
                formatY={amountTick}
                focus={focus}
                partial={splitPartial}
                series={[
                  { key: "other", values: splitRows.map((row) => row.other_cents), color: "var(--ink-2)" },
                  { key: "recurring", values: splitRows.map((row) => row.recurring_cents), color: "var(--rec)" },
                ]}
                onSelect={(index) => openLedger(monthBounds(splitRows[index].month))}
                tooltip={(index) => {
                  const row = splitRows[index]
                  return (
                    <ChartTooltip
                      title={`${MONTH_YEAR.format(monthDate(row.month))}${index === splitPartial ? " so far" : ""}`}
                      rows={[
                        { key: "recurring", label: "Recurring", value: <Amount cents={row.recurring_cents} />, color: "var(--rec)" },
                        { key: "other", label: "Other", value: <Amount cents={row.other_cents} />, color: "var(--ink-2)" },
                      ]}
                    />
                  )
                }}
              />
            ) : (
              <ChartLoading height={150} axis="columns" />
            )
          }
        </ChartCard>
      </CardRow>
      <ChartCard
        title="By month"
        meta="last 12 months"
        controlsBelow
        controls={
          <SegmentedControl
            label="Rows"
            value={gridKind}
            options={[
              { value: "expense", label: "Expenses" },
              { value: "income", label: "Income" },
              { value: "tag", label: "Tags" },
            ]}
            onChange={setGridKind}
          />
        }
        empty={
          grid.isError
            ? "The month grid is unavailable."
            : !grid.data
              ? "Loading…"
              : gridRows.length
                ? undefined
                : gridKind === "tag"
                  ? "No tagged spending in these months."
                  : "Nothing in these months."
        }
        table={
          <ChartTable
            label="Amounts by month"
            columns={[
              gridKind === "tag" ? "Tag" : "Category",
              ...gridMonths.map((month) => MONTH_YEAR.format(monthDate(month))),
              "Total",
              ...(gridChangeLabel ? [gridChangeLabel] : []),
            ]}
            rows={(grid.data?.rows ?? []).map((row, rowIndex) => ({
              key: String(row.id),
              cells: [
                row.name,
                ...row.values_cents.map((value, index) =>
                  row.id === null ? (
                    <Amount key={index} cents={value} decimals={false} />
                  ) : (
                    <TableLink
                      key={index}
                      to={ledgerUrl(monthBounds(gridMonths[index]), { key: gridKind === "tag" ? "tags" : "category", id: row.id })}
                    >
                      <Amount cents={value} decimals={false} />
                    </TableLink>
                  )
                ),
                <Amount cents={sum(row.values_cents)} decimals={false} />,
                ...(gridChangeLabel ? [gridRows[rowIndex].change] : []),
              ],
            }))}
          />
        }
      >
        {() => (
          <MonthGrid
            months={gridLabels}
            shortMonths={gridShort}
            rows={gridRows}
            totalLabel="Total"
            changeLabel={gridChangeLabel}
            tooltip={(row, index) => {
              const source = gridNames.get(row.key)
              const current = index === gridMonths.length - 1
              return (
                <ChartTooltip
                  title={source?.name}
                  period={`${MONTH_YEAR.format(monthDate(gridMonths[index]))}${current ? " so far" : ""}`}
                  rows={[
                    { key: "amount", label: gridKind === "income" ? "Received" : "Spent", value: <Amount cents={row.values[index]} /> },
                    // Mobile drops the change column, so the tooltip carries it.
                    ...(gridChangeLabel ? [{ key: "change", label: gridChangeLabel, value: row.change }] : []),
                  ]}
                />
              )
            }}
            onSelect={(row, index) => {
              const source = gridNames.get(row.key)
              if (source?.id == null) return
              openLedger(monthBounds(gridMonths[index]), { key: gridKind === "tag" ? "tags" : "category", id: source.id })
            }}
          />
        )}
      </ChartCard>
      <ChartCard
        title="Daily spending"
        meta="last 12 months"
        lead={{ note: "Without recurring" }}
        empty={calendar.isError ? "Daily spending is unavailable" : undefined}
        table={
          calendar.data && days ? (
            <>
              <ChartTable
                label="Average spending by weekday"
                columns={["Weekday", "Average"]}
                rows={calendar.data.weekday_avg_cents.map((value, index) => ({
                  key: WEEKDAYS[index],
                  cells: [WEEKDAYS[index], <Amount cents={value} />],
                }))}
              />
              <ChartTable
                label="Spending by day"
                columns={["Day", "Spent"]}
                rows={calendar.data.days.map((day) => ({
                  key: day.date,
                  cells: [
                    <TableLink to={ledgerUrl({ start: day.date, end: day.date })}>
                      {dayLabel(day.date)}
                    </TableLink>,
                    <Amount cents={day.amount_cents} />,
                  ],
                }))}
              />
            </>
          ) : null
        }
      >
        {() =>
          calendar.data && days ? (
            <ChartWithAside
              chart={
                <DayCalendar
                  days={days.levels}
                  months={days.months}
                  scale={DAY_LEVELS}
                  tooltip={(index) => (
                    <ChartTooltip
                      title={dayLabel(days.dates[index].toISOString().slice(0, 10))}
                      rows={[
                        {
                          key: "spent",
                          label: "Spent",
                          value: days.amounts[index] ? <Amount cents={days.amounts[index]} /> : "Nothing",
                        },
                      ]}
                    />
                  )}
                  onSelect={(index) => {
                    const day = days.dates[index].toISOString().slice(0, 10)
                    openLedger({ start: day, end: day })
                  }}
                />
              }
              aside={
                <WeekdayBars
                  values={calendar.data.weekday_avg_cents}
                  labels={["M", "T", "W", "T", "F", "S", "S"]}
                  marked={[5, 6]}
                  heading="Average by weekday"
                  summary={
                    <>
                      Weekends <b>{formatPercent(calendar.data.weekend_share * 100)}</b>
                    </>
                  }
                  tooltip={(index) => (
                    <ChartTooltip
                      title={WEEKDAYS[index]}
                      rows={[{ key: "average", label: "Average", value: <Amount cents={calendar.data.weekday_avg_cents[index]} /> }]}
                    />
                  )}
                />
              }
            />
          ) : (
            <ChartLoading>
              <ChartWithAside
                chart={<DayCalendar days={LOADING_DAYS} scale={DAY_LEVELS} />}
                aside={
                  <WeekdayBars
                    values={LOADING_WEEKDAYS}
                    labels={["M", "T", "W", "T", "F", "S", "S"]}
                    marked={[5, 6]}
                    heading="Average by weekday"
                    summary={null}
                    tooltip={() => null}
                  />
                }
              />
            </ChartLoading>
          )
        }
      </ChartCard>
      <ChartCard
        title="Budget history"
        meta="last 12 months"
        controls={<IconButton icon={ArrowRightIcon} label="Open budgets" onClick={() => navigate("/budgets")} />}
        empty={
          budgets.isError ? "Budget history is unavailable." : !budgets.data ? "Loading…" : budgetRows.length ? undefined : "No budgets yet."
        }
        table={
          <ChartTable
            label="Budget history by month"
            columns={["Budget", ...budgetMonths.map((month) => MONTH_YEAR.format(monthDate(month))), "Past months within"]}
            rows={budgetRows.map((row) => ({
              key: row.key,
              cells: [
                budgetSources.get(row.key)?.name,
                ...(budgetSources.get(row.key)?.cells ?? []).map((cell) =>
                  cell.budget_cents === null ? (
                    "–"
                  ) : (
                    <TableLink to={`/budgets?month=${cell.month}`}>
                      <Amount cents={cell.spent_cents} decimals={false} /> of <Amount cents={cell.budget_cents} decimals={false} />
                    </TableLink>
                  )
                ),
                row.total,
              ],
            }))}
          />
        }
      >
        {() => (
          <BudgetGrid
            months={monthLabels(budgetMonths)}
            shortMonths={budgetMonths.map((month) => SHORT_MONTH.format(monthDate(month)).slice(0, 1))}
            rows={budgetRows}
            totalLabel="Within"
            tooltip={(row, index) => {
              const source = budgetSources.get(row.key)
              const cell = source?.cells[index]
              const current = budgetMonths[index] === budgets.data?.current_month
              const period = `${MONTH_YEAR.format(monthDate(budgetMonths[index]))}${current ? " so far" : ""}`
              return (
                <ChartTooltip
                  title={source?.name}
                  period={period}
                  actionLabel="Budgets"
                  rows={
                    cell?.budget_cents == null
                      ? [{ key: "none", label: "No budget", value: "" }]
                      : [
                          {
                            key: "spent",
                            // A zero budget has no share to show, only whether it was kept.
                            label: cell.budget_cents
                              ? `${formatPercent(100 * cell.spent_cents / cell.budget_cents)} used`
                              : cell.spent_cents > 0
                                ? "Over budget"
                                : "Within budget",
                            value: (
                              <>
                                <Amount cents={cell.spent_cents} decimals={false} /> of <Amount cents={cell.budget_cents} decimals={false} />
                              </>
                            ),
                          },
                        ]
                  }
                />
              )
            }}
            onSelect={(_, index) => navigate(`/budgets?month=${budgetMonths[index]}`)}
          />
        )}
      </ChartCard>
    </Panel>
  )
}

export default InsightsPage
