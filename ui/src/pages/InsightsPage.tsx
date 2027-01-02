import { formatLocale, t } from "../i18n/messages"
import { categoryLabel } from "../app/categories"
import { useMemo, useState } from "react"
import { useQuery, type UseQueryResult } from "@tanstack/react-query"
import { ArrowRightIcon } from "@phosphor-icons/react/ArrowRight"
import { FunnelIcon } from "@phosphor-icons/react/Funnel"
import { PackageIcon } from "@phosphor-icons/react/Package"
import { useNavigate, useSearchParams } from "react-router-dom"
import { apiFetch } from "../app/api"
import type { components } from "../app/api-schema"
import { formatAmountTick, formatPercent } from "../app/format"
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
import { SwitchField } from "../components/ui/Switch"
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
const SHORT_MONTH = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short", timeZone: "UTC" })
function savingsShare(saved: number, income: number): string {
  const share = formatPercent(100 * Math.abs(saved) / income)
  return saved < 0 ? t("{share} overspent", { share }) : t("{share} saved", { share })
}

const MONTH_YEAR = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short", year: "numeric", timeZone: "UTC" })
const WEEKDAYS = [t("Monday"), t("Tuesday"), t("Wednesday"), t("Thursday"), t("Friday"), t("Saturday"), t("Sunday")]
const DAY_LEVELS = [t("None"), t("Under 25 €"), "25–60 €", "60–120 €", t("120 € or more")]
const DAY_MS = 24 * 60 * 60 * 1000
const SPLIT_LOADING_LEGEND: LegendEntry[] = [
  { key: "recurring", label: t("Recurring"), color: "var(--rec)" },
  { key: "other", label: t("Other"), color: "var(--ink-2)" },
]
const LOADING_DAYS: null[] = Array.from({ length: 53 * 7 }, () => null)
const LOADING_WEEKDAYS = [0, 0, 0, 0, 0, 0, 0]

function monthDate(month: string): Date {
  return new Date(`${month}-01T00:00:00Z`)
}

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

function monthLabels(months: string[]): string[] {
  return months.map((month, index) => {
    const date = monthDate(month)
    return index === 0 || date.getUTCMonth() === 0 ? MONTH_YEAR.format(date) : SHORT_MONTH.format(date)
  })
}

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

type OpenLedger = (range: { start: string; end: string }, scope?: { key: "category" | "tags"; id: number }) => void

function insightsMetrics(data: InsightsResponse): Metric[] {
  const income = data.income_cents
  const spent = data.expense_cents
  const saved = income - spent
  const recurring = data.recurring_cents
  return [
    { label: t("Income"), value: <Amount cents={income} /> },
    {
      label: t("Spent"),
      value: <Amount cents={spent} />,
      detail:
        data.average_monthly_expense_cents != null ? (
          <>
            <Amount cents={data.average_monthly_expense_cents} /> {t("per month over")} {data.full_month_count}{" "}
            {data.full_month_count === 1 ? t("full month") : t("full months")}
          </>
        ) : undefined,
    },
    {
      label: t("Saved"),
      value: <Amount cents={saved} tone={saved > 0 ? "income" : undefined} />,
      detail: income > 0 ? t("{percent} of income", { percent: formatPercent(100 * saved / income) }) : undefined,
    },
    {
      label: t("Recurring"),
      value: spent ? formatPercent(100 * recurring / spent) : "–",
      detail: t("of spending"),
    },
  ]
}

function FlowCard({ data, thisMonth, onOpen }: { data: InsightsResponse; thisMonth: string; onOpen: OpenLedger }) {
  const isDesktop = useIsDesktop()
  const series = data.series
  const income = data.income_cents
  const spent = data.expense_cents
  const saved = income - spent
  const seriesMonths = series.map((point) => `${point.year}-${String(point.month).padStart(2, "0")}`)
  const longSeries = seriesMonths.length > 13
  const seriesLabels = longSeries
    ? seriesMonths.map((month, index) => (index > 0 && month.endsWith("-01") ? month.slice(0, 4) : MONTH_YEAR.format(monthDate(month))))
    : axisLabels(seriesMonths)
  const seriesPartial = seriesMonths[seriesMonths.length - 1] === thisMonth ? seriesMonths.length - 1 : undefined
  const flowIncome = series.map((point) => point.income_cents)
  const flowExpenses = series.map((point) => point.expense_cents)

  const flowLegend: LegendEntry[] = [
    { key: "income", label: t("Income"), color: "var(--income)", mark: "line" },
    { key: "expenses", label: t("Expenses"), color: "var(--ink)", mark: "line" },
    { key: "saved", label: t("Saved"), color: "var(--saved)", mark: "area" },
  ]
  if (series.some((point, index) => index !== seriesPartial && point.expense_cents > point.income_cents)) {
    flowLegend.push({ key: "overspent", label: t("Overspent"), color: "var(--overspent)", mark: "area" })
  }
  if (seriesPartial !== undefined) flowLegend.push({ key: "partial", label: t("In progress"), color: "var(--ink-2)", mark: "dash" })
  const flowEmpty = series.every((point) => !point.income_cents && !point.expense_cents)
  const flowEvery = isDesktop ? 1 : 3
  const flowTicks = longSeries ? seriesMonths.flatMap((month, index) => (index === 0 || month.endsWith("-01") ? [index] : [])) : undefined

  return (
    <ChartCard
      title={t("Income and expenses")}
      meta={income > 0 ? savingsShare(saved, income) : undefined}
      legend={flowLegend}
      empty={flowEmpty ? t("No transactions in this period") : series.length < 2 ? t("Choose a longer period to compare months") : undefined}
      table={() => (
        <ChartTable
          label={t("Income and expenses by month")}
          columns={[t("Month"), t("Income"), t("Expenses"), t("Saved")]}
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
      )}
    >
      {(focus) => (
        <LineChart
          labels={seriesLabels}
          height={150}
          zero
          formatY={formatAmountTick}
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
          onSelect={(index) => onOpen(monthBounds(seriesMonths[index]))}
          tooltip={(index) => {
            const point = series[index]
            const pointSaved = point.income_cents - point.expense_cents
            const share = point.income_cents > 0 ? ` (${formatPercent(100 * Math.abs(pointSaved) / point.income_cents)})` : ""
            return (
              <ChartTooltip
                title={index === seriesPartial ? t("{period} so far", { period: MONTH_YEAR.format(monthDate(seriesMonths[index])) }) : MONTH_YEAR.format(monthDate(seriesMonths[index]))}
                rows={[
                  { key: "income", label: t("Income"), value: <Amount cents={point.income_cents} />, color: "var(--income)", mark: "line" },
                  { key: "expenses", label: t("Expenses"), value: <Amount cents={point.expense_cents} />, color: "var(--ink)", mark: "line" },
                  {
                    key: "saved",
                    label: `${pointSaved < 0 ? t("Overspent") : t("Saved")}${share}`,
                    value: <Amount cents={Math.abs(pointSaved)} />,
                  },
                ]}
              />
            )
          }}
        />
      )}
    </ChartCard>
  )
}

function SplitCard({ split, thisMonth, onOpen }: { split: UseQueryResult<RecurringSplitResponse>; thisMonth: string; onOpen: OpenLedger }) {
  const splitStart = Math.max(0, (split.data?.rows ?? []).findIndex((row) => row.recurring_cents + row.other_cents > 0))
  const splitRows = (split.data?.rows ?? []).slice(splitStart)
  const splitLabels = axisLabels(splitRows.map((row) => row.month))
  const splitShort = splitRows.map((row) => SHORT_MONTH.format(monthDate(row.month)).slice(0, 1))
  const splitPartial = splitRows.at(-1)?.month === thisMonth ? splitRows.length - 1 : undefined
  const splitLegend: LegendEntry[] = [
    ...(splitRows.some((row) => row.recurring_cents) ? [{ key: "recurring", label: t("Recurring"), color: "var(--rec)" }] : []),
    ...(splitRows.some((row) => row.other_cents) ? [{ key: "other", label: t("Other"), color: "var(--ink-2)" }] : []),
    ...(splitPartial !== undefined ? [{ key: "partial", label: t("In progress"), color: "var(--ink-2)", mark: "partial" as const }] : []),
  ]

  return (
    <ChartCard
      title={t("Recurring and other spending")}
      meta={t("last 12 months")}
      legend={split.data ? splitLegend : SPLIT_LOADING_LEGEND}
      empty={split.isError ? t("Recurring spending is unavailable") : undefined}
      loading={split.data ? undefined : <ChartLoading height={150} axis="columns" />}
      table={() => (
        <ChartTable
          label={t("Recurring and other spending by month")}
          columns={[t("Month"), t("Recurring"), t("Other")]}
          rows={splitRows.map((row) => ({
            key: row.month,
            cells: [
              <TableLink to={ledgerUrl(monthBounds(row.month))}>{MONTH_YEAR.format(monthDate(row.month))}</TableLink>,
              <Amount cents={row.recurring_cents} />,
              <Amount cents={row.other_cents} />,
            ],
          }))}
        />
      )}
    >
      {(focus) => (
        <ColumnChart
          labels={splitLabels}
          shortLabels={splitShort}
          formatY={formatAmountTick}
          focus={focus}
          partial={splitPartial}
          series={[
            { key: "other", values: splitRows.map((row) => row.other_cents), color: "var(--ink-2)" },
            { key: "recurring", values: splitRows.map((row) => row.recurring_cents), color: "var(--rec)" },
          ]}
          onSelect={(index) => onOpen(monthBounds(splitRows[index].month))}
          tooltip={(index) => {
            const row = splitRows[index]
            return (
              <ChartTooltip
                title={index === splitPartial ? t("{period} so far", { period: MONTH_YEAR.format(monthDate(row.month)) }) : MONTH_YEAR.format(monthDate(row.month))}
                rows={[
                  { key: "recurring", label: t("Recurring"), value: <Amount cents={row.recurring_cents} />, color: "var(--rec)" },
                  { key: "other", label: t("Other"), value: <Amount cents={row.other_cents} />, color: "var(--ink-2)" },
                ]}
              />
            )
          }}
        />
      )}
    </ChartCard>
  )
}

function MonthGridCard({
  grid,
  gridKind,
  categoryColors,
  onKindChange,
  onOpen,
}: {
  grid: UseQueryResult<MonthGridResponse>
  gridKind: GridKind
  categoryColors: (categoryId: number | null | undefined) => number | null
  onKindChange: (kind: GridKind) => void
  onOpen: OpenLedger
}) {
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
            {categoryLabel(row.name)}
          </>
        ),
      values: row.values_cents,
      color: gridKind === "tag" ? "var(--ink-2)" : categoryColor(categoryColors(row.id)),
      total: <Amount cents={sum(row.values_cents)} decimals={false} />,
      change: regular && average ? formatPercent((100 * (full[full.length - 1] - average)) / average, { signed: true }) : "–",
      selectable: row.id != null,
    }
  })
  const gridChangeLabel = lastFull ? t("{value} vs avg", { value: SHORT_MONTH.format(monthDate(lastFull)) }) : undefined
  const gridNames = new Map((grid.data?.rows ?? []).map((row) => [String(row.id), row]))

  return (
    <ChartCard
      title={t("By month")}
      meta={t("last 12 months")}
      controlsBelow
      controls={
        <SegmentedControl
          label={t("Rows")}
          value={gridKind}
          options={[
            { value: "expense", label: t("Expenses") },
            { value: "income", label: t("Income") },
            { value: "tag", label: t("Tags") },
          ]}
          onChange={onKindChange}
        />
      }
      empty={
        grid.isError
          ? t("The month grid is unavailable.")
          : !grid.data
            ? t("Loading…")
            : gridRows.length
              ? undefined
              : gridKind === "tag"
                ? t("No tagged spending in these months.")
                : t("Nothing in these months.")
      }
      table={() => (
        <ChartTable
          label={t("Amounts by month")}
          columns={[
            gridKind === "tag" ? t("Tag") : t("Category"),
            ...gridMonths.map((month) => MONTH_YEAR.format(monthDate(month))),
            t("Total"),
            ...(gridChangeLabel ? [gridChangeLabel] : []),
          ]}
          rows={(grid.data?.rows ?? []).map((row, rowIndex) => ({
            key: String(row.id),
            cells: [
              gridKind === "tag" ? row.name : categoryLabel(row.name),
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
      )}
    >
      {() => (
        <MonthGrid
          months={gridLabels}
          shortMonths={gridShort}
          rows={gridRows}
          totalLabel={t("Total")}
          changeLabel={gridChangeLabel}
          tooltip={(row, index) => {
            const source = gridNames.get(row.key)
            const current = index === gridMonths.length - 1
            return (
              <ChartTooltip
                title={gridKind === "tag" ? source?.name : categoryLabel(source?.name)}
                period={current ? t("{period} so far", { period: MONTH_YEAR.format(monthDate(gridMonths[index])) }) : MONTH_YEAR.format(monthDate(gridMonths[index]))}
                rows={[
                  { key: "amount", label: gridKind === "income" ? t("Received") : t("Spent"), value: <Amount cents={row.values[index]} /> },
                  ...(gridChangeLabel ? [{ key: "change", label: gridChangeLabel, value: row.change }] : []),
                ]}
              />
            )
          }}
          onSelect={(row, index) => {
            const source = gridNames.get(row.key)
            if (source?.id == null) return
            onOpen(monthBounds(gridMonths[index]), { key: gridKind === "tag" ? "tags" : "category", id: source.id })
          }}
        />
      )}
    </ChartCard>
  )
}

function DailySpendingCard({ calendar, onOpen }: { calendar: UseQueryResult<DayCalendarResponse>; onOpen: OpenLedger }) {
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

  return (
    <ChartCard
      title={t("Daily spending")}
      meta={t("last 12 months")}
      lead={{ note: t("Without recurring") }}
      empty={calendar.isError ? t("Daily spending is unavailable") : undefined}
      loading={
        calendar.data ? undefined : (
          <ChartLoading>
            <ChartWithAside
              chart={<DayCalendar days={LOADING_DAYS} scale={DAY_LEVELS} />}
              aside={
                <WeekdayBars
                  values={LOADING_WEEKDAYS}
                  labels={["M", "T", "W", "T", "F", "S", "S"]}
                  marked={[5, 6]}
                  heading={t("Average by weekday")}
                  summary={null}
                  tooltip={() => null}
                />
              }
            />
          </ChartLoading>
        )
      }
      table={() => (
        calendar.data && days ? (
          <>
            <ChartTable
              label={t("Average spending by weekday")}
              columns={[t("Weekday"), t("Average")]}
              rows={calendar.data.weekday_avg_cents.map((value, index) => ({
                key: WEEKDAYS[index],
                cells: [WEEKDAYS[index], <Amount cents={value} />],
              }))}
            />
            <ChartTable
              label={t("Spending by day")}
              columns={[t("Day"), t("Spent")]}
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
      )}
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
                        label: t("Spent"),
                        value: days.amounts[index] ? <Amount cents={days.amounts[index]} /> : t("Nothing"),
                      },
                    ]}
                  />
                )}
                onSelect={(index) => {
                  const day = days.dates[index].toISOString().slice(0, 10)
                  onOpen({ start: day, end: day })
                }}
              />
            }
            aside={
              <WeekdayBars
                values={calendar.data.weekday_avg_cents}
                labels={["M", "T", "W", "T", "F", "S", "S"]}
                marked={[5, 6]}
                heading={t("Average by weekday")}
                summary={
                  <>{t("Weekends")} <b>{formatPercent(calendar.data.weekend_share * 100)}</b>
                  </>
                }
                tooltip={(index) => (
                  <ChartTooltip
                    title={WEEKDAYS[index]}
                    rows={[{ key: "average", label: t("Average"), value: <Amount cents={calendar.data.weekday_avg_cents[index]} /> }]}
                  />
                )}
              />
            }
          />
        ) : null
      }
    </ChartCard>
  )
}

function BudgetHistoryCard({
  budgets,
  categoryColors,
}: {
  budgets: UseQueryResult<BudgetHistoryResponse>
  categoryColors: (categoryId: number | null | undefined) => number | null
}) {
  const navigate = useNavigate()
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
            {categoryLabel(row.name)}
          </>
        ),
        cells: row.cells.map((cell) => ({
          state: cell.budget_cents === null ? "none" : cell.spent_cents > cell.budget_cents ? "over" : "within",
          current: cell.month === budgets.data?.current_month,
        })),
        total: t("{count} of {total}", { count: within, total: full.length }),
      }
    })

  return (
    <ChartCard
      title={t("Budget history")}
      meta={t("last 12 months")}
      controls={<IconButton icon={ArrowRightIcon} label={t("Open budgets")} onClick={() => navigate("/budgets")} />}
      empty={
        budgets.isError ? t("Budget history is unavailable.") : !budgets.data ? t("Loading…") : budgetRows.length ? undefined : t("No budgets yet.")
      }
      table={() => (
        <ChartTable
          label={t("Budget history by month")}
          columns={[t("Budget"), ...budgetMonths.map((month) => MONTH_YEAR.format(monthDate(month))), t("Past months within")]}
          rows={budgetRows.map((row) => ({
            key: row.key,
            cells: [
              categoryLabel(budgetSources.get(row.key)?.name),
              ...(budgetSources.get(row.key)?.cells ?? []).map((cell) =>
                cell.budget_cents === null ? (
                  "–"
                ) : (
                  <TableLink to={`/budgets?month=${cell.month}`}>
                    <Amount cents={cell.spent_cents} decimals={false} /> {t("of")} <Amount cents={cell.budget_cents} decimals={false} />
                  </TableLink>
                )
              ),
              row.total,
            ],
          }))}
        />
      )}
    >
      {() => (
        <BudgetGrid
          months={monthLabels(budgetMonths)}
          shortMonths={budgetMonths.map((month) => SHORT_MONTH.format(monthDate(month)).slice(0, 1))}
          rows={budgetRows}
          totalLabel={t("Within")}
          tooltip={(row, index) => {
            const source = budgetSources.get(row.key)
            const cell = source?.cells[index]
            const current = budgetMonths[index] === budgets.data?.current_month
            const period = current ? t("{period} so far", { period: MONTH_YEAR.format(monthDate(budgetMonths[index])) }) : MONTH_YEAR.format(monthDate(budgetMonths[index]))
            return (
              <ChartTooltip
                title={categoryLabel(source?.name)}
                period={period}
                actionLabel={t("Budgets")}
                rows={
                  cell?.budget_cents == null
                    ? [{ key: "none", label: t("No budget"), value: "" }]
                    : [
                        {
                          key: "spent",
                          label: cell.budget_cents
                            ? t("{share} used", { share: formatPercent(100 * cell.spent_cents / cell.budget_cents) })
                            : cell.spent_cents > 0
                              ? t("Over budget")
                              : t("Within budget"),
                          value: (
                            <>
                              <Amount cents={cell.spent_cents} decimals={false} /> {t("of")} <Amount cents={cell.budget_cents} decimals={false} />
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
  )
}

function InsightsPage() {
  const isDesktop = useIsDesktop()
  const categoryColors = useCategoryColors()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const [gridKind, setGridKind] = useState<GridKind>("expense")
  const [emptyTagMode, setEmptyTagMode] = useState<TagMode>("include")
  const [now] = useState(() => new Date())

  const period = periodFromSearch(searchParams, DEFAULT_PERIOD)
  const includedTagIds = parseTagIds(searchParams, ["tag", "tags"])
  const excludedTagIds = parseTagIds(searchParams, ["exclude_tags"])
  const tagMode: TagMode = excludedTagIds.length ? "exclude" : includedTagIds.length ? "include" : emptyTagMode
  const tagIds = tagMode === "exclude" ? excludedTagIds : includedTagIds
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
  if (insights.isLoading) {
    return (
      <Panel title={t("Insights")} viewRow={<ViewRow>{periodControl}</ViewRow>}>
        <LoadingBody label={t("Loading insights…")} />
      </Panel>
    )
  }
  if (insights.error || !insights.data) {
    return (
      <Panel title={t("Insights")} viewRow={<ViewRow>{periodControl}</ViewRow>}>
        <ErrorBody message={t("Unable to load insights.")} />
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
  const openLedger: OpenLedger = (range, scope) => {
    navigate(ledgerUrl(range, scope))
  }

  const setSpread = (next: boolean) => setSearchParams(buildSearchParams(searchParams, { spread_durables: next ? "true" : null }))
  const spreadInFilter = spread && !isDesktop
  const filterCount = tagIds.length + (spreadInFilter ? 1 : 0)
  const thisMonth = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`

  return (
    <Panel
      title={t("Insights")}
      viewRow={
        <ViewRow
          end={
            <Popover
              form
              label={t("Filter")}
              sheetHeading={{
                onClear: filterCount
                  ? () =>
                      setSearchParams(buildSearchParams(searchParams, { tag: null, tags: null, exclude_tags: null, spread_durables: null }))
                  : undefined,
              }}
              align="end"
              trigger={
                <Pill
                  icon={FunnelIcon}
                  set={filterCount > 0}
                  count={filterCount}
                  aria-label={spreadInFilter ? t("Filter, {count} active", { count: filterCount }) : tagIds.length ? (tagIds.length === 1 ? t("Filter, {length} tag", { length: tagIds.length }) : t("Filter, {length} tags", { length: tagIds.length })) : t("Filter")}
                >{t("Filter")}</Pill>
              }
            >
              {isDesktop ? null : (
                <SwitchField checked={spread} onCheckedChange={setSpread}>{t("Spread durables")}</SwitchField>
              )}
              <TagFilterOptions tags={data.tags} mode={tagMode} ids={tagIds} onChange={setTagFilter} />
            </Popover>
          }
        >
          {periodControl}
          {isDesktop ? (
            <Pill icon={PackageIcon} set={spread} aria-pressed={spread} onClick={() => setSpread(!spread)}>{t("Spread durables")}</Pill>
          ) : null}
        </ViewRow>
      }
    >
      <MetricStrip metrics={insightsMetrics(data)} />
      <CardRow>
        <FlowCard data={data} thisMonth={thisMonth} onOpen={openLedger} />
        <SplitCard split={split} thisMonth={thisMonth} onOpen={openLedger} />
      </CardRow>
      <MonthGridCard grid={grid} gridKind={gridKind} categoryColors={categoryColors} onKindChange={setGridKind} onOpen={openLedger} />
      <DailySpendingCard calendar={calendar} onOpen={openLedger} />
      <BudgetHistoryCard budgets={budgets} categoryColors={categoryColors} />
    </Panel>
  )
}

export default InsightsPage
