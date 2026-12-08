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
import { SettingRow, SettingsShell } from "../components/ui/SettingsShell"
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
  { value: "7", label: "7 days" },
  { value: "14", label: "14 days" },
  { value: "30", label: "30 days" },
  { value: "90", label: "90 days" },
]
const THEME_OPTIONS: Array<{ value: ThemePreference; label: string }> = [
  { value: "system", label: "System" },
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
]
// The note sits under the date, so the amount lines up with the current balance above.
const SNAPSHOT_COLUMNS: Columns = { columns: "minmax(0, 1fr) auto 28px" }
const PREVIEW_COLUMNS: Columns = {
  columns: "96px minmax(0, 1fr) minmax(0, 160px) 110px",
  mobileColumns: "minmax(0, 1fr) auto",
}
const PREVIEW_ROWS = 15

// A balance may be negative, written with "-" or the "−" the app displays.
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
    <Sheet title="Profile" body="flush">
      <SettingRow label="Username">{user?.username}</SettingRow>
      <SettingRow label="Session">
        <Button variant="quiet" icon={SignOutIcon} disabled={signingOut} aria-busy={signingOut || undefined} onClick={() => void signOut()}>
          Sign out
        </Button>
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
      showToast({ message: token ? "Ingest token rotated." : "Ingest token created." })
      void queryClient.invalidateQueries({ queryKey: ["settings"] })
    },
  })
  const revoke = useMutation({
    mutationFn: () => apiFetch<{ status: string }>("/api/settings/ingest-token", { method: "DELETE" }),
    onSuccess: () => {
      setGenerated("")
      showToast({ message: "Ingest token revoked." })
      void queryClient.invalidateQueries({ queryKey: ["settings"] })
    },
  })
  const busy = rotate.isPending || revoke.isPending
  const error = rotate.error
    ? getApiErrorMessage(rotate.error, "Unable to create ingest token.")
    : revoke.error
      ? getApiErrorMessage(revoke.error, "Unable to revoke ingest token.")
      : null

  return (
    <Sheet title="Ingest token" body="flush">
      <SettingRow
        label={token ? `Token ending in ${token.token_hint}` : "No token"}
        detail={token ? (token.last_used_at ? `Used ${formatShortDateTime(token.last_used_at)}` : "Not used yet") : undefined}
      >
        <Button
          variant="quiet"
          disabled={busy}
          onClick={() => {
            revoke.reset()
            rotate.mutate()
          }}
        >
          {token ? "Rotate token" : "Create token"}
        </Button>
        {token ? (
          <Button
            variant="danger"
            disabled={busy}
            onClick={async () => {
              const confirmed = await confirmDialog({
                title: "Revoke the ingest token?",
                description: "Clients that use it stop working.",
                confirmLabel: "Revoke",
                tone: "danger",
              })
              if (!confirmed) return
              rotate.reset()
              revoke.mutate()
            }}
          >
            Revoke
          </Button>
        ) : null}
      </SettingRow>
      {generated ? (
        <SettingRow label="Copy the new token now. It is shown once." stack>
          <TextField
            ref={tokenField}
            readOnly
            value={generated}
            aria-label="New ingest token"
            onFocus={(event) => event.target.select()}
          />
          <IconButton
            icon={CopyIcon}
            label="Copy token"
            onClick={async () => {
              if (await copyText(generated)) {
                showToast({ message: "Token copied." })
                return
              }
              // Selected, so it can be copied by hand.
              tokenField.current?.focus()
              tokenField.current?.select()
              showToast({ message: "Could not copy the token. Copy it from the field." })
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
      <SettingRow label="Theme">
        <SegmentedControl label="Theme" value={preference} options={THEME_OPTIONS} onChange={setPreference} />
      </SettingRow>
    </Sheet>
  )
}

type AssistantSettings = components["schemas"]["AssistantSettingsOut"]

// The server deletes chats this long after their last message.
function AssistantCard() {
  const queryClient = useQueryClient()
  const { data, isLoading, error } = useQuery({
    queryKey: ["assistant-settings"],
    queryFn: () => apiFetch<AssistantSettings>("/api/assistant/settings"),
  })
  const save = useMutation({
    mutationFn: (chatDays: number) =>
      apiFetch<AssistantSettings>("/api/assistant/settings", { method: "PUT", body: JSON.stringify({ chat_days: chatDays }) }),
    onSuccess: (result) => queryClient.setQueryData(["assistant-settings"], result),
  })
  if (isLoading) return <LoadingBody label="Loading Assistant settings…" />
  if (error || !data) return <ErrorBody message="Unable to load Assistant settings." />
  const days = save.isPending ? save.variables : data.chat_days
  return (
    <Sheet title="Assistant" body="flush">
      <SettingRow label="Keep chats">
        <SegmentedControl label="Keep chats" value={String(days) as ChatDays} options={CHAT_DAYS_OPTIONS} onChange={(value) => save.mutate(Number(value))} />
      </SettingRow>
      {save.error ? <SettingRow label={<FieldError>{getApiErrorMessage(save.error, "Unable to save how long chats are kept.")}</FieldError>} /> : null}
    </Sheet>
  )
}

// Snapshots set the balances that Dashboard, Forecast and the portfolio's net worth show.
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
      label="As of"
      submitLabel="Done"
      error={error}
      onOpen={() => {
        setDraft(value)
        setError(null)
      }}
      onSubmit={() => {
        if (!draft) {
          setError("Select a date and time.")
          return false
        }
        onChange(draft)
        return true
      }}
      trigger={
        <Pill icon={CalendarBlankIcon} aria-label={`As of ${occurredChipLabel(value)}`}>
          {occurredChipLabel(value)}
        </Pill>
      }
    >
      <Field label="As of">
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
    setBalanceError(balanceCents === null ? "Enter a valid balance." : null)
    if (balanceCents === null) return
    create.mutate({ as_of_at: `${asOf}:00`, balance_cents: balanceCents, note: note.trim() || null })
  }
  return (
    <EntryDialog
      open
      onOpenChange={(next) => {
        if (!next) onClose()
      }}
      title="Add snapshot"
      submitLabel="Add snapshot"
      onSubmit={submit}
      pending={create.isPending}
      error={create.error ? getApiErrorMessage(create.error, "Unable to save the snapshot.") : null}
    >
      {/* A balance may be negative, and the decimal keypad has no minus. */}
      <EntryAmount
        autoFocus
        inputMode="text"
        aria-label="Balance"
        placeholder="0,00 €"
        value={balance}
        error={balanceError}
        onChange={(event) => setBalance(event.target.value)}
      />
      <EntryName aria-label="Note" placeholder="Note" maxLength={200} value={note} onChange={(event) => setNote(event.target.value)} />
      <EntryChips>
        <AsOfChip value={asOf} onChange={setAsOf} />
      </EntryChips>
    </EntryDialog>
  )
}

// In the page header, like every other create action.
function AddSnapshotAction() {
  const isDesktop = useIsDesktop()
  const [adding, setAdding] = useState(false)
  return (
    <>
      <Button variant="primary" icon={PlusIcon} aria-label="Add snapshot" onClick={() => setAdding(true)}>
        {isDesktop ? "Add snapshot" : "Add"}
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
      asOf: asOf ? undefined : "Select a date and time.",
      balance: balanceCents === null ? "Enter a valid balance." : undefined,
    }
    setErrors(nextErrors)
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
      title="Edit snapshot"
      size="narrow"
      footerStart={
        <Button
          variant="danger"
          disabled={remove.isPending}
          onClick={async () => {
            if (await confirmSnapshotDelete()) remove.mutate(anchor.id)
          }}
        >
          Delete
        </Button>
      }
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" disabled={save.isPending} aria-busy={save.isPending || undefined} onClick={submit}>
            Save
          </Button>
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
          <Field label="As of" error={errors.asOf}>
            <TextField type="datetime-local" value={asOf} autoFocus onChange={(event) => setAsOf(event.target.value)} />
          </Field>
          <Field label="Balance" error={errors.balance}>
            <TextField suffix="€" placeholder="0,00" value={balance} onChange={(event) => setBalance(event.target.value)} />
          </Field>
          <Field label="Note">
            <TextField maxLength={200} placeholder="Bank statement" value={note} onChange={(event) => setNote(event.target.value)} />
          </Field>
        </FieldGrid>
        {mutationError ? <FieldError>{getApiErrorMessage(mutationError, "Unable to save the snapshot.")}</FieldError> : null}
        {/* oxlint-disable-next-line jsx-a11y/control-has-associated-label -- A hidden button lets Enter submit the form. */}
        <button type="submit" hidden />
      </form>
    </Dialog>
  )
}

async function confirmSnapshotDelete() {
  return confirmDialog({ title: "Delete this balance snapshot?", confirmLabel: "Delete", tone: "danger" })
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
        <SettingRow label="Current balance">
          <Amount cents={data.current_balance} />
        </SettingRow>
        {data.balance_anchors.length ? (
          <List flat label="Balance snapshots">
            {data.balance_anchors.map((anchor) => (
              <Row
                key={anchor.id}
                {...SNAPSHOT_COLUMNS}
                label={`Snapshot ${formatShortDateTime(anchor.as_of_at)}`}
                onOpen={() => setEditing(anchor)}
              >
                <Cell detail={anchor.note || undefined}>{formatShortDateTime(anchor.as_of_at)}</Cell>
                <AmountCell>
                  <Amount cents={anchor.balance_cents} />
                </AmountCell>
                <RowActions reveal={isDesktop}>
                  <IconButton
                    icon={XIcon}
                    label={`Delete snapshot ${formatShortDateTime(anchor.as_of_at)}`}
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
          <EmptyState inline>No snapshots yet</EmptyState>
        )}
        {remove.error ? <SettingRow label={<FieldError>{getApiErrorMessage(remove.error, "Unable to delete the snapshot.")}</FieldError>} /> : null}
      </Sheet>
      {editing ? <SnapshotDialog anchor={editing} onClose={() => setEditing(null)} /> : null}
    </>
  )
}

function ExportCard() {
  return (
    <Sheet title="Export" body="flush">
      <SettingRow label="Transactions as CSV">
        <LinkButton variant="quiet" icon={DownloadSimpleIcon} to="/api/export/csv" reloadDocument aria-label="Download transactions as CSV">
          Download
        </LinkButton>
      </SettingRow>
      <SettingRow label="Portable archive">
        <LinkButton variant="quiet" icon={DownloadSimpleIcon} to="/api/export/portable.zip" reloadDocument aria-label="Download portable archive">
          Download
        </LinkButton>
      </SettingRow>
    </Sheet>
  )
}

function CsvImportCard() {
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
      showToast({ message: `Imported ${result.imported_count} transaction${result.imported_count === 1 ? "" : "s"}.` })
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
  const error = preview.error
    ? getApiErrorMessage(preview.error, "Unable to preview CSV import.")
    : commit.error
      ? getApiErrorMessage(commit.error, "Unable to import CSV.")
      : null

  return (
    <Sheet
      title="Import CSV"
      meta={file ? file.name : undefined}
      actions={
        file && result?.rows.length && !result.errors.length ? (
          <Button variant="primary" disabled={commit.isPending} aria-busy={commit.isPending || undefined} onClick={() => commit.mutate(file)}>
            {`Import ${result.rows.length} transaction${result.rows.length === 1 ? "" : "s"}`}
          </Button>
        ) : null
      }
    >
      <FileDrop accept=".csv" label="CSV file" disabled={preview.isPending || commit.isPending} onFile={choose}>
        {preview.isPending ? "Reading the file…" : file ? "Drop another CSV file or choose one" : "Drop a CSV file or choose one"}
      </FileDrop>
      {error ? <FieldError>{error}</FieldError> : null}
      {result?.errors.slice(0, 8).map((message) => (
        <FieldError key={message}>{message}</FieldError>
      ))}
      {result ? (
        result.rows.length ? (
          <List flat label="Preview">
            {result.rows.slice(0, PREVIEW_ROWS).map((row, index) => (
              <Row key={`${index}-${row.date}-${row.title}`} {...PREVIEW_COLUMNS} label={row.title}>
                <Cell tone="muted" hide="mobile">
                  {formatShortDate(row.date)}
                </Cell>
                <Cell>{row.title}</Cell>
                <Cell tone="muted" hide="mobile">
                  {row.category ?? "Uncategorized"}
                </Cell>
                <AmountCell>
                  <Amount cents={row.amount_cents} kind={row.type === "income" ? "income" : "expense"} />
                </AmountCell>
              </Row>
            ))}
          </List>
        ) : (
          <EmptyState inline>The file has no rows to import</EmptyState>
        )
      ) : null}
      {result && result.rows.length > PREVIEW_ROWS ? (
        <EmptyState inline>{result.rows.length - PREVIEW_ROWS === 1 ? "1 more row is not shown." : `${result.rows.length - PREVIEW_ROWS} more rows are not shown.`}</EmptyState>
      ) : null}
    </Sheet>
  )
}

// A section's create action, in the page header.
const SECTION_ACTIONS: Partial<Record<SettingsSectionKey, ReactNode>> = {
  snapshots: <AddSnapshotAction />,
  depots: <AddDepotAction />,
}

function SettingsPage() {
  const { section = "account" } = useParams()
  const groups = useSettingsGroups()
  const { expenses } = useModules()
  const queryClient = useQueryClient()
  const { data, isLoading, error } = useQuery({
    queryKey: ["settings"],
    queryFn: () => apiFetch<SettingsPayload>("/api/settings"),
    refetchInterval: (query) =>
      query.state.data?.auto_categorization.enabled && query.state.data.auto_categorization.training_status === "training"
        ? 2000
        : false,
  })
  // Sections of a module that is off, or of an AI feature that is off, are not listed.
  const listed = groups.some((group) => group.sections.some((entry) => entry.key === section))
  if (!SETTINGS_SECTIONS.includes(section as SettingsSectionKey) || !listed) return <Navigate to="/settings" replace />
  const key = section as SettingsSectionKey
  const needsData = key === "account" || key === "categorization" || key === "snapshots"

  return (
    <SettingsShell
      title="Settings"
      groups={groups}
      current={key}
      actions={SECTION_ACTIONS[key]}
    >
      {needsData && isLoading ? <LoadingBody label="Loading settings…" /> : null}
      {needsData && !isLoading && (error || !data) ? <ErrorBody message="Unable to load settings." /> : null}
      {key === "account" && data ? (
        <>
          <ProfileCard />
          <IngestTokenCard token={data.ingest_token} />
        </>
      ) : null}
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
            // The inbox shows model suggestions only while categorization is on.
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
