import { formatLocale, t } from "../i18n/messages"
import { categoryLabel } from "../app/categories"
import { useCallback, useState, type ReactNode } from "react"
import { keepPreviousData, useQuery } from "@tanstack/react-query"
import type { Icon } from "@phosphor-icons/react"
import { CalendarDotIcon } from "@phosphor-icons/react/CalendarDot"
import { DotsThreeIcon } from "@phosphor-icons/react/DotsThree"
import { EraserIcon } from "@phosphor-icons/react/Eraser"
import { MinusCircleIcon } from "@phosphor-icons/react/MinusCircle"
import { PencilSimpleIcon } from "@phosphor-icons/react/PencilSimple"
import { PlusIcon } from "@phosphor-icons/react/Plus"
import { PlusCircleIcon } from "@phosphor-icons/react/PlusCircle"
import { SlidersHorizontalIcon } from "@phosphor-icons/react/SlidersHorizontal"
import { WarningIcon } from "@phosphor-icons/react/Warning"
import { XIcon } from "@phosphor-icons/react/X"
import { useSearchParams } from "react-router-dom"
import { apiFetch } from "../app/api"
import type { components } from "../app/api-schema"
import { formatAmount, formatAmountPrivate } from "../app/format"
import { parseAmountCents } from "../app/transactions"
import { useRedrawOnPrivacyChange } from "../app/privacy"
import { Amount } from "../components/ui/Amount"
import { Button, IconButton } from "../components/ui/Button"
import { IconGlyph } from "../components/ui/CategoryGlyph"
import { ChartCard, ChartTable, ChartTooltip, type LegendEntry } from "../components/ui/ChartCard"
import { LineChart } from "../components/ui/Charts"
import { EmptyState, Status } from "../components/ui/EmptyState"
import { useIsDesktop } from "../components/ui/layout-state"
import { Cell, List, ListHead, Row, RowActions, type Columns } from "../components/ui/LedgerRow"
import { Menu, MenuItem } from "../components/ui/Menu"
import { ErrorBody, LoadingBody, Panel, ViewRow } from "../components/ui/Panel"
import { AsideLayout } from "../components/ui/Peek"
import { MonthPicker } from "../components/ui/PeriodControl"
import { PopoverActions } from "../components/ui/Popover"
import { SegmentedControl } from "../components/ui/SegmentedControl"
import { CardForm, MetricStrip, Sheet, type Metric } from "../components/ui/Sheet"
import { Field, FieldError, FieldGrid, Select, TextField } from "../components/ui/TextField"
import { buildSearchParams } from "../lib/searchParams"
import type { Currency } from "./recurring-rule"
import { trySetStorageItem } from "../lib/storage"

type ForecastProjection = components["schemas"]["ForecastProjectionOut"]

type MonthlyDelta = Array<{ month: string; delta_end_balance_cents: number }>

type ScenarioResponse = ForecastProjection & {
  baseline: ForecastProjection
  impact: {
    final_delta_cents: number
    monthly_delta: MonthlyDelta
    by_modification: Array<{ index: number; final_delta_cents: number; monthly_delta: MonthlyDelta }>
  }
}

type RuleRow = { id: number; name: string | null; type: "income" | "expense"; currency_code: Currency; amount_cents: number }
type CategoryRow = { id: number; name: string; type: "income" | "expense" }
type RecurringResponse = { rules: RuleRow[]; categories: CategoryRow[] }

type Direction = "income" | "expense"
type Interval = "monthly" | "yearly" | "weekly"

type ScenarioModification =
  | { id: string; type: "remove_rule"; rule_id: number }
  | { id: string; type: "add_rule"; name: string; tx_type: Direction; amount_cents: number; interval: Interval }
  | { id: string; type: "modify_rule"; rule_id: number; new_amount_cents: number; effective_month: string }
  | { id: string; type: "one_time"; name: string; tx_type: Direction; amount_cents: number; month: string }
  | { id: string; type: "adjust_category"; category_id: number; new_monthly_cents: number }

type ModificationType = ScenarioModification["type"]

type Horizon = "3" | "6" | "12"
type Mode = "recurring" | "full"

const KINDS: Array<{ type: ModificationType; label: string; icon: Icon }> = [
  { type: "remove_rule", label: t("Remove a recurring rule"), icon: MinusCircleIcon },
  { type: "add_rule", label: t("Add a recurring rule"), icon: PlusCircleIcon },
  { type: "modify_rule", label: t("Change a recurring rule"), icon: PencilSimpleIcon },
  { type: "one_time", label: t("One-time event"), icon: CalendarDotIcon },
  { type: "adjust_category", label: t("Category estimate"), icon: SlidersHorizontalIcon },
]
const KIND_ICON = Object.fromEntries(KINDS.map((kind) => [kind.type, kind.icon])) as Record<ModificationType, Icon>
const CURRENCY_SYMBOL: Record<Currency, string> = { EUR: "€", USD: "$" }
const MAX_ADJUSTMENTS = 50
const INTERVAL_TEXT: Record<Interval, string> = { monthly: t("per month"), yearly: t("per year"), weekly: t("per week") }

const SHORT_MONTH = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short", timeZone: "UTC" })
const MONTH_YEAR = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short", year: "numeric", timeZone: "UTC" })

const ADJUSTMENT_COLUMNS = "18px minmax(0, 1fr) 28px"
const ADJUSTMENTS_KEY = "ew.whatIf.adjustments"

function readAdjustments(): ScenarioModification[] {
  try {
    const stored: unknown = JSON.parse(window.sessionStorage.getItem(ADJUSTMENTS_KEY) ?? "[]")
    return Array.isArray(stored) ? (stored as ScenarioModification[]) : []
  } catch {
    return []
  }
}

function storeAdjustments(modifications: ScenarioModification[]) {
  trySetStorageItem("sessionStorage", ADJUSTMENTS_KEY, JSON.stringify(modifications))
}

function monthDate(month: string): Date {
  return new Date(`${month}-01T00:00:00Z`)
}

function newId(): string {
  return `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
}

function nextMonthValue(): string {
  const now = new Date()
  const value = new Date(now.getFullYear(), now.getMonth() + 1, 1)
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, "0")}`
}

function requestModification(mod: ScenarioModification) {
  switch (mod.type) {
    case "remove_rule":
      return { type: mod.type, rule_id: mod.rule_id }
    case "add_rule":
      return { type: mod.type, name: mod.name, tx_type: mod.tx_type, amount_cents: mod.amount_cents, interval: mod.interval }
    case "modify_rule":
      return { type: mod.type, rule_id: mod.rule_id, new_amount_cents: mod.new_amount_cents, effective_month: mod.effective_month }
    case "one_time":
      return { type: mod.type, name: mod.name, tx_type: mod.tx_type, amount_cents: mod.amount_cents, month: mod.month }
    case "adjust_category":
      return { type: mod.type, category_id: mod.category_id, new_monthly_cents: mod.new_monthly_cents }
  }
}

function monthlyChange(deltas: MonthlyDelta): number[] {
  return deltas.map((row, index) => row.delta_end_balance_cents - (index ? deltas[index - 1].delta_end_balance_cents : 0))
}

function ChangeCell({ cents }: { cents: number }) {
  return (
    <Cell align="right" hide="narrow" tone={cents ? undefined : "faint"}>
      {cents ? <Amount cents={cents} kind="signed" decimals={false} tone={cents > 0 ? "income" : undefined} /> : "–"}
    </Cell>
  )
}

function AdjustmentForm({
  type,
  rules,
  categories,
  full,
  onTypeChange,
  onAdd,
  onCancel,
}: {
  type: ModificationType
  full: boolean
  rules: RuleRow[]
  categories: CategoryRow[]
  onTypeChange: (type: ModificationType) => void
  onAdd: (modification: ScenarioModification) => void
  onCancel: () => void
}) {
  useRedrawOnPrivacyChange()
  const [ruleId, setRuleId] = useState("")
  const [categoryId, setCategoryId] = useState("")
  const [name, setName] = useState("")
  const [direction, setDirection] = useState<Direction>("expense")
  const [repeat, setRepeat] = useState<Interval>("monthly")
  const [amount, setAmount] = useState("")
  const [month, setMonth] = useState(nextMonthValue)
  const [error, setError] = useState("")
  const typeSelect = useCallback((select: HTMLSelectElement | null) => {
    select?.closest("form")?.scrollIntoView({ block: "nearest" })
    select?.focus({ preventScroll: true })
  }, [])

  const submit = () => {
    if (full) return setError(t("A scenario can have up to {MAXADJUSTMENTS} adjustments.", { MAXADJUSTMENTS: MAX_ADJUSTMENTS }))
    if (currency !== "EUR" && amount.includes("€")) return setError(t("Enter the amount in {currency}.", { currency }))
    const cents = parseAmountCents(amount, currency)
    if (type === "remove_rule") {
      if (!ruleId) return setError(t("Select a rule to remove."))
      return onAdd({ id: newId(), type, rule_id: Number(ruleId) })
    }
    if (type === "add_rule") {
      if (!name.trim() || cents === null) return setError(t("Enter a valid name and amount."))
      return onAdd({ id: newId(), type, name: name.trim(), tx_type: direction, amount_cents: cents, interval: repeat })
    }
    if (type === "modify_rule") {
      if (!ruleId || cents === null) return setError(t("Select a rule, month, and valid amount."))
      return onAdd({ id: newId(), type, rule_id: Number(ruleId), new_amount_cents: cents, effective_month: month })
    }
    if (type === "one_time") {
      if (!name.trim() || cents === null) return setError(t("Enter a valid name, month, and amount."))
      return onAdd({ id: newId(), type, name: name.trim(), tx_type: direction, amount_cents: cents, month })
    }
    if (!categoryId || cents === null) return setError(t("Select a category and valid monthly estimate."))
    onAdd({ id: newId(), type, category_id: Number(categoryId), new_monthly_cents: cents })
  }

  const ruleSelect = (
    <Select value={ruleId} onChange={(event) => setRuleId(event.target.value)}>
      <option value="">{t("Select rule…")}</option>
      {rules.map((rule) => (
        <option key={rule.id} value={rule.id}>
          {rule.name || t("Recurring rule")} (
          {formatAmountPrivate(rule.amount_cents, rule.type === "income" ? "income" : "expense", true, CURRENCY_SYMBOL[rule.currency_code])})
        </option>
      ))}
    </Select>
  )
  const currency = type === "modify_rule" ? (rules.find((rule) => String(rule.id) === ruleId)?.currency_code ?? "EUR") : "EUR"
  const amountField = (label: string) => (
    <Field label={label}>
      <TextField
        value={amount}
        onChange={(event) => setAmount(event.target.value)}
        inputMode="decimal"
        placeholder="0,00"
        suffix={CURRENCY_SYMBOL[currency]}
      />
    </Field>
  )
  const directionField = (
    <Field label={t("Type")}>
      <SegmentedControl
        label={t("Type")}
        value={direction}
        options={[
          { value: "expense", label: t("Expense") },
          { value: "income", label: t("Income") },
        ]}
        onChange={setDirection}
      />
    </Field>
  )

  return (
    <CardForm onSubmit={submit}>
      <FieldGrid narrow>
        <Field label={t("Adjustment")}>
          <Select ref={typeSelect} value={type} onChange={(event) => onTypeChange(event.target.value as ModificationType)}>
            {KINDS.map((kind) => (
              <option key={kind.type} value={kind.type}>
                {kind.label}
              </option>
            ))}
          </Select>
        </Field>
        {type === "remove_rule" ? <Field label={t("Rule")}>{ruleSelect}</Field> : null}
        {type === "add_rule" || type === "one_time" ? (
          <>
            <Field label={t("Name")}>
              <TextField value={name} onChange={(event) => setName(event.target.value)} />
            </Field>
            {directionField}
          </>
        ) : null}
        {type === "add_rule" ? (
          <>
            <Field label={t("Repeats")}>
              <Select value={repeat} onChange={(event) => setRepeat(event.target.value as Interval)}>
                <option value="monthly">{t("Monthly")}</option>
                <option value="yearly">{t("Yearly")}</option>
                <option value="weekly">{t("Weekly")}</option>
              </Select>
            </Field>
            {amountField(t("Amount"))}
          </>
        ) : null}
        {type === "modify_rule" ? (
          <>
            <Field label={t("Rule")}>{ruleSelect}</Field>
            {amountField(t("New amount"))}
            <Field label={t("From")}>
              <MonthPicker value={month} onChange={setMonth} />
            </Field>
          </>
        ) : null}
        {type === "one_time" ? (
          <>
            {amountField(t("Amount"))}
            <Field label={t("Month")}>
              <MonthPicker value={month} onChange={setMonth} />
            </Field>
          </>
        ) : null}
        {type === "adjust_category" ? (
          <>
            <Field label={t("Category")}>
              <Select value={categoryId} onChange={(event) => setCategoryId(event.target.value)}>
                <option value="">{t("Select category…")}</option>
                {categories.map((category) => (
                  <option key={category.id} value={category.id}>
                    {categoryLabel(category.name)}
                  </option>
                ))}
              </Select>
            </Field>
            {amountField(t("Per month"))}
          </>
        ) : null}
      </FieldGrid>
      {error ? <FieldError>{error}</FieldError> : null}
      <PopoverActions>
        <Button variant="ghost" onClick={onCancel}>{t("Cancel")}</Button>
        <Button variant="primary" type="submit">{t("Add")}</Button>
      </PopoverActions>
    </CardForm>
  )
}

function scenarioParams(searchParams: URLSearchParams): { horizon: Horizon; mode: Mode } {
  const horizonParam = searchParams.get("horizon")
  const horizon: Horizon = horizonParam === "3" || horizonParam === "12" ? horizonParam : "6"
  const mode: Mode = searchParams.get("mode")?.toLowerCase() === "recurring" ? "recurring" : "full"
  return { horizon, mode }
}

function ScenarioViewRow({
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
        label={t("Scenario horizon")}
        value={horizon}
        options={[
          { value: "3", label: isDesktop ? "3 months" : "3M" },
          { value: "6", label: isDesktop ? "6 months" : "6M" },
          { value: "12", label: isDesktop ? "12 months" : "12M" },
        ]}
        onChange={(next) => onChange({ horizon: next })}
      />
      <SegmentedControl
        label={t("Scenario model")}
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

function describeModification(row: ScenarioModification, rules: RuleRow[], expenseCategories: CategoryRow[]): ReactNode {
  const ruleName = (id: number) => rules.find((rule) => rule.id === id)?.name || "rule"
  switch (row.type) {
    case "remove_rule":
      return t("Cancel {value}", { value: ruleName(row.rule_id) })
    case "add_rule":
      return (
        <>
          {row.name} {t("at")} <Amount cents={row.amount_cents} kind={row.tx_type} decimals={false} /> {INTERVAL_TEXT[row.interval]}
        </>
      )
    case "modify_rule":
      return (
        <>
          {ruleName(row.rule_id)}{" "}
          <Amount
            cents={row.new_amount_cents}
            decimals={false}
            currency={rules.find((rule) => rule.id === row.rule_id)?.currency_code}
          />{" "}{t("from")}{" "}
          {MONTH_YEAR.format(monthDate(row.effective_month))}
        </>
      )
    case "one_time":
      return t("{name} in {month}", { name: row.name, month: MONTH_YEAR.format(monthDate(row.month)) })
    case "adjust_category":
      return (
        <>
          {categoryLabel(expenseCategories.find((category) => category.id === row.category_id)?.name) ?? t("Category")} {t("at")}{" "}
          <Amount cents={row.new_monthly_cents} decimals={false} /> {t("per month")}</>
      )
  }
}

function scenarioMetrics(
  base: ForecastProjection,
  result: { result: ScenarioResponse; adjustments: ScenarioModification[] } | undefined,
  horizon: Horizon,
  lastName: string | null,
): Metric[] {
  const difference = result?.result.impact.final_delta_cents ?? null
  return [
    {
      label: lastName ? t("Baseline in {lastName}", { lastName }) : t("Baseline"),
      value: <Amount cents={base.summary.projected_balance_cents} decimals={false} />,
    },
    {
      label: lastName ? t("Scenario in {lastName}", { lastName }) : t("Scenario"),
      value: <Amount cents={result?.result.summary.projected_balance_cents ?? base.summary.projected_balance_cents} decimals={false} />,
      detail: result
        ? (result.adjustments.length === 1 ? t("after {count} adjustment", { count: result.adjustments.length }) : t("after {count} adjustments", { count: result.adjustments.length }))
        : undefined,
    },
    {
      label: t("Difference"),
      value:
        difference === null ? (
          t("No changes")
        ) : (
          <Amount cents={difference} kind="signed" decimals={false} tone={difference > 0 ? "income" : undefined} />
        ),
      detail: t("over {horizon} months", { horizon }),
    },
  ]
}

function AdjustmentsSheet({
  modifications,
  draft,
  rules,
  categories,
  scenarioFailed,
  onDraftChange,
  onAdd,
  onModificationsChange,
}: {
  modifications: ScenarioModification[]
  draft: ModificationType | null
  rules: RuleRow[]
  categories: CategoryRow[]
  scenarioFailed: boolean
  onDraftChange: (type: ModificationType | null) => void
  onAdd: (modification: ScenarioModification) => void
  onModificationsChange: (next: ScenarioModification[]) => void
}) {
  const isDesktop = useIsDesktop()
  return (
    <Sheet
      title={t("Adjustments")}
      meta={modifications.length || undefined}
      actions={
        <Menu label={t("Add adjustment")} trigger={<Button variant="quiet" icon={PlusIcon}>{t("Add")}</Button>}>
          {KINDS.map((kind) => (
            <MenuItem key={kind.type} icon={kind.icon} onSelect={() => onDraftChange(kind.type)}>
              {kind.label}
            </MenuItem>
          ))}
        </Menu>
      }
    >
      {draft ? (
        <AdjustmentForm
          key={draft}
          type={draft}
          rules={rules}
          categories={categories}
          full={modifications.length >= MAX_ADJUSTMENTS}
          onTypeChange={onDraftChange}
          onAdd={onAdd}
          onCancel={() => onDraftChange(null)}
        />
      ) : null}
      {scenarioFailed ? (
        <Status icon={WarningIcon} tone="bad">{t("Unable to calculate this scenario.")}</Status>
      ) : null}
      {modifications.length ? (
        <List flat label={t("Adjustments")}>
          {modifications.map((row) => (
            <Row key={row.id} columns={ADJUSTMENT_COLUMNS}>
              <IconGlyph icon={KIND_ICON[row.type]} />
              <Cell wrap>{describeModification(row, rules, categories)}</Cell>
              <RowActions reveal={isDesktop}>
                <IconButton
                  icon={XIcon}
                  label={t("Remove adjustment")}
                  size="small"
                  onClick={() => onModificationsChange(modifications.filter((entry) => entry.id !== row.id))}
                />
              </RowActions>
            </Row>
          ))}
        </List>
      ) : draft ? null : (
        <EmptyState inline>{t("No adjustments")}</EmptyState>
      )}
    </Sheet>
  )
}

function ImpactTable({
  months,
  impact,
  adjustments,
  describe,
}: {
  months: ForecastProjection["months"]
  impact: ScenarioResponse["impact"]
  adjustments: ScenarioModification[]
  describe: (row: ScenarioModification) => ReactNode
}) {
  const impactMonth = (month: string, index: number) => {
    const date = monthDate(month)
    if (index) return SHORT_MONTH.format(date)
    return `${SHORT_MONTH.format(new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth() - 1, 1)))}–${SHORT_MONTH.format(date)}`
  }
  const wideImpact = months.length > 6
  const impactColumns: Columns = {
    columns: wideImpact
      ? `minmax(160px, 1fr) repeat(${months.length}, 80px) 104px`
      : `minmax(48px, 1fr) repeat(${months.length}, minmax(80px, 88px)) 104px`,
    narrowColumns: "minmax(0, 1fr) 104px",
  }
  const impactMinWidth = wideImpact ? 28 + 160 + months.length * (80 + 12) + 12 + 104 : undefined
  return (
    <List scroll={false} label={t("Impact by adjustment")} minWidth={impactMinWidth}>
      <ListHead {...impactColumns}>
        <span>{t("Adjustment")}</span>
        {months.map((row, index) => (
          <Cell key={row.month} align="right" hide="narrow">
            {impactMonth(row.month, index)}
          </Cell>
        ))}
        <Cell align="right">{t("Total")}</Cell>
      </ListHead>
      {impact.by_modification.map((row) => (
        <Row key={row.index} {...impactColumns}>
          <Cell>{adjustments[row.index] ? describe(adjustments[row.index]) : null}</Cell>
          {monthlyChange(row.monthly_delta).map((cents, index) => <ChangeCell key={index} cents={cents} />)}
          <Cell align="right" strong>
            <Amount cents={row.final_delta_cents} kind="signed" decimals={false} />
          </Cell>
        </Row>
      ))}
      {impact.by_modification.length > 1 ? (
        <Row {...impactColumns}>
          <Cell strong>{t("Total")}</Cell>
          {monthlyChange(impact.monthly_delta).map((cents, index) => <ChangeCell key={index} cents={cents} />)}
          <Cell align="right" strong>
            <Amount
              cents={impact.final_delta_cents}
              kind="signed"
              decimals={false}
              tone={impact.final_delta_cents > 0 ? "income" : undefined}
            />
          </Cell>
        </Row>
      ) : null}
    </List>
  )
}

function ScenariosPage() {
  const isDesktop = useIsDesktop()
  const [searchParams, setSearchParams] = useSearchParams()
  const [modifications, setModificationsState] = useState<ScenarioModification[]>(readAdjustments)
  const setModifications = (next: ScenarioModification[]) => {
    setModificationsState(next)
    storeAdjustments(next)
  }
  const [draft, setDraft] = useState<ModificationType | null>(null)

  const { horizon, mode } = scenarioParams(searchParams)

  const recurring = useQuery({
    queryKey: ["recurring"],
    queryFn: () => apiFetch<RecurringResponse>("/api/recurring"),
  })
  const baseline = useQuery({
    queryKey: ["forecast", "baseline", Number(horizon), mode],
    queryFn: () => apiFetch<ForecastProjection>(`/api/forecast?horizon=${horizon}&mode=${mode}`),
  })
  const requested = modifications.map(requestModification)
  const scenario = useQuery({
    queryKey: ["forecast", "scenario", Number(horizon), mode, JSON.stringify(requested)],
    queryFn: async () => ({
      result: await apiFetch<ScenarioResponse>(`/api/forecast/scenario?mode=${mode}`, {
        method: "POST",
        body: JSON.stringify({ horizon: Number(horizon), modifications: requested }),
      }),
      adjustments: modifications,
    }),
    enabled: modifications.length > 0,
    placeholderData: keepPreviousData,
  })

  const update = (values: Record<string, string | null>) => setSearchParams(buildSearchParams(searchParams, values))
  const actions = (
    <Menu label={t("More actions")} trigger={<IconButton icon={DotsThreeIcon} label={t("More actions")} />}>
      <MenuItem
        icon={EraserIcon}
        danger
        disabled={!modifications.length}
        onSelect={() => {
          setModifications([])
          setDraft(null)
        }}
      >{t("Clear all adjustments")}</MenuItem>
    </Menu>
  )
  const viewRow = <ScenarioViewRow horizon={horizon} mode={mode} onChange={update} />
  if (baseline.isLoading) {
    return (
      <Panel title={t("What If")} actions={actions} viewRow={viewRow}>
        <LoadingBody label={t("Loading scenarios…")} />
      </Panel>
    )
  }
  if (baseline.error || !baseline.data) {
    return (
      <Panel title={t("What If")} actions={actions} viewRow={viewRow}>
        <ErrorBody message={t("Unable to load scenario simulator.")} />
      </Panel>
    )
  }

  const rules = recurring.data?.rules ?? []
  const expenseCategories = recurring.data?.categories.filter((row) => row.type === "expense") ?? []

  const describe = (row: ScenarioModification) => describeModification(row, rules, expenseCategories)

  const result = modifications.length ? scenario.data : undefined
  const base = result?.result.baseline ?? baseline.data
  const months = base.months
  const lastMonth = months[months.length - 1]
  const baselineValues = [base.start_balance_cents, ...months.map((row) => row.end_balance_cents)]
  const scenarioValues = result
    ? [result.result.start_balance_cents, ...result.result.months.map((row) => row.end_balance_cents)]
    : null

  const labels = [
    t("Today"),
    ...months.map((row, index) =>
      (isDesktop && (index === 0 || row.month.endsWith("-01")) ? MONTH_YEAR : SHORT_MONTH).format(monthDate(row.month))
    ),
  ]
  const monthName = (index: number) => (index === 0 ? t("Today") : MONTH_YEAR.format(monthDate(months[index - 1].month)))
  const lastName = lastMonth ? MONTH_YEAR.format(monthDate(lastMonth.month)) : null

  const metrics = scenarioMetrics(base, result, horizon, lastName)

  const legend: LegendEntry[] = scenarioValues
    ? [
        { key: "scenario", label: t("Scenario"), color: "var(--ink)", mark: "line" },
        { key: "baseline", label: t("Baseline"), color: "var(--ink-3)", mark: "dash" },
        { key: "difference", label: t("Difference"), color: "var(--band)", mark: "area" },
      ]
    : [{ key: "baseline", label: t("Baseline"), color: "var(--ink)", mark: "line" }]

  const impact = result?.result.impact

  const addModification = (modification: ScenarioModification) => {
    setModifications([...modifications, modification])
    setDraft(null)
  }

  const adjustments = (
    <AdjustmentsSheet
      modifications={modifications}
      draft={draft}
      rules={rules}
      categories={expenseCategories}
      scenarioFailed={scenario.isError}
      onDraftChange={setDraft}
      onAdd={addModification}
      onModificationsChange={setModifications}
    />
  )

  return (
    <Panel
      title={t("What If")}
      layout="fill"
      actions={actions}
      viewRow={viewRow}
    >
      <AsideLayout
        aside={adjustments}
        main={
          <>
            <MetricStrip metrics={metrics} />
            <ChartCard
              title={t("Balance")}
              meta={scenario.isFetching ? t("Updating…") : undefined}
              legend={legend}
              table={
                <ChartTable
                  label={t("Scenario and baseline balance by month")}
                  columns={scenarioValues ? [t("Month"), t("Scenario"), t("Baseline"), t("Difference")] : [t("Month"), t("Baseline")]}
                  rows={labels.map((_, index) => ({
                    key: String(index),
                    cells: scenarioValues
                      ? [
                          monthName(index),
                          <Amount cents={scenarioValues[index]} />,
                          <Amount cents={baselineValues[index]} />,
                          <Amount cents={scenarioValues[index] - baselineValues[index]} kind="signed" />,
                        ]
                      : [monthName(index), <Amount cents={baselineValues[index]} />],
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
                  series={
                    scenarioValues
                      ? [
                          { key: "baseline", values: baselineValues, color: "var(--ink-3)", dash: true, width: 1.25 },
                          { key: "scenario", values: scenarioValues },
                        ]
                      : [{ key: "baseline", values: baselineValues }]
                  }
                  bands={
                    scenarioValues
                      ? [
                          {
                            key: "difference",
                            lo: baselineValues.map((value, index) => Math.min(value, scenarioValues[index])),
                            hi: baselineValues.map((value, index) => Math.max(value, scenarioValues[index])),
                          },
                        ]
                      : []
                  }
                  tooltip={(index) => (
                    <ChartTooltip
                      title={monthName(index)}
                      rows={
                        scenarioValues
                          ? [
                              {
                                key: "scenario",
                                label: t("Scenario"),
                                value: <Amount cents={scenarioValues[index]} />,
                                color: "var(--ink)",
                                mark: "line",
                              },
                              {
                                key: "baseline",
                                label: t("Baseline"),
                                value: <Amount cents={baselineValues[index]} />,
                                color: "var(--ink-3)",
                                mark: "dash",
                              },
                              {
                                key: "difference",
                                label: t("Difference"),
                                value: <Amount cents={scenarioValues[index] - baselineValues[index]} kind="signed" />,
                                color: "var(--band)",
                                mark: "area",
                              },
                            ]
                          : [{ key: "baseline", label: t("Baseline"), value: <Amount cents={baselineValues[index]} /> }]
                      }
                    />
                  )}
                />
              )}
            </ChartCard>
            {impact && result ? <ImpactTable months={months} impact={impact} adjustments={result.adjustments} describe={describe} /> : null}
          </>
        }
      />
    </Panel>
  )
}

export default ScenariosPage
