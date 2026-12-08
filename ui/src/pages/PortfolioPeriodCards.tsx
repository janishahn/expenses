import { formatLocale, t } from "../i18n/messages"
import { useState, type ReactNode } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { apiFetch, getApiErrorMessage } from "../app/api"
import type { PortfolioInstrument, PortfolioPerformance, PortfolioPreferences, PortfolioReturns } from "../app/api-types"
import { formatDateRange, formatFromTo, formatPercent, formatUnbrokenDate } from "../app/format"
import { BENCHMARK_PRESETS, PORTFOLIO_KEY, benchmarkName, invalidatePortfolio, refreshAfterLookup } from "../app/portfolio"
import { term } from "../app/terms"
import { Amount, Gain, PercentChange } from "../components/ui/Amount"
import { Button } from "../components/ui/Button"
import { ChartCard, ChartTable, ChartTooltip } from "../components/ui/ChartCard"
import { ColumnChart } from "../components/ui/Charts"
import { ReturnGrid, type ReturnGridRow } from "../components/ui/Grids"
import { Dialog } from "../components/ui/Dialog"
import { Menu, MenuItem, MenuSeparator } from "../components/ui/Menu"
import { showToast } from "../components/ui/toast-store"
import { EmptyState } from "../components/ui/EmptyState"
import { useIsDesktop } from "../components/ui/layout-state"
import { Property, PropertyList } from "../components/ui/PropertyList"
import { SegmentedControl } from "../components/ui/SegmentedControl"
import { Sheet } from "../components/ui/Sheet"
import { Term } from "../components/ui/Term"
import { Field, FieldError, FieldGrid, TextField } from "../components/ui/TextField"

// Gains are in the income tone (Gain); losses in ink.
const GAIN_COLOR = "var(--income)"
const MONTH_YEAR = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short", year: "numeric", timeZone: "UTC" })
const MONTH = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short", timeZone: "UTC" })
// The chart shows this many months; its table lists them all.
const MONTHS_SHOWN = 12
const MONTH_HEADS = Array.from({ length: 12 }, (_, index) => MONTH.format(new Date(Date.UTC(2000, index, 1))))

const percent = (ratio: number | null) => (ratio === null ? "–" : formatPercent(ratio * 100, { signed: true, tenths: true }))

// The figures only the range has: what the depots held at its start, the money paid in or out
// during it, its gain split into price, dividends before tax, taxes and fees (they add up to the
// headline's gain), the money-weighted return, and the deepest fall, beside the comparison's. The
// headline gives its gain and time-weighted return. A preset range names its base close as Gain
// does (`since`); a custom one its first and last day. `note` follows the figures.
export function PeriodCard({
  performance,
  since,
  failed,
  note,
}: {
  performance: PortfolioPerformance | undefined
  since: string | null
  failed: boolean
  note?: ReactNode
}) {
  if (!performance) {
    return (
      <Sheet title={t("Period")}>
        <EmptyState inline>{failed ? t("Figures are unavailable") : t("Loading…")}</EmptyState>
      </Sheet>
    )
  }
  const benchmark = performance.benchmark
  return (
    <Sheet title={t("Period")} meta={since ? t("since {date}", { date: formatUnbrokenDate(since) }) : formatDateRange(performance.start, performance.end)}>
      <PropertyList wide keepRows>
        <Property label={t("Opening value")}>
          <Amount cents={performance.start_value_cents} />
        </Property>
        <Property {...term("Net invested")}>
          <Amount cents={performance.flow_cents} kind="signed" />
        </Property>
        <Property label={t("Price gain")}>
          <Gain cents={performance.price_gain_cents} />
        </Property>
        <Property label={t("Dividends")}>
          <Gain cents={performance.dividends_cents} />
        </Property>
        {/* Paid, so negative; a net refund shows positive. */}
        <Property label={t("Taxes")}>
          <Gain cents={-performance.taxes_cents} />
        </Property>
        <Property label={t("Fees")}>
          <Gain cents={-performance.fees_cents} />
        </Property>
        <Property {...term("Money-weighted return")}>
          {performance.irr === null ? "–" : performance.irr_annualized ? t("{return} a year", { return: percent(performance.irr) }) : percent(performance.irr)}
        </Property>
        <Property
          {...term("Max drawdown")}
          detail={benchmark && benchmark.max_drawdown !== null ? `${benchmarkName(benchmark.instrument)} ${percent(benchmark.max_drawdown)}` : undefined}
        >
          {performance.max_drawdown !== null && performance.max_drawdown_from && performance.max_drawdown_to
            ? `${percent(performance.max_drawdown)} ${formatFromTo(performance.max_drawdown_from, performance.max_drawdown_to)}`
            : "–"}
        </Property>
      </PropertyList>
      {note}
    </Sheet>
  )
}

type Period = PortfolioReturns["months"][number]

// Every month's return in a row per year, newest year first, with the year's own return.
function returnRows(returns: PortfolioReturns): ReturnGridRow[] {
  const latest = returns.months.at(-1)
  return [...new Set(returns.months.map((period) => period.year))].reverse().map((year) => {
    const total = returns.years.find((period) => period.year === year)?.ttwror ?? null
    return {
      key: String(year),
      label: String(year),
      cells: MONTH_HEADS.map((_, index) => {
        const period = returns.months.find((entry) => entry.year === year && entry.month === index + 1)
        return period ? { percent: period.ttwror === null ? null : period.ttwror * 100, current: period === latest } : null
      }),
      total: total === null ? null : total * 100,
    }
  })
}

function periodLabel(period: Period): string {
  return period.month === null ? String(period.year) : MONTH_YEAR.format(new Date(Date.UTC(period.year, period.month - 1, 1)))
}

// Gain and time-weighted return per month or year as columns, the latest in progress; the table
// lists every period, newest first. On desktop, months read as a grid of every year instead.
export function ReturnsCard({ depotId }: { depotId: number | null }) {
  const isDesktop = useIsDesktop()
  const [by, setBy] = useState<"month" | "year">("month")
  const returns = useQuery({
    queryKey: [...PORTFOLIO_KEY, "returns", depotId],
    queryFn: () => apiFetch<PortfolioReturns>(`/api/portfolio/returns${depotId === null ? "" : `?depot_id=${depotId}`}`),
    placeholderData: undefined,
  })
  // Oldest first; the last period is the one in progress.
  const periods = (by === "month" ? returns.data?.months : returns.data?.years) ?? []
  const shown = by === "month" ? periods.slice(-MONTHS_SHOWN) : periods
  const label = (period: Period, index: number) => (index === shown.length - 1 ? t("{value}, in progress", { value: periodLabel(period) }) : periodLabel(period))
  return (
    <ChartCard
      title={t("Returns")}
      controls={
        <SegmentedControl
          label={t("Returns by")}
          value={by}
          options={[
            { value: "month", label: t("Month") },
            { value: "year", label: t("Year") },
          ]}
          onChange={setBy}
        />
      }
      legend={[
        { key: "return", label: <Term {...term("Time-weighted return")} />, color: GAIN_COLOR },
        { key: "partial", label: t("In progress"), color: "var(--ink-2)", mark: "partial" },
      ]}
      empty={returns.isLoading ? t("Loading…") : !returns.data ? t("Returns are unavailable") : !periods.length ? t("No returns yet") : undefined}
      table={
        <ChartTable
          label={by === "month" ? t("Returns by month") : t("Returns by year")}
          columns={[by === "month" ? t("Month") : t("Year"), t("Gain"), t("Return")]}
          rows={periods
            .map((period, index) => ({
              key: `${period.year}-${period.month}`,
              cells: [
                index === periods.length - 1 ? t("{value}, in progress", { value: periodLabel(period) }) : periodLabel(period),
                <Gain cents={period.gain_cents} />,
                period.ttwror === null ? "–" : <PercentChange percent={period.ttwror * 100} />,
              ],
            }))
            .reverse()}
        />
      }
    >
      {(focus) =>
        isDesktop && by === "month" && returns.data ? (
          <ReturnGrid months={MONTH_HEADS} rows={returnRows(returns.data)} totalLabel={t("Year")} />
        ) : (
        <ColumnChart
          labels={shown.map((period) => (period.month === null ? String(period.year) : MONTH.format(new Date(Date.UTC(period.year, period.month - 1, 1)))))}
          shortLabels={by === "month" ? shown.map((period) => MONTH.format(new Date(Date.UTC(period.year, (period.month ?? 1) - 1, 1))).slice(0, 1)) : undefined}
          series={[{ key: "return", values: shown.map((period) => (period.ttwror === null ? null : period.ttwror * 100)), color: GAIN_COLOR }]}
          negativeColor="var(--ink-2)"
          // At least 2 percentage points, so ticks in tenths of a percent never repeat.
          minSpan={2}
          partial={shown.length - 1}
          height={isDesktop ? 160 : 140}
          formatY={(value) => formatPercent(value, { signed: value !== 0, tenths: true })}
          focus={focus}
          tooltip={(index) => (
            <ChartTooltip
              title={label(shown[index], index)}
              rows={[
                { key: "gain", label: t("Gain"), value: <Gain cents={shown[index].gain_cents} /> },
                {
                  key: "return",
                  label: t("Return"),
                  value: shown[index].ttwror === null ? "–" : <PercentChange percent={shown[index].ttwror * 100} />,
                },
              ]}
            />
          )}
        />
        )
      }
    </ChartCard>
  )
}

// Saves the ETF the value chart compares with, or none. The server fetches its prices back to the
// first booking after it answers.
function useSaveComparison(onSaved?: () => void) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (benchmark: string | null) =>
      apiFetch<PortfolioPreferences>("/api/portfolio/preferences", { method: "PUT", body: JSON.stringify({ benchmark_isin: benchmark }) }),
    onSuccess: async (saved) => {
      await invalidatePortfolio(queryClient)
      if (saved.benchmark) refreshAfterLookup(queryClient)
      onSaved?.()
    },
  })
}

// Picks the comparison: a preset, none, or Other ISIN…, which alone asks for more.
export function CompareMenu({ current, onOther }: { current: PortfolioInstrument | null; onOther: () => void }) {
  const save = useSaveComparison()
  const known = BENCHMARK_PRESETS.some((preset) => preset.isin === current?.isin)
  const choose = (isin: string | null) =>
    save.mutate(isin, { onError: (failure) => showToast({ message: getApiErrorMessage(failure, t("Unable to save the comparison.")) }) })
  return (
    <Menu
      label={t("Compare with")}
      align="start"
      trigger={
        <Button variant="ghost" size="small" disabled={save.isPending}>{t("Compare with…")}</Button>
      }
    >
      {BENCHMARK_PRESETS.map((preset) => (
        <MenuItem key={preset.isin} checked={current?.isin === preset.isin} onSelect={() => choose(preset.isin)}>
          {preset.label}
        </MenuItem>
      ))}
      <MenuSeparator />
      <MenuItem checked={current === null} onSelect={() => choose(null)}>{t("None")}</MenuItem>
      <MenuItem checked={current !== null && !known} onSelect={onOther}>{t("Other ISIN…")}</MenuItem>
    </Menu>
  )
}

// Compares with an ETF by its ISIN.
export function CompareDialog({ current, onClose }: { current: PortfolioInstrument | null; onClose: () => void }) {
  const known = BENCHMARK_PRESETS.some((preset) => preset.isin === current?.isin)
  const [isin, setIsin] = useState(current && !known ? current.isin : "")
  const [isinError, setIsinError] = useState<string | null>(null)
  const save = useSaveComparison(onClose)
  const submit = () => {
    if (!isin.trim()) {
      setIsinError(t("Enter an ISIN."))
      return
    }
    save.mutate(isin.trim().toUpperCase())
  }
  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (!next && !save.isPending) onClose()
      }}
      title={t("Compare with")}
      size="narrow"
      // The comparison is its price alone, so a distributing ETF would leave out its payouts.
      warning={t("Use an accumulating ETF: dividends aren't counted.")}
      footer={
        <>
          <Button variant="ghost" disabled={save.isPending} onClick={onClose}>{t("Cancel")}</Button>
          <Button variant="primary" disabled={save.isPending} onClick={submit}>{t("Save")}</Button>
        </>
      }
    >
      <FieldGrid narrow>
        <Field label="ISIN" error={isinError}>
          <TextField
            inputMode="text"
            autoComplete="off"
            placeholder="IE00B4L5Y983"
            value={isin}
            onChange={(event) => {
              setIsin(event.target.value)
              setIsinError(null)
            }}
          />
        </Field>
      </FieldGrid>
      {save.error ? <FieldError>{getApiErrorMessage(save.error, t("Unable to save the comparison."))}</FieldError> : null}
    </Dialog>
  )
}
