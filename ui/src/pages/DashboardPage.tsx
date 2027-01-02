import { formatLocale, t } from "../i18n/messages"
import { categoryLabel } from "../app/categories"
import { useMemo, useState, type ReactNode } from "react"
import { useQuery, type UseQueryResult } from "@tanstack/react-query"
import { ArrowRightIcon } from "@phosphor-icons/react/ArrowRight"
import { DotsThreeIcon } from "@phosphor-icons/react/DotsThree"
import { EyeIcon } from "@phosphor-icons/react/Eye"
import { EyeSlashIcon } from "@phosphor-icons/react/EyeSlash"
import { FunnelIcon } from "@phosphor-icons/react/Funnel"
import { useNavigate, useSearchParams, type NavigateFunction } from "react-router-dom"
import { apiFetch } from "../app/api"
import { useModules } from "../app/auth"
import type { components } from "../app/api-schema"
import { RANGE_LABEL, formatAmountTick, formatComparisonWindow, formatCount, formatPercent } from "../app/format"
import { netWorthQuery } from "../app/portfolio"
import { setPrivacy, usePrivacy } from "../app/privacy"
import { foldCategories, useCategoryColors } from "../app/category-colors"
import { TagFilterOptions, type TagMode } from "../components/TagFilterOptions"
import { Amount, AmountRange } from "../components/ui/Amount"
import { IconButton } from "../components/ui/Button"
import { CategoryGlyph } from "../components/ui/CategoryGlyph"
import { overPace, paceState } from "./budget-pace"
import { ChartCard, ChartTable, ChartTooltip, TableLink, type LegendEntry } from "../components/ui/ChartCard"
import { BudgetBar, CardRow, ChartLoading, Donut, LineChart, StackedBands, type StackedRow } from "../components/ui/Charts"
import { NetWorthCard } from "./NetWorthCard"
import { EmptyState } from "../components/ui/EmptyState"
import { useIsDesktop } from "../components/ui/layout-state"
import { AmountCell, Cell, List, Row, TransactionAmount, type Columns } from "../components/ui/LedgerRow"
import { Menu, MenuItem, MenuLink, MenuSeparator } from "../components/ui/Menu"
import { ErrorBody, LoadingBody, Panel, ViewRow } from "../components/ui/Panel"
import { PeriodControl } from "../components/ui/PeriodControl"
import { periodFromSearch, periodLabel, writePeriodToSearch, DEFAULT_PERIOD_PRESETS, type PeriodSelection } from "../components/ui/period"
import { Pill } from "../components/ui/Pill"
import { Popover } from "../components/ui/Popover"
import { SegmentedControl } from "../components/ui/SegmentedControl"
import { MetricStrip, Sheet, SummaryCard, type Metric, type SummaryBudget } from "../components/ui/Sheet"
import { categoryColor } from "../components/ui/tokens"
import { buildSearchParams } from "../lib/searchParams"
import { canonicalizeTagScope, parseTagIds, serializeTagIds } from "../lib/tagFilters"
import { trySetStorageItem } from "../lib/storage"

type DashboardResponse = components["schemas"]["DashboardResponseOut"]

type ForecastMonth = components["schemas"]["ForecastMonthOut"]

type DurablePurchases = components["schemas"]["DurablePurchasesResponseOut"]

type CardKey = "balance" | "spending" | "share" | "networth"

const DEFAULT_PERIOD: PeriodSelection = { slug: "this_month" }
const FORECAST_MONTHS = 6
const HIDDEN_CARDS_KEY = "ew.dashboard.hidden"
const SHORT_MONTH = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short", timeZone: "UTC" })
const MONTH_YEAR = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short", year: "numeric", timeZone: "UTC" })

const RECENT_COLUMNS: Columns = { columns: "18px minmax(0, 1fr) auto", mobileColumns: "18px minmax(0, 1fr) auto" }
const DURABLE_COLUMNS: Columns = {
  columns: "18px minmax(0, 1fr) 130px minmax(80px, 160px) 130px",
  mobileColumns: "18px minmax(0, 1fr) auto",
}

function readHiddenCards(): CardKey[] {
  try {
    const stored: unknown = JSON.parse(window.localStorage.getItem(HIDDEN_CARDS_KEY) ?? "[]")
    return Array.isArray(stored) ? stored.filter((key): key is CardKey => ["balance", "spending", "share", "networth"].includes(key)) : []
  } catch {
    return []
  }
}

function storeHiddenCards(keys: CardKey[]) {
  trySetStorageItem("localStorage", HIDDEN_CARDS_KEY, JSON.stringify(keys))
}

function monthDate(month: string): Date {
  return new Date(`${month}-01T00:00:00Z`)
}

function monthBounds(month: string): { start: string; end: string } {
  const start = monthDate(month)
  const end = new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth() + 1, 0))
  return { start: `${month}-01`, end: end.toISOString().slice(0, 10) }
}

function localIsoDate(date: Date): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`
}

type LedgerUrl = (categoryId: number | null, range: { start: string; end: string } | null, type?: "expense" | "income") => string
type OpenSlice = (key: string, range: { start: string; end: string } | null, type: "expense" | "income") => ReturnType<NavigateFunction>

function isProjecting(data: DashboardResponse, singleMonth: boolean, today: string, now: Date): boolean {
  return (
    !(singleMonth && (data.period.end < today || data.period.start > today)) &&
    now.getDate() < new Date(now.getFullYear(), now.getMonth() + 1, 0).getDate()
  )
}

function dashboardMetrics(data: DashboardResponse, today: string, projecting: boolean) {
  const { kpis, deltas } = data
  const comparedWith = data.comparison_period
    ? formatComparisonWindow(data.comparison_period.start, data.comparison_period.end, Number(data.period.end.slice(0, 4)))
    : null
  const delta = (current: number, cents: number) =>
    comparedWith && (current !== 0 || cents !== 0) ? (
      <>
        <Amount cents={cents} kind="signed" decimals={false} /> {t("vs")} {comparedWith}
      </>
    ) : undefined
  const balanceMetric: Metric = {
    label: t("Balance"),
    value: <Amount cents={kpis.balance} />,
    detail: data.period.end >= today ? t("as of today") : t("as of {value}", { value: MONTH_YEAR.format(new Date(`${data.period.end}T00:00:00Z`)) }),
  }
  const incomeMetric: Metric = { label: t("Income"), value: <Amount cents={kpis.income} kind="income" />, detail: deltas ? delta(kpis.income, deltas.income) : undefined }
  const spentMetric: Metric = { label: t("Spent"), value: <Amount cents={kpis.expenses} />, detail: deltas ? delta(kpis.expenses, deltas.expenses) : undefined }
  const netMetric: Metric = {
    label: t("Net"),
    value: (
      <Amount
        cents={kpis.income - kpis.expenses}
        kind="signed"
        tone={kpis.income > kpis.expenses ? "income" : undefined}
      />
    ),
    detail: deltas ? delta(kpis.income - kpis.expenses, deltas.income - deltas.expenses) : undefined,
  }
  const metrics = [balanceMetric, incomeMetric, spentMetric, netMetric]
  if (data.budget_pace && projecting) {
    metrics.push({
      label: t("Budget pace"),
      value:
        data.budget_pace.budget_cents === 0 && data.budget_pace.remaining_cents < 0 ? (
          <>
            <Amount cents={-data.budget_pace.remaining_cents} decimals={false} tone="over" /> {t("over")}</>
        ) : (
          t(paceState(data.budget_pace.velocity_ratio))
        ),
      detail: (
        <>
          <Amount cents={data.budget_pace.projected_cents} decimals={false} /> {t("of")}{" "}
          <Amount cents={data.budget_pace.budget_cents} decimals={false} /> {t("projected")}</>
      ),
    })
  }
  return { balanceMetric, incomeMetric, spentMetric, netMetric, metrics }
}

function summaryBudget(overall: DashboardResponse["budget_pace"], projecting: boolean): SummaryBudget | undefined {
  return overall
    ? {
        label: t("Overall budget"),
        used: (
          <>
            <Amount cents={overall.spent_cents} decimals={false} /> {t("of")} <Amount cents={overall.budget_cents} decimals={false} />
          </>
        ),
        ratio: overall.budget_cents ? overall.spent_cents / overall.budget_cents : 0,
        over: overall.remaining_cents < 0,
        pace: projecting && overall.budget_cents && overall.projected_cents ? overall.projected_cents / overall.budget_cents : null,
        remaining:
          overall.remaining_cents < 0 ? (
            <>
              <Amount cents={-overall.remaining_cents} decimals={false} tone="over" /> {t("over")}</>
          ) : (
            <>
              <Amount cents={overall.remaining_cents} decimals={false} /> {t("left")}</>
          ),
        projection: projecting ? (
          <>
            <Amount cents={overall.projected_cents} decimals={false} /> {t("projected")}</>
        ) : undefined,
        projectionOver: overPace(overall.projected_cents, overall.budget_cents),
      }
    : undefined
}

function BalanceCard({
  history,
  forecast,
  showRange,
  onShowRange,
  onHide,
}: {
  history: UseQueryResult<{ months: Array<{ month: string; balance_cents: number }> }>
  forecast: UseQueryResult<{ months: ForecastMonth[] }>
  showRange: boolean
  onShowRange: (show: boolean) => void
  onHide: () => void
}) {
  const isDesktop = useIsDesktop()
  const actual = history.data?.months ?? []
  const projected = forecast.data?.months ?? []
  const todayIndex = actual.length - 1
  const lastMonth = forecast.isLoading && actual.length ? monthDate(actual[todayIndex].month) : null
  const projectedMonths = lastMonth
    ? Array.from({ length: FORECAST_MONTHS }, (_, index) => new Date(Date.UTC(lastMonth.getUTCFullYear(), lastMonth.getUTCMonth() + index + 1, 1)))
    : projected.map((point) => monthDate(point.month))
  const balanceLabels = [
    ...actual.map((point, index) => (index === todayIndex ? t("Today") : SHORT_MONTH.format(monthDate(point.month)))),
    ...projectedMonths.map((month) => SHORT_MONTH.format(month)),
  ]
  const actualValues = [...actual.map((point) => point.balance_cents), ...projectedMonths.map(() => null)]
  const bridge = actual[todayIndex]?.balance_cents ?? null
  const likelyValues = [...actual.map((_, index) => (index === todayIndex ? bridge : null)), ...projectedMonths.map((_, index) => projected[index]?.end_balance_cents ?? null)]
  const rangeAvailable = projected.length > 0 && projected.every((point) => point.end_balance_p10_cents != null && point.end_balance_p90_cents != null)
  const rangeLo = [...actual.map((_, index) => (index === todayIndex ? bridge : null)), ...projected.map((point) => point.end_balance_p10_cents ?? null)]
  const rangeHi = [...actual.map((_, index) => (index === todayIndex ? bridge : null)), ...projected.map((point) => point.end_balance_p90_cents ?? null)]
  const finalForecast = projected[projected.length - 1]
  const balanceLegend: LegendEntry[] = [
    { key: "actual", label: t("Actual"), color: "var(--ink)", mark: "line" },
    ...(projectedMonths.length || forecast.isLoading ? [{ key: "likely", label: t("Likely"), color: "var(--ink-3)", mark: "dash" as const }] : []),
    ...((rangeAvailable || forecast.isLoading) && showRange ? [{ key: "range", label: RANGE_LABEL, color: "var(--band)", mark: "area" as const }] : []),
  ]
  const balanceTip = (index: number) => {
    const projectedPoint = index > todayIndex ? projected[index - actual.length] : undefined
    return (
      <ChartTooltip
        title={balanceLabels[index]}
        rows={
          projectedPoint
            ? [
                { key: "likely", label: t("Likely"), value: <Amount cents={projectedPoint.end_balance_cents} decimals={false} /> },
                ...(rangeAvailable
                  ? [
                      {
                        key: "range",
                        label: RANGE_LABEL,
                        value: <AmountRange low={projectedPoint.end_balance_p10_cents ?? 0} high={projectedPoint.end_balance_p90_cents ?? 0} />,
                      },
                    ]
                  : []),
              ]
            : index > todayIndex
              ? [{ key: "likely", label: t("Likely"), value: "–" }]
              : [{ key: "actual", label: t("Balance"), value: <Amount cents={actual[index].balance_cents} /> }]
        }
      />
    )
  }

  return (
    <ChartCard
      title={t("Balance")}
      meta={
        finalForecast && actual.length ? (
          <>{t("likely")} <Amount cents={finalForecast.end_balance_cents} decimals={false} /> {t("in")}{" "}
            {SHORT_MONTH.format(monthDate(finalForecast.month))}
          </>
        ) : undefined
      }
      menu={
        <>
          <MenuLink to="/forecast">{t("Open in Forecast")}</MenuLink>
          <MenuSeparator />
          <MenuItem onSelect={onHide}>{t("Hide from dashboard")}</MenuItem>
          {rangeAvailable ? (
            <>
              <MenuSeparator />
              <MenuItem checked={showRange} onSelect={() => onShowRange(!showRange)}>{t("Show forecast range")}</MenuItem>
            </>
          ) : null}
        </>
      }
      legend={balanceLegend}
      empty={history.isError ? t("Balance history is unavailable") : actual.length || history.isLoading ? undefined : t("No balance history yet")}
      loading={history.isLoading ? <ChartLoading height={isDesktop ? 180 : 120} /> : undefined}
      table={() => (
        <ChartTable
          label={t("Balance by month")}
          columns={[t("Month"), t("Actual"), t("Likely"), RANGE_LABEL]}
          rows={balanceLabels.map((label, index) => ({
            key: String(index),
            cells: [
              label,
              actualValues[index] === null ? "–" : <Amount cents={actualValues[index]} />,
              index > todayIndex && likelyValues[index] !== null ? <Amount cents={likelyValues[index]} /> : "–",
              index > todayIndex && rangeAvailable ? (
                <>
                  <Amount cents={rangeLo[index] as number} /> {t("to")} <Amount cents={rangeHi[index] as number} />
                </>
              ) : (
                "–"
              ),
            ],
          }))}
        />
      )}
    >
      {(focus) => (
        <LineChart
          formatY={formatAmountTick}
          labels={balanceLabels}
          height={isDesktop ? 180 : 120}
          xEvery={isDesktop ? 1 : 3}
          mark={projectedMonths.length ? todayIndex : undefined}
          idle={todayIndex}
          focus={focus}
          series={[
            { key: "actual", values: actualValues },
            ...(projectedMonths.length ? [{ key: "likely", values: likelyValues, color: "var(--ink-3)", dash: true }] : []),
          ]}
          bands={rangeAvailable && showRange ? [{ key: "range", lo: rangeLo, hi: rangeHi }] : []}
          tooltip={balanceTip}
        />
      )}
    </ChartCard>
  )
}

function RecentCard({ recent, allUrl }: { recent: DashboardResponse["recent"]; allUrl: string }) {
  const navigate = useNavigate()
  return (
    <Sheet
      title={t("Recent")}
        actions={<IconButton icon={ArrowRightIcon} label={t("Open transactions")} onClick={() => navigate(allUrl)} />}
    >
      {recent.length ? (
        <List flat label={t("Recent transactions")}>
          {recent.slice(0, 7).map((row) => (
            <Row
              key={row.id}
              {...RECENT_COLUMNS}
              label={row.title || t("Untitled")}
              onOpen={() => navigate(`/transactions?peek=${row.id}`)}
            >
              <CategoryGlyph color={row.category?.color} icon={row.category?.icon} name={row.category?.name} />
              <Cell>{row.title || t("Untitled")}</Cell>
              <AmountCell>
                <TransactionAmount row={row} />
              </AmountCell>
            </Row>
          ))}
        </List>
      ) : (
        <EmptyState inline>{t("No transactions in this period")}</EmptyState>
      )}
    </Sheet>
  )
}

function SpendingCard({
  bands,
  bandMonths,
  onBandMonths,
  today,
  categoryColors,
  menu,
  ledgerUrl,
  onOpenSlice,
}: {
  bands: UseQueryResult<components["schemas"]["CategoryBandsOut"]>
  bandMonths: "6" | "12"
  onBandMonths: (months: "6" | "12") => void
  today: string
  categoryColors: (categoryId: number | null | undefined) => number | null
  menu: ReactNode
  ledgerUrl: LedgerUrl
  onOpenSlice: OpenSlice
}) {
  const bandMonthsAll = bands.data?.months ?? []
  const bandData = bandMonthsAll.slice(Math.max(0, bandMonthsAll.findIndex((month) => month.total_cents > 0)))
  const bandMax = Math.max(1, ...bandData.map((month) => month.total_cents))
  const bandCategories = new Map<string, { id: number | null; label: string; total: number }>()
  for (const month of bandData) {
    for (const segment of month.segments) {
      const key = String(segment.category_id)
      const entry = bandCategories.get(key) ?? { id: segment.category_id, label: categoryLabel(segment.name), total: 0 }
      entry.total += segment.amount_cents
      bandCategories.set(key, entry)
    }
  }
  const bandOrder = [...bandCategories.entries()].filter(([, entry]) => entry.total > 0).sort((a, b) => b[1].total - a[1].total)
  const bandFold = foldCategories(bandOrder, ([, entry]) => entry.id)
  const bandNamed = new Set(bandFold.named.map(([key]) => key))
  const bandLegend: LegendEntry[] = [
    ...bandFold.named.map(([key, entry]) => ({ key, label: entry.label, color: categoryColor(categoryColors(entry.id)) })),
    ...(bandFold.other.length ? [{ key: "other", label: t("Other"), color: categoryColor(null) }] : []),
    ...(bandData.at(-1)?.month === today.slice(0, 7) ? [{ key: "partial", label: t("In progress"), color: "var(--ink-2)", mark: "partial" as const }] : []),
  ]
  const bandColor = new Map(bandLegend.map((entry) => [entry.key, entry.color]))
  const bandRows: StackedRow[] = [...bandData].reverse().map((month) => {
    const spent = month.segments.filter((segment) => segment.amount_cents > 0)
    const otherCents = spent.filter((segment) => !bandNamed.has(String(segment.category_id))).reduce((sum, segment) => sum + segment.amount_cents, 0)
    return {
      key: month.month,
      label: SHORT_MONTH.format(monthDate(month.month)),
      total: <Amount cents={month.total_cents} />,
      partial: month.month === today.slice(0, 7),
      segments: [
        ...spent
          .filter((segment) => bandNamed.has(String(segment.category_id)))
          // oxlint-disable-next-line typescript/no-non-null-assertion -- bandLegend has every named category.
          .map((segment) => ({ key: String(segment.category_id), value: segment.amount_cents, color: bandColor.get(String(segment.category_id))! })),
        ...(otherCents ? [{ key: "other", value: otherCents, color: categoryColor(null), selectable: false }] : []),
      ],
    }
  })

  return (
    <ChartCard
      title={t("Spending by category")}
      controls={
        <SegmentedControl
          label={t("Months")}
          value={bandMonths}
          options={[
            { value: "6", label: t("6M") },
            { value: "12", label: t("12M") },
          ]}
          onChange={onBandMonths}
        />
      }
      menu={menu}
      legend={bandLegend}
      empty={bands.isError ? t("Spending is unavailable") : bandData.some((month) => month.total_cents > 0) || bands.isLoading ? undefined : t("No spending in these months")}
      loading={bands.isLoading ? <ChartLoading bands={Number(bandMonths)} /> : undefined}
      table={() => (
        <ChartTable
          label={t("Spending by category and month")}
          columns={[t("Month"), ...bandOrder.map(([, entry]) => entry.label), t("Total")]}
          rows={bandData.map((month) => ({
            key: month.month,
            cells: [
              MONTH_YEAR.format(monthDate(month.month)),
              ...bandOrder.map(([key]) => {
                const segment = month.segments.find((item) => String(item.category_id) === key)
                if (!segment) return "–"
                return segment.category_id === null ? (
                  <Amount cents={segment.amount_cents} />
                ) : (
                  <TableLink to={ledgerUrl(segment.category_id, monthBounds(month.month))}>
                    <Amount cents={segment.amount_cents} />
                  </TableLink>
                )
              }),
              <Amount cents={month.total_cents} />,
            ],
          }))}
        />
      )}
    >
      {(focus) => (
        <StackedBands
          rows={bandRows}
          max={bandMax}
          focus={focus}
          tooltip={(row, segment) => {
            const label = segment.key === "other" ? t("Other") : bandCategories.get(segment.key)?.label
            return (
              <ChartTooltip
                title={MONTH_YEAR.format(monthDate(row.key))}
                rows={[{ key: segment.key, label, value: <Amount cents={segment.value} />, color: segment.color }]}
              />
            )
          }}
          onSelect={(row, segment) => onOpenSlice(segment.key, monthBounds(row.key), "expense")}
        />
      )}
    </ChartCard>
  )
}

function ShareCard({
  donut,
  shareType,
  onShareType,
  periodName,
  categoryColors,
  menu,
  ledgerUrl,
  onOpenSlice,
}: {
  donut: DashboardResponse["donut"]
  shareType: "expense" | "income"
  onShareType: (type: "expense" | "income") => void
  periodName: string
  categoryColors: (categoryId: number | null | undefined) => number | null
  menu: ReactNode
  ledgerUrl: LedgerUrl
  onOpenSlice: OpenSlice
}) {
  const isDesktop = useIsDesktop()
  const shareItems = (shareType === "expense" ? donut.expense_breakdown : donut.income_breakdown) ?? []
  const shareTotal = shareItems.reduce((sum, item) => sum + item.amount_cents, 0)
  const shareFold = foldCategories(shareItems, (item) => item.category_id)
  const shareOtherCents = shareFold.other.reduce((sum, item) => sum + item.amount_cents, 0)

  return (
    <ChartCard
      title={t("Category share")}
      controls={
        <SegmentedControl
          label={t("Type")}
          value={shareType}
          options={[
            { value: "expense", label: t("Expenses") },
            { value: "income", label: t("Income") },
          ]}
          onChange={onShareType}
        />
      }
      menu={menu}
      empty={shareItems.length ? undefined : shareType === "expense" ? t("No spending in this period") : t("No income in this period")}
      table={() => (
        <ChartTable
          label={t("Category share")}
          columns={[t("Category"), t("Amount"), t("Share")]}
          rows={shareItems.map((item) => ({
            key: String(item.category_id),
            cells: [
              categoryLabel(item.name),
              item.category_id === null ? (
                <Amount cents={item.amount_cents} />
              ) : (
                <TableLink to={ledgerUrl(item.category_id, null)}>
                  <Amount cents={item.amount_cents} />
                </TableLink>
              ),
              formatPercent(item.percent, { share: true }),
            ],
          }))}
        />
      )}
    >
      {(focus) => (
        <Donut
          focus={focus}
          center={<Amount cents={shareTotal} decimals={false} />}
          centerLabel={isDesktop ? periodName : undefined}
          compact={!isDesktop}
          items={[
            ...shareFold.named.map((item) => ({
              key: String(item.category_id),
              label: categoryLabel(item.name),
              value: item.amount_cents,
              color: categoryColor(categoryColors(item.category_id)),
              amount: <Amount cents={item.amount_cents} />,
              share: formatPercent(item.percent, { share: true }),
            })),
            ...(shareFold.other.length
              ? [
                  {
                    key: "other",
                    label: t("Other"),
                    value: shareOtherCents,
                    color: categoryColor(null),
                    amount: <Amount cents={shareOtherCents} />,
                    share: formatPercent(shareFold.other.reduce((sum, item) => sum + item.percent, 0), { share: true }),
                    selectable: false,
                  },
                ]
              : []),
          ]}
          tooltip={(item) => (
            <ChartTooltip rows={[{ key: item.key, label: item.label, value: item.amount, color: item.color }]} />
          )}
          onSelect={(item) => onOpenSlice(item.key, null, shareType)}
        />
      )}
    </ChartCard>
  )
}

function BudgetPulseCard({
  budgets,
  categoriesById,
  projecting,
  budgetsUrl,
}: {
  budgets: NonNullable<DashboardResponse["category_budget_pulse"]>
  categoriesById: Map<number, DashboardResponse["categories"][number]>
  projecting: boolean
  budgetsUrl: (peek: number | null) => string
}) {
  const navigate = useNavigate()
  return (
    <Sheet
      title={t("Budgets")}
        actions={<IconButton icon={ArrowRightIcon} label={t("Open budgets")} onClick={() => navigate(budgetsUrl(null))} />}
    >
      {budgets.length ? (
          <List flat label={t("Budgets")}>
            {budgets.map((budget) => {
              const category = categoriesById.get(budget.scope_category_id)
              const over = budget.remaining_cents < 0
              const overPaced = projecting && !over && paceState(budget.velocity_ratio) === "Over pace"
              return (
                <Row
                  key={budget.scope_category_id}
                  columns="18px minmax(110px, 1fr) minmax(80px, 1fr) 110px"
                  mobileColumns="18px minmax(0, 2fr) minmax(40px, 1fr) 104px"
                  label={categoryLabel(budget.scope_label)}
                  onOpen={() => navigate(budgetsUrl(budget.scope_category_id))}
                >
                  <CategoryGlyph color={category?.color} icon={category?.icon} name={budget.scope_label} />
                  <Cell>{categoryLabel(budget.scope_label)}</Cell>
                  <BudgetBar
                    ratio={budget.spent_cents / budget.amount_cents}
                    over={over}
                    pace={projecting && budget.velocity_ratio > 0 ? budget.velocity_ratio : null}
                  />
                  <Cell align="right" tone="muted" detail={overPaced ? t("Over pace") : undefined}>
                    {over ? (
                      <>
                        <Amount cents={-budget.remaining_cents} decimals={false} tone="over" /> {t("over")}</>
                    ) : (
                      <>
                        <Amount cents={budget.remaining_cents} decimals={false} /> {t("left")}</>
                    )}
                  </Cell>
                </Row>
              )
            })}
          </List>
      ) : (
        <EmptyState inline>{t("No category budgets this month")}</EmptyState>
      )}
    </Sheet>
  )
}

function DurableCard({
  durable,
  showEnded,
  onShowEnded,
  filtered,
}: {
  durable: UseQueryResult<DurablePurchases>
  showEnded: boolean
  onShowEnded: (show: boolean) => void
  filtered: boolean
}) {
  const navigate = useNavigate()
  const durableItems = (durable.data?.items ?? []).filter((item) => showEnded || !item.ended)
  const endedCount = (durable.data?.items ?? []).filter((item) => item.ended).length

  return (
    <Sheet
      title={t("Durable purchases")}
      menu={
        endedCount ? (
          <MenuItem checked={showEnded} onSelect={() => onShowEnded(!showEnded)}>{t("Show ended ({endedCount})", { endedCount })}</MenuItem>
        ) : undefined
      }
    >
      {durableItems.length ? (
        <List flat label={t("Durable purchases")}>
          {durableItems.map((item) => (
            <Row
              key={item.id}
              {...DURABLE_COLUMNS}
              label={item.title || t("Untitled")}
              onOpen={() => navigate(`/transactions?peek=${item.transaction_id}`)}
            >
              <CategoryGlyph color={item.category?.color} icon={item.category?.icon} name={item.category?.name} />
              <Cell>{item.title || t("Untitled")}</Cell>
              <Cell align="right" tone="muted">
                <Amount cents={Math.round(item.fully_amortized ? item.actual_cost_per_day_cents : item.cost_per_day_cents)} /> {t("per day")}</Cell>
              <Cell hide="mobile">
                <BudgetBar ratio={item.percent_amortized / 100} />
              </Cell>
              <Cell align="right" tone="muted" hide="mobile">{t("{count} of {count2} days", { count: formatCount(item.days_owned), count2: formatCount(item.expected_lifespan_days) })}</Cell>
            </Row>
          ))}
        </List>
      ) : (
        <EmptyState inline>
          {filtered ? t("No durable purchases match the filter") : t("No durable purchases are being tracked")}
        </EmptyState>
      )}
    </Sheet>
  )
}

function DashboardFilter({
  tags,
  failed,
  mode,
  ids,
  onChange,
}: {
  tags: { id: number; name: string }[] | undefined
  failed: boolean
  mode: TagMode
  ids: number[]
  onChange: (mode: TagMode, ids: number[]) => void
}) {
  return (
    <Popover
      form
      label={t("Filter")}
      sheetHeading={{ onClear: ids.length ? () => onChange(mode, []) : undefined }}
      align="end"
      trigger={
        <Pill
          icon={FunnelIcon}
          disabled={!tags}
          set={ids.length > 0}
          count={ids.length}
          onClear={failed && ids.length ? () => onChange(mode, []) : undefined}
          aria-label={ids.length ? (ids.length === 1 ? t("Filter, {length} tag", { length: ids.length }) : t("Filter, {length} tags", { length: ids.length })) : t("Filter")}
        >{t("Filter")}</Pill>
      }
    >
      <TagFilterOptions tags={tags ?? []} mode={mode} ids={ids} onChange={onChange} />
    </Popover>
  )
}

function DashboardPage() {
  const navigate = useNavigate()
  const modules = useModules()
  const categoryColors = useCategoryColors()
  const hidden = usePrivacy()
  const isDesktop = useIsDesktop()
  const [searchParams, setSearchParams] = useSearchParams()
  const [bandMonths, setBandMonths] = useState<"6" | "12">("6")
  const [shareType, setShareType] = useState<"expense" | "income">("expense")
  const [showRange, setShowRange] = useState(true)
  const [showEnded, setShowEnded] = useState(false)
  const [hiddenCards, setHiddenCards] = useState<CardKey[]>(readHiddenCards)
  const [emptyTagMode, setEmptyTagMode] = useState<TagMode>("include")
  const [now] = useState(() => new Date())

  const period = periodFromSearch(searchParams, DEFAULT_PERIOD)
  const includedTagIds = parseTagIds(searchParams, ["tag", "tags"])
  const excludedTagIds = parseTagIds(searchParams, ["exclude_tags"])
  const tagMode: TagMode = excludedTagIds.length ? "exclude" : includedTagIds.length ? "include" : emptyTagMode
  const tagIds = tagMode === "exclude" ? excludedTagIds : includedTagIds

  const queryString = useMemo(() => {
    const params = canonicalizeTagScope(searchParams)
    if (!params.get("period")) params.set("period", "this_month")
    params.delete("type")
    return params.toString()
  }, [searchParams])
  const bandsQuery = useMemo(() => {
    const params = new URLSearchParams(queryString)
    params.set("view", "monthly")
    params.set("months", bandMonths)
    return params.toString()
  }, [queryString, bandMonths])

  const dashboard = useQuery({
    queryKey: ["dashboard", queryString],
    queryFn: () => apiFetch<DashboardResponse>(`/api/dashboard?${queryString}`),
  })
  const bands = useQuery({
    queryKey: ["dashboard", "spending-bands", bandsQuery],
    queryFn: () => apiFetch<components["schemas"]["CategoryBandsOut"]>(`/api/category-breakdown?${bandsQuery}`),
  })
  const history = useQuery({
    queryKey: ["dashboard", "balance-history", 6],
    queryFn: () => apiFetch<{ months: Array<{ month: string; balance_cents: number }> }>("/api/dashboard/balance-history?months=6"),
  })
  const forecast = useQuery({
    queryKey: ["forecast", FORECAST_MONTHS, "full"],
    queryFn: () => apiFetch<{ months: ForecastMonth[] }>(`/api/forecast?horizon=${FORECAST_MONTHS}&mode=full`),
  })
  const durableQuery = tagIds.length ? `${tagMode === "exclude" ? "exclude_tags" : "tags"}=${tagIds.join(",")}` : ""
  const durable = useQuery({
    queryKey: ["durable-purchases", durableQuery],
    queryFn: () => apiFetch<DurablePurchases>(`/api/durable-purchases?${durableQuery}`),
  })
  const showsNetWorth = modules.portfolio && !hiddenCards.includes("networth")
  useQuery({ ...netWorthQuery, enabled: showsNetWorth, notifyOnChangeProps: [] })

  const setPeriod = (next: PeriodSelection) => setSearchParams(writePeriodToSearch(searchParams, next))
  const periodControl = <PeriodControl value={period} onChange={setPeriod} loading={dashboard.isPlaceholderData} />
  const privacyToggle = (
    <IconButton
      icon={hidden ? EyeIcon : EyeSlashIcon}
      label={hidden ? t("Show amounts") : t("Hide amounts")}
      aria-pressed={hidden}
      onClick={() => setPrivacy(!hidden)}
    />
  )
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
  const showAllCards = () => {
    setHiddenCards([])
    storeHiddenCards([])
  }
  const actions = (
    <>
      {privacyToggle}
      {hiddenCards.length ? (
        <Menu label={t("More actions")} trigger={<IconButton icon={DotsThreeIcon} label={t("More actions")} />}>
          <MenuItem onSelect={showAllCards}>{t("Show hidden cards ({length})", { length: hiddenCards.length })}</MenuItem>
        </Menu>
      ) : null}
    </>
  )
  const viewRow = (
    <ViewRow
      end={
        <DashboardFilter
          tags={dashboard.data?.tags}
          failed={dashboard.isError}
          mode={tagMode}
          ids={tagIds}
          onChange={setTagFilter}
        />
      }
    >
      {periodControl}
    </ViewRow>
  )
  if (dashboard.isLoading) {
    return (
      <Panel title={t("Dashboard")} actions={actions} viewRow={viewRow}>
        <LoadingBody label={t("Loading dashboard…")} />
      </Panel>
    )
  }
  if (dashboard.error || !dashboard.data) {
    return (
      <Panel title={t("Dashboard")} actions={actions} viewRow={viewRow}>
        <ErrorBody message={t("Unable to load dashboard data.")} />
      </Panel>
    )
  }
  const data = dashboard.data
  const hideCard = (key: CardKey) => {
    const next = [...hiddenCards, key]
    setHiddenCards(next)
    storeHiddenCards(next)
  }
  const netWorthCard = showsNetWorth ? <NetWorthCard onHide={() => hideCard("networth")} /> : null
  const categoriesById = new Map(data.categories.map((category) => [category.id, category]))
  const ledgerUrl: LedgerUrl = (categoryId, range, type) => {
    const params = new URLSearchParams()
    if (categoryId !== null) params.set("category", String(categoryId))
    if (type) params.set("type", type)
    if (range) {
      params.set("period", "custom")
      params.set("start", range.start)
      params.set("end", range.end)
    } else {
      params.set("period", data.period.slug === "custom" ? "custom" : data.period.slug)
      if (data.period.slug === "custom") {
        params.set("start", data.period.start)
        params.set("end", data.period.end)
      }
    }
    for (const [key, value] of canonicalizeTagScope(searchParams)) {
      if (key === "tags" || key === "exclude_tags") params.set(key, value)
    }
    params.set("from", "dashboard")
    return `/transactions?${params.toString()}`
  }
  const openSlice: OpenSlice = (key, range, type) =>
    navigate(key === "null" ? ledgerUrl(null, range, type) : ledgerUrl(Number(key), range))

  const today = localIsoDate(now)
  const singleMonth = data.period.start.slice(0, 7) === data.period.end.slice(0, 7)
  const projecting = isProjecting(data, singleMonth, today, now)
  const { balanceMetric, incomeMetric, spentMetric, netMetric, metrics } = dashboardMetrics(data, today, projecting)

  const budgetsUrl = (peek: number | null) => {
    const params = new URLSearchParams()
    if (singleMonth) params.set("month", data.period.start.slice(0, 7))
    if (peek !== null) params.set("peek", `month:${peek}`)
    const query = params.toString()
    return `/budgets${query ? `?${query}` : ""}`
  }

  const chartMenu = (key: CardKey, insights: boolean) => (
    <>
      {insights ? <MenuLink to="/insights">{t("Open in Insights")}</MenuLink> : null}
      <MenuSeparator />
      <MenuItem onSelect={() => hideCard(key)}>{t("Hide from dashboard")}</MenuItem>
    </>
  )

  const balanceCard = hiddenCards.includes("balance") ? null : (
    <BalanceCard history={history} forecast={forecast} showRange={showRange} onShowRange={setShowRange} onHide={() => hideCard("balance")} />
  )
  const recentCard = <RecentCard recent={data.recent} allUrl={ledgerUrl(null, null)} />
  const spendingCard = hiddenCards.includes("spending") ? null : (
    <SpendingCard
      bands={bands}
      bandMonths={bandMonths}
      onBandMonths={setBandMonths}
      today={today}
      categoryColors={categoryColors}
      menu={chartMenu("spending", true)}
      ledgerUrl={ledgerUrl}
      onOpenSlice={openSlice}
    />
  )
  const shareCard = hiddenCards.includes("share") ? null : (
    <ShareCard
      donut={data.donut}
      shareType={shareType}
      onShareType={setShareType}
      periodName={periodLabel(period, DEFAULT_PERIOD_PRESETS)}
      categoryColors={categoryColors}
      menu={chartMenu("share", true)}
      ledgerUrl={ledgerUrl}
      onOpenSlice={openSlice}
    />
  )
  const budgetsCard = tagIds.length ? null : (
    <BudgetPulseCard budgets={data.category_budget_pulse ?? []} categoriesById={categoriesById} projecting={projecting} budgetsUrl={budgetsUrl} />
  )

  return (
    <Panel title={t("Dashboard")} actions={actions} viewRow={viewRow}>
      {isDesktop ? (
        <>
          <MetricStrip metrics={metrics} />
          <CardRow wide>
            {balanceCard}
            {recentCard}
          </CardRow>
          {netWorthCard}
          {spendingCard}
          <CardRow>
            {shareCard}
            {budgetsCard}
          </CardRow>
        </>
      ) : (
        <>
          <SummaryCard lead={spentMetric} budget={summaryBudget(data.budget_pace, projecting)} metrics={[balanceMetric, incomeMetric, netMetric]} />
          {budgetsCard}
          {recentCard}
          {balanceCard}
          {netWorthCard}
          {spendingCard}
          {shareCard}
        </>
      )}
      <DurableCard durable={durable} showEnded={showEnded} onShowEnded={setShowEnded} filtered={tagIds.length > 0} />
    </Panel>
  )
}

export default DashboardPage
