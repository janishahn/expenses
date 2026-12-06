import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { ArrowRightIcon } from "@phosphor-icons/react/ArrowRight"
import { ArrowUpRightIcon } from "@phosphor-icons/react/ArrowUpRight"
import { useNavigate, useSearchParams } from "react-router-dom"
import { apiFetch } from "../app/api"
import type { components } from "../app/api-schema"
import type { CategoriesResponse } from "../app/api-types"
import { formatComparisonWindow, formatDateRange, formatPercent } from "../app/format"
import { foldCategories, useCategoryColors } from "../app/category-colors"
import { Amount } from "../components/ui/Amount"
import { IconButton } from "../components/ui/Button"
import { CategoryGlyph } from "../components/ui/CategoryGlyph"
import { ChartCard, ChartTable, ChartTooltip } from "../components/ui/ChartCard"
import { BudgetBar, CardRow, ShareBar, type DonutItem } from "../components/ui/Charts"
import { EmptyState } from "../components/ui/EmptyState"
import { AmountCell, Cell, List, Row, type Columns } from "../components/ui/LedgerRow"
import { ErrorBody, LoadingBody, Panel, ViewRow } from "../components/ui/Panel"
import { WeekStepper } from "../components/ui/PeriodControl"
import { MetricStrip, Sheet } from "../components/ui/Sheet"
import { ICON_SIZE, categoryColor } from "../components/ui/tokens"

type DigestResponse = components["schemas"]["DigestResponseOut"]

const TOP_COLUMNS: Columns = {
  columns: "18px minmax(96px, 1fr) minmax(80px, 1fr) 84px 96px",
  mobileColumns: "18px minmax(0, 1fr) 72px 84px",
}
const BUDGET_COLUMNS: Columns = {
  columns: "18px minmax(110px, 1fr) minmax(80px, 1fr) 110px",
  mobileColumns: "18px minmax(0, 2fr) minmax(40px, 1fr) 104px",
}
const ROW_COLUMNS = "18px minmax(0, 1fr) auto auto"
const WEEKDAY = new Intl.DateTimeFormat("en-GB", { weekday: "short", timeZone: "UTC" })
// en-US, because en-GB writes September as "Sept".
const SHORT_MONTH = new Intl.DateTimeFormat("en-US", { month: "short", timeZone: "UTC" })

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

function share(part: number, total: number): string {
  return formatPercent(total ? (100 * part) / total : 0, { share: true })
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
      <Panel title="Digest" viewRow={viewRow}>
        <LoadingBody label="Loading digest…" />
      </Panel>
    )
  }
  if (error || !data) {
    return (
      <Panel title="Digest" viewRow={viewRow}>
        <ErrorBody message="Unable to load digest." />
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

  // The week's spending: the top categories, then everything else as Other.
  // Categories with nothing spent this week are not part of it.
  const spentCategories = data.top_categories.filter((category) => category.amount_cents > 0)
  const topTotal = spentCategories.reduce((sum, category) => sum + category.amount_cents, 0)
  const weekTotal = Math.max(headline.total_spent_cents, topTotal)
  const weekNamed = foldCategories(spentCategories, (category) => category.category_id).named
  const otherCents = weekTotal - weekNamed.reduce((sum, category) => sum + category.amount_cents, 0)
  const weekItems: DonutItem[] = [
    ...weekNamed.map((category) => ({
      key: String(category.category_id),
      label: category.name,
      value: category.amount_cents,
      color: categoryColor(category.color),
      amount: <Amount cents={category.amount_cents} decimals={false} />,
      share: share(category.amount_cents, weekTotal),
    })),
    ...(otherCents > 0
      ? [{ key: "other", label: "Other", value: otherCents, color: categoryColor(null), amount: <Amount cents={otherCents} decimals={false} />, share: share(otherCents, weekTotal) }]
      : []),
  ]

  // Budgets of the month the week ends in, with even pace as of the week's last day.
  const weekEnd = new Date(`${data.week_end}T00:00:00Z`)
  const pace = weekEnd.getUTCDate() / new Date(Date.UTC(weekEnd.getUTCFullYear(), weekEnd.getUTCMonth() + 1, 0)).getUTCDate()
  const overPace = data.budget_pulse.filter((budget) => budget.pace_state === "over").length
  const categoryIcons = new Map((categories.data?.categories ?? []).map((category) => [category.id, category.icon]))

  return (
    <Panel title="Digest" viewRow={viewRow}>
      <MetricStrip
        metrics={[
          {
            label: "Spent",
            value: <Amount cents={headline.total_spent_cents} />,
            detail: headline.transaction_count === 1 ? "1 transaction" : `${headline.transaction_count} transactions`,
          },
          {
            // A week in progress compares with the same days of the week before.
            label: `Change vs ${formatComparisonWindow(headline.comparison_period.start, headline.comparison_period.end, Number(data.week_end.slice(0, 4)))}`,
            value: <Amount cents={headline.vs_last_week_cents} kind="signed" />,
            detail: (
              <>
                <Amount cents={headline.total_spent_cents - headline.vs_last_week_cents} /> spent
              </>
            ),
          },
          {
            label: "Change vs 4-week average",
            value: <Amount cents={headline.vs_four_week_avg_cents} kind="signed" />,
            detail: (
              <>
                <Amount cents={headline.total_spent_cents - headline.vs_four_week_avg_cents} /> average
              </>
            ),
          },
          {
            label: "Budgets on pace",
            value: data.budget_pulse.length ? `${data.budget_pulse.length - overPace} of ${data.budget_pulse.length}` : "None",
            detail: data.budget_pulse.length ? `${overPace} over pace` : undefined,
          },
        ]}
      />
      <ChartCard
        title="Week"
        empty={weekItems.length ? undefined : "No spending this week"}
        table={
          <ChartTable
            label="Spending this week by category"
            columns={["Category", "Amount", "Share"]}
            rows={weekItems.map((item) => ({ key: item.key, cells: [item.label, <Amount cents={item.value} />, item.share] }))}
          />
        }
      >
        {(focus) => (
          <ShareBar
            focus={focus}
            items={weekItems}
            tooltip={(item) => <ChartTooltip rows={[{ key: item.key, label: item.label, value: item.amount, color: item.color }]} />}
            onSelect={(item) => {
              if (item.key !== "other") openLedger(Number(item.key))
            }}
          />
        )}
      </ChartCard>
      <CardRow>
        <Sheet title="Top categories">
          {spentCategories.length ? (
            <List flat label="Top categories">
              {spentCategories.map((category) => (
                <Row key={category.category_id} {...TOP_COLUMNS} label={category.name} onOpen={() => openLedger(category.category_id)}>
                  <CategoryGlyph color={category.color} icon={category.icon} name={category.name} />
                  <Cell>{category.name}</Cell>
                  <Cell hide="mobile">
                    <BudgetBar ratio={category.bar_percent / 100} />
                  </Cell>
                  <AmountCell>
                    <Amount cents={category.amount_cents} decimals={false} />
                  </AmountCell>
                  <Cell align="right" tone="faint">
                    {category.is_above_trailing_50 ? <ArrowUpRightIcon size={ICON_SIZE.chrome} role="img" aria-label="Above its average" /> : null} avg{" "}
                    <Amount cents={category.trailing_weekly_avg_cents} decimals={false} />
                  </Cell>
                </Row>
              ))}
            </List>
          ) : (
            <EmptyState inline>No spending this week</EmptyState>
          )}
        </Sheet>
        <Sheet
          title="Budgets"
         
          actions={<IconButton icon={ArrowRightIcon} label="Open budgets" onClick={() => navigate("/budgets")} />}
        >
          {data.budget_pulse.length ? (
            <List flat label="Budgets">
              {data.budget_pulse.map((budget) => {
                const remaining = budget.amount_cents - budget.spent_cents
                return (
                  <Row
                    key={`${budget.scope_category_id ?? "overall"}-${budget.scope_label}`}
                    {...BUDGET_COLUMNS}
                    label={budget.scope_label}
                    onOpen={() => navigate("/budgets")}
                  >
                    <CategoryGlyph
                      color={categoryColors(budget.scope_category_id)}
                      icon={categoryIcons.get(budget.scope_category_id ?? 0)}
                      name={budget.scope_label}
                    />
                    <Cell>{budget.scope_label}</Cell>
                    <BudgetBar ratio={budget.spent_cents / budget.amount_cents} over={remaining < 0} pace={pace} />
                    <Cell align="right" tone="muted">
                      {remaining < 0 ? (
                        <>
                          <Amount cents={-remaining} decimals={false} tone="over" /> over
                        </>
                      ) : (
                        <>
                          <Amount cents={remaining} decimals={false} /> left
                        </>
                      )}
                    </Cell>
                  </Row>
                )
              })}
            </List>
          ) : (
            <EmptyState inline>No budgets this month</EmptyState>
          )}
        </Sheet>
      </CardRow>
      <CardRow>
        <Sheet title="Unusual">
          {data.unusual_transactions.length ? (
            <List flat label="Unusual transactions">
              {data.unusual_transactions.map((item) => {
                const title = item.title || item.category?.name || "Untitled"
                return (
                  <Row key={item.id} columns={ROW_COLUMNS} label={title} onOpen={() => navigate(`/transactions/${item.id}`)}>
                    <CategoryGlyph color={item.category?.color} icon={item.category?.icon} name={item.category?.name ?? "Uncategorized"} />
                    <Cell>{title}</Cell>
                    <Cell tone="faint">
                      avg <Amount cents={item.trailing_avg_cents} decimals={false} />
                    </Cell>
                    <AmountCell>
                      <Amount cents={item.amount_cents} kind="expense" />
                    </AmountCell>
                  </Row>
                )
              })}
            </List>
          ) : (
            <EmptyState inline>Nothing unusual this week</EmptyState>
          )}
        </Sheet>
        <Sheet title="Auto-posted">
          {data.recurring_postings.length ? (
            <List flat label="Auto-posted transactions">
              {data.recurring_postings.map((item) => (
                <Row
                  key={item.transaction_id}
                  columns={ROW_COLUMNS}
                  label={item.rule_name || "Recurring"}
                  onOpen={() => navigate(item.rule_id ? `/recurring?peek=${item.rule_id}` : `/transactions/${item.transaction_id}`)}
                >
                  <CategoryGlyph color={item.category?.color} icon={item.category?.icon} name={item.category?.name ?? "Uncategorized"} />
                  <Cell>{item.rule_name || "Recurring"}</Cell>
                  <Cell tone="faint">{dayLabel(item.date)}</Cell>
                  <AmountCell>
                    <Amount cents={item.amount_cents} kind={item.type} />
                  </AmountCell>
                </Row>
              ))}
            </List>
          ) : (
            <EmptyState inline>Nothing auto-posted this week</EmptyState>
          )}
        </Sheet>
      </CardRow>
    </Panel>
  )
}

export default DigestPage
