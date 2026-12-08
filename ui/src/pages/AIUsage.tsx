import { formatLocale, t } from "../i18n/messages"
import { Fragment, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { useNavigate } from "react-router-dom"
import { WarningIcon } from "@phosphor-icons/react/Warning"
import { apiFetch } from "../app/api"
import type { AIUsage, AIUsageChat, AIUsageChatDetail, AIUsagePeriod, AIUsageRun, AIUsageSlice } from "../app/api-types"
import { formatCount, formatShortDate, formatShortDateTime } from "../app/format"
import { Button, LinkButton } from "../components/ui/Button"
import { ChartCard, ChartTable, ChartTooltip, Swatch } from "../components/ui/ChartCard"
import { ColumnChart } from "../components/ui/Charts"
import { DayBand } from "../components/ui/DayBand"
import { EmptyState, Status } from "../components/ui/EmptyState"
import { Cell, List, ListFooter, ListHead, Row, type Columns } from "../components/ui/LedgerRow"
import { useIsDesktop } from "../components/ui/layout-state"
import { ErrorBody, LoadingBody } from "../components/ui/Panel"
import { Peek, PeekHeadline, PeekSection } from "../components/ui/Peek"
import { Property, PropertyList } from "../components/ui/PropertyList"
import { SegmentedControl } from "../components/ui/SegmentedControl"
import { MetricStrip, Sheet, type Metric } from "../components/ui/Sheet"
import { FEATURE_NAMES, featurePhrase, type UsageScope } from "./ai-usage"

const RUN_STATUS: Record<AIUsageRun["status"], string> = {
  running: t("Running"),
  completed: t("Completed"),
  failed: t("Failed"),
  stopped: t("Stopped"),
}
const CHAT_PAGE = 50
// The most chats the server lists at once.
const CHAT_LIMIT = 500
// Sized for the settings column, which stays under the 780px narrow width.
const SLICE_COLUMNS: Columns = {
  columns: "10px minmax(0, 1fr) minmax(0, 112px) 48px 96px 80px",
  mobileColumns: "10px minmax(0, 1fr) auto",
}
const CHAT_COLUMNS: Columns = {
  columns: "minmax(0, 1fr) 124px 48px 96px 80px",
  mobileColumns: "minmax(0, 1fr) auto",
}
const RUN_COLUMNS: Columns = {
  columns: "minmax(0, 1fr) auto 96px 96px",
  mobileColumns: "minmax(0, 1fr) auto auto",
}
const MONTH = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short", timeZone: "UTC" })
const MONTH_YEAR = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "long", year: "numeric", timeZone: "UTC" })
const COMPACT = new Intl.NumberFormat(formatLocale("en-US"), { notation: "compact", maximumFractionDigits: 1 })

// "$0.0123", "$1.84": costs under a dollar keep three significant digits, so a fraction of a cent stays short.
function usd(decimal: string): string {
  const amount = Number(decimal)
  const options = Math.abs(amount) < 1 ? { maximumSignificantDigits: 3 } : { minimumFractionDigits: 2, maximumFractionDigits: 2 }
  return `$${amount.toLocaleString(formatLocale("en-US"), options)}`
}

// A cost no backend reported reads as a dash, never as $0; accessible names say "not priced".
function cost(priced: number, decimal: string): string {
  return priced > 0 ? usd(decimal) : "–"
}

function costLabel(priced: number, decimal: string): string {
  return priced > 0 ? usd(decimal) : t("not priced")
}

// "1 turn", "6 turns".
function turns(value: number): string {
  const count = formatCount(value)
  return value === 1 ? t("{count} turn", { count }) : t("{count} turns", { count })
}

function runs(value: number): string {
  const count = formatCount(value)
  return value === 1 ? t("{count} run", { count }) : t("{count} runs", { count })
}

function seconds(ms: number): string {
  return `${(ms / 1000).toLocaleString("de-DE", { maximumFractionDigits: 1 })} s`
}

function sliceKey(slice: AIUsageSlice): string {
  return `${slice.feature}|${slice.backend ?? ""}|${slice.model}`
}

function sliceColor(index: number): string {
  return `var(--cat-${(index % 8) + 1})`
}

// "qwen3 on local"; "for receipt items" joins it when the same model serves several features.
function sliceName(slice: AIUsageSlice, slices: AIUsageSlice[]): string {
  const name = slice.backend ? t("{model} on {backend}", { model: slice.model, backend: slice.backend }) : slice.model
  const shared = slices.some((other) => other !== slice && other.model === slice.model && other.backend === slice.backend)
  return shared ? t("{model} for {feature}", { model: name, feature: featurePhrase(slice.feature) }) : name
}

function scopeHref(slice: AIUsageSlice): string {
  const params = new URLSearchParams({ feature: slice.feature, model: slice.model })
  if (slice.backend) params.set("backend", slice.backend)
  return `/admin/usage?${params.toString()}`
}

function chatName(chat: AIUsageChat): string {
  if (chat.access === "own" && chat.title) return chat.title
  if (chat.access === "private") return t("Chat by {value}", { value: chat.username ?? t("a removed user") })
  return t("Deleted chat")
}

function bucketLabel(bucket: AIUsage["bucket"], iso: string): string {
  const date = new Date(`${iso}T00:00:00Z`)
  if (bucket === "day") return String(date.getUTCDate())
  if (bucket === "week") return `${date.getUTCDate()} ${MONTH.format(date)}`
  return MONTH.format(date)
}

function bucketTitle(bucket: AIUsage["bucket"], iso: string): string {
  if (bucket === "day") return formatShortDate(iso)
  if (bucket === "week") return t("Week of {shortdate}", { shortdate: formatShortDate(iso) })
  return MONTH_YEAR.format(new Date(`${iso}T00:00:00Z`))
}

// Stored times are UTC; show them in the browser's time zone.
function localTime(iso: string): string {
  const date = new Date(/(Z|[+-]\d\d:\d\d)$/.test(iso) ? iso : `${iso}Z`)
  const pad = (value: number) => String(value).padStart(2, "0")
  return formatShortDateTime(`${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`)
}

function usageMetrics(totals: AIUsage["totals"], chats: boolean): Metric[] {
  return [
    {
      label: t("Cost"),
      value: cost(totals.priced_runs, totals.cost_usd),
      detail:
        totals.priced_runs === 0
          ? t("No prices reported")
          : totals.priced_runs < totals.runs
            ? t("{count} of {count2} runs priced", { count: formatCount(totals.priced_runs), count2: formatCount(totals.runs) })
            : undefined,
    },
    {
      label: t("Tokens"),
      value: formatCount(totals.total_tokens),
      detail: t("{count} cached", { count: formatCount(totals.cached_input_tokens) }),
    },
    { label: t("Runs"), value: formatCount(totals.runs), detail: totals.failed_runs ? t("{count} failed", { count: formatCount(totals.failed_runs) }) : undefined },
    ...(totals.p95_duration_ms != null ? [{ label: t("Response time"), value: seconds(totals.p95_duration_ms), detail: t("p95") }] : []),
    ...(chats ? [{ label: t("Chats"), value: formatCount(totals.chats), detail: turns(totals.turns) }] : []),
  ]
}

function UsageChart({ data }: { data: AIUsage }) {
  const [chosen, setChosen] = useState<"cost" | "tokens" | null>(null)
  // Usage that no backend priced, such as a self-hosted model's, opens on tokens.
  const measure = chosen ?? (data.totals.priced_runs > 0 ? "cost" : "tokens")
  const value = (slice: AIUsageSlice, index: number) =>
    measure === "cost" ? Number(slice.bucket_cost_usd[index]) : slice.bucket_tokens[index]
  const shown = (slice: AIUsageSlice, index: number) =>
    measure === "cost" ? usd(slice.bucket_cost_usd[index]) : formatCount(slice.bucket_tokens[index])
  // The table keeps each cost exact, where the chart and its tooltip round it.
  const exact = (slice: AIUsageSlice, index: number) =>
    measure === "cost" ? `$${slice.bucket_cost_usd[index]}` : formatCount(slice.bucket_tokens[index])
  const labels = data.buckets.map((iso) => bucketLabel(data.bucket, iso))
  const last = data.buckets.length - 1
  const title = (index: number) => `${bucketTitle(data.bucket, data.buckets[index])}${index === last ? t(" so far") : ""}`
  return (
    <ChartCard
      title={data.bucket === "day" ? t("By day") : data.bucket === "week" ? t("By week") : t("By month")}
      controls={
        <SegmentedControl
          label={t("Chart measure")}
          value={measure}
          options={[
            { value: "cost", label: t("Cost") },
            { value: "tokens", label: t("Tokens") },
          ]}
          onChange={setChosen}
        />
      }
      legend={data.slices.map((slice, index) => ({ key: sliceKey(slice), label: sliceName(slice, data.slices), color: sliceColor(index) }))}
      empty={measure === "cost" && data.totals.priced_runs === 0 ? t("No prices reported in this period") : undefined}
      table={
        <ChartTable
          label={measure === "cost" ? t("Cost over time") : t("Tokens over time")}
          columns={[t("Date"), ...data.slices.map((slice) => sliceName(slice, data.slices))]}
          rows={data.buckets.map((iso, index) => ({
            key: iso,
            cells: [title(index), ...data.slices.map((slice) => exact(slice, index))],
          }))}
        />
      }
    >
      {(focus) => (
        <ColumnChart
          labels={labels}
          // Phones label every fifth day.
          shortLabels={data.bucket === "day" && labels.length > 7 ? labels.map((label, index) => (index % 5 === 0 ? label : "")) : undefined}
          formatY={(tick) => (measure === "cost" ? usd(String(tick)) : COMPACT.format(tick))}
          focus={focus}
          series={data.slices.map((slice, index) => ({
            key: sliceKey(slice),
            values: data.buckets.map((_, bucket) => value(slice, bucket)),
            color: sliceColor(index),
          }))}
          tooltip={(index) => (
            <ChartTooltip
              title={title(index)}
              rows={data.slices.map((slice, sliceIndex) => ({
                key: sliceKey(slice),
                label: sliceName(slice, data.slices),
                value: shown(slice, index),
                color: sliceColor(sliceIndex),
              }))}
            />
          )}
        />
      )}
    </ChartCard>
  )
}

function SliceList({ slices }: { slices: AIUsageSlice[] }) {
  const navigate = useNavigate()
  const isDesktop = useIsDesktop()
  const features = [...new Set(slices.map((slice) => slice.feature))]
  return (
    <Sheet title={t("Features and models")} body="flush">
      <List flat label={t("Usage by feature and model")}>
        <ListHead {...SLICE_COLUMNS}>
          <span />
          <span>{t("Model")}</span>
          <Cell hide="mobile">{t("Backend")}</Cell>
          <Cell align="right" hide="mobile">{t("Runs")}</Cell>
          <Cell align="right" hide="mobile">{t("Tokens")}</Cell>
          <Cell align="right">{isDesktop ? t("Cost") : t("Usage")}</Cell>
        </ListHead>
        {features.map((feature) => {
          const group = slices.filter((slice) => slice.feature === feature)
          const priced = group.reduce((sum, slice) => sum + slice.priced_runs, 0)
          const groupCost = group.reduce((sum, slice) => sum + Number(slice.cost_usd), 0)
          const tokens = group.reduce((sum, slice) => sum + slice.total_tokens, 0)
          return (
            <Fragment key={feature}>
              <DayBand label={FEATURE_NAMES[feature]} end={priced > 0 ? usd(String(groupCost)) : t("{count} tokens", { count: formatCount(tokens) })} />
              {group.map((slice) => (
                <Row
                  key={sliceKey(slice)}
                  {...SLICE_COLUMNS}
                  label={t("{value}, {value2}, {value3}, {count} tokens, {value5}", { value: FEATURE_NAMES[slice.feature], value2: sliceName(slice, []), value3: runs(slice.runs), count: formatCount(slice.total_tokens), value5: costLabel(slice.priced_runs, slice.cost_usd) })}
                  onOpen={() => navigate(scopeHref(slice))}
                >
                  <Cell>
                    <Swatch color={sliceColor(slices.indexOf(slice))} />
                  </Cell>
                  <Cell>{slice.model}</Cell>
                  <Cell tone="muted" hide="mobile">
                    {slice.backend}
                  </Cell>
                  <Cell align="right" hide="mobile">
                    {formatCount(slice.runs)}
                  </Cell>
                  <Cell align="right" hide="mobile">
                    {formatCount(slice.total_tokens)}
                  </Cell>
                  <Cell align="right">
                    {isDesktop || slice.priced_runs > 0 ? cost(slice.priced_runs, slice.cost_usd) : t("{count} tokens", { count: formatCount(slice.total_tokens) })}
                  </Cell>
                </Row>
              ))}
            </Fragment>
          )
        })}
      </List>
    </Sheet>
  )
}

function ChatList({
  data,
  selected,
  onSelect,
  onMore,
}: {
  data: AIUsage
  selected: string | null
  onSelect: (id: string) => void
  onMore: () => void
}) {
  const isDesktop = useIsDesktop()
  return (
    <Sheet title={t("Chats")} meta={formatCount(data.chat_count)} body="flush">
      <List
        flat
        label={t("Assistant chats")}
        footer={
          data.chats.length < Math.min(data.chat_count, CHAT_LIMIT) ? (
            <ListFooter>
              <Button variant="ghost" onClick={onMore}>{t("Show more")}</Button>
            </ListFooter>
          ) : null
        }
      >
        <ListHead {...CHAT_COLUMNS}>
          <span>{t("Chat")}</span>
          <Cell hide="mobile">{t("Last turn")}</Cell>
          <Cell align="right" hide="mobile">{t("Turns")}</Cell>
          <Cell align="right" hide="mobile">{t("Tokens")}</Cell>
          <Cell align="right">{isDesktop ? t("Cost") : t("Usage")}</Cell>
        </ListHead>
        {data.chats.map((chat) => (
          <Row
            key={chat.id}
            {...CHAT_COLUMNS}
            label={t("{value}, {value2}, {count} tokens, {value4}", { value: chatName(chat), value2: turns(chat.turns), count: formatCount(chat.total_tokens), value4: costLabel(chat.priced_runs, chat.cost_usd) })}
            selected={chat.id === selected}
            onOpen={() => onSelect(chat.id)}
          >
            <Cell tone={chat.access === "own" ? undefined : "muted"}>{chatName(chat)}</Cell>
            <Cell tone="muted" hide="mobile">
              {localTime(chat.last_run_at)}
            </Cell>
            <Cell align="right" hide="mobile">
              {formatCount(chat.turns)}
            </Cell>
            <Cell align="right" hide="mobile">
              {formatCount(chat.total_tokens)}
            </Cell>
            <Cell align="right">
              {isDesktop || chat.priced_runs > 0 ? cost(chat.priced_runs, chat.cost_usd) : t("{count} tokens", { count: formatCount(chat.total_tokens) })}
            </Cell>
          </Row>
        ))}
      </List>
    </Sheet>
  )
}

// The server's AI usage in a period: totals, a chart and list by feature and model, and
// Assistant chats. A model's row opens the same view for that model alone.
export function UsageSection({
  period,
  scope,
  selectedChat,
  onSelectChat,
}: {
  period: AIUsagePeriod
  scope: UsageScope | null
  selectedChat: string | null
  onSelectChat: (id: string | null) => void
}) {
  const [chatLimit, setChatLimit] = useState(CHAT_PAGE)
  const params = new URLSearchParams({ period, chats: String(chatLimit) })
  if (scope) {
    params.set("feature", scope.feature)
    params.set("model", scope.model)
    if (scope.backend) params.set("backend", scope.backend)
  }
  const view = ["ai-usage", period, scope?.feature, scope?.backend, scope?.model]
  const usage = useQuery({
    queryKey: [...view, chatLimit],
    queryFn: () => apiFetch<AIUsage>(`/api/admin/ai/usage?${params.toString()}`),
    staleTime: 60_000,
    // Showing more chats keeps the figures on screen while the longer list loads.
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey.slice(0, view.length).every((part, index) => part === view[index]) ? previous : undefined,
  })
  if (usage.isPending) return <LoadingBody label={t("Loading usage…")} />
  if (usage.error) return <ErrorBody message={t("Usage is unavailable right now.")} />
  const data = usage.data
  if (data.totals.runs === 0) return <EmptyState>{t("No AI usage in this period")}</EmptyState>
  const chats = scope === null || scope.feature === "spending_chat"
  return (
    <>
      <MetricStrip metrics={usageMetrics(data.totals, chats)} />
      <UsageChart data={data} />
      {scope === null ? <SliceList slices={data.slices} /> : null}
      {chats && data.chat_count > 0 ? (
        <ChatList data={data} selected={selectedChat} onSelect={onSelectChat} onMore={() => setChatLimit(chatLimit + CHAT_PAGE)} />
      ) : null}
    </>
  )
}

function RunRow({ run }: { run: AIUsageRun }) {
  const isDesktop = useIsDesktop()
  const failed = run.status === "failed"
  return (
    <Row
      {...RUN_COLUMNS}
      label={t("{value} turn at {value2}, {count} tokens, {value4}", { value: RUN_STATUS[run.status], value2: localTime(run.created_at), count: formatCount(run.total_tokens), value4: run.cost_usd !== null ? usd(run.cost_usd) : t("not priced") })}
    >
      <Cell>{localTime(run.created_at)}</Cell>
      <Cell>
        {run.status !== "completed" ? (
          <Status icon={failed ? WarningIcon : undefined} tone={failed ? "bad" : "neutral"}>
            {RUN_STATUS[run.status]}
          </Status>
        ) : null}
      </Cell>
      <Cell align="right" hide="mobile">
        {formatCount(run.total_tokens)}
      </Cell>
      <Cell align="right">
        {run.cost_usd !== null ? usd(run.cost_usd) : isDesktop ? "–" : t("{count} tokens", { count: formatCount(run.total_tokens) })}
      </Cell>
    </Row>
  )
}

// One chat's usage, turn by turn. Each turn counts every model request and tool call it made.
export function UsageChatPeek({ id, onClose }: { id: string; onClose: () => void }) {
  const chat = useQuery({
    queryKey: ["ai-usage-chat", id],
    queryFn: () => apiFetch<AIUsageChatDetail>(`/api/admin/ai/usage/chats/${id}`),
    staleTime: 60_000,
  })
  const title = chat.data ? chatName(chat.data) : t("Chat")
  const models = chat.data ? chat.data.models.map((used) => (used.backend ? t("{model} on {backend}", { model: used.model, backend: used.backend }) : used.model)) : []
  // A long chat lists its latest turns, as the Assistant does.
  const turnsTitle = chat.data && chat.data.runs.length < chat.data.turns ? t("Latest {count} turns", { count: formatCount(chat.data.runs.length) }) : t("Turns")
  return (
    <Peek
      parent={t("AI usage")}
      title={title}
      onClose={onClose}
      footer={
        chat.data?.access === "own" ? (
          <LinkButton variant="quiet" to={`/assistant?chat=${id}`}>{t("Open chat")}</LinkButton>
        ) : undefined
      }
    >
      {chat.isPending ? (
        <LoadingBody label={t("Loading chat usage…")} />
      ) : chat.error ? (
        <ErrorBody message={t("This chat's usage is unavailable right now.")} />
      ) : (
        <>
          <PeekHeadline
            title={title}
            figure={chat.data.priced_runs > 0 ? usd(chat.data.cost_usd) : t("{count} tokens", { count: formatCount(chat.data.total_tokens) })}
            detail={chat.data.priced_runs > 0 ? t("{count} tokens", { count: formatCount(chat.data.total_tokens) }) : undefined}
          />
          <PropertyList>
            <Property label={t("User")}>{chat.data.username ?? t("Removed user")}</Property>
            <Property label={t("Started")}>{localTime(chat.data.started_at)}</Property>
            <Property label={t("Turns")}>{formatCount(chat.data.turns)}</Property>
            <Property label={t("Model")}>{models.join(", ")}</Property>
            <Property label={t("Tool calls")}>{formatCount(chat.data.tool_calls)}</Property>
          </PropertyList>
          <PeekSection title={turnsTitle}>
            <List flat label={turnsTitle}>
              {chat.data.runs.map((run, index) => (
                <RunRow key={index} run={run} />
              ))}
            </List>
          </PeekSection>
        </>
      )}
    </Peek>
  )
}
