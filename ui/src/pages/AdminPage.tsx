import { t } from "../i18n/messages"
import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ArrowRightIcon } from "@phosphor-icons/react/ArrowRight"
import { CheckCircleIcon } from "@phosphor-icons/react/CheckCircle"
import { DownloadSimpleIcon } from "@phosphor-icons/react/DownloadSimple"
import { MagnifyingGlassIcon } from "@phosphor-icons/react/MagnifyingGlass"
import { WarningIcon } from "@phosphor-icons/react/Warning"
import { WarningCircleIcon } from "@phosphor-icons/react/WarningCircle"
import { Navigate, useParams } from "react-router-dom"
import { apiFetch, getApiErrorMessage } from "../app/api"
import type { components } from "../app/api-schema"
import type { AIUsagePeriod } from "../app/api-types"
import { formatCount, formatPercent, formatShortDate, formatShortDateTime } from "../app/format"
import AISettingsPanel from "../components/AISettingsPanel"
import { confirmDialog } from "../components/confirm"
import { Button, LinkButton } from "../components/ui/Button"
import { EmptyState, Status } from "../components/ui/EmptyState"
import { Cell, List, ListFooter, Row, type Columns } from "../components/ui/LedgerRow"
import { useIsDesktop } from "../components/ui/layout-state"
import { ErrorBody, LoadingBody, ViewRow } from "../components/ui/Panel"
import { Peek, PeekSection } from "../components/ui/Peek"
import { Property, PropertyList } from "../components/ui/PropertyList"
import { SegmentedControl } from "../components/ui/SegmentedControl"
import { SettingRow, SettingsShell } from "../components/ui/SettingsShell"
import { CodeBlock, MetricStrip, Sheet } from "../components/ui/Sheet"
import { FieldError, TextField } from "../components/ui/TextField"
import { showToast } from "../components/ui/toast-store"
import { UsageChatPeek, UsageSection } from "./AIUsage"
import { usageScopeTitle, useUsageScope } from "./ai-usage"
import { ADMIN_SECTIONS, useSettingsGroups, type AdminSectionKey } from "./settings-nav"

type AdminInfo = components["schemas"]["AdminInfoOut"]

type SystemHealth = {
  cpu_temp_celsius: number | null
  cpu_load_percent: number
  ram_used_bytes: number
  ram_total_bytes: number
  disk_used_bytes: number
  disk_total_bytes: number
  disk_free_bytes: number
  db_size_bytes: number
  receipts_size_bytes: number
  status: "healthy" | "warm" | "critical"
  status_reason?: string | null
}

type RecurringCatchUpResult = {
  advanced_rules: number
  overdue_rules: number
  updated: boolean
}

type LogEntry = {
  timestamp: string
  level: string
  logger: string
  event: string
  request_id?: string
  method?: string
  path?: string
  route?: string
  status_code?: number
  duration_ms?: number
  raw_body?: string
  [key: string]: unknown
}

type AdminLogsResponse = {
  entries: LogEntry[]
  next_cursor: string | null
}

type LogFilter = "errors" | "ingest" | "imports" | "scheduler" | "all"

const DECIMAL = new Intl.NumberFormat("de-DE", { maximumFractionDigits: 1 })
const GB = 1024 ** 3
const LOG_COLUMNS: Columns = {
  columns: "96px 64px minmax(0, 1fr) minmax(0, 200px)",
  narrowColumns: "96px 64px minmax(0, 1fr)",
  mobileColumns: "88px 56px minmax(0, 1fr)",
}
const USAGE_PERIODS: Array<{ value: AIUsagePeriod; label: string }> = [
  { value: "week", label: t("Week") },
  { value: "month", label: t("Month") },
  { value: "all", label: t("All time") },
]
const LOG_FILTERS: Array<{ value: LogFilter; label: string }> = [
  { value: "errors", label: t("Errors") },
  { value: "ingest", label: t("Ingest") },
  { value: "imports", label: t("Imports") },
  { value: "scheduler", label: t("Scheduler") },
  { value: "all", label: t("All") },
]
const HEALTH_STATUS = {
  healthy: { label: t("Healthy"), tone: "ok", icon: CheckCircleIcon },
  warm: { label: t("Warning"), tone: "neutral", icon: WarningCircleIcon },
  critical: { label: t("Critical"), tone: "bad", icon: WarningIcon },
} as const

const gigabytes = (bytes: number) => `${DECIMAL.format(bytes / GB)} GB`
const SIZE_UNITS = ["B", "KB", "MB", "GB", "TB"]
function fileSize(bytes: number): string {
  let value = bytes
  let unit = 0
  while (value >= 1024 && unit < SIZE_UNITS.length - 1) {
    value /= 1024
    unit += 1
  }
  return `${DECIMAL.format(value)} ${SIZE_UNITS[unit]}`
}
const levelLabel = (level: string) =>
  level === "ERROR" || level === "CRITICAL" ? t("Error") : level === "WARNING" ? t("Warning") : level === "INFO" ? t("Info") : level
// "12 Oct 14:32"; the peek shows the full timestamp.
const logTime = (iso: string) => `${formatShortDate(iso).replace(/ \d{4}$/, "")} ${iso.slice(11, 16)}`
const sameEntry = (a: LogEntry, b: LogEntry) => a.timestamp === b.timestamp && a.event === b.event && a.request_id === b.request_id

// Health polls its readings; System reads them once.
function useSystemHealth(refetchInterval: number | false) {
  return useQuery({
    queryKey: ["admin", "system-health"],
    queryFn: () => apiFetch<SystemHealth>("/api/admin/system-health"),
    refetchInterval,
  })
}

function HealthSection() {
  const { data, error } = useSystemHealth(60_000)
  if (error) return <ErrorBody message={t("Unable to load server health.")} />
  if (!data) return <LoadingBody label={t("Loading server health…")} />
  const status = HEALTH_STATUS[data.status]
  return (
    <>
      <MetricStrip
        metrics={[
          { label: t("CPU temperature"), value: data.cpu_temp_celsius === null ? t("Not available") : `${DECIMAL.format(data.cpu_temp_celsius)} °C` },
          { label: t("Load"), value: formatPercent(data.cpu_load_percent) },
          { label: t("Memory"), value: gigabytes(data.ram_used_bytes), detail: t("of {value}", { value: gigabytes(data.ram_total_bytes) }) },
          { label: t("Disk used"), value: gigabytes(data.disk_used_bytes), detail: t("of {value}", { value: gigabytes(data.disk_total_bytes) }) },
        ]}
      />
      <Sheet title={t("Status")} body="flush">
        <SettingRow label={t("Server")} detail={data.status_reason ?? undefined}>
          <Status icon={status.icon} tone={status.tone}>
            {status.label}
          </Status>
        </SettingRow>
        <SettingRow label={t("Database")}>{fileSize(data.db_size_bytes)}</SettingRow>
        <SettingRow label={t("Receipts")}>{fileSize(data.receipts_size_bytes)}</SettingRow>
      </Sheet>
    </>
  )
}

function MaintenanceSection() {
  const queryClient = useQueryClient()
  const [days, setDays] = useState("30")
  const validDays = /^\d{1,5}$/.test(days) && Number(days) >= 1
  const preview = useQuery({
    queryKey: ["admin", "purge-preview", days],
    queryFn: () => apiFetch<{ count: number }>(`/api/admin/purge-deleted/preview?days=${days}`),
    enabled: validDays,
  })
  const purge = useMutation({
    mutationFn: (value: number) =>
      apiFetch<{ count: number; attachments_count: number }>("/api/admin/purge-deleted", {
        method: "POST",
        body: JSON.stringify({ days: value }),
      }),
    onSuccess: (result) => {
      showToast({ message: (result.count === 1 ? t("Purged {count} deleted transaction.", { count: result.count }) : t("Purged {count} deleted transactions.", { count: result.count })) })
      void queryClient.invalidateQueries({ queryKey: ["admin", "purge-preview"] })
      void queryClient.invalidateQueries({ queryKey: ["transactions"] })
    },
  })
  const rebuild = useMutation({
    mutationFn: () => apiFetch("/api/admin/rebuild-rollups", { method: "POST" }),
    onSuccess: () => showToast({ message: t("Monthly totals rebuilt.") }),
  })
  const catchUp = useMutation({
    mutationFn: () => apiFetch<RecurringCatchUpResult>("/api/admin/recurring-catch-up", { method: "POST" }),
    onSuccess: (result) => {
      void queryClient.invalidateQueries({ queryKey: ["recurring"] })
      void queryClient.invalidateQueries({ queryKey: ["transactions"] })
      showToast({
        message: result.updated
          ? result.advanced_rules === 1
            ? t("Catch-up ran. Updated 1 rule.")
            : t("Catch-up ran. Updated {count} rules.", { count: result.advanced_rules })
          : result.overdue_rules > 0
            ? result.overdue_rules === 1
              ? t("Catch-up ran. No updates. 1 overdue rule remains.")
              : t("Catch-up ran. No updates. {count} overdue rules remain.", { count: result.overdue_rules })
            : t("Catch-up ran. No updates needed."),
      })
    },
  })
  const count = preview.data?.count
  const error = rebuild.error
    ? getApiErrorMessage(rebuild.error, t("Unable to rebuild monthly totals."))
    : catchUp.error
      ? getApiErrorMessage(catchUp.error, t("Catch-up failed."))
      : null

  return (
    <>
      <Sheet body="flush">
        <SettingRow label={t("Database backup")}>
          <LinkButton variant="quiet" icon={DownloadSimpleIcon} to="/api/admin/download-db" reloadDocument aria-label={t("Download database backup")}>{t("Download")}</LinkButton>
        </SettingRow>
        <SettingRow label={t("All users’ transactions as CSV")}>
          <LinkButton variant="quiet" icon={DownloadSimpleIcon} to="/api/admin/export-csv" reloadDocument aria-label={t("Download all users’ transactions as CSV")}>{t("Download")}</LinkButton>
        </SettingRow>
        <SettingRow label={t("Rebuild monthly totals")}>
          <Button
            variant="quiet"
            disabled={rebuild.isPending}
            aria-busy={rebuild.isPending || undefined}
            onClick={async () => {
              if (await confirmDialog({ title: t("Rebuild monthly totals now?"), confirmLabel: t("Rebuild"), tone: "primary" })) {
                catchUp.reset()
                rebuild.mutate()
              }
            }}
          >{t("Rebuild")}</Button>
        </SettingRow>
        <SettingRow label={t("Post overdue recurring transactions")}>
          <Button
            variant="quiet"
            disabled={catchUp.isPending}
            aria-busy={catchUp.isPending || undefined}
            onClick={() => {
              rebuild.reset()
              catchUp.mutate()
            }}
          >{t("Run")}</Button>
        </SettingRow>
        <SettingRow label={t("Legacy SQLite import")}>
          <LinkButton variant="quiet" to="/admin/import" aria-label={t("Open legacy SQLite import")}>{t("Open")}<ArrowRightIcon aria-hidden="true" />
          </LinkButton>
        </SettingRow>
        {error ? <SettingRow label={<FieldError>{error}</FieldError>} /> : null}
      </Sheet>
      <Sheet title={t("Purge deleted transactions")} body="flush">
        <SettingRow
          label={<label htmlFor="purge-days">{t("Older than")}</label>}
        >
          <TextField
            id="purge-days"
            short
            inputMode="numeric"
            suffix={Number(days) === 1 ? t("day") : t("days")}
            value={days}
            invalid={!validDays}
            onChange={(event) => {
              setDays(event.target.value)
              purge.reset()
            }}
          />
          <Button
            variant="danger"
            disabled={!validDays || !count || purge.isPending}
            onClick={async () => {
              if (!count) return
              const confirmed = await confirmDialog({
                title: (count === 1 ? t("Purge {count} deleted transaction?", { count }) : t("Purge {count} deleted transactions?", { count })),
                description: Number(days) === 1
                  ? t("Deleted more than a day ago. This cannot be undone.")
                  : t("Deleted more than {days} days ago. This cannot be undone.", { days }),
                confirmLabel: t("Purge"),
                tone: "danger",
              })
              if (confirmed) purge.mutate(Number(days))
            }}
          >
            {validDays && count ? (count === 1 ? t("Purge {count} transaction", { count }) : t("Purge {count} transactions", { count })) : validDays && count === 0 ? t("Nothing to purge") : t("Purge")}
          </Button>
        </SettingRow>
        {!validDays ? <SettingRow label={<FieldError>{t("Enter a whole number of days, at least 1.")}</FieldError>} /> : null}
        {purge.error ? (
          <SettingRow label={<FieldError>{getApiErrorMessage(purge.error, t("Unable to purge deleted transactions."))}</FieldError>} />
        ) : null}
      </Sheet>
    </>
  )
}

function useLogs(filter: LogFilter, search: string, cursor: string | null) {
  const params = new URLSearchParams({ limit: "40" })
  if (cursor) params.set("cursor", cursor)
  if (filter === "ingest") params.set("path", "/api/ingest")
  else if (filter === "imports") params.set("q", "import_")
  else if (filter === "scheduler") params.set("q", "scheduler_")
  else if (filter === "errors") params.set("error_only", "true")
  if (search.trim()) params.set("q", search.trim())
  return useQuery({
    queryKey: ["admin", "logs", filter, search, cursor],
    queryFn: () => apiFetch<AdminLogsResponse>(`/api/admin/logs?${params.toString()}`),
    refetchInterval: cursor === null ? 30_000 : false,
  })
}

function LogPeek({ entry, onClose }: { entry: LogEntry; onClose: () => void }) {
  return (
    <Peek parent={t("Logs")} title={entry.event} onClose={onClose}>
      <PropertyList wide>
        <Property label={t("Time")}>{entry.timestamp}</Property>
        <Property label={t("Level")}>{levelLabel(entry.level)}</Property>
        <Property label={t("Logger")}>{entry.logger}</Property>
        <Property label={t("Request ID")} empty={!entry.request_id}>
          {entry.request_id ?? t("None")}
        </Property>
        {entry.method || entry.path ? <Property label={t("Request")}>{[entry.method, entry.path].filter(Boolean).join(" ")}</Property> : null}
        {entry.status_code !== undefined ? <Property label={t("Status")}>{entry.status_code}</Property> : null}
        {entry.duration_ms !== undefined ? <Property label={t("Duration")}>{t("{count} ms", { count: formatCount(entry.duration_ms) })}</Property> : null}
      </PropertyList>
      {typeof entry.raw_body === "string" ? (
        <PeekSection title={t("Captured body")}>
          <CodeBlock label={t("Captured body")}>{entry.raw_body}</CodeBlock>
        </PeekSection>
      ) : null}
      <PeekSection title={t("Payload")}>
        <CodeBlock label={t("Structured payload")}>{JSON.stringify(entry, null, 2)}</CodeBlock>
      </PeekSection>
    </Peek>
  )
}

function LogsSection({ selected, onSelect }: { selected: LogEntry | null; onSelect: (entry: LogEntry | null) => void }) {
  const isDesktop = useIsDesktop()
  const [filter, setFilter] = useState<LogFilter>("errors")
  const [search, setSearch] = useState("")
  const [cursor, setCursor] = useState<string | null>(null)
  const logs = useLogs(filter, search, cursor)
  const entries = logs.data?.entries ?? []
  const reset = () => {
    setCursor(null)
    onSelect(null)
  }
  const searchField = (
    <TextField
      type="search"
      icon={MagnifyingGlassIcon}
      aria-label={t("Search logs")}
      placeholder={t("Request ID, event, text")}
      value={search}
      onChange={(event) => {
        setSearch(event.target.value)
        reset()
      }}
      onClear={() => {
        setSearch("")
        reset()
      }}
    />
  )

  return (
    <>
      {isDesktop ? null : searchField}
      <ViewRow>
        {isDesktop ? searchField : null}
        <SegmentedControl
          label={t("Log type")}
          value={filter}
          options={LOG_FILTERS}
          onChange={(value) => {
            setFilter(value)
            reset()
          }}
        />
      </ViewRow>
      {logs.error ? (
        <ErrorBody message={t("Unable to load logs.")} />
      ) : logs.isPending ? (
        <LoadingBody label={t("Loading logs…")} />
      ) : (
        <List
          scroll={false}
          label={t("Log entries")}
          footer={
            entries.length === 0 ? (
              <EmptyState inline>{t("No matching log entries")}</EmptyState>
            ) : logs.data.next_cursor ? (
              <ListFooter>
                <Button variant="ghost" onClick={() => setCursor(logs.data.next_cursor)}>{t("Load older")}</Button>
              </ListFooter>
            ) : null
          }
        >
          {entries.map((entry, index) => {
            const isError = entry.level === "ERROR" || entry.level === "CRITICAL"
            return (
              <Row
                key={`${entry.timestamp}-${entry.event}-${entry.request_id ?? index}`}
                {...LOG_COLUMNS}
                label={t("{value} {event} at {value3}", { value: levelLabel(entry.level), event: entry.event, value3: logTime(entry.timestamp) })}
                selected={selected !== null && sameEntry(selected, entry)}
                onOpen={() => onSelect(entry)}
              >
                <Cell tone="muted">{logTime(entry.timestamp)}</Cell>
                <Cell tone={isError ? undefined : "muted"}>{isError ? <Status tone="bad">{t("Error")}</Status> : levelLabel(entry.level)}</Cell>
                <Cell>{entry.event}</Cell>
                <Cell tone="muted" hide="narrow">
                  {entry.path}
                </Cell>
              </Row>
            )
          })}
        </List>
      )}
    </>
  )
}

function SystemSection() {
  const { data, error } = useQuery({
    queryKey: ["admin", "info"],
    queryFn: () => apiFetch<AdminInfo>("/api/admin/info"),
  })
  // The info rounds the database size to 0.01 MB; Health's exact bytes keep both sections equal.
  const health = useSystemHealth(false)
  if (error || health.error) return <ErrorBody message={t("Unable to load admin info.")} />
  if (!data || !health.data) return <LoadingBody label={t("Loading admin info…")} />
  return (
    <Sheet>
      <PropertyList wide>
        <Property label={t("Version")}>{data.app_version}</Property>
        <Property label={t("Environment")}>{data.environment}</Property>
        <Property label={t("Database")}>{data.db_path}</Property>
        <Property label={t("Database size")}>{fileSize(health.data.db_size_bytes)}</Property>
        <Property label={t("Modified")} empty={!data.db_modified}>
          {data.db_modified ? formatShortDateTime(data.db_modified) : t("Unknown")}
        </Property>
        <Property label={t("Logs")}>{data.log_path}</Property>
        <Property label={t("Log size")}>
          {(data.log_retained_files === 1 ? t("{value} MB in {logRetainedFiles} file", { value: DECIMAL.format(data.log_size_mb), logRetainedFiles: data.log_retained_files }) : t("{value} MB in {logRetainedFiles} files", { value: DECIMAL.format(data.log_size_mb), logRetainedFiles: data.log_retained_files }))}
        </Property>
        <Property label={t("Logs modified")} empty={!data.log_modified}>
          {data.log_modified ? formatShortDateTime(data.log_modified) : t("Unknown")}
        </Property>
      </PropertyList>
    </Sheet>
  )
}

function AdminPage() {
  const { section = "health" } = useParams()
  const groups = useSettingsGroups()
  const [usagePeriod, setUsagePeriod] = useState<AIUsagePeriod>("week")
  const usageScope = useUsageScope()
  const [selectedChat, setSelectedChat] = useState<string | null>(null)
  const [selectedLog, setSelectedLog] = useState<LogEntry | null>(null)
  if (!ADMIN_SECTIONS.includes(section as AdminSectionKey)) {
    return <Navigate to="/admin" replace />
  }
  const key = section as AdminSectionKey

  return (
    <SettingsShell
      title={t("Admin")}
      groups={groups}
      current={key}
      page={key === "usage" && usageScope ? usageScopeTitle(usageScope) : undefined}
      peek={
        key === "logs" ? (
          selectedLog ? (
            <LogPeek entry={selectedLog} onClose={() => setSelectedLog(null)} />
          ) : null
        ) : key === "usage" ? (
          selectedChat ? (
            <UsageChatPeek key={selectedChat} id={selectedChat} onClose={() => setSelectedChat(null)} />
          ) : null
        ) : undefined
      }
    >
      {key === "health" ? <HealthSection /> : null}
      {key === "maintenance" ? <MaintenanceSection /> : null}
      {key === "ai" ? <AISettingsPanel /> : null}
      {key === "usage" ? (
        <ViewRow>
          <SegmentedControl label={t("AI usage period")} value={usagePeriod} options={USAGE_PERIODS} onChange={setUsagePeriod} />
        </ViewRow>
      ) : null}
      {key === "usage" ? (
        <UsageSection
          key={[usagePeriod, usageScope && usageScopeTitle(usageScope), usageScope?.backend].join("|")}
          period={usagePeriod}
          scope={usageScope}
          selectedChat={selectedChat}
          onSelectChat={setSelectedChat}
        />
      ) : null}
      {key === "logs" ? <LogsSection selected={selectedLog} onSelect={setSelectedLog} /> : null}
      {key === "system" ? <SystemSection /> : null}
    </SettingsShell>
  )
}

export default AdminPage
