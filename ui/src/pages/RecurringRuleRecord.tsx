import { language, t } from "../i18n/messages"
import { categoryLabel } from "../app/categories"
import { useState, type FormEvent, type ReactElement } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { TrashIcon } from "@phosphor-icons/react/Trash"
import { useNavigate } from "react-router-dom"
import { apiFetch, getApiErrorMessage } from "../app/api"
import type { CategorySummary } from "../app/api-types"
import { amountInput, parseAmountCents } from "../app/transactions"
import { CategoryPicker } from "../components/CategoryPicker"
import { confirmDialog } from "../components/confirm"
import { Amount } from "../components/ui/Amount"
import { Button } from "../components/ui/Button"
import { CategoryGlyph } from "../components/ui/CategoryGlyph"
import { EmptyState, Status } from "../components/ui/EmptyState"
import { AmountCell, Cell, List, Row, type Columns } from "../components/ui/LedgerRow"
import { Menu, MenuItem } from "../components/ui/Menu"
import { PeekSection } from "../components/ui/Peek"
import { Popover, PopoverActions } from "../components/ui/Popover"
import { InlineText, Property, PropertyButton, PropertyList } from "../components/ui/PropertyList"
import { Switch } from "../components/ui/Switch"
import { Field, FieldGrid, Select, TextField } from "../components/ui/TextField"
import { showToast } from "../components/ui/toast-store"
import {
  MONTH_DAY_POLICIES,
  fullDate,
  needsMonthDayPolicy,
  nextDatesText,
  repeatsText,
  ruleLabel,
  scheduleText,
  type Currency,
  type IntervalUnit,
  type MonthDayPolicy,
  type OccurrencesResponse,
  type RecurringRule,
} from "./recurring-rule"
import { ruleFullView, useRuleRecord, useUpcoming, type Schedule } from "./recurring-record"

// The parts a recurring rule's peek and full view share.

const POSTED_COLUMNS: Columns = { columns: "110px minmax(0, 1fr) auto" }
const UNITS: Array<{ value: IntervalUnit; label: string }> = [
  { value: "day", label: t("Days") },
  { value: "week", label: t("Weeks") },
  { value: "month", label: t("Months") },
  { value: "year", label: t("Years") },
]

export function DatePopover({
  label,
  value,
  trigger,
  submitLabel,
  onSave,
  clearLabel,
  onClear,
}: {
  label: string
  value: string
  trigger: ReactElement
  submitLabel: string
  onSave: (value: string) => void
  clearLabel?: string
  onClear?: () => void
}) {
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState(value)
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    event.stopPropagation()
    setOpen(false)
    if (draft && draft !== value) onSave(draft)
  }
  return (
    <Popover
      form
      label={label}
      open={open}
      onOpenChange={(next) => {
        if (next) setDraft(value)
        setOpen(next)
      }}
      trigger={trigger}
    >
      <form onSubmit={submit}>
        <FieldGrid narrow>
          <Field label={label}>
            <TextField type="date" required autoFocus value={draft} onChange={(event) => setDraft(event.target.value)} />
          </Field>
        </FieldGrid>
        <PopoverActions
          start={
            onClear ? (
              <Button
                variant="ghost"
                size="small"
                onClick={() => {
                  setOpen(false)
                  onClear()
                }}
              >
                {clearLabel}
              </Button>
            ) : undefined
          }
        >
          <Button type="submit" variant="primary" size="small" disabled={!draft}>
            {submitLabel}
          </Button>
        </PopoverActions>
      </form>
    </Popover>
  )
}

export function RepeatsPopover({
  value,
  anchor,
  trigger,
  submitLabel,
  onSave,
}: {
  value: Schedule
  anchor: string
  trigger: ReactElement
  submitLabel: string
  onSave: (value: Schedule) => void
}) {
  const [open, setOpen] = useState(false)
  const [unit, setUnit] = useState(value.unit)
  const [count, setCount] = useState(String(value.count))
  const [policy, setPolicy] = useState(value.policy)
  const parsedCount = Number(count)
  const valid = Number.isInteger(parsedCount) && parsedCount >= 1
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    event.stopPropagation()
    if (!valid) return
    setOpen(false)
    onSave({ unit, count: parsedCount, policy })
  }
  return (
    <Popover
      form
      label={t("Repeats")}
      open={open}
      onOpenChange={(next) => {
        if (next) {
          setUnit(value.unit)
          setCount(String(value.count))
          setPolicy(value.policy)
        }
        setOpen(next)
      }}
      trigger={trigger}
    >
      <form onSubmit={submit}>
        <FieldGrid narrow>
          <Field label={t("Every")}>
            <TextField type="number" inputMode="numeric" min={1} step={1} autoFocus value={count} onChange={(event) => setCount(event.target.value)} />
          </Field>
          <Field label={t("Unit")}>
            <Select value={unit} onChange={(event) => setUnit(event.target.value as IntervalUnit)}>
              {UNITS.map((entry) => (
                <option key={entry.value} value={entry.value}>
                  {entry.label}
                </option>
              ))}
            </Select>
          </Field>
          {anchor && needsMonthDayPolicy(unit, anchor) ? (
            <Field label={t("Short months")}>
              <Select value={policy} onChange={(event) => setPolicy(event.target.value as MonthDayPolicy)}>
                {MONTH_DAY_POLICIES.map((entry) => (
                  <option key={entry.value} value={entry.value}>
                    {entry.label}
                  </option>
                ))}
              </Select>
            </Field>
          ) : null}
        </FieldGrid>
        <PopoverActions>
          <Button type="submit" variant="primary" size="small" disabled={!valid}>
            {submitLabel}
          </Button>
        </PopoverActions>
      </form>
    </Popover>
  )
}

export function CurrencyMenu({ value, trigger, onSelect }: { value: Currency; trigger: ReactElement; onSelect: (value: Currency) => void }) {
  return (
    <Menu label={t("Currency")} align="start" trigger={trigger}>
      <MenuItem checked={value === "EUR"} onSelect={() => onSelect("EUR")}>{t("Euro (€)")}</MenuItem>
      <MenuItem checked={value === "USD"} onSelect={() => onSelect("USD")}>{t("US dollar ($)")}</MenuItem>
    </Menu>
  )
}

type RuleRecord = ReturnType<typeof useRuleRecord>

// The rule's name and amount, both edited in place.
export function RuleHead({ record }: { record: RuleRecord }) {
  const { view: rule, errors, setError, save } = record
  const frequency = repeatsText(rule.interval_unit, rule.interval_count)

  return (
    <>
      <InlineText
        variant="title"
        label={t("Name")}
        value={rule.name ?? ""}
        placeholder={categoryLabel(rule.category?.name) ?? t("Untitled")}
        error={errors.name}
        onCancel={() => setError("name", null)}
        onSave={(next) => {
          if (!next.trim()) {
            setError("name", t("Enter a name."))
            return false
          }
          return save("name", { name: next.trim() })
        }}
      />
      <InlineText
        variant="amount"
        label={t("Amount")}
        inputMode="decimal"
        value={amountInput(rule.amount_cents)}
        display={<Amount cents={rule.amount_cents} kind={rule.type} currency={rule.currency_code} />}
        detail={language === "en" ? frequency.toLowerCase() : frequency}
        error={errors.amount}
        onCancel={() => setError("amount", null)}
        onSave={(next) => {
          const cents = parseAmountCents(next, rule.currency_code)
          if (cents === null) {
            setError("amount", t("Enter a valid amount."))
            return false
          }
          return save("amount", { amount_cents: cents })
        }}
      />
    </>
  )
}

export function RuleProperties({ record, categories }: { record: RuleRecord; categories: CategorySummary[] }) {
  const { view: rule, errors, setError, save } = record
  const schedule: Schedule = { unit: rule.interval_unit, count: rule.interval_count, policy: rule.month_day_policy }
  const category = categories.find((entry) => entry.id === rule.category_id) ?? rule.category
  return (
    <PropertyList>
      <Property label={t("Type")} editable error={errors.type}>
        <Menu label={t("Type")} align="start" trigger={<PropertyButton>{rule.type === "expense" ? t("Expense") : t("Income")}</PropertyButton>}>
          {(["expense", "income"] as const).map((next) => (
            <MenuItem
              key={next}
              checked={rule.type === next}
              onSelect={() => {
                if (rule.type === next) return
                const fallback = categories.find((entry) => entry.type === next)
                if (!fallback) {
                  setError("type", t("Add an {next} category first.", { next }))
                  return
                }
                void save("type", { type: next, category_id: fallback.id })
              }}
            >
              {next === "expense" ? t("Expense") : t("Income")}
            </MenuItem>
          ))}
        </Menu>
      </Property>
      <Property label={t("Category")} editable error={errors.category}>
        <CategoryPicker
          categories={categories.filter((entry) => entry.type === rule.type)}
          selectedId={rule.category_id}
          onSelect={(categoryId) => {
            if (categoryId !== null && (categoryId !== rule.category_id || errors.category)) void save("category", { category_id: categoryId })
          }}
          trigger={
            <PropertyButton empty={!category}>
              {category ? (
                <>
                  <CategoryGlyph color={category.color} icon={category.icon} name={category.name} />
                  {categoryLabel(category.name)}
                </>
              ) : (
                t("Uncategorized")
              )}
            </PropertyButton>
          }
        />
      </Property>
      <Property label={t("Repeats")} editable error={errors.repeats}>
        <RepeatsPopover
          value={schedule}
          anchor={rule.anchor_date}
          submitLabel={t("Save")}
          onSave={(next) => void save("repeats", { interval_unit: next.unit, interval_count: next.count, month_day_policy: next.policy })}
          trigger={<PropertyButton>{scheduleText(rule.interval_unit, rule.interval_count, rule.anchor_date)}</PropertyButton>}
        />
      </Property>
      <Property label={t("Starts")} editable error={errors.starts}>
        <DatePopover
          label={t("Starts")}
          value={rule.anchor_date}
          submitLabel={t("Save")}
          onSave={(next) => void save("starts", { anchor_date: next })}
          trigger={<PropertyButton>{fullDate(rule.anchor_date)}</PropertyButton>}
        />
      </Property>
      <Property label={t("Ends")} editable error={errors.ends}>
        <DatePopover
          label={t("Ends")}
          value={rule.end_date ?? rule.next_occurrence}
          submitLabel={t("Save")}
          onSave={(next) => void save("ends", { end_date: next })}
          clearLabel={t("No end")}
          onClear={rule.end_date ? () => void save("ends", { end_date: null }) : undefined}
          trigger={<PropertyButton empty={!rule.end_date}>{rule.end_date ? fullDate(rule.end_date) : t("Never")}</PropertyButton>}
        />
      </Property>
      <Property label={t("Currency")} editable error={errors.currency}>
        <CurrencyMenu
          value={rule.currency_code}
          onSelect={(next) => {
            if (next !== rule.currency_code || errors.currency) void save("currency", { currency_code: next })
          }}
          trigger={<PropertyButton>{rule.currency_code === "USD" ? t("US dollar ($)") : t("Euro (€)")}</PropertyButton>}
        />
      </Property>
      <Property label={t("Post")} error={errors.post}>
        <Switch label={t("Post automatically")} checked={rule.auto_post} onCheckedChange={(checked) => void save("post", { auto_post: checked })} />
        {rule.auto_post ? t("Automatically") : t("Manually")}
      </Property>
      <Property label={t("Weekends")} error={errors.weekends}>
        <Switch label={t("Skip weekends")} checked={rule.skip_weekends} onCheckedChange={(checked) => void save("weekends", { skip_weekends: checked })} />
        {rule.skip_weekends ? t("Moved to Monday") : t("Kept as scheduled")}
      </Property>
    </PropertyList>
  )
}

// What an expense rule costs over longer spans; income rules have no Cost section.
export function RuleCost({ rule }: { rule: RecurringRule }) {
  if (rule.type !== "expense") return null
  const perYear = rule.monthly_equivalent_cents * 12
  return (
    <PeekSection title={t("Cost")}>
      <PropertyList>
        <Property label={t("Per day")}>
          <Amount cents={Math.round(perYear / 365)} />
        </Property>
        <Property label={t("Per year")}>
          <Amount cents={perYear} />
        </Property>
        <Property label={t("5 years")}>
          <Amount cents={rule.monthly_equivalent_cents * 60} />
        </Property>
      </PropertyList>
    </PeekSection>
  )
}

export function RuleUpcoming({ rule }: { rule: RecurringRule }) {
  const [now] = useState(() => new Date())
  const upcoming = useUpcoming(
    rule.next_occurrence,
    { unit: rule.interval_unit, count: rule.interval_count, policy: rule.month_day_policy, skipWeekends: rule.skip_weekends },
    rule.anchor_date
  )
  const dates = (upcoming.data?.error ? [] : (upcoming.data?.occurrences ?? [])).filter((date) => !rule.end_date || date <= rule.end_date)
  return (
    <PeekSection title={t("Upcoming")}>
      {dates.length ? (
        <Status wrap>{nextDatesText(dates, now)}</Status>
      ) : (
        <EmptyState inline>{upcoming.isLoading ? t("Loading…") : t("None")}</EmptyState>
      )}
    </PeekSection>
  )
}

// The transactions the rule posted, newest first: the latest `limit` with a link to the full
// view, or all of them there. A row names its transaction only when it differs from the rule.
export function RulePosted({ rule, limit }: { rule: RecurringRule; limit?: number }) {
  const navigate = useNavigate()
  const posted = useQuery({
    queryKey: ["recurring", rule.id, "occurrences"],
    queryFn: () => apiFetch<OccurrencesResponse>(`/api/recurring/${rule.id}/occurrences`),
  })
  const occurrences = posted.data?.occurrences ?? []
  const label = ruleLabel(rule)
  return (
    <PeekSection
      title={t("Posted")}
      action={
        limit !== undefined && occurrences.length > limit ? (
          <Button variant="ghost" size="small" onClick={() => navigate(ruleFullView(rule.id))}>{t("All {length}", { length: occurrences.length })}</Button>
        ) : undefined
      }
    >
      {occurrences.length ? (
        <List flat label={t("Posted")}>
          {occurrences.slice(0, limit).map((occurrence) => {
            const date = occurrence.occurrence_date ? fullDate(occurrence.occurrence_date) : "–"
            const title = occurrence.title && occurrence.title !== label ? occurrence.title : null
            return (
              <Row
                key={occurrence.id}
                {...POSTED_COLUMNS}
                label={title ? t("{title} on {date}", { title, date }) : date}
                onOpen={() => navigate(`/transactions/${occurrence.id}`)}
              >
                <Cell tone="muted">{date}</Cell>
                <Cell>{title}</Cell>
                <AmountCell>
                  <Amount cents={occurrence.amount_cents} kind={rule.type} />
                </AmountCell>
              </Row>
            )
          })}
        </List>
      ) : (
        <EmptyState inline>
          {posted.isLoading ? t("Loading…") : posted.isError ? getApiErrorMessage(posted.error, t("Unable to load posted transactions.")) : t("None yet")}
        </EmptyState>
      )}
    </PeekSection>
  )
}

// The rule's actions, in the peek's and full view's ⋯ menu and the row's context menu.
export function RuleMenuItems({ rule, onDeleted }: { rule: RecurringRule; onDeleted: () => void }) {
  const queryClient = useQueryClient()
  const label = ruleLabel(rule)
  return (
    <MenuItem
      icon={TrashIcon}
      danger
      onSelect={async () => {
        if (!(await confirmDialog({ title: t("Delete recurring rule \"{label}\"?", { label }), confirmLabel: t("Delete"), tone: "danger" }))) return
        try {
          await apiFetch(`/api/recurring/${rule.id}`, { method: "DELETE" })
        } catch (failure) {
          showToast({ message: getApiErrorMessage(failure, t("Unable to delete the rule.")) })
          return
        }
        onDeleted()
        queryClient.removeQueries({ queryKey: ["recurring", rule.id] })
        void queryClient.invalidateQueries({ queryKey: ["recurring"], exact: true })
      }}
    >{t("Delete recurring rule")}</MenuItem>
  )
}
