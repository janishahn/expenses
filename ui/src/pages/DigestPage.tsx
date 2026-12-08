import { formatLocale, t } from "../i18n/messages"
import { categoryLabel } from "../app/categories"
import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { ArrowRightIcon } from "@phosphor-icons/react/ArrowRight"
import { ArrowUpRightIcon } from "@phosphor-icons/react/ArrowUpRight"
import { useNavigate, useSearchParams } from "react-router-dom"
import { apiFetch } from "../app/api"
import type { components } from "../app/api-schema"
import type { CategoriesResponse } from "../app/api-types"
import { formatComparisonWindow, formatDateRange, formatPercent } from "../app/format"
import { useCategoryColors } from "../app/category-colors"
import { Amount } from "../components/ui/Amount"
import { IconButton } from "../components/ui/Button"
import { CategoryGlyph } from "../components/ui/CategoryGlyph"
import { BudgetBar, CardRow } from "../components/ui/Charts"
import { EmptyState } from "../components/ui/EmptyState"
import { AmountCell, Cell, List, Row, type Columns } from "../components/ui/LedgerRow"
import { ErrorBody, LoadingBody, Panel, ViewRow } from "../components/ui/Panel"
import { WeekStepper } from "../components/ui/PeriodControl"
import { MetricStrip, Sheet } from "../components/ui/Sheet"
import { Tooltip } from "../components/ui/Tooltip"
import { ICON_SIZE } from "../components/ui/tokens"

type DigestResponse = components["schemas"]["DigestResponseOut"]

const TOP_COLUMNS: Columns = {
  columns: "18px minmax(96px, 1fr) minmax(80px, 1fr) 84px 96px",
  tightColumns: "18px minmax(0, 1fr) 84px 96px",
  mobileColumns: "18px minmax(0, 1fr) 72px 84px",
}
const BUDGET_COLUMNS: Columns = {
  columns: "18px minmax(110px, 1fr) minmax(80px, 1fr) 110px",
  // A narrow card keeps the whole amount; the bar gives way.
  tightColumns: "18px minmax(0, 1fr) minmax(40px, 80px) auto",
  mobileColumns: "18px minmax(0, 2fr) minmax(40px, 1fr) 104px",
}
const ROW_COLUMNS = "18px minmax(0, 1fr) auto auto"
const WEEKDAY = new Intl.DateTimeFormat(formatLocale("en-GB"), { weekday: "short", timeZone: "UTC" })
// en-US, because en-GB writes September as "Sept".
const SHORT_MONTH = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short", timeZone: "UTC" })
const ABOVE_AVERAGE = t("More than {percent} above its average", { percent: formatPercent(50) })

function shiftDays(isoDate: string, days: number): string {
  const date = new Date(`${isoDate}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + days)
  return date.toISOString().slice(0, 10)
}

// The Monday that starts the week holding the date, as the server counts weeks.
function weekStartOf(isoDate: string): string {
  return shiftDays(isoDate, -((new Date(`${isoDate}T00:00:00Z`).getUTCDay() + 6) % 7))
}

function dayLabel(isoDate: string): string {
  const date = new Date(`${isoDate}T00:00:00Z`)
  return `${WEEKDAY.format(date)} ${date.getUTCDate()} ${SHORT_MONTH.format(date)}`
}

function DigestPage() {
  const categoryColors = useCategoryColors()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const weekOf = searchParams.get("week_of")
  const [now] = useState(() => new Date())
  const { data, isLoading, isPlaceholderData, error } = useQuery({
    queryKey: ["digest", weekOf ?? ""],
    queryFn: () => apiFetch<DigestResponse>(weekOf ? `/api/digest?week_of=${weekOf}` : "/api/digest"),
  })
  // Budget rows carry no icon, so their glyphs come from the category list.
  const categories = useQuery({
    queryKey: ["categories", "options"],
    queryFn: () => apiFetch<CategoriesResponse>("/api/categories/options"),
  })

  // The week shown comes from the request, so the stepper changes at the click; it stays busy while the previous week's figures are still on screen.
  const today = new Date(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate())).toISOString().slice(0, 10)
  const requested = weekOf && !Number.isNaN(Date.parse(`${weekOf}T00:00:00Z`)) ? weekOf : null
  const weekStart = weekStartOf(requested ?? (data && !isPlaceholderData ? data.week_start : today))
  const viewRow = (
    <ViewRow>
      <WeekStepper
        label={formatDateRange(weekStart, shiftDays(weekStart, 6))}
        loading={isPlaceholderData}
        // Weeks after the current one have no spending yet.
        nextDisabled={weekStart >= weekStartOf(today)}
        onStep={(direction) => {
          const params = new URLSearchParams(searchParams)
          params.set("week_of", shiftDays(weekStart, direction * 7))
          setSearchParams(params)
        }}
      />
    </ViewRow>
  )

  if (isLoading) {
    return (
      <Panel title={t("Digest")} viewRow={viewRow}>
        <LoadingBody label={t("Loading digest…")} />
      </Panel>
    )
  }
  if (error || !data) {
    return (
      <Panel title={t("Digest")} viewRow={viewRow}>
        <ErrorBody message={t("Unable to load digest.")} />
      </Panel>
    )
  }

  const { headline } = data
  const openLedger = (categoryId: number) => {
    const params = new URLSearchParams({
      category: String(categoryId),
      period: "custom",
      start: data.week_start,
      end: data.week_end,
      from: "digest",
    })
    navigate(`/transactions?${params.toString()}`)
  }

  // Categories with nothing spent this week are not part of it. The server sends the five
  // largest; the rest of the week's spending follows as Other, so the list adds up to Spent.
  const spentCategories = data.top_categories.filter((category) => category.amount_cents > 0)
  const otherCents = headline.total_spent_cents - spentCategories.reduce((sum, category) => sum + category.amount_cents, 0)

  // Budgets of the month the week ends in, with even pace as of the week's last day.
  const weekEnd = new Date(`${data.week_end}T00:00:00Z`)
  const pace = weekEnd.getUTCDate() / new Date(Date.UTC(weekEnd.getUTCFullYear(), weekEnd.getUTCMonth() + 1, 0)).getUTCDate()
  const overPace = data.budget_pulse.filter((budget) => budget.pace_state === "over").length
  const categoryIcons = new Map((categories.data?.categories ?? []).map((category) => [category.id, category.icon]))

  return (
    <Panel title={t("Digest")} viewRow={viewRow}>
      <MetricStrip
        metrics={[
          {
            label: t("Spent"),
            value: <Amount cents={headline.total_spent_cents} />,
            detail: headline.transaction_count === 1 ? "1 transaction" : t("{transactionCount} transactions", { transactionCount: headline.transaction_count }),
          },
          {
            // A week in progress compares with the same days of the week before.
            label: t("Change vs {comparisonwindow}", { comparisonwindow: formatComparisonWindow(headline.comparison_period.start, headline.comparison_period.end, Number(data.week_end.slice(0, 4))) }),
            value: <Amount cents={headline.vs_last_week_cents} kind="signed" />,
            detail: (
              <>
                <Amount cents={headline.total_spent_cents - headline.vs_last_week_cents} /> {t("spent")}</>
            ),
          },
          {
            label: t("Change vs 4-week average"),
            value: <Amount cents={headline.vs_four_week_avg_cents} kind="signed" />,
            detail: (
              <>
                <Amount cents={headline.total_spent_cents - headline.vs_four_week_avg_cents} /> {t("average")}</>
            ),
          },
          {
            label: t("Budgets on pace"),
            value: data.budget_pulse.length ? t("{count} of {total}", { count: data.budget_pulse.length - overPace, total: data.budget_pulse.length }) : t("None"),
            detail: data.budget_pulse.length ? t("{overPace} over pace", { overPace }) : undefined,
          },
        ]}
      />
      <CardRow>
        <Sheet title={t("Top categories")}>
          {spentCategories.length ? (
            <List flat label={t("Top categories")}>
              {spentCategories.map((category) => (
                <Row key={category.category_id} {...TOP_COLUMNS} label={categoryLabel(category.name)} onOpen={() => openLedger(category.category_id)}>
                  <CategoryGlyph color={category.color} icon={category.icon} name={category.name} />
                  <Cell>{categoryLabel(category.name)}</Cell>
                  <Cell hide="tight">
                    <BudgetBar ratio={category.bar_percent / 100} />
                  </Cell>
                  <AmountCell>
                    <Amount cents={category.amount_cents} decimals={false} />
                  </AmountCell>
                  <Cell align="right" tone="faint">
                    {category.is_above_trailing_50 ? (
                      <Tooltip label={ABOVE_AVERAGE}>
                        <ArrowUpRightIcon size={ICON_SIZE.chrome} role="img" aria-label={ABOVE_AVERAGE} />
                      </Tooltip>
                    ) : null}{" "}{t("avg")}{" "}
                    <Amount cents={category.trailing_weekly_avg_cents} decimals={false} />
                  </Cell>
                </Row>
              ))}
              {otherCents > 0 ? (
                <Row {...TOP_COLUMNS} label={t("Other")}>
                  <span />
                  <Cell>{t("Other")}</Cell>
                  <Cell hide="tight" />
                  <AmountCell>
                    <Amount cents={otherCents} decimals={false} />
                  </AmountCell>
                  <span />
                </Row>
              ) : null}
            </List>
          ) : (
            <EmptyState inline>{t("No spending this week")}</EmptyState>
          )}
        </Sheet>
        <Sheet
          title={t("Budgets")}
         
          actions={<IconButton icon={ArrowRightIcon} label={t("Open budgets")} onClick={() => navigate("/budgets")} />}
        >
          {data.budget_pulse.length ? (
            <List flat label={t("Budgets")}>
              {data.budget_pulse.map((budget) => {
                const remaining = budget.amount_cents - budget.spent_cents
                return (
                  <Row
                    key={`${budget.scope_category_id ?? "overall"}-${budget.scope_label}`}
                    {...BUDGET_COLUMNS}
                    label={categoryLabel(budget.scope_label)}
                    onOpen={() => navigate("/budgets")}
                  >
                    <CategoryGlyph
                      color={categoryColors(budget.scope_category_id)}
                      icon={categoryIcons.get(budget.scope_category_id ?? 0)}
                      name={budget.scope_label}
                    />
                    <Cell>{categoryLabel(budget.scope_label)}</Cell>
                    <BudgetBar ratio={budget.spent_cents / budget.amount_cents} over={remaining < 0} pace={pace} />
                    <Cell align="right" tone="muted">
                      {remaining < 0 ? (
                        <>
                          <Amount cents={-remaining} decimals={false} tone="over" /> {t("over")}</>
                      ) : (
                        <>
                          <Amount cents={remaining} decimals={false} /> {t("left")}</>
                      )}
                    </Cell>
                  </Row>
                )
              })}
            </List>
          ) : (
            <EmptyState inline>{t("No budgets this month")}</EmptyState>
          )}
        </Sheet>
      </CardRow>
      <CardRow>
        <Sheet title={t("Unusual")}>
          {data.unusual_transactions.length ? (
            <List flat label={t("Unusual transactions")}>
              {data.unusual_transactions.map((item) => {
                const title = item.title || categoryLabel(item.category?.name) || t("Untitled")
                return (
                  <Row key={item.id} columns={ROW_COLUMNS} label={title} onOpen={() => navigate(`/transactions/${item.id}`)}>
                    <CategoryGlyph color={item.category?.color} icon={item.category?.icon} name={item.category?.name ?? t("Uncategorized")} />
                    <Cell>{title}</Cell>
                    <Cell tone="faint">{t("avg")} <Amount cents={item.trailing_avg_cents} decimals={false} />
                    </Cell>
                    <AmountCell>
                      <Amount cents={item.amount_cents} kind="expense" />
                    </AmountCell>
                  </Row>
                )
              })}
            </List>
          ) : (
            <EmptyState inline>{t("Nothing unusual this week")}</EmptyState>
          )}
        </Sheet>
        <Sheet title={t("Auto-posted")}>
          {data.recurring_postings.length ? (
            <List flat label={t("Auto-posted transactions")}>
              {data.recurring_postings.map((item) => (
                <Row
                  key={item.transaction_id}
                  columns={ROW_COLUMNS}
                  label={item.rule_name || t("Recurring")}
                  onOpen={() => navigate(item.rule_id ? `/recurring?peek=${item.rule_id}` : `/transactions/${item.transaction_id}`)}
                >
                  <CategoryGlyph color={item.category?.color} icon={item.category?.icon} name={item.category?.name ?? t("Uncategorized")} />
                  <Cell>{item.rule_name || t("Recurring")}</Cell>
                  <Cell tone="faint">{dayLabel(item.date)}</Cell>
                  <AmountCell>
                    <Amount cents={item.amount_cents} kind={item.type} />
                  </AmountCell>
                </Row>
              ))}
            </List>
          ) : (
            <EmptyState inline>{t("Nothing auto-posted this week")}</EmptyState>
          )}
        </Sheet>
      </CardRow>
    </Panel>
  )
}

export default DigestPage
