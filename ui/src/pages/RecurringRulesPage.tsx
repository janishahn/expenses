import { t } from "../i18n/messages"
import { categoryLabel } from "../app/categories"
import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ArrowsClockwiseIcon } from "@phosphor-icons/react/ArrowsClockwise"
import { CalendarBlankIcon } from "@phosphor-icons/react/CalendarBlank"
import { CalendarSlashIcon } from "@phosphor-icons/react/CalendarSlash"
import { CalendarXIcon } from "@phosphor-icons/react/CalendarX"
import { CurrencyDollarIcon } from "@phosphor-icons/react/CurrencyDollar"
import { CurrencyEurIcon } from "@phosphor-icons/react/CurrencyEur"
import { LightningIcon } from "@phosphor-icons/react/Lightning"
import { PlusIcon } from "@phosphor-icons/react/Plus"
import { ShapesIcon } from "@phosphor-icons/react/Shapes"
import { useSearchParams } from "react-router-dom"
import { apiFetch, getApiErrorMessage } from "../app/api"
import type { components } from "../app/api-schema"
import type { CategorySummary } from "../app/api-types"
import { formatPercent } from "../app/format"
import { parseAmountCents } from "../app/transactions"
import { foldCategories } from "../app/category-colors"
import { Amount } from "../components/ui/Amount"
import { Button } from "../components/ui/Button"
import { CategoryGlyph } from "../components/ui/CategoryGlyph"
import { ChartCard, ChartTable, ChartTooltip } from "../components/ui/ChartCard"
import { Donut } from "../components/ui/Charts"
import { Combobox } from "../components/ui/Combobox"
import { DayBand } from "../components/ui/DayBand"
import { EmptyState } from "../components/ui/EmptyState"
import { EntryAmount, EntryChips, EntryDialog, EntryName, EntryPreview } from "../components/ui/EntryDialog"
import { useIsDesktop } from "../components/ui/layout-state"
import { AmountCell, Cell, List, ListHead, Row, type Columns } from "../components/ui/LedgerRow"
import { ErrorBody, LoadingBody, Panel, ViewRow } from "../components/ui/Panel"
import { Peek, PeekLayout } from "../components/ui/Peek"
import { Pill } from "../components/ui/Pill"
import { SegmentedControl } from "../components/ui/SegmentedControl"
import { MetricStrip, Sheet } from "../components/ui/Sheet"
import { Tooltip } from "../components/ui/Tooltip"
import { ICON_SIZE, categoryColor } from "../components/ui/tokens"
import { buildSearchParams } from "../lib/searchParams"
import {
  fullDate,
  nextDatesText,
  repeatsText,
  ruleLabel,
  shortDate,
  type Currency,
  type RecurringResponse,
  type RecurringRule,
} from "./recurring-rule"
import {
  CurrencyMenu,
  DatePopover,
  RepeatsPopover,
  RuleCost,
  RuleHead,
  RuleMenuItems,
  RulePosted,
  RuleProperties,
  RuleUpcoming,
} from "./RecurringRuleRecord"
import { ruleFullView, useRuleRecord, useUpcoming, type Schedule } from "./recurring-record"

type View = "commitments" | "audit"

const COMMITMENT_COLUMNS: Columns = {
  columns: "18px minmax(0, 1fr) 120px 120px 120px 20px 110px",
  narrowColumns: "18px minmax(0, 1fr) 120px 20px 110px",
  // Next moves under the title, as on mobile.
  tightColumns: "18px minmax(0, 1fr) auto",
  mobileColumns: "18px minmax(0, 1fr) auto",
}
const AUDIT_COLUMNS: Columns = {
  columns: "18px minmax(0, 1fr) 110px 80px 100px 100px 100px",
  narrowColumns: "18px minmax(0, 1fr) 100px 100px",
  mobileColumns: "18px minmax(0, 1fr) 100px",
}

function todayIso(now: Date): string {
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`
}


function AddRuleDialog({ data, onClose }: { data: RecurringResponse; onClose: () => void }) {
  const queryClient = useQueryClient()
  const [now] = useState(() => new Date())
  const [type, setType] = useState<"expense" | "income">("expense")
  const [amount, setAmount] = useState("")
  const [name, setName] = useState("")
  const [currency, setCurrency] = useState<Currency>("EUR")
  const [categoryId, setCategoryId] = useState<number | null>(null)
  const [schedule, setSchedule] = useState<Schedule>({ unit: "month", count: 1, policy: "snap_to_end" })
  const [start, setStart] = useState(() => todayIso(now))
  const [end, setEnd] = useState("")
  const [autoPost, setAutoPost] = useState(true)
  const [skipWeekends, setSkipWeekends] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const upcoming = useUpcoming(start, { ...schedule, skipWeekends })
  const categories = data.categories.filter((category) => category.type === type)
  const category = categories.find((entry) => entry.id === categoryId)

  const create = useMutation({
    mutationFn: (payload: components["schemas"]["RecurringRuleIn"]) =>
      apiFetch("/api/recurring", { method: "POST", body: JSON.stringify(payload) }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["recurring"] })
      onClose()
    },
    onError: (failure) => setError(getApiErrorMessage(failure, t("Unable to add the rule."))),
  })

  const submit = () => {
    setError(null)
    const cents = parseAmountCents(amount, currency)
    if (cents === null) return setError(t("Enter a valid amount."))
    if (!name.trim()) return setError(t("Enter a name."))
    if (!start) return setError(t("Select a start date."))
    if (categoryId === null) return setError(t("Select a category."))
    create.mutate({
      name: name.trim(),
      type,
      currency_code: currency,
      amount_cents: cents,
      category_id: categoryId,
      anchor_date: start,
      interval_unit: schedule.unit,
      interval_count: schedule.count,
      next_occurrence: start,
      end_date: end || null,
      auto_post: autoPost,
      skip_weekends: skipWeekends,
      month_day_policy: schedule.policy,
    })
  }

  const dates = (upcoming.data?.error ? [] : (upcoming.data?.occurrences ?? [])).filter((date) => !end || date <= end)

  return (
    <EntryDialog
      open
      onOpenChange={(next) => {
        if (!next) onClose()
      }}
      title={t("Add recurring rule")}
      direction={
        <SegmentedControl
          label={t("Type")}
          value={type}
          options={[
            { value: "expense", label: t("Expense") },
            { value: "income", label: t("Income") },
          ]}
          onChange={(next) => {
            setType(next)
            setCategoryId(null)
          }}
        />
      }
      submitLabel={t("Add recurring rule")}
      onSubmit={submit}
      pending={create.isPending}
      error={error}
    >
      <EntryAmount
        autoFocus
        placeholder={currency === "USD" ? "0,00 $" : "0,00 €"}
        value={amount}
        onChange={(event) => setAmount(event.target.value)}
      />
      <EntryName placeholder={t("Name")} value={name} onChange={(event) => setName(event.target.value)} />
      <EntryChips>
        <Combobox
          label={t("Category")}
          options={categories.map((entry) => ({
            value: entry.id,
            label: categoryLabel(entry.name),
            leading: <CategoryGlyph color={entry.color} icon={entry.icon} name={entry.name} />,
          }))}
          selected={categoryId === null ? [] : [categoryId]}
          onSelect={setCategoryId}
          trigger={
            <Pill
              icon={category ? undefined : ShapesIcon}
              leading={category ? <CategoryGlyph color={category.color} icon={category.icon} name={category.name} /> : undefined}
              set={Boolean(category)}
              aria-label={t("Category {value}", { value: categoryLabel(category?.name) ?? t("None") })}
            >
              {categoryLabel(category?.name) ?? t("Category")}
            </Pill>
          }
        />
        <RepeatsPopover
          value={schedule}
          anchor={start}
          submitLabel={t("Done")}
          onSave={setSchedule}
          trigger={
            <Pill icon={ArrowsClockwiseIcon} aria-label={t("Repeats {value}", { value: repeatsText(schedule.unit, schedule.count) })}>
              {repeatsText(schedule.unit, schedule.count)}
            </Pill>
          }
        />
        <DatePopover
          label={t("Starts")}
          value={start}
          submitLabel={t("Done")}
          onSave={setStart}
          trigger={
            <Pill icon={CalendarBlankIcon} aria-label={t("Starts {value}", { value: start ? fullDate(start) : t("not set") })}>
              {start ? t("From {value}", { value: fullDate(start) }) : t("Start date")}
            </Pill>
          }
        />
        <DatePopover
          label={t("Ends")}
          value={end || start}
          submitLabel={t("Done")}
          onSave={setEnd}
          trigger={
            <Pill
              icon={CalendarSlashIcon}
              set={Boolean(end)}
              onClear={end ? () => setEnd("") : undefined}
              clearLabel={t("Clear end date")}
              aria-label={end ? t("Ends {value}", { value: fullDate(end) }) : t("Never ends")}
            >
              {end ? t("Until {value}", { value: fullDate(end) }) : t("No end")}
            </Pill>
          }
        />
        <Pill icon={LightningIcon} set={autoPost} aria-pressed={autoPost} onClick={() => setAutoPost(!autoPost)}>{t("Post automatically")}</Pill>
        <Pill icon={CalendarXIcon} set={skipWeekends} aria-pressed={skipWeekends} onClick={() => setSkipWeekends(!skipWeekends)}>{t("Skip weekends")}</Pill>
        <CurrencyMenu
          value={currency}
          onSelect={setCurrency}
          trigger={
            <Pill icon={currency === "USD" ? CurrencyDollarIcon : CurrencyEurIcon} set={currency === "USD"} aria-label={t("Currency {currency}", { currency })}>
              {currency}
            </Pill>
          }
        />
      </EntryChips>
      <EntryPreview>
        {upcoming.data?.error
          ? upcoming.data.error
          : upcoming.isError
            ? t("Preview unavailable")
            : dates.length
              ? nextDatesText(dates, now)
              : null}
      </EntryPreview>
    </EntryDialog>
  )
}

function RulePeek({ rule: stored, categories, onClose }: { rule: RecurringRule; categories: CategorySummary[]; onClose: () => void }) {
  const record = useRuleRecord(stored)
  const rule = record.view
  return (
    <Peek
      parent={t("Recurring")}
      title={ruleLabel(rule)}
      onClose={onClose}
      fullViewTo={ruleFullView(rule.id)}
      menu={<RuleMenuItems rule={rule} onDeleted={onClose} />}
    >
      <RuleHead record={record} />
      <RuleProperties record={record} categories={categories} />
      <RuleCost rule={rule} />
      <RuleUpcoming rule={rule} />
      <RulePosted rule={rule} limit={3} />
    </Peek>
  )
}

function RecurringRulesPage() {
  const isDesktop = useIsDesktop()
  const [searchParams, setSearchParams] = useSearchParams()
  const [now] = useState(() => new Date())
  const [adding, setAdding] = useState(false)
  const view: View = searchParams.get("view") === "audit" ? "audit" : "commitments"
  const peekId = Number(searchParams.get("peek")) || null

  const { data, isLoading, error } = useQuery({
    queryKey: ["recurring"],
    queryFn: () => apiFetch<RecurringResponse>("/api/recurring"),
  })

  const update = (values: Record<string, string | null>) => setSearchParams(buildSearchParams(searchParams, values))
  // The header and view row stay in every state, so the page does not move when the rules arrive.
  const addButton = (
    <Button variant="primary" icon={PlusIcon} aria-label={t("Add recurring rule")} disabled={!data} onClick={() => setAdding(true)}>
      {isDesktop ? t("Add recurring rule") : t("Add")}
    </Button>
  )
  const viewRow = (
    <ViewRow>
      <SegmentedControl
        label={t("Recurring view")}
        value={view}
        options={[
          { value: "commitments", label: t("Commitments") },
          { value: "audit", label: t("Audit") },
        ]}
        onChange={(next) => update({ view: next === "audit" ? "audit" : null })}
      />
    </ViewRow>
  )
  if (isLoading) {
    return (
      <Panel title={t("Recurring")} actions={addButton} viewRow={viewRow}>
        <LoadingBody label={t("Loading recurring rules…")} />
      </Panel>
    )
  }
  if (error || !data) {
    return (
      <Panel title={t("Recurring")} actions={addButton} viewRow={viewRow}>
        <ErrorBody message={t("Unable to load recurring rules.")} />
      </Panel>
    )
  }

  const closePeek = () => setSearchParams(buildSearchParams(searchParams, { peek: null }), { replace: true })
  const stats = data.stats
  const expenses = data.rules.filter((rule) => rule.type === "expense")
  const income = data.rules.filter((rule) => rule.type === "income")
  const peekRule = data.rules.find((rule) => rule.id === peekId)
  const rowMenu = (rule: RecurringRule) => (
    <RuleMenuItems
      rule={rule}
      onDeleted={() => {
        if (rule.id === peekId) closePeek()
      }}
    />
  )

  const ruleRow = (rule: RecurringRule) => (
    <Row
      key={rule.id}
      {...COMMITMENT_COLUMNS}
      label={ruleLabel(rule)}
      selected={rule.id === peekId}
      onOpen={() => update({ peek: String(rule.id) })}
      contextMenu={rowMenu(rule)}
    >
      <CategoryGlyph color={rule.category?.color} icon={rule.category?.icon} name={rule.category?.name} />
      <Cell strong detail={t("Next {value}", { value: shortDate(rule.next_occurrence, now) })} detailOn="tight">
        {ruleLabel(rule)}
      </Cell>
      <Cell tone="muted" hide="narrow">
        {categoryLabel(rule.category?.name) ?? t("Uncategorized")}
      </Cell>
      <Cell tone="muted" hide="narrow">
        {repeatsText(rule.interval_unit, rule.interval_count)}
      </Cell>
      <Cell tone="muted" hide="tight">{t("Next {value}", { value: shortDate(rule.next_occurrence, now) })}</Cell>
      <Cell tone="faint" hide="tight">
        {rule.auto_post ? (
          <Tooltip label={t("Posts automatically")}>
            <LightningIcon size={ICON_SIZE.chrome} role="img" aria-label={t("Posts automatically")} />
          </Tooltip>
        ) : null}
      </Cell>
      <AmountCell>
        <Amount cents={rule.amount_cents} kind={rule.type} currency={rule.currency_code} />
      </AmountCell>
    </Row>
  )

  const byCost = expenses.slice().sort((a, b) => b.monthly_equivalent_cents - a.monthly_equivalent_cents)
  // Ended rules cost nothing more, as in the server's totals.
  const activeExpenses = byCost.filter((rule) => !rule.ended)
  const mix = Array.from(
    activeExpenses
      .reduce((groups, rule) => {
        const entry = groups.get(rule.category_id) ?? { rule, perYear: 0 }
        entry.perYear += rule.monthly_equivalent_cents * 12
        return groups.set(rule.category_id, entry)
      }, new Map<number, { rule: RecurringRule; perYear: number }>())
      .values()
  ).sort((a, b) => b.perYear - a.perYear)
  const mixFold = foldCategories(mix, (entry) => (entry.rule.category ? entry.rule.category_id : null))
  const mixOtherCents = mixFold.other.reduce((sum, entry) => sum + entry.perYear, 0)
  const annualTotal = stats.total_monthly_expenses * 12
  const share = (cents: number) => formatPercent(annualTotal ? (100 * cents) / annualTotal : 0, { share: true })

  const ruleCount = (count: number) => count === 1 ? t("{count} rule", { count }) : t("{count} rules", { count })

  const commitments = data.rules.length ? (
    <>
      <MetricStrip
        metrics={[
          {
            label: t("Income per month"),
            value: <Amount cents={stats.total_monthly_income} kind="income" />,
            detail: ruleCount(stats.rule_counts.income),
          },
          {
            label: t("Expenses per month"),
            value: <Amount cents={stats.total_monthly_expenses} />,
            detail: ruleCount(stats.rule_counts.expense),
          },
          {
            label: t("Covered"),
            value: formatPercent(stats.coverage_ratio),
          },
        ]}
      />
      <List scroll={false} label={t("Recurring rules")}>
        {expenses.length ? (
          <>
            <DayBand
              label={t("Expenses")}
              end={
                <>
                  <Amount cents={stats.total_monthly_expenses} /> {t("per month")}</>
              }
            />
            {expenses.map(ruleRow)}
          </>
        ) : null}
        {income.length ? (
          <>
            <DayBand
              label={t("Income")}
              end={
                <>
                  <Amount cents={stats.total_monthly_income} kind="income" /> {t("per month")}</>
              }
            />
            {income.map(ruleRow)}
          </>
        ) : null}
      </List>
    </>
  ) : null

  const audit = activeExpenses.length ? (
    <>
      <MetricStrip
        metrics={[
          {
            label: t("Per month"),
            value: <Amount cents={stats.total_monthly_expenses} />,
            detail: (activeExpenses.length === 1 ? t("{count} expense rule", { count: activeExpenses.length }) : t("{count} expense rules", { count: activeExpenses.length })),
          },
          { label: t("Per year"), value: <Amount cents={annualTotal} /> },
          { label: t("Over 5 years"), value: <Amount cents={stats.total_monthly_expenses * 60} /> },
        ]}
      />
      <ChartCard
        title={t("Annual mix")}
        table={
          <ChartTable
            label={t("Annual cost by category")}
            columns={[t("Category"), t("Per year"), t("Share")]}
            rows={mix.map((entry) => ({
              key: String(entry.rule.category_id),
              cells: [categoryLabel(entry.rule.category?.name) ?? t("Uncategorized"), <Amount cents={entry.perYear} />, share(entry.perYear)],
            }))}
          />
        }
      >
        {(focus) => (
          <Donut
            focus={focus}
            center={<Amount cents={annualTotal} decimals={false} />}
            centerLabel={t("per year")}
            items={[
              ...mixFold.named.map((entry) => ({
                key: String(entry.rule.category_id),
                label: categoryLabel(entry.rule.category?.name) ?? t("Uncategorized"),
                value: entry.perYear,
                color: categoryColor(entry.rule.category?.color),
                amount: <Amount cents={entry.perYear} />,
                share: share(entry.perYear),
              })),
              ...(mixFold.other.length
                ? [
                    {
                      key: "other",
                      label: t("Other"),
                      value: mixOtherCents,
                      color: categoryColor(null),
                      amount: <Amount cents={mixOtherCents} />,
                      share: share(mixOtherCents),
                    },
                  ]
                : []),
            ]}
            tooltip={(item) => <ChartTooltip rows={[{ key: item.key, label: item.label, value: item.amount, color: item.color }]} />}
          />
        )}
      </ChartCard>
      <List scroll={false} label={t("True cost")}>
        <ListHead {...AUDIT_COLUMNS}>
          <span />
          <span>{t("Rule")}</span>
          <Cell hide="narrow">{t("Repeats")}</Cell>
          <Cell hide="narrow">{t("Next")}</Cell>
          <Cell align="right">{t("Per month")}</Cell>
          <Cell align="right" hide="mobile">{t("Per year")}</Cell>
          <Cell align="right" hide="narrow">{t("5 years")}</Cell>
        </ListHead>
        {activeExpenses.map((rule) => (
          <Row
            key={rule.id}
            {...AUDIT_COLUMNS}
            label={ruleLabel(rule)}
            selected={rule.id === peekId}
            onOpen={() => update({ peek: String(rule.id) })}
            contextMenu={rowMenu(rule)}
          >
            <CategoryGlyph color={rule.category?.color} icon={rule.category?.icon} name={rule.category?.name} />
            <Cell strong>{ruleLabel(rule)}</Cell>
            <Cell tone="muted" hide="narrow">
              {repeatsText(rule.interval_unit, rule.interval_count)}
            </Cell>
            <Cell tone="muted" hide="narrow">
              {shortDate(rule.next_occurrence, now)}
            </Cell>
            <Cell align="right">
              <Amount cents={rule.monthly_equivalent_cents} />
            </Cell>
            <Cell align="right" tone="muted" hide="mobile">
              <Amount cents={rule.monthly_equivalent_cents * 12} decimals={false} />
            </Cell>
            <Cell align="right" tone="muted" hide="narrow">
              <Amount cents={rule.monthly_equivalent_cents * 60} decimals={false} />
            </Cell>
          </Row>
        ))}
      </List>
    </>
  ) : null

  const empty = (
    <Sheet>
      <EmptyState
        icon={ArrowsClockwiseIcon}
        action={
          <Button variant="primary" icon={PlusIcon} onClick={() => setAdding(true)}>{t("Add recurring rule")}</Button>
        }
      >
        {view === "audit" && data.rules.length ? t("No recurring expenses.") : t("No recurring rules yet.")}
      </EmptyState>
    </Sheet>
  )

  const peek = peekRule ? <RulePeek key={peekRule.id} rule={peekRule} categories={data.categories} onClose={closePeek} /> : null

  return (
    <Panel
      title={t("Recurring")}
      layout="fill"
      peekOpen={peek !== null}
      actions={addButton}
      viewRow={viewRow}
    >
      <PeekLayout scroll peek={peek} main={(view === "audit" ? audit : commitments) ?? empty} />
      {adding ? <AddRuleDialog data={data} onClose={() => setAdding(false)} /> : null}
    </Panel>
  )
}

export default RecurringRulesPage
