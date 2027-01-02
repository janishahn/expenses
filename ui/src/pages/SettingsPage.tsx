import { languagePreference, setLanguagePreference, t, type LanguagePreference } from "../i18n/messages"
import { categoryLabel } from "../app/categories"
import { useRef, useState, type ReactNode } from "react"
import { useMutation, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query"
import { CalendarBlankIcon } from "@phosphor-icons/react/CalendarBlank"
import { CopyIcon } from "@phosphor-icons/react/Copy"
import { DownloadSimpleIcon } from "@phosphor-icons/react/DownloadSimple"
import { PlusIcon } from "@phosphor-icons/react/Plus"
import { SignOutIcon } from "@phosphor-icons/react/SignOut"
import { XIcon } from "@phosphor-icons/react/X"
import { Navigate, useNavigate, useParams } from "react-router-dom"
import { apiFetch, apiFetchFormData, getApiErrorMessage } from "../app/api"
import type { components } from "../app/api-schema"
import { useAuth, useModules } from "../app/auth"
import { copyText } from "../app/clipboard"
import { formatShortDate, formatShortDateTime } from "../app/format"
import { PORTFOLIO_KEY } from "../app/portfolio"
import { amountInput, currentLocalDateTime, occurredChipLabel, parseSignedAmountCents } from "../app/transactions"
import AutoCategorizationSettings, { type AutoCategorizationSettingsData } from "../components/AutoCategorizationSettings"
import { confirmDialog } from "../components/confirm"
import { FormPopover } from "../components/FormPopover"
import { Amount } from "../components/ui/Amount"
import { Button, IconButton, LinkButton } from "../components/ui/Button"
import { Dialog } from "../components/ui/Dialog"
import { EntryAmount, EntryChips, EntryDialog, EntryName } from "../components/ui/EntryDialog"
import { EmptyState } from "../components/ui/EmptyState"
import { FileDrop } from "../components/ui/FileDrop"
import { useIsDesktop } from "../components/ui/layout-state"
import { AmountCell, Cell, List, Row, RowActions, type Columns } from "../components/ui/LedgerRow"
import { ErrorBody, LoadingBody } from "../components/ui/Panel"
import { Pill } from "../components/ui/Pill"
import { SegmentedControl } from "../components/ui/SegmentedControl"
import { SettingRow, SettingsList, SettingsShell } from "../components/ui/SettingsShell"
import { Sheet } from "../components/ui/Sheet"
import { Field, FieldError, FieldGrid, TextField } from "../components/ui/TextField"
import { showToast } from "../components/ui/toast-store"
import type { ThemePreference } from "../theme/runtime"
import { useThemePreference } from "../theme/useThemePreference"
import { AddDepotAction, DepotsCard } from "./DepotSettings"
import { ModulesCard, TabBarCard } from "./ModuleSettings"
import { SETTINGS_SECTIONS, useSettingsGroups, type SettingsSectionKey } from "./settings-nav"

type BalanceAnchor = components["schemas"]["BalanceAnchorOut"]

type IngestTokenMetadata = components["schemas"]["IngestTokenMetadataOut"]

type SettingsPayload = {
  auto_categorization: AutoCategorizationSettingsData
  current_balance: number
  balance_anchors: BalanceAnchor[]
  ingest_token: IngestTokenMetadata | null
}

const SETTINGS_QUERY = { queryKey: ["settings"], queryFn: () => apiFetch<SettingsPayload>("/api/settings") }

type CsvPreviewRow = {
  date: string
  type: string
  is_reimbursement: boolean
  amount_cents: number
  category: string | null
  title: string
  description: string | null
  category_id: number | null
}

type CsvPreviewResponse = { rows: CsvPreviewRow[]; errors: string[] }

type ChatDays = "7" | "14" | "30" | "90"
const CHAT_DAYS_OPTIONS: Array<{ value: ChatDays; label: string }> = [
  { value: "7", label: t("7 days") },
  { value: "14", label: t("14 days") },
  { value: "30", label: t("30 days") },
  { value: "90", label: t("90 days") },
]
const THEME_OPTIONS: Array<{ value: ThemePreference; label: string }> = [
  { value: "system", label: t("System") },
  { value: "light", label: t("Light") },
  { value: "dark", label: t("Dark") },
]
const SNAPSHOT_COLUMNS: Columns = { columns: "minmax(0, 1fr) auto 28px" }
const PREVIEW_COLUMNS: Columns = {
  columns: "96px minmax(0, 1fr) minmax(0, 160px) 110px",
  mobileColumns: "minmax(0, 1fr) auto",
}
const PREVIEW_ROWS = 15

function parseBalance(raw: string): number | null {
  return parseSignedAmountCents(raw)
}

function ProfileCard() {
  const navigate = useNavigate()
  const { user, logout } = useAuth()
  const [signingOut, setSigningOut] = useState(false)
  const signOut = async () => {
    setSigningOut(true)
    try {
      await logout()
      navigate("/login", { replace: true })
    } finally {
      setSigningOut(false)
    }
  }
  return (
    <Sheet title={t("Profile")} body="flush">
      <SettingRow label={t("Username")}>{user?.username}</SettingRow>
      <SettingRow label={t("Session")}>
        <Button variant="quiet" icon={SignOutIcon} disabled={signingOut} aria-busy={signingOut || undefined} onClick={() => void signOut()}>{t("Sign out")}</Button>
      </SettingRow>
    </Sheet>
  )
}

function IngestTokenCard({ token }: { token: IngestTokenMetadata | null }) {
  const queryClient = useQueryClient()
  const [generated, setGenerated] = useState("")
  const tokenField = useRef<HTMLInputElement>(null)
  const rotate = useMutation({
    mutationFn: () => apiFetch<{ token: string; ingest_token: IngestTokenMetadata }>("/api/settings/ingest-token", { method: "POST" }),
    onSuccess: (result) => {
      setGenerated(result.token)
      showToast({ message: token ? t("Ingest token rotated.") : t("Ingest token created.") })
      void queryClient.invalidateQueries({ queryKey: ["settings"] })
    },
  })
  const revoke = useMutation({
    mutationFn: () => apiFetch<{ status: string }>("/api/settings/ingest-token", { method: "DELETE" }),
    onSuccess: () => {
      setGenerated("")
      showToast({ message: t("Ingest token revoked.") })
      void queryClient.invalidateQueries({ queryKey: ["settings"] })
    },
  })
  const busy = rotate.isPending || revoke.isPending
  const error = rotate.error
    ? getApiErrorMessage(rotate.error, t("Unable to create ingest token."))
    : revoke.error
      ? getApiErrorMessage(revoke.error, t("Unable to revoke ingest token."))
      : null

  return (
    <Sheet title={t("Ingest token")} body="flush">
      <SettingRow
        label={token ? t("Token ending in {tokenHint}", { tokenHint: token.token_hint }) : t("No token")}
        detail={token ? (token.last_used_at ? t("Used {shortdatetime}", { shortdatetime: formatShortDateTime(token.last_used_at) }) : t("Not used yet")) : undefined}
      >
        <Button
          variant="quiet"
          disabled={busy}
          onClick={() => {
            revoke.reset()
            rotate.mutate()
          }}
        >
          {token ? t("Rotate token") : t("Create token")}
        </Button>
        {token ? (
          <Button
            variant="danger"
            disabled={busy}
            onClick={async () => {
              const confirmed = await confirmDialog({
                title: t("Revoke the ingest token?"),
                description: t("Clients that use it stop working."),
                confirmLabel: t("Revoke"),
                tone: "danger",
              })
              if (!confirmed) return
              rotate.reset()
              revoke.mutate()
            }}
          >{t("Revoke")}</Button>
        ) : null}
      </SettingRow>
      {generated ? (
        <SettingRow label={t("Copy the new token now. It is shown once.")} stack>
          <TextField
            ref={tokenField}
            readOnly
            value={generated}
            aria-label={t("New ingest token")}
            onFocus={(event) => event.target.select()}
          />
          <IconButton
            icon={CopyIcon}
            label={t("Copy token")}
            onClick={async () => {
              if (await copyText(generated)) {
                showToast({ message: t("Token copied.") })
                return
              }
              tokenField.current?.focus()
              tokenField.current?.select()
              showToast({ message: t("Could not copy the token. Copy it from the field.") })
            }}
          />
        </SettingRow>
      ) : null}
      {error ? (
        <SettingRow label={<FieldError>{error}</FieldError>} />
      ) : null}
    </Sheet>
  )
}

function AppearanceCard() {
  const { preference, setPreference } = useThemePreference()
  return (
    <Sheet body="flush">
      <SettingRow label={t("Language")}>
        <SegmentedControl<LanguagePreference>
          label={t("Language")}
          value={languagePreference}
          onChange={setLanguagePreference}
          options={[
            { value: "system", label: t("System") },
            { value: "en", label: "English" },
            { value: "de", label: "Deutsch" },
          ]}
        />
      </SettingRow>
      <SettingRow label={t("Theme")}>
        <SegmentedControl label={t("Theme")} value={preference} options={THEME_OPTIONS} onChange={setPreference} />
      </SettingRow>
    </Sheet>
  )
}

type AssistantSettings = components["schemas"]["AssistantSettingsOut"]

const ASSISTANT_SETTINGS_QUERY = {
  queryKey: ["assistant-settings"],
  queryFn: () => apiFetch<AssistantSettings>("/api/assistant/settings"),
}

function AssistantCard() {
  const queryClient = useQueryClient()
  const { data, isLoading, error } = useQuery(ASSISTANT_SETTINGS_QUERY)
  const save = useMutation({
    mutationFn: (chatDays: number) =>
      apiFetch<AssistantSettings>("/api/assistant/settings", { method: "PUT", body: JSON.stringify({ chat_days: chatDays }) }),
    onSuccess: (result) => queryClient.setQueryData(["assistant-settings"], result),
  })
  if (isLoading) return <LoadingBody label={t("Loading Assistant settings…")} />
  if (error || !data) return <ErrorBody message={t("Unable to load Assistant settings.")} />
  const days = save.isPending ? save.variables : data.chat_days
  return (
    <Sheet title={t("Assistant")} body="flush">
      <SettingRow label={t("Keep chats")}>
        <SegmentedControl label={t("Keep chats")} value={String(days) as ChatDays} options={CHAT_DAYS_OPTIONS} onChange={(value) => save.mutate(Number(value))} />
      </SettingRow>
      {save.error ? <SettingRow label={<FieldError>{getApiErrorMessage(save.error, t("Unable to save how long chats are kept."))}</FieldError>} /> : null}
    </Sheet>
  )
}

function invalidateSnapshotViews(queryClient: QueryClient) {
  for (const key of ["settings", "dashboard", "forecast"]) {
    void queryClient.invalidateQueries({ queryKey: [key] })
  }
  void queryClient.invalidateQueries({ queryKey: [...PORTFOLIO_KEY, "net-worth"] })
}

function AsOfChip({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const [draft, setDraft] = useState(value)
  const [error, setError] = useState<string | null>(null)
  return (
    <FormPopover
      label={t("As of")}
      submitLabel={t("Done")}
      error={error}
      onOpen={() => {
        setDraft(value)
        setError(null)
      }}
      onSubmit={() => {
        if (!draft) {
          setError(t("Select a date and time."))
          return false
        }
        onChange(draft)
        return true
      }}
      trigger={
        <Pill icon={CalendarBlankIcon} aria-label={t("As of {value}", { value: occurredChipLabel(value) })}>
          {occurredChipLabel(value)}
        </Pill>
      }
    >
      <Field label={t("As of")}>
        <TextField type="datetime-local" autoFocus value={draft} onChange={(event) => setDraft(event.target.value)} />
      </Field>
    </FormPopover>
  )
}

function AddSnapshotDialog({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient()
  const [asOf, setAsOf] = useState(currentLocalDateTime)
  const [balance, setBalance] = useState("")
  const [note, setNote] = useState("")
  const [balanceError, setBalanceError] = useState<string | null>(null)
  const create = useMutation({
    mutationFn: (payload: Record<string, unknown>) =>
      apiFetch<{ id: number }>("/api/settings/balance-anchors", { method: "POST", body: JSON.stringify(payload) }),
    onSuccess: () => {
      invalidateSnapshotViews(queryClient)
      onClose()
    },
  })
  const submit = () => {
    const balanceCents = parseBalance(balance)
    setBalanceError(balanceCents === null ? t("Enter a valid balance.") : null)
    if (balanceCents === null) return
    create.mutate({ as_of_at: `${asOf}:00`, balance_cents: balanceCents, note: note.trim() || null })
  }
  return (
    <EntryDialog
      open
      onOpenChange={(next) => {
        if (!next) onClose()
      }}
      title={t("Add snapshot")}
      submitLabel={t("Add snapshot")}
      onSubmit={submit}
      pending={create.isPending}
      error={create.error ? getApiErrorMessage(create.error, t("Unable to save the snapshot.")) : null}
    >
      <EntryAmount
        autoFocus
        inputMode="text"
        aria-label={t("Balance")}
        placeholder="0,00 €"
        value={balance}
        error={balanceError}
        onChange={(event) => setBalance(event.target.value)}
      />
      <EntryName aria-label={t("Note")} placeholder={t("Note")} maxLength={200} value={note} onChange={(event) => setNote(event.target.value)} />
      <EntryChips>
        <AsOfChip value={asOf} onChange={setAsOf} />
      </EntryChips>
    </EntryDialog>
  )
}

function AddSnapshotAction() {
  const isDesktop = useIsDesktop()
  const [adding, setAdding] = useState(false)
  return (
    <>
      <Button variant="primary" icon={PlusIcon} aria-label={t("Add snapshot")} onClick={() => setAdding(true)}>
        {isDesktop ? t("Add snapshot") : t("Add")}
      </Button>
      {adding ? <AddSnapshotDialog onClose={() => setAdding(false)} /> : null}
    </>
  )
}

function SnapshotDialog({ anchor, onClose }: { anchor: BalanceAnchor; onClose: () => void }) {
  const queryClient = useQueryClient()
  const [asOf, setAsOf] = useState(anchor.as_of_at.slice(0, 16))
  const [balance, setBalance] = useState(amountInput(anchor.balance_cents))
  const [note, setNote] = useState(anchor.note ?? "")
  const [errors, setErrors] = useState<{ asOf?: string; balance?: string }>({})
  const save = useMutation({
    mutationFn: (payload: Record<string, unknown>) =>
      apiFetch<{ id: number }>(`/api/settings/balance-anchors/${anchor.id}`, { method: "PUT", body: JSON.stringify(payload) }),
    onSuccess: () => {
      invalidateSnapshotViews(queryClient)
      onClose()
    },
  })
  const remove = useMutation({
    mutationFn: (id: number) => apiFetch<{ status: string }>(`/api/settings/balance-anchors/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      invalidateSnapshotViews(queryClient)
      onClose()
    },
  })
  const submit = () => {
    const balanceCents = parseBalance(balance)
    const nextErrors = {
      asOf: asOf ? undefined : t("Select a date and time."),
      balance: balanceCents === null ? t("Enter a valid balance.") : undefined,
    }
    setErrors(nextErrors)
    remove.reset()
    if (nextErrors.asOf || nextErrors.balance) return
    save.mutate({ as_of_at: `${asOf}:00`, balance_cents: balanceCents, note: note.trim() || null })
  }
  const mutationError = save.error ?? remove.error

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
      title={t("Edit snapshot")}
      size="narrow"
      footerStart={
        <Button
          variant="danger"
          disabled={remove.isPending}
          onClick={async () => {
            if (!(await confirmSnapshotDelete())) return
            setErrors({})
            save.reset()
            remove.mutate(anchor.id)
          }}
        >{t("Delete")}</Button>
      }
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>{t("Cancel")}</Button>
          <Button variant="primary" disabled={save.isPending} aria-busy={save.isPending || undefined} onClick={submit}>{t("Save")}</Button>
        </>
      }
    >
      <form
        onSubmit={(event) => {
          event.preventDefault()
          submit()
        }}
      >
        <FieldGrid narrow>
          <Field label={t("As of")} error={errors.asOf}>
            <TextField type="datetime-local" value={asOf} autoFocus onChange={(event) => setAsOf(event.target.value)} />
          </Field>
          <Field label={t("Balance")} error={errors.balance}>
            <TextField suffix="€" placeholder="0,00" value={balance} onChange={(event) => setBalance(event.target.value)} />
          </Field>
          <Field label={t("Note")}>
            <TextField maxLength={200} placeholder={t("Bank statement")} value={note} onChange={(event) => setNote(event.target.value)} />
          </Field>
        </FieldGrid>
        {mutationError ? <FieldError>{getApiErrorMessage(mutationError, t("Unable to save the snapshot."))}</FieldError> : null}
        {/* oxlint-disable-next-line jsx-a11y/control-has-associated-label -- A hidden button lets Enter submit the form. */}
        <button type="submit" hidden />
      </form>
    </Dialog>
  )
}

async function confirmSnapshotDelete() {
  return confirmDialog({ title: t("Delete this balance snapshot?"), confirmLabel: t("Delete"), tone: "danger" })
}

function SnapshotsCard({ data }: { data: SettingsPayload }) {
  const queryClient = useQueryClient()
  const isDesktop = useIsDesktop()
  const [editing, setEditing] = useState<BalanceAnchor | null>(null)
  const remove = useMutation({
    mutationFn: (id: number) => apiFetch<{ status: string }>(`/api/settings/balance-anchors/${id}`, { method: "DELETE" }),
    onSuccess: () => invalidateSnapshotViews(queryClient),
  })
  return (
    <>
      <Sheet body="flush">
        <SettingRow label={t("Current balance")}>
          <Amount cents={data.current_balance} />
        </SettingRow>
        {data.balance_anchors.length ? (
          <List flat label={t("Balance snapshots")}>
            {data.balance_anchors.map((anchor) => (
              <Row
                key={anchor.id}
                {...SNAPSHOT_COLUMNS}
                label={t("Snapshot {shortdatetime}", { shortdatetime: formatShortDateTime(anchor.as_of_at) })}
                onOpen={() => setEditing(anchor)}
              >
                <Cell detail={anchor.note || undefined}>{formatShortDateTime(anchor.as_of_at)}</Cell>
                <AmountCell>
                  <Amount cents={anchor.balance_cents} />
                </AmountCell>
                <RowActions reveal={isDesktop}>
                  <IconButton
                    icon={XIcon}
                    label={t("Delete snapshot {shortdatetime}", { shortdatetime: formatShortDateTime(anchor.as_of_at) })}
                    size="small"
                    disabled={remove.isPending}
                    onClick={async () => {
                      if (await confirmSnapshotDelete()) remove.mutate(anchor.id)
                    }}
                  />
                </RowActions>
              </Row>
            ))}
          </List>
        ) : (
          <EmptyState inline>{t("No snapshots yet")}</EmptyState>
        )}
        {remove.error ? <SettingRow label={<FieldError>{getApiErrorMessage(remove.error, t("Unable to delete the snapshot."))}</FieldError>} /> : null}
      </Sheet>
      {editing ? <SnapshotDialog anchor={editing} onClose={() => setEditing(null)} /> : null}
    </>
  )
}

function ExportCard() {
  return (
    <Sheet title={t("Export")} body="flush">
      <SettingRow label={t("Transactions as CSV")}>
        <LinkButton variant="quiet" icon={DownloadSimpleIcon} to="/api/export/csv" reloadDocument aria-label={t("Download transactions as CSV")}>{t("Download")}</LinkButton>
      </SettingRow>
      <SettingRow label={t("Portable archive")}>
        <LinkButton variant="quiet" icon={DownloadSimpleIcon} to="/api/export/portable.zip" reloadDocument aria-label={t("Download portable archive")}>{t("Download")}</LinkButton>
      </SettingRow>
    </Sheet>
  )
}

function CsvImportCard() {
  const isDesktop = useIsDesktop()
  const queryClient = useQueryClient()
  const [file, setFile] = useState<File | null>(null)
  const form = (chosen: File) => {
    const body = new FormData()
    body.append("file", chosen)
    return body
  }
  const preview = useMutation({
    mutationFn: (chosen: File) =>
      apiFetchFormData<CsvPreviewResponse>("/api/import/csv/preview", { method: "POST", body: form(chosen) }),
  })
  const commit = useMutation({
    mutationFn: (chosen: File) =>
      apiFetchFormData<{ imported_count: number }>("/api/import/csv/commit", { method: "POST", body: form(chosen) }),
    onSuccess: (result) => {
      showToast({ message: (result.imported_count === 1 ? t("Imported {importedCount} transaction.", { importedCount: result.imported_count }) : t("Imported {importedCount} transactions.", { importedCount: result.imported_count })) })
      setFile(null)
      preview.reset()
      void queryClient.invalidateQueries({ queryKey: ["transactions"] })
      void queryClient.invalidateQueries({ queryKey: [...PORTFOLIO_KEY, "net-worth"] })
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] })
    },
  })
  const choose = (chosen: File) => {
    setFile(chosen)
    commit.reset()
    preview.mutate(chosen)
  }
  const result = preview.data
  const importLabel = result?.rows.length === 1
    ? t("Import {length} transaction", { length: result.rows.length })
    : result
      ? t("Import {length} transactions", { length: result.rows.length })
      : t("Import")
  const error = preview.error
    ? getApiErrorMessage(preview.error, t("Unable to preview CSV import."))
    : commit.error
      ? getApiErrorMessage(commit.error, t("Unable to import CSV."))
      : null

  return (
    <Sheet
      title={t("Import CSV")}
      meta={file ? file.name : undefined}
      actions={
        file && result?.rows.length && !result.errors.length ? (
          <Button variant="primary" disabled={commit.isPending} aria-busy={commit.isPending || undefined} aria-label={importLabel} onClick={() => commit.mutate(file)}>
            {isDesktop ? importLabel : t("Import")}
          </Button>
        ) : null
      }
    >
      <FileDrop accept=".csv" label={t("CSV file")} disabled={preview.isPending || commit.isPending} onFile={choose}>
        {preview.isPending ? t("Reading the file…") : file ? t("Drop another CSV file or choose one") : t("Drop a CSV file or choose one")}
      </FileDrop>
      {error ? <FieldError>{error}</FieldError> : null}
      {result?.errors.slice(0, 8).map((message) => (
        <FieldError key={message}>{message}</FieldError>
      ))}
      {result ? (
        result.rows.length ? (
          <List flat label={t("Preview")}>
            {result.rows.slice(0, PREVIEW_ROWS).map((row, index) => (
              <Row key={`${index}-${row.date}-${row.title}`} {...PREVIEW_COLUMNS} label={row.title}>
                <Cell tone="muted" hide="mobile">
                  {formatShortDate(row.date)}
                </Cell>
                <Cell>{row.title}</Cell>
                <Cell tone="muted" hide="mobile">
                  {categoryLabel(row.category) ?? t("Uncategorized")}
                </Cell>
                <AmountCell>
                  <Amount cents={row.amount_cents} kind={row.type === "income" ? "income" : "expense"} />
                </AmountCell>
              </Row>
            ))}
          </List>
        ) : (
          <EmptyState inline>{t("The file has no rows to import")}</EmptyState>
        )
      ) : null}
      {result && result.rows.length > PREVIEW_ROWS ? (
        <EmptyState inline>{result.rows.length - PREVIEW_ROWS === 1 ? t("1 more row is not shown.") : t("{value} more rows are not shown.", { value: result.rows.length - PREVIEW_ROWS })}</EmptyState>
      ) : null}
    </Sheet>
  )
}

const SECTION_ACTIONS: Partial<Record<SettingsSectionKey, ReactNode>> = {
  snapshots: <AddSnapshotAction />,
  depots: <AddDepotAction />,
}

function PhoneSettings() {
  const groups = useSettingsGroups()
  const { data: settings } = useQuery(SETTINGS_QUERY)
  const { user } = useAuth()
  const { expenses, portfolio } = useModules()
  const assistant = useQuery({
    ...ASSISTANT_SETTINGS_QUERY,
    enabled: groups.some((group) => group.sections.some((entry) => entry.key === "assistant")),
  })
  return (
    <SettingsList
      groups={groups}
      values={{
        account: user?.username,
        modules: [expenses && t("Expenses"), portfolio && t("Portfolio")].filter(Boolean).join(", "),
        categorization: settings && (settings.auto_categorization.enabled ? t("On") : t("Off")),
        assistant: CHAT_DAYS_OPTIONS.find((option) => option.value === String(assistant.data?.chat_days))?.label,
        snapshots: settings?.balance_anchors.length || undefined,
      }}
    />
  )
}

function SettingsPage() {
  const isDesktop = useIsDesktop()
  const { section } = useParams()
  return section === undefined && !isDesktop ? <PhoneSettings /> : <SettingsSectionPage section={section ?? "account"} />
}

function SettingsSectionPage({ section }: { section: string }) {
  const groups = useSettingsGroups()
  const { expenses } = useModules()
  const queryClient = useQueryClient()
  const { data, isLoading, error } = useQuery({
    ...SETTINGS_QUERY,
    refetchInterval: (query) =>
      query.state.data?.auto_categorization.enabled && query.state.data.auto_categorization.training_status === "training"
        ? 2000
        : false,
  })
  const listed = groups.some((group) => group.sections.some((entry) => entry.key === section))
  if (!SETTINGS_SECTIONS.includes(section as SettingsSectionKey) || !listed) return <Navigate to="/settings" replace />
  const key = section as SettingsSectionKey
  const needsData = key === "account" || key === "categorization" || key === "snapshots"

  return (
    <SettingsShell
      title={t("Settings")}
      groups={groups}
      current={key}
      actions={SECTION_ACTIONS[key]}
    >
      {key === "account" ? <ProfileCard /> : null}
      {needsData && isLoading ? <LoadingBody label={t("Loading settings…")} /> : null}
      {needsData && !isLoading && (error || !data) ? <ErrorBody message={t("Unable to load settings.")} /> : null}
      {key === "account" && data ? <IngestTokenCard token={data.ingest_token} /> : null}
      {key === "appearance" ? (
        <>
          <AppearanceCard />
          <TabBarCard />
        </>
      ) : null}
      {key === "modules" ? <ModulesCard /> : null}
      {key === "depots" ? <DepotsCard /> : null}
      {key === "categorization" && data ? (
        <AutoCategorizationSettings
          settings={data.auto_categorization}
          onSaved={(auto_categorization) => {
            queryClient.setQueryData<SettingsPayload>(["settings"], (previous) => (previous ? { ...previous, auto_categorization } : previous))
            void queryClient.invalidateQueries({ queryKey: ["transactions", "uncategorized"] })
          }}
        />
      ) : null}
      {key === "assistant" ? <AssistantCard /> : null}
      {key === "snapshots" && data ? <SnapshotsCard data={data} /> : null}
      {key === "data" ? (
        <>
          <ExportCard />
          {expenses ? <CsvImportCard /> : null}
        </>
      ) : null}
    </SettingsShell>
  )
}

export default SettingsPage
