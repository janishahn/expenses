import { formatLocale, t } from "../../i18n/messages"
import { useState } from "react"
import { CalendarBlankIcon } from "@phosphor-icons/react/CalendarBlank"
import { CaretLeftIcon } from "@phosphor-icons/react/CaretLeft"
import { CaretRightIcon } from "@phosphor-icons/react/CaretRight"
import clsx from "clsx"
import { formatDateRange } from "../../app/format"
import { Button, IconButton } from "./Button"
import { Dialog } from "./Dialog"
import { Menu, MenuItem, MenuSeparator } from "./Menu"
import {
  DEFAULT_PERIOD_PRESETS,
  periodDates,
  periodLabel,
  samePeriod,
  stepPeriod,
  type PeriodPreset,
  type PeriodSelection,
} from "./period"
import { Popover } from "./Popover"
import { Field, FieldGrid, TextField } from "./TextField"
import s from "./kit.module.css"

type CustomDraft = { start: string; end: string; error: string | null }

// The page period: ‹ label ›. The arrows step by month when the period is one calendar
// month; the label opens the presets and a custom range.
export function PeriodControl({
  value,
  onChange,
  presets = DEFAULT_PERIOD_PRESETS,
  loading = false,
}: {
  value: PeriodSelection
  onChange: (next: PeriodSelection) => void
  presets?: PeriodPreset[]
  // The page still shows the previous period's data while this one loads.
  loading?: boolean
}) {
  const [draft, setDraft] = useState<CustomDraft | null>(null)
  const previous = stepPeriod(value, -1)
  const next = stepPeriod(value, 1)
  const label = periodLabel(value, presets)

  const openCustom = () => {
    const dates = periodDates(value)
    setDraft({ start: dates?.start ?? "", end: dates?.end ?? "", error: null })
  }
  const applyCustom = () => {
    if (!draft) return
    if (!draft.start || !draft.end) {
      setDraft({ ...draft, error: t("Select a start and end date.") })
      return
    }
    if (draft.end < draft.start) {
      setDraft({ ...draft, error: t("End date must be after start date.") })
      return
    }
    onChange({ slug: "custom", start: draft.start, end: draft.end })
    setDraft(null)
  }

  return (
    <span role="group" aria-label={t("Period")} aria-busy={loading || undefined} className={clsx(s.pill, s.pillStepper)}>
      {previous ? (
        <button type="button" className={s.pillStep} aria-label={t("Previous month")} onClick={() => onChange(previous)}>
          <CaretLeftIcon aria-hidden="true" />
        </button>
      ) : null}
      <Menu
        label={t("Period")}
        align="start"
        trigger={
          <button type="button" className={s.pillInner} aria-label={t("Period: {label}", { label })}>
            <span className={s.pillLabel} data-sizer={previous || next ? MONTH_SIZER : undefined}>
              {label}
            </span>
          </button>
        }
      >
        {presets.map((preset) => (
          <MenuItem
            key={preset.label}
            checked={samePeriod(preset.selection, value)}
            onSelect={() => onChange(preset.selection)}
          >
            {preset.label}
          </MenuItem>
        ))}
        <MenuSeparator />
        <MenuItem icon={CalendarBlankIcon} onSelect={openCustom}>{t("Custom range…")}</MenuItem>
      </Menu>
      {next ? (
        <button type="button" className={s.pillStep} aria-label={t("Next month")} onClick={() => onChange(next)}>
          <CaretRightIcon aria-hidden="true" />
        </button>
      ) : null}
      <Dialog
        open={draft !== null}
        onOpenChange={(open) => {
          if (!open) setDraft(null)
        }}
        title={t("Custom range")}
        size="narrow"
        footer={
          <>
            <span className={s.sp} />
            <Button variant="ghost" onClick={() => setDraft(null)}>{t("Cancel")}</Button>
            <Button variant="primary" onClick={applyCustom}>{t("Apply")}</Button>
          </>
        }
      >
        <FieldGrid narrow>
          <Field label={t("Start")} error={draft?.error}>
            <TextField
              type="date"
              value={draft?.start ?? ""}
              onChange={(event) => draft && setDraft({ ...draft, start: event.target.value, error: null })}
            />
          </Field>
          <Field label={t("End")}>
            <TextField
              type="date"
              value={draft?.end ?? ""}
              onChange={(event) => draft && setDraft({ ...draft, end: event.target.value, error: null })}
            />
          </Field>
        </FieldGrid>
      </Dialog>
    </span>
  )
}

const MONTH_NAMES = [t("Jan"), t("Feb"), t("Mar"), t("Apr"), t("May"), t("Jun"), t("Jul"), t("Aug"), t("Sep"), t("Oct"), t("Nov"), t("Dec")]
const MONTH_LABEL = new Intl.DateTimeFormat(formatLocale("en-GB"), { month: "long", year: "numeric", timeZone: "UTC" })
// Every label a stepper can show, one per line; the label reserves the widest so ‹ › hold still.
const MONTH_SIZER = Array.from({ length: 12 }, (_, month) => MONTH_LABEL.format(new Date(Date.UTC(2000, month, 1)))).join("\n")
// December 28 runs into the next year, so the widest label spans two years.
const WEEK_SIZER = Array.from({ length: 12 }, (_, month) =>
  formatDateRange(new Date(Date.UTC(2000, month, 28)).toISOString().slice(0, 10), new Date(Date.UTC(2000, month + 1, 3)).toISOString().slice(0, 10))
).join("\n")

function shiftMonth(month: string, delta: number): string {
  const [year, index] = month.split("-").map(Number)
  const date = new Date(Date.UTC(year, index - 1 + delta, 1))
  return date.toISOString().slice(0, 7)
}

// One month (YYYY-MM) for month-scoped pages such as Budgets: ‹ October 2026 › with a month grid.
export function MonthPicker({
  value,
  onChange,
  loading = false,
}: {
  value: string
  onChange: (month: string) => void
  // The page still shows the previous month's data while this one loads.
  loading?: boolean
}) {
  const [year, setYear] = useState(() => Number(value.slice(0, 4)))
  const [valueYear, valueIndex] = value.split("-").map(Number)
  const label = MONTH_LABEL.format(new Date(Date.UTC(valueYear, valueIndex - 1, 1)))
  return (
    <span role="group" aria-label={t("Month")} aria-busy={loading || undefined} className={clsx(s.pill, s.pillStepper)}>
      <button type="button" className={s.pillStep} aria-label={t("Previous month")} onClick={() => onChange(shiftMonth(value, -1))}>
        <CaretLeftIcon aria-hidden="true" />
      </button>
      <Popover
        label={t("Choose month")}
        className={s.monthPicker}
        onOpenChange={(open) => {
          if (open) setYear(valueYear)
        }}
        trigger={
          <button type="button" className={s.pillInner} aria-label={t("Month: {label}", { label })}>
            <span className={s.pillLabel} data-sizer={MONTH_SIZER}>
              {label}
            </span>
          </button>
        }
      >
        {(close) => (
          <>
            <div className={s.mpYear}>
              <IconButton icon={CaretLeftIcon} label={t("Previous year")} size="small" onClick={() => setYear(year - 1)} />
              <span>{year}</span>
              <IconButton icon={CaretRightIcon} label={t("Next year")} size="small" onClick={() => setYear(year + 1)} />
            </div>
            <div className={s.mpGrid}>
              {MONTH_NAMES.map((name, index) => {
                const month = `${year}-${String(index + 1).padStart(2, "0")}`
                return (
                  <button
                    key={name}
                    type="button"
                    aria-pressed={month === value}
                    onClick={() => {
                      onChange(month)
                      close()
                    }}
                  >
                    {name}
                  </button>
                )
              })}
            </div>
          </>
        )}
      </Popover>
      <button type="button" className={s.pillStep} aria-label={t("Next month")} onClick={() => onChange(shiftMonth(value, 1))}>
        <CaretRightIcon aria-hidden="true" />
      </button>
    </span>
  )
}

// One week or year for pages scoped to one, such as the Digest: ‹ 12 – 18 Oct 2026 ›, ‹ 2026 ›.
// An arrow that would step past the data is disabled.
export function WeekStepper({
  label,
  onStep,
  unit = "week",
  previousDisabled = false,
  nextDisabled = false,
  loading = false,
}: {
  label: string
  onStep: (direction: -1 | 1) => void
  unit?: "week" | "year"
  previousDisabled?: boolean
  nextDisabled?: boolean
  loading?: boolean
}) {
  return (
    <span role="group" aria-label={unit === "year" ? t("Year") : t("Week")} aria-busy={loading || undefined} className={clsx(s.pill, s.pillStepper)}>
      <button type="button" className={s.pillStep} aria-label={unit === "year" ? t("Previous year") : t("Previous week")} disabled={previousDisabled} onClick={() => onStep(-1)}>
        <CaretLeftIcon aria-hidden="true" />
      </button>
      <span className={s.pillInner}>
        <span className={s.pillLabel} data-sizer={WEEK_SIZER}>
          {label}
        </span>
      </span>
      <button type="button" className={s.pillStep} aria-label={unit === "year" ? t("Next year") : t("Next week")} disabled={nextDisabled} onClick={() => onStep(1)}>
        <CaretRightIcon aria-hidden="true" />
      </button>
    </span>
  )
}
