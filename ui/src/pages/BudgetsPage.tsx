import { useState, type FormEvent } from "react"
import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query"
import type { Icon } from "@phosphor-icons/react"
import { ArrowCounterClockwiseIcon } from "@phosphor-icons/react/ArrowCounterClockwise"
import { CalendarBlankIcon } from "@phosphor-icons/react/CalendarBlank"
import { CalendarSlashIcon } from "@phosphor-icons/react/CalendarSlash"
import { ClockCounterClockwiseIcon } from "@phosphor-icons/react/ClockCounterClockwise"
import { DotsThreeIcon } from "@phosphor-icons/react/DotsThree"
import { PencilSimpleIcon } from "@phosphor-icons/react/PencilSimple"
import { PlusIcon } from "@phosphor-icons/react/Plus"
import { ShapesIcon } from "@phosphor-icons/react/Shapes"
import { SlidersHorizontalIcon } from "@phosphor-icons/react/SlidersHorizontal"
import { TargetIcon } from "@phosphor-icons/react/Target"
import { TrashIcon } from "@phosphor-icons/react/Trash"
import { useSearchParams } from "react-router-dom"
import { apiFetch, getApiErrorMessage } from "../app/api"
import type { components } from "../app/api-schema"
import type { TagsResponse } from "../app/api-types"
import { formatAmountPrivate, formatPercent } from "../app/format"
import { amountInput, dayLabel, parseAmountCents, shortDateLabel } from "../app/transactions"
import { usePrivacy } from "../app/privacy"
import { confirmDialog } from "../components/confirm"
import { Amount } from "../components/ui/Amount"
import { Button, IconButton } from "../components/ui/Button"
import { CategoryGlyph } from "../components/ui/CategoryGlyph"
import { ChartCard, ChartTable, ChartTooltip, type ChartFocus, type LegendEntry } from "../components/ui/ChartCard"
import { BudgetBar, ChartLoading, LineChart } from "../components/ui/Charts"
import { Combobox } from "../components/ui/Combobox"
import { DayBand } from "../components/ui/DayBand"
import { EmptyState } from "../components/ui/EmptyState"
import { EntryAmount, EntryChips, EntryDialog } from "../components/ui/EntryDialog"
import { useIsDesktop } from "../components/ui/layout-state"
import { Cell, List, Row, RowActions, RowFlags, type Columns } from "../components/ui/LedgerRow"
import { Menu, MenuItem, MenuSeparator } from "../components/ui/Menu"
import { ErrorBody, LoadingBody, Panel, ViewRow } from "../components/ui/Panel"
import { Peek, PeekHeadline, PeekLayout, PeekSection } from "../components/ui/Peek"
import { MonthPicker } from "../components/ui/PeriodControl"
import { Pill } from "../components/ui/Pill"
import { Popover, PopoverActions } from "../components/ui/Popover"
import { Property, PropertyButton, PropertyList } from "../components/ui/PropertyList"
import { RadioField, RadioGroup } from "../components/ui/Radio"
import { SegmentedControl } from "../components/ui/SegmentedControl"
import { MetricStrip, Sheet, type Metric } from "../components/ui/Sheet"
import { Field, FieldGrid, TextField } from "../components/ui/TextField"
import { Tooltip } from "../components/ui/Tooltip"
import { buildSearchParams } from "../lib/searchParams"
import { overPace } from "./budget-pace"

type BudgetRow = {
  scope_category_id: number | null
  scope_label: string
  amount_cents: number
  source: string
  source_id: number
}

type BudgetProgressRow = {
  scope_category_id: number | null
  spent_cents: number
  remaining_cents: number
  velocity_ratio: number
  daily_remaining_cents: number
  projected_total_cents: number
  days_elapsed: number
  days_remaining: number
}

type BudgetTemplateRow = components["schemas"]["BudgetTemplateRowOut"]

type BudgetCategory = components["schemas"]["BudgetCategoryOut"]

type BudgetResponse = {
  month_value: string
  budgets: BudgetRow[]
  progress: BudgetProgressRow[]
  categories: BudgetCategory[]
  templates: BudgetTemplateRow[]
  year_value: number
  yearly_budgets: BudgetRow[]
  yearly_spent: Array<{ scope_category_id: number | null; spent_cents: number }>
}

type BurndownResponse = {
  budget_amount_cents: number
  days_in_month: number
  daily_series: Array<{ day: number; cumulative_cents: number }>
  compare_daily_series: Array<{ day: number; cumulative_cents: number }>
  top_spending_days: Array<{
    day: number
    date?: string
    total_cents: number
    transactions: Array<{ id: number; title: string; amount_cents: number }>
  }>
}

type Frequency = "monthly" | "yearly"
type Kind = "month" | "year"
type BudgetRequest =
  | { path: "/api/budgets/overrides"; body: components["schemas"]["BudgetOverrideIn"] }
  | { path: "/api/budgets/templates"; body: components["schemas"]["BudgetTemplateIn"] }
  | { path: "/api/budgets/templates/apply-from"; body: components["schemas"]["BudgetTemplateApplyFromIn"] }

const MONTH_LONG = new Intl.DateTimeFormat("en-GB", { month: "long", year: "numeric", timeZone: "UTC" })
const MONTH_SHORT = new Intl.DateTimeFormat("en-US", { month: "short", year: "numeric", timeZone: "UTC" })

const BUDGET_COLUMNS: Columns = {
  columns: "18px minmax(0, 1fr) 16px minmax(80px, 220px) 150px 120px",
  narrowColumns: "18px minmax(0, 1fr) 72px 104px",
  // The bar narrows, so the name keeps its room; the amounts keep one column, so the bars line up.
  tightColumns: "18px minmax(0, 1fr) 40px 104px",
  mobileColumns: "18px minmax(0, 2fr) minmax(40px, 1fr) 104px",
}
const INACTIVE_COLUMNS: Columns = {
  columns: "18px minmax(0, 1fr) 28px",
}
const TOP_DAY_COLUMNS = "96px minmax(0, 1fr) auto"
const EMPTY_BAND_COLUMNS = "18px minmax(0, 1fr)"

function monthDate(month: string): Date {
  const [year, index] = month.split("-").map(Number)
  return new Date(Date.UTC(year, index - 1, 1))
}

function shiftMonth(month: string, delta: number): string {
  const date = monthDate(month)
  return new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + delta, 1)).toISOString().slice(0, 7)
}

function currentMonth(now: Date): string {
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`
}

function monthDays(month: string): number {
  const date = monthDate(month)
  return new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + 1, 0)).getUTCDate()
}

// Days of the month that have passed: all of a past month, none of a future one.
function daysElapsed(month: string, now: Date): number {
  const today = currentMonth(now)
  return month < today ? monthDays(month) : month > today ? 0 : now.getDate()
}

function scopeKey(categoryId: number | null): string {
  return categoryId === null ? "overall" : String(categoryId)
}

// The active template per scope: the latest one that covers `day`.
function activeTemplates(templates: BudgetTemplateRow[], frequency: Frequency, day: string): Map<string, BudgetTemplateRow> {
  const active = new Map<string, BudgetTemplateRow>()
  for (const template of templates
    .filter((row) => row.frequency === frequency && row.starts_on <= day && (!row.ends_on || row.ends_on >= day))
    .sort((left, right) => right.starts_on.localeCompare(left.starts_on))) {
    const key = scopeKey(template.category?.id ?? null)
    if (!active.has(key)) active.set(key, template)
  }
  return active
}

function useBurndown(month: string, scope: string | null, compare: boolean) {
  return useQuery({
    queryKey: ["budgets", "burndown", month, scope, compare],
    enabled: scope !== null,
    queryFn: () =>
      apiFetch<BurndownResponse>(
        `/api/budgets/burndown?month=${month}&scope=${scope}${compare ? `&compare_month=${shiftMonth(month, -1)}` : ""}`
      ),
  })
}

// Budgets also show on the Dashboard and in the Insights budget history.
function invalidateBudgetViews(queryClient: QueryClient) {
  for (const key of ["budgets", "dashboard", "insights"]) {
    void queryClient.invalidateQueries({ queryKey: [key] })
  }
}

function useSaveBudget(onSaved: () => void, onFailed: (message: string) => void) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (request: BudgetRequest) => apiFetch(request.path, { method: "POST", body: JSON.stringify(request.body) }),
    onSuccess: () => {
      onSaved()
      invalidateBudgetViews(queryClient)
    },
    onError: (error) => onFailed(getApiErrorMessage(error, "Could not save the budget.")),
  })
}

// Cumulative spending by day against the budget, with the previous month when compared. While the
// month runs, a dashed line leads from today's spending to the projected month total; the days
// between only draw the line, so the tooltip and table show the projection on the last day alone.
function paceLines(data: BurndownResponse, elapsed: number, projected: number | null) {
  const days = Array.from({ length: data.days_in_month }, (_, index) => index + 1)
  const actual = new Map(data.daily_series.map((row) => [row.day, row.cumulative_cents]))
  const previous = new Map(data.compare_daily_series.map((row) => [row.day, row.cumulative_cents]))
  const today = actual.get(elapsed)
  const remaining = data.days_in_month - elapsed
  return {
    days,
    budget: days.map(() => data.budget_amount_cents),
    actual: days.map((day) => (day <= elapsed ? (actual.get(day) ?? null) : null)),
    projection:
      projected !== null && today !== undefined && remaining > 0
        ? days.map((day) => (day < elapsed ? null : today + ((projected - today) * (day - elapsed)) / remaining))
        : [],
    previous: data.compare_daily_series.length ? days.map((day) => previous.get(day) ?? null) : [],
  }
}

function PaceChart({
  data,
  month,
  elapsed,
  projected,
  height,
  xEvery,
  focus,
}: {
  data: BurndownResponse
  month: string
  elapsed: number
  // The projected month total while the month runs, else null.
  projected: number | null
  height: number
  xEvery: number
  focus?: ChartFocus
}) {
  const lines = paceLines(data, elapsed, projected)
  const start = monthDate(month)
  const dayDate = (day: number) => new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth(), day))
  const last = data.days_in_month - 1
  return (
    <LineChart
      labels={lines.days.map(String)}
      height={height}
      xEvery={xEvery}
      mark={elapsed > 0 && elapsed < data.days_in_month ? elapsed - 1 : undefined}
      idle={elapsed > 0 ? elapsed - 1 : undefined}
      focus={focus}
      series={[
        { key: "budget", values: lines.budget, color: "var(--ink-3)", dash: true, width: 1.25 },
        ...(lines.previous.length ? [{ key: "previous", values: lines.previous, color: "var(--ink-3)", width: 1.25 }] : []),
        ...(lines.projection.length ? [{ key: "projected", values: lines.projection, dash: true }] : []),
        { key: "actual", values: lines.actual },
      ]}
      tooltip={(index) => (
        <ChartTooltip
          title={shortDateLabel(dayDate(index + 1).toISOString().slice(0, 10))}
          rows={[
            ...(lines.actual[index] !== null
              ? [{ key: "actual", label: "Actual", value: <Amount cents={lines.actual[index]} decimals={false} />, color: "var(--ink)", mark: "line" as const }]
              : []),
            ...(projected !== null && lines.projection.length && index === last
              ? [{ key: "projected", label: "Projected", value: <Amount cents={projected} decimals={false} />, color: "var(--ink)", mark: "dash" as const }]
              : []),
            { key: "budget", label: "Budget", value: <Amount cents={data.budget_amount_cents} decimals={false} />, color: "var(--ink-3)", mark: "dash" },
            ...(lines.previous[index] != null
              ? [{ key: "previous", label: "Previous month", value: <Amount cents={lines.previous[index]} decimals={false} />, color: "var(--ink-3)", mark: "line" as const }]
              : []),
          ]}
        />
      )}
    />
  )
}

function OverallPace({
  month,
  elapsed,
  projected,
  onEdit,
}: {
  month: string
  elapsed: number
  projected: number | null
  onEdit: () => void
}) {
  const isDesktop = useIsDesktop()
  const [compare, setCompare] = useState(false)
  const burndown = useBurndown(month, "overall", compare)
  const lines = burndown.data ? paceLines(burndown.data, elapsed, projected) : null
  const legend: LegendEntry[] = [
    ...(elapsed > 0 ? [{ key: "actual", label: "Actual", color: "var(--ink)", mark: "line" as const }] : []),
    ...(lines?.projection.length ? [{ key: "projected", label: "Projected", color: "var(--ink)", mark: "dash" as const }] : []),
    { key: "budget", label: "Budget", color: "var(--ink-3)", mark: "dash" },
    ...(lines?.previous.length ? [{ key: "previous", label: "Previous month", color: "var(--ink-3)", mark: "line" as const }] : []),
  ]
  return (
    <ChartCard
      title="Overall pace"
      menu={
        <>
          <MenuItem icon={ClockCounterClockwiseIcon} checked={compare} onSelect={() => setCompare(!compare)}>
            Compare previous month
          </MenuItem>
          <MenuSeparator />
          <MenuItem icon={PencilSimpleIcon} onSelect={onEdit}>
            Edit overall budget
          </MenuItem>
        </>
      }
      legend={legend}
      empty={burndown.isError ? "The pace chart is unavailable" : undefined}
      table={
        lines && burndown.data ? (
          <ChartTable
            label="Overall pace by day"
            columns={[
              "Day",
              "Actual",
              ...(lines.projection.length ? ["Projected"] : []),
              "Budget",
              ...(lines.previous.length ? ["Previous month"] : []),
            ]}
            rows={lines.days.map((day, index) => ({
              key: String(day),
              cells: [
                String(day),
                lines.actual[index] === null ? "–" : <Amount cents={lines.actual[index]} />,
                ...(lines.projection.length
                  ? [projected !== null && index === lines.days.length - 1 ? <Amount cents={projected} /> : "–"]
                  : []),
                <Amount cents={lines.budget[index]} />,
                ...(lines.previous.length
                  ? [lines.previous[index] === null ? "–" : <Amount cents={lines.previous[index]} />]
                  : []),
              ],
            }))}
          />
        ) : null
      }
    >
      {(focus) =>
        burndown.data ? (
          <PaceChart
            data={burndown.data}
            month={month}
            elapsed={elapsed}
            projected={projected}
            height={150}
            xEvery={isDesktop ? 5 : 10}
            focus={focus}
          />
        ) : (
          <ChartLoading height={150} />
        )
      }
    </ChartCard>
  )
}

// The budget's amount, edited in a popover. A month's amount applies to that month only or
// becomes the usual amount from that month on; a year's amount applies from that year on.
function AmountEditor({
  kind,
  row,
  periodLabel,
  request,
}: {
  kind: Kind
  row: BudgetRow
  periodLabel: string
  request: (cents: number, range: "period" | "later") => BudgetRequest
}) {
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState("")
  const [range, setRange] = useState<"period" | "later">("period")
  const [error, setError] = useState<string | null>(null)
  const save = useSaveBudget(() => setOpen(false), setError)
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const cents = parseAmountCents(draft)
    if (cents === null) {
      setError("Enter a valid amount.")
      return
    }
    save.mutate(request(cents, kind === "year" ? "later" : range))
  }
  return (
    <Popover
      form
      label="Edit amount"
      open={open}
      onOpenChange={(next) => {
        if (next) {
          setDraft(amountInput(row.amount_cents))
          setRange("period")
          setError(null)
        }
        setOpen(next)
      }}
      trigger={
        <PropertyButton>
          <Amount cents={row.amount_cents} />
        </PropertyButton>
      }
    >
      <form onSubmit={submit}>
        <FieldGrid narrow>
          <Field label="Amount" error={error}>
            <TextField autoFocus inputMode="decimal" suffix="€" value={draft} onChange={(event) => setDraft(event.target.value)} />
          </Field>
        </FieldGrid>
        {kind === "month" ? (
          <RadioGroup label="Apply to" value={range} onValueChange={(value) => setRange(value === "later" ? "later" : "period")}>
            <RadioField value="period">Only {periodLabel}</RadioField>
            <RadioField value="later">{periodLabel} and later</RadioField>
          </RadioGroup>
        ) : null}
        <PopoverActions>
          <Button size="small" variant="ghost" onClick={() => setOpen(false)}>
            Cancel
          </Button>
          <Button type="submit" size="small" variant="primary" disabled={save.isPending}>
            Save
          </Button>
        </PopoverActions>
      </form>
    </Popover>
  )
}

// A start or end in the add dialog: a month, or a year for annual budgets.
function TimingChip({
  icon,
  label,
  field,
  value,
  yearly,
  onChange,
  onClear,
}: {
  icon: Icon
  label: string
  field: string
  value: string
  yearly: boolean
  onChange: (value: string) => void
  onClear?: () => void
}) {
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState(value)
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    event.stopPropagation()
    if (draft) onChange(draft)
    setOpen(false)
  }
  return (
    <Popover
      form
      label={field}
      open={open}
      onOpenChange={(next) => {
        if (next) setDraft(value)
        setOpen(next)
      }}
      trigger={
        <Pill icon={icon} set={Boolean(onClear)} onClear={onClear} clearLabel={`Clear ${field.toLowerCase()}`}>
          {label}
        </Pill>
      }
    >
      <form onSubmit={submit}>
        <FieldGrid narrow>
          <Field label={field}>
            <TextField
              autoFocus
              type={yearly ? "number" : "month"}
              inputMode={yearly ? "numeric" : undefined}
              min={yearly ? 1970 : undefined}
              max={yearly ? 3000 : undefined}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
            />
          </Field>
        </FieldGrid>
        <PopoverActions>
          <Button type="submit" variant="primary" size="small" disabled={!draft}>
            Done
          </Button>
        </PopoverActions>
      </form>
    </Popover>
  )
}

function AddBudgetDialog({ data, onClose }: { data: BudgetResponse; onClose: () => void }) {
  const [frequency, setFrequency] = useState<Frequency>("monthly")
  const [amount, setAmount] = useState("")
  const [categoryId, setCategoryId] = useState<number | null>(null)
  const [start, setStart] = useState(data.month_value)
  const [end, setEnd] = useState("")
  const [amountError, setAmountError] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const save = useSaveBudget(onClose, setError)
  const yearly = frequency === "yearly"
  const categories = data.categories.filter((category) => category.type === "expense" && !category.archived_at)
  const category = categories.find((entry) => entry.id === categoryId)
  const timingLabel = (value: string) => (yearly ? value : MONTH_SHORT.format(monthDate(value)))

  const submit = () => {
    setError(null)
    const amountCents = parseAmountCents(amount)
    setAmountError(amountCents === null ? (amount.trim() ? "Enter a valid amount." : "Enter an amount.") : null)
    if (amountCents === null) return
    const startsOn = yearly ? `${start}-01-01` : `${start}-01`
    const existing = data.templates.find(
      (template) =>
        template.frequency === frequency &&
        (template.category?.id ?? null) === categoryId &&
        template.starts_on <= startsOn &&
        (!template.ends_on || template.ends_on >= startsOn)
    )
    if (existing) {
      setError(
        `${existing.category?.name ?? "All expense categories"} already has a ${yearly ? "yearly" : "monthly"} budget for this period. Edit that budget instead.`
      )
      return
    }
    const body = { frequency, category_id: categoryId, amount_cents: amountCents, starts_on: startsOn }
    if (!end) {
      save.mutate({ path: "/api/budgets/templates/apply-from", body })
      return
    }
    const endsOn = yearly
      ? `${end}-12-31`
      : `${end}-${String(new Date(Date.UTC(Number(end.slice(0, 4)), Number(end.slice(5, 7)), 0)).getUTCDate()).padStart(2, "0")}`
    if (endsOn < startsOn) {
      setError("The end must not be before the start.")
      return
    }
    save.mutate({ path: "/api/budgets/templates", body: { ...body, ends_on: endsOn } })
  }

  return (
    <EntryDialog
      open
      onOpenChange={(next) => {
        if (!next) onClose()
      }}
      title="Add budget"
      direction={
        <SegmentedControl
          label="Budget period"
          value={frequency}
          options={[
            { value: "monthly", label: "Monthly" },
            { value: "yearly", label: "Annual" },
          ]}
          onChange={(next) => {
            setFrequency(next)
            setStart(next === "monthly" ? data.month_value : String(data.year_value))
            setEnd("")
          }}
        />
      }
      submitLabel="Add budget"
      onSubmit={submit}
      pending={save.isPending}
      error={error}
    >
      <EntryAmount
        autoFocus
        placeholder="0,00 €"
        value={amount}
        error={amountError}
        onChange={(event) => setAmount(event.target.value)}
      />
      <EntryChips>
        <Combobox
          label="Category"
          options={[
            { value: 0, label: "All expense categories" },
            ...categories.map((entry) => ({
              value: entry.id,
              label: entry.name,
              leading: <CategoryGlyph color={entry.color} icon={entry.icon} name={entry.name} />,
            })),
          ]}
          selected={[categoryId ?? 0]}
          onSelect={(value) => setCategoryId(value === 0 ? null : value)}
          trigger={
            <Pill
              icon={category ? undefined : ShapesIcon}
              leading={category ? <CategoryGlyph color={category.color} icon={category.icon} name={category.name} /> : undefined}
              set={Boolean(category)}
              aria-label={`Category ${category?.name ?? "All expense categories"}`}
            >
              {category?.name ?? "All expense categories"}
            </Pill>
          }
        />
        <TimingChip
          icon={CalendarBlankIcon}
          field="Starts"
          label={`From ${timingLabel(start)}`}
          value={start}
          yearly={yearly}
          onChange={setStart}
        />
        <TimingChip
          icon={CalendarSlashIcon}
          field="Ends"
          label={end ? `Until ${timingLabel(end)}` : "No end"}
          value={end || start}
          yearly={yearly}
          onChange={setEnd}
          onClear={end ? () => setEnd("") : undefined}
        />
      </EntryChips>
    </EntryDialog>
  )
}

function SpentAgainst({ spent, amount }: { spent: number; amount: number }) {
  return (
    <>
      <Amount cents={spent} decimals={false} /> of <Amount cents={amount} decimals={false} />
    </>
  )
}

function LeftOrOver({ remaining }: { remaining: number }) {
  return remaining < 0 ? (
    <>
      <Amount cents={-remaining} decimals={false} tone="over" /> over
    </>
  ) : (
    <>
      <Amount cents={remaining} decimals={false} /> left
    </>
  )
}

// oxlint-disable-next-line complexity
function BudgetsPage() {
  usePrivacy() // The Adjusted flag's label holds an amount; redraw when Hide amounts changes.
  const [searchParams, setSearchParams] = useSearchParams()
  const queryClient = useQueryClient()
  const isDesktop = useIsDesktop()
  const [now] = useState(() => new Date())
  const [adding, setAdding] = useState(false)
  const [showInactive, setShowInactive] = useState(false)
  const [compareInPeek, setCompareInPeek] = useState(false)

  const month = searchParams.get("month") ?? currentMonth(now)
  const peekKey = searchParams.get("peek")
  const queryString = `view=workspace&month=${month}&year=${month.slice(0, 4)}`
  const { data, isLoading, isPlaceholderData, error } = useQuery({
    queryKey: ["budgets", queryString],
    queryFn: () => apiFetch<BudgetResponse>(`/api/budgets?${queryString}`),
  })
  const tags = useQuery({
    queryKey: ["tags", "options"],
    queryFn: () => apiFetch<TagsResponse>("/api/tags/options"),
  })
  const excludedTags = (tags.data?.tags ?? []).filter((tag) => tag.is_hidden_from_budget)

  const peekTarget = (() => {
    if (!data || !peekKey) return null
    const [kind, scope] = peekKey.split(":")
    const rows = kind === "year" ? data.yearly_budgets : kind === "month" ? data.budgets : []
    const row = rows.find((entry) => scopeKey(entry.scope_category_id) === scope)
    return row ? { kind: kind as Kind, row } : null
  })()
  const peekScope = peekTarget?.kind === "month" ? scopeKey(peekTarget.row.scope_category_id) : null
  const peekBurndown = useBurndown(month, peekScope, compareInPeek)

  const remove = useMutation({
    mutationFn: (path: string) => apiFetch(path, { method: "DELETE" }),
    onSuccess: () => invalidateBudgetViews(queryClient),
  })

  const setMonth = (next: string) => setSearchParams(buildSearchParams(searchParams, { month: next, peek: null }))
  // The month control stays, so a month that fails to load can be left. A malformed URL month shows the loaded one.
  const shownMonth = /^\d{4}-(0[1-9]|1[0-2])$/.test(month) ? month : (data?.month_value ?? currentMonth(now))
  const viewRow = (
    <ViewRow>
      <MonthPicker value={shownMonth} onChange={setMonth} loading={isPlaceholderData} />
    </ViewRow>
  )
  if (isLoading) {
    return (
      <Panel title="Budgets" viewRow={viewRow}>
        <LoadingBody label="Loading budgets…" />
      </Panel>
    )
  }
  if (error || !data) {
    return (
      <Panel title="Budgets" viewRow={viewRow}>
        <ErrorBody message="Unable to load budgets." />
      </Panel>
    )
  }

  const openPeek = (kind: Kind, row: BudgetRow) =>
    setSearchParams(buildSearchParams(searchParams, { peek: `${kind}:${scopeKey(row.scope_category_id)}` }), { replace: true })
  const closePeek = () => setSearchParams(buildSearchParams(searchParams, { peek: null }), { replace: true })

  const monthLabel = MONTH_LONG.format(monthDate(data.month_value))
  const daysInMonth = monthDays(data.month_value)
  // The server's days, so the projection and the pace state agree with the spending it counted.
  const elapsed = data.progress[0]?.days_elapsed ?? daysElapsed(data.month_value, now)
  // Only a month in progress has a projection; a past month is settled, a future one not begun.
  const inProgress = elapsed > 0 && elapsed < daysInMonth
  const categoriesById = new Map(data.categories.map((category) => [category.id, category]))
  const progressByScope = new Map(data.progress.map((row) => [scopeKey(row.scope_category_id), row]))
  const yearlySpent = new Map(data.yearly_spent.map((row) => [scopeKey(row.scope_category_id), row.spent_cents]))
  const monthlyTemplates = activeTemplates(data.templates, "monthly", `${data.month_value}-01`)
  const yearlyTemplates = activeTemplates(data.templates, "yearly", `${data.year_value}-01-01`)
  const activeIds = new Set([...monthlyTemplates.values(), ...yearlyTemplates.values()].map((template) => template.id))
  const inactiveTemplates = data.templates.filter((template) => !activeIds.has(template.id))

  const overall = data.budgets.find((row) => row.scope_category_id === null)
  const categoryBudgets = data.budgets.filter((row) => row.scope_category_id !== null)
  // The overall annual budget already covers every category, so the band totals only one of them.
  const overallYearly = data.yearly_budgets.find((row) => row.scope_category_id === null)
  const annualTotals = overallYearly ? [overallYearly] : data.yearly_budgets
  const overallProgress = progressByScope.get("overall")
  const spentFor = (row: BudgetRow) => progressByScope.get(scopeKey(row.scope_category_id))?.spent_cents ?? 0
  const sum = (rows: BudgetRow[], value: (row: BudgetRow) => number) => rows.reduce((total, row) => total + value(row), 0)
  const allocation = overall?.amount_cents ?? sum(categoryBudgets, (row) => row.amount_cents)
  const spent = overallProgress?.spent_cents ?? sum(categoryBudgets, spentFor)
  const remaining = overallProgress?.remaining_cents ?? allocation - spent
  const projected =
    overallProgress?.projected_total_cents ??
    sum(categoryBudgets, (row) => progressByScope.get(scopeKey(row.scope_category_id))?.projected_total_cents ?? 0)
  const daysRemaining = daysInMonth - elapsed
  const hasBudgets = data.budgets.length > 0 || data.yearly_budgets.length > 0

  const metrics: Metric[] = [
    {
      label: overall ? "Overall budget" : "Category budgets",
      value: <Amount cents={allocation} />,
      // The overall budget leaves out expenses with a tag hidden from budgets; the detail names them.
      detail: overall
        ? excludedTags.length === 0
          ? "All expense categories"
          : excludedTags.length === 1
            ? `Excludes ${excludedTags[0].name}`
            : `Excludes ${excludedTags.length} tags`
        : `${categoryBudgets.length} ${categoryBudgets.length === 1 ? "category" : "categories"}`,
    },
    {
      label: "Spent",
      value: <Amount cents={spent} />,
      detail: allocation ? `${formatPercent((100 * spent) / allocation)} used` : undefined,
    },
    {
      label: remaining < 0 ? "Over" : "Left",
      value: <Amount cents={Math.abs(remaining)} tone={remaining < 0 ? "over" : undefined} />,
      detail:
        remaining > 0 && daysRemaining > 0 ? (
          <>
            <Amount cents={Math.round(remaining / daysRemaining)} decimals={false} /> per day
          </>
        ) : undefined,
    },
    ...(inProgress
      ? [
          {
            label: "Projected",
            value: <Amount cents={projected} tone={overPace(projected, allocation) ? "over" : undefined} />,
            detail: overPace(projected, allocation) ? "Over pace" : "On pace",
          },
        ]
      : []),
  ]

  const budgetRow = (kind: Kind, row: BudgetRow) => {
    const rowSpent = kind === "month" ? spentFor(row) : (yearlySpent.get(scopeKey(row.scope_category_id)) ?? 0)
    const rowRemaining = row.amount_cents - rowSpent
    const category = row.scope_category_id === null ? undefined : categoriesById.get(row.scope_category_id)
    const key = `${kind}:${scopeKey(row.scope_category_id)}`
    const usual = (kind === "month" ? monthlyTemplates : yearlyTemplates).get(scopeKey(row.scope_category_id))?.amount_cents
    const adjusted =
      row.source === "override" ? (usual === undefined ? "Adjusted" : `Adjusted from ${formatAmountPrivate(usual, "balance", false)}`) : null
    const rowProjected = kind === "month" && inProgress ? progressByScope.get(scopeKey(row.scope_category_id))?.projected_total_cents : undefined
    return (
      <Row
        key={key}
        {...BUDGET_COLUMNS}
        label={row.scope_label}
        selected={peekKey === key}
        onOpen={() => openPeek(kind, row)}
      >
        <CategoryGlyph color={category?.color} icon={category?.icon} name={row.scope_label} />
        <Cell>{row.scope_label}</Cell>
        <RowFlags hide="narrow">
          {adjusted ? (
            <Tooltip label={adjusted}>
              <SlidersHorizontalIcon role="img" aria-label={adjusted} />
            </Tooltip>
          ) : null}
        </RowFlags>
        <BudgetBar
          ratio={row.amount_cents ? rowSpent / row.amount_cents : 0}
          over={rowRemaining < 0}
          // The tick marks the projected month total; nothing projected draws none.
          pace={rowProjected && row.amount_cents ? rowProjected / row.amount_cents : null}
        />
        <Cell align="right" tone="muted" hide="narrow">
          <SpentAgainst spent={rowSpent} amount={row.amount_cents} />
        </Cell>
        <Cell
          align="right"
          detail={rowProjected !== undefined && rowRemaining >= 0 && overPace(rowProjected, row.amount_cents) ? "Over pace" : undefined}
        >
          <LeftOrOver remaining={rowRemaining} />
        </Cell>
      </Row>
    )
  }

  // oxlint-disable-next-line complexity
  const peek = (() => {
    if (!peekTarget) return null
    const { kind, row } = peekTarget
    const scope = scopeKey(row.scope_category_id)
    const category = row.scope_category_id === null ? undefined : categoriesById.get(row.scope_category_id)
    const template = (kind === "month" ? monthlyTemplates : yearlyTemplates).get(scope) ?? null
    const progress = kind === "month" ? progressByScope.get(scope) : undefined
    const rowSpent = kind === "month" ? spentFor(row) : (yearlySpent.get(scope) ?? 0)
    const periodLabel = kind === "month" ? monthLabel : String(data.year_value)
    const request = (cents: number, range: "period" | "later"): BudgetRequest =>
      kind === "month" && range === "period"
        ? {
            path: "/api/budgets/overrides",
            body: {
              year: Number(data.month_value.slice(0, 4)),
              month: Number(data.month_value.slice(5, 7)),
              category_id: row.scope_category_id,
              amount_cents: cents,
            },
          }
        : {
            path: "/api/budgets/templates/apply-from",
            body: {
              frequency: kind === "month" ? "monthly" : "yearly",
              category_id: row.scope_category_id,
              amount_cents: cents,
              starts_on: kind === "month" ? `${data.month_value}-01` : `${data.year_value}-01-01`,
            },
          }
    const removeTemplate = async (id: number) => {
      if (
        await confirmDialog({
          title: `Remove the ${row.scope_label} budget?`,
          description: "It is removed from every period it applies to.",
          confirmLabel: "Remove",
          tone: "danger",
        })
      ) {
        remove.mutate(`/api/budgets/templates/${id}`, { onSuccess: closePeek })
      }
    }
    const burndown = peekBurndown.data
    return (
      <Peek
        parent="Budgets"
        title={row.scope_label}
        onClose={closePeek}
        menu={
          <>
            {kind === "month" ? (
              <>
                <MenuItem icon={ClockCounterClockwiseIcon} checked={compareInPeek} onSelect={() => setCompareInPeek(!compareInPeek)}>
                  Compare previous month
                </MenuItem>
                <MenuSeparator />
              </>
            ) : null}
            {row.source === "override" ? (
              template ? (
                <MenuItem icon={ArrowCounterClockwiseIcon} onSelect={() => remove.mutate(`/api/budgets/overrides/${row.source_id}`)}>
                  Reset to usual <Amount cents={template.amount_cents} />
                </MenuItem>
              ) : (
                <MenuItem
                  icon={TrashIcon}
                  danger
                  onSelect={() => remove.mutate(`/api/budgets/overrides/${row.source_id}`, { onSuccess: closePeek })}
                >
                  Remove {monthLabel} budget
                </MenuItem>
              )
            ) : (
              <MenuItem icon={TrashIcon} danger onSelect={() => void removeTemplate(row.source_id)}>
                Remove budget
              </MenuItem>
            )}
          </>
        }
      >
        <PeekHeadline
          glyph={
            row.scope_category_id === null ? undefined : (
              <CategoryGlyph color={category?.color} icon={category?.icon} name={row.scope_label} />
            )
          }
          title={row.scope_label}
          figure={<Amount cents={rowSpent} />}
          detail={
            <>
              of <Amount cents={row.amount_cents} />
            </>
          }
        />
        <PropertyList>
          <Property label="Amount" editable>
            <AmountEditor
              key={`${peekKey}-${row.amount_cents}`}
              kind={kind}
              row={row}
              periodLabel={periodLabel}
              request={request}
            />
          </Property>
          {template && row.source === "override" ? (
            <Property label="Usually">
              <Amount cents={template.amount_cents} />
            </Property>
          ) : null}
          <Property label="Repeats">
            {kind === "year" ? "Every year" : row.source === "override" && !template ? `Only ${monthLabel}` : "Every month"}
          </Property>
          {template ? (
            <Property label="Started">
              {kind === "year" ? template.starts_on.slice(0, 4) : MONTH_SHORT.format(monthDate(template.starts_on.slice(0, 7)))}
            </Property>
          ) : null}
          {template?.ends_on ? (
            <Property label="Ends">
              {kind === "year" ? template.ends_on.slice(0, 4) : MONTH_SHORT.format(monthDate(template.ends_on.slice(0, 7)))}
            </Property>
          ) : null}
          {progress && inProgress ? (
            <Property label="Projected">
              <Amount cents={progress.projected_total_cents} tone={overPace(progress.projected_total_cents, row.amount_cents) ? "over" : undefined} />
            </Property>
          ) : null}
          {progress && progress.remaining_cents > 0 && progress.days_remaining > 0 ? (
            <Property label="Allowance">
              <span>
                <Amount cents={progress.daily_remaining_cents} decimals={false} /> per day
              </span>
            </Property>
          ) : null}
          {kind === "year" ? (
            <Property label={row.amount_cents - rowSpent < 0 ? "Over" : "Left"}>
              <Amount cents={Math.abs(row.amount_cents - rowSpent)} tone={row.amount_cents - rowSpent < 0 ? "over" : undefined} />
            </Property>
          ) : null}
        </PropertyList>
        {kind === "month" ? (
          <>
            <PeekSection title="Pace">
              {burndown ? (
                <PaceChart
                  data={burndown}
                  month={data.month_value}
                  elapsed={elapsed}
                  projected={progress && inProgress ? progress.projected_total_cents : null}
                  height={110}
                  xEvery={10}
                />
              ) : peekBurndown.isError ? (
                <EmptyState inline>The pace chart is unavailable</EmptyState>
              ) : (
                <ChartLoading height={110} />
              )}
            </PeekSection>
            <PeekSection title="Top spending days">
              {burndown?.top_spending_days.length ? (
                <List flat label="Top spending days">
                  {burndown.top_spending_days.map((day) => (
                    <Row key={day.day} columns={TOP_DAY_COLUMNS}>
                      <Cell tone="muted">
                        {dayLabel(`${data.month_value.slice(0, 7)}-${String(day.day).padStart(2, "0")}`)}
                      </Cell>
                      <Cell>{day.transactions.map((transaction) => transaction.title || "Untitled").join(", ")}</Cell>
                      <Cell align="right">
                        <Amount cents={day.total_cents} kind="expense" />
                      </Cell>
                    </Row>
                  ))}
                </List>
              ) : burndown ? (
                <EmptyState inline>No spending yet</EmptyState>
              ) : null}
            </PeekSection>
          </>
        ) : null}
      </Peek>
    )
  })()

  const showList = hasBudgets || (showInactive && inactiveTemplates.length > 0)

  return (
    <Panel
      title="Budgets"
      layout="fill"
      peekOpen={peek !== null}
      actions={
        <>
          <Button variant="primary" icon={PlusIcon} aria-label="Add budget" onClick={() => setAdding(true)}>
            {isDesktop ? "Add budget" : "Add"}
          </Button>
          <Menu label="More actions" trigger={<IconButton icon={DotsThreeIcon} label="More actions" />}>
            <MenuItem
              icon={ClockCounterClockwiseIcon}
              checked={showInactive}
              onSelect={() => setShowInactive(!showInactive)}
              end={inactiveTemplates.length || undefined}
            >
              Show ended and future budgets
            </MenuItem>
          </Menu>
        </>
      }
      viewRow={viewRow}
    >
      <PeekLayout
        scroll
        main={
          <>
            {data.budgets.length ? <MetricStrip metrics={metrics} /> : null}
            {overall ? (
              <OverallPace
                month={data.month_value}
                elapsed={elapsed}
                projected={inProgress ? (overallProgress?.projected_total_cents ?? null) : null}
                onEdit={() => openPeek("month", overall)}
              />
            ) : null}
            {showList ? (
              <List scroll={false} label="Budgets">
                <DayBand
                  label="Monthly"
                  end={
                    categoryBudgets.length ? (
                      <SpentAgainst spent={sum(categoryBudgets, spentFor)} amount={sum(categoryBudgets, (row) => row.amount_cents)} />
                    ) : undefined
                  }
                />
                {categoryBudgets.length ? (
                  categoryBudgets.map((row) => budgetRow("month", row))
                ) : (
                  <Row columns={EMPTY_BAND_COLUMNS}>
                    <span />
                    <Cell tone="muted">No category budgets for {monthLabel}</Cell>
                  </Row>
                )}
                <DayBand
                  label="Annual"
                  end={
                    data.yearly_budgets.length ? (
                      <SpentAgainst
                        spent={sum(annualTotals, (row) => yearlySpent.get(scopeKey(row.scope_category_id)) ?? 0)}
                        amount={sum(annualTotals, (row) => row.amount_cents)}
                      />
                    ) : undefined
                  }
                />
                {data.yearly_budgets.length ? (
                  data.yearly_budgets.map((row) => budgetRow("year", row))
                ) : (
                  <Row columns={EMPTY_BAND_COLUMNS}>
                    <span />
                    <Cell tone="muted">No annual budgets for {data.year_value}</Cell>
                  </Row>
                )}
                {showInactive && inactiveTemplates.length ? (
                  <>
                    <DayBand label="Ended and future" />
                    {inactiveTemplates.map((template) => {
                      const label = template.category?.name ?? "All expense categories"
                      const yearlyTemplate = template.frequency === "yearly"
                      const period = (date: string) =>
                        yearlyTemplate ? date.slice(0, 4) : MONTH_SHORT.format(monthDate(date.slice(0, 7)))
                      return (
                        <Row key={template.id} {...INACTIVE_COLUMNS} dim label={label}>
                          <CategoryGlyph color={template.category?.color} icon={template.category?.icon} name={label} />
                          <Cell
                            detail={
                              <>
                                <Amount cents={template.amount_cents} decimals={false} /> per {yearlyTemplate ? "year" : "month"} from{" "}
                                {period(template.starts_on)}
                                {template.ends_on ? ` to ${period(template.ends_on)}` : null}
                              </>
                            }
                          >
                            {label}
                          </Cell>
                          <RowActions>
                            <IconButton
                              icon={TrashIcon}
                              size="small"
                              label={`Remove the ${label} budget`}
                              onClick={async () => {
                                if (
                                  await confirmDialog({
                                    title: `Remove the ${label} budget?`,
                                    confirmLabel: "Remove",
                                    tone: "danger",
                                  })
                                ) {
                                  remove.mutate(`/api/budgets/templates/${template.id}`)
                                }
                              }}
                            />
                          </RowActions>
                        </Row>
                      )
                    })}
                  </>
                ) : null}
              </List>
            ) : (
              <Sheet>
                <EmptyState
                  icon={TargetIcon}
                  action={
                    <Button variant="quiet" icon={PlusIcon} onClick={() => setAdding(true)}>
                      Add budget
                    </Button>
                  }
                >
                  No budgets for {monthLabel}
                </EmptyState>
              </Sheet>
            )}
          </>
        }
        peek={peek}
      />
      {adding ? <AddBudgetDialog data={data} onClose={() => setAdding(false)} /> : null}
    </Panel>
  )
}

export default BudgetsPage
