import { t } from "../i18n/messages"
import { useRef, useState, type ReactElement, type ReactNode } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import type { Icon } from "@phosphor-icons/react"
import { ArrowCounterClockwiseIcon } from "@phosphor-icons/react/ArrowCounterClockwise"
import { ArrowsLeftRightIcon } from "@phosphor-icons/react/ArrowsLeftRight"
import { BankIcon } from "@phosphor-icons/react/Bank"
import { CaretDownIcon } from "@phosphor-icons/react/CaretDown"
import { CaretLeftIcon } from "@phosphor-icons/react/CaretLeft"
import { CaretRightIcon } from "@phosphor-icons/react/CaretRight"
import { CheckCircleIcon } from "@phosphor-icons/react/CheckCircle"
import { ChecksIcon } from "@phosphor-icons/react/Checks"
import { CircleDashedIcon } from "@phosphor-icons/react/CircleDashed"
import { DotsThreeIcon } from "@phosphor-icons/react/DotsThree"
import { EyeSlashIcon } from "@phosphor-icons/react/EyeSlash"
import { FunnelIcon } from "@phosphor-icons/react/Funnel"
import { GitForkIcon } from "@phosphor-icons/react/GitFork"
import { LinkSimpleIcon } from "@phosphor-icons/react/LinkSimple"
import { MagnifyingGlassIcon } from "@phosphor-icons/react/MagnifyingGlass"
import { MoneyIcon } from "@phosphor-icons/react/Money"
import { PencilSimpleIcon } from "@phosphor-icons/react/PencilSimple"
import { PlusCircleIcon } from "@phosphor-icons/react/PlusCircle"
import { SealCheckIcon } from "@phosphor-icons/react/SealCheck"
import { UploadSimpleIcon } from "@phosphor-icons/react/UploadSimple"
import { Navigate, useSearchParams } from "react-router-dom"
import { apiFetch, apiFetchFormData, getApiErrorMessage } from "../app/api"
import type {
  BankAccount,
  BankReconciliationTransaction,
  BankRowResolution,
  BankRowsPage,
  BankStatementRow,
} from "../app/api-types"
import { formatShortDate } from "../app/format"
import { invalidateTransactionData, shortDateLabel, useSettledSearch } from "../app/transactions"
import { useCategoryColors } from "../app/category-colors"
import { confirmDialog } from "../components/confirm"
import { Amount } from "../components/ui/Amount"
import { Button, IconButton } from "../components/ui/Button"
import { CategoryGlyph, IconGlyph } from "../components/ui/CategoryGlyph"
import { DayBand } from "../components/ui/DayBand"
import { EmptyState } from "../components/ui/EmptyState"
import { useIsDesktop } from "../components/ui/layout-state"
import { AmountCell, Cell, List, ListFooter, PairRow, Row, RowActions, type Columns } from "../components/ui/LedgerRow"
import { Menu, MenuItem, MenuSeparator } from "../components/ui/Menu"
import { ErrorBody, LoadingBody, Panel, ViewRow } from "../components/ui/Panel"
import { Peek, PeekHeadline, PeekLayout, PeekSection } from "../components/ui/Peek"
import { Pill } from "../components/ui/Pill"
import { Property, PropertyLink, PropertyList } from "../components/ui/PropertyList"
import { Radio, RadioGroup } from "../components/ui/Radio"
import { SegmentedControl } from "../components/ui/SegmentedControl"
import { Switch } from "../components/ui/Switch"
import { TextField } from "../components/ui/TextField"
import { showToast } from "../components/ui/toast-store"
import { bankRowName, bankRowTitle, candidateTitle, dayDistance } from "./bank-row"
import {
  CreateFromRowDialog,
  IgnoreReasonDialog,
  ImportStatementDialog,
  ReopenCreatedDialog,
  type CreateFromRowPayload,
} from "./ReconcileDialogs"

type View = "open" | "resolved"
type OpenStatus = "suggested" | "ambiguous" | "missing"

const PAGE_SIZE = 50
const IGNORE_REASONS: Array<{ value: string; label: string; icon: Icon }> = [
  { value: "Cash withdrawal", label: t("Cash withdrawal"), icon: MoneyIcon },
  { value: "Transfer between my accounts", label: t("Transfer between my accounts"), icon: ArrowsLeftRightIcon },
  { value: "Not something I track", label: t("Not something I track"), icon: EyeSlashIcon },
]
function ignoreReasonText(reason: string): string {
  return IGNORE_REASONS.find((entry) => entry.value === reason)?.label ?? reason
}

const BANDS: Array<{ status: OpenStatus; label: string; icon: Icon }> = [
  { status: "suggested", label: t("Suggested match"), icon: SealCheckIcon },
  { status: "ambiguous", label: t("Several matches"), icon: GitForkIcon },
  { status: "missing", label: t("No match"), icon: CircleDashedIcon },
]
const OUTCOMES: Record<BankRowResolution, { label: string; empty: string; icon: Icon }> = {
  matched: { label: t("Matched"), empty: t("No matched rows"), icon: LinkSimpleIcon },
  created: { label: t("Created"), empty: t("No created rows"), icon: PlusCircleIcon },
  ignored: { label: t("Ignored"), empty: t("No ignored rows"), icon: EyeSlashIcon },
}

const OPEN_COLUMNS: Columns = {
  columns: "18px minmax(0, 220px) 56px minmax(0, 1fr) 160px 110px",
  narrowColumns: "18px minmax(0, 1fr) 56px 160px 110px",
  tightColumns: "18px minmax(0, 1fr) 56px auto",
  mobileColumns: "18px minmax(0, 1fr) auto",
}
const RESOLVED_COLUMNS: Columns = {
  columns: "18px minmax(0, 220px) 56px minmax(0, 1fr) 110px",
  narrowColumns: "18px minmax(0, 1fr) 56px 110px",
  tightColumns: "18px minmax(0, 1fr) 56px auto",
  mobileColumns: "18px minmax(0, 1fr) auto",
}
const CANDIDATE_COLUMNS: Columns = { columns: "16px 18px minmax(0, 1fr) auto auto" }

const rowCount = (count: number) => (count === 1 ? t("{count} row", { count: count }) : t("{count} rows", { count: count }))
const rowKind = (row: BankStatementRow) => (row.amount_cents > 0 ? "income" : "expense")

function BankAmount({ row }: { row: BankStatementRow }) {
  return <Amount cents={Math.abs(row.amount_cents)} kind={rowKind(row)} currency={row.currency} />
}

function IgnoreMenu({
  trigger,
  onIgnore,
  onOtherReason,
}: {
  trigger: ReactElement
  onIgnore: (reason: string) => void
  onOtherReason: () => void
}) {
  return (
    <Menu label={t("Ignore")} trigger={trigger}>
      {IGNORE_REASONS.map((reason) => (
        <MenuItem key={reason.value} icon={reason.icon} onSelect={() => onIgnore(reason.value)}>
          {reason.label}
        </MenuItem>
      ))}
      <MenuSeparator />
      <MenuItem icon={PencilSimpleIcon} onSelect={onOtherReason}>{t("Other reason…")}</MenuItem>
    </Menu>
  )
}

function ignoreTrigger(disabled = false) {
  return (
    <Button variant="ghost" disabled={disabled}>{t("Ignore")}<CaretDownIcon aria-hidden="true" />
    </Button>
  )
}

function OpenRowPeek({
  row,
  pending,
  onClose,
  onMatch,
  onCreate,
  onIgnore,
  onOtherReason,
}: {
  row: BankStatementRow
  pending: boolean
  onClose: () => void
  onMatch: (transaction: BankReconciliationTransaction, setAmount: boolean) => void
  onCreate: () => void
  onIgnore: (reason: string) => void
  onOtherReason: () => void
}) {
  const categoryColors = useCategoryColors()
  const [selected, setSelected] = useState<BankReconciliationTransaction | null>(
    row.status === "suggested" ? (row.candidates[0] ?? null) : null
  )
  const [query, setQuery] = useState("")
  const [setAmount, setSetAmount] = useState(true)
  const search = useSettledSearch(query.trim())
  const results = useQuery({
    queryKey: ["reconciliation", "candidates", row.id, search],
    queryFn: () =>
      apiFetch<{ items: BankReconciliationTransaction[] }>(
        `/api/reconciliation/bank-rows/${row.id}/candidates?query=${encodeURIComponent(search)}&limit=8`
      ),
    enabled: search.length > 0,
  })
  const found = search ? (results.data?.items ?? []).filter((item) => !row.candidates.some((candidate) => candidate.id === item.id)) : []
  const listed = [...row.candidates, ...found]
  if (selected && !listed.some((item) => item.id === selected.id)) listed.unshift(selected)
  const hasCandidates = row.candidates.length > 0
  const bankCents = Math.abs(row.amount_cents)
  const canSetAmount =
    selected !== null && selected.amount_cents !== bankCents && selected.type === rowKind(row) && row.currency === "EUR"
  const title = bankRowTitle(row)

  return (
    <Peek
      parent={t("Reconcile")}
      title={title}
      onClose={onClose}
      footer={
        <>
          <Button
            variant={hasCandidates ? "primary" : "quiet"}
            disabled={!selected || pending}
            onClick={() => selected && onMatch(selected, canSetAmount && setAmount)}
          >{t("Match")}</Button>
          <Button variant={hasCandidates ? "quiet" : "primary"} disabled={pending} onClick={onCreate}>{t("Create…")}</Button>
        </>
      }
      footerEnd={<IgnoreMenu trigger={ignoreTrigger(pending)} onIgnore={onIgnore} onOtherReason={onOtherReason} />}
    >
      <PeekHeadline title={title} figure={<BankAmount row={row} />} />
      <PropertyList>
        <Property label={t("Booked")}>{formatShortDate(row.booking_date)}</Property>
        <Property label={t("Account")}>{row.account_label}</Property>
        {row.payee && row.booking_text ? <Property label={t("Booking text")}>{row.booking_text}</Property> : null}
        {row.purpose ? <Property label={t("Purpose")}>{row.purpose}</Property> : null}
      </PropertyList>
      <PeekSection title={t("Match")}>
        {hasCandidates ? null : (
          <EmptyState inline>{t("No transaction with")} <BankAmount row={row} /> {t("within 5 days.")}</EmptyState>
        )}
        <TextField
          type="search"
          icon={MagnifyingGlassIcon}
          aria-label={t("Find a transaction")}
          placeholder={hasCandidates ? t("Find another transaction") : t("Find a transaction")}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          onClear={() => setQuery("")}
        />
        {listed.length ? (
          <RadioGroup
            label={t("Transactions")}
            value={selected ? String(selected.id) : null}
            onValueChange={(value) => setSelected(listed.find((item) => String(item.id) === value) ?? null)}
          >
            <List flat label={t("Transactions")}>
              {listed.map((item) => (
                <Row
                  key={item.id}
                  {...CANDIDATE_COLUMNS}
                  label={candidateTitle(item)}
                  selected={item.id === selected?.id}
                  onOpen={() => setSelected(item)}
                >
                  <Radio value={String(item.id)} label={candidateTitle(item)} />
                  <CategoryGlyph color={categoryColors(item.category_id)} icon={item.category_icon} name={item.category} />
                  <Cell>{candidateTitle(item)}</Cell>
                  <Cell tone="faint">{dayDistance(item.date_delta_days)}</Cell>
                  <AmountCell>
                    <Amount cents={item.amount_cents} kind={item.type} />
                  </AmountCell>
                </Row>
              ))}
            </List>
          </RadioGroup>
        ) : search && results.isSuccess ? (
          <EmptyState inline>{t("No matching transactions")}</EmptyState>
        ) : null}
        {selected && canSetAmount ? (
          <PropertyList>
            <Property label={t("Amount")}>
              <Switch label={t("Set the amount to the bank amount")} checked={setAmount} onCheckedChange={setSetAmount} />{t("Change")} <Amount cents={selected.amount_cents} kind={selected.type} /> {t("to")} <BankAmount row={row} />
            </Property>
          </PropertyList>
        ) : null}
      </PeekSection>
    </Peek>
  )
}

function ResolvedRowPeek({
  row,
  pending,
  onClose,
  onReopen,
}: {
  row: BankStatementRow
  pending: boolean
  onClose: () => void
  onReopen: () => void
}) {
  const outcome = OUTCOMES[row.resolution ?? "matched"]
  const transaction = row.suggested_transaction
  const title = bankRowTitle(row)
  return (
    <Peek
      parent={t("Reconcile")}
      title={title}
      onClose={onClose}
      footer={
        <Button variant="quiet" icon={ArrowCounterClockwiseIcon} disabled={pending} onClick={onReopen}>{t("Reopen")}</Button>
      }
    >
      <PeekHeadline title={title} figure={<BankAmount row={row} />} />
      <PropertyList>
        <Property label={t("Booked")}>{formatShortDate(row.booking_date)}</Property>
        <Property label={t("Account")}>{row.account_label}</Property>
        <Property label={t("Outcome")} icon={outcome.icon}>
          {outcome.label}
        </Property>
        {row.resolution === "ignored" ? (
          <Property label={t("Reason")} empty={!row.ignore_reason}>
            {row.ignore_reason ? ignoreReasonText(row.ignore_reason) : t("None")}
          </Property>
        ) : transaction ? (
          <Property label={t("Transaction")}>
            <PropertyLink to={`/transactions/${transaction.id}`} end={<Amount cents={transaction.amount_cents} kind={transaction.type} />}>
              {candidateTitle(transaction)}
            </PropertyLink>
          </Property>
        ) : null}
        {row.resolved_at ? <Property label={t("Resolved")}>{formatShortDate(row.resolved_at)}</Property> : null}
        {row.payee && row.booking_text ? <Property label={t("Booking text")}>{row.booking_text}</Property> : null}
        {row.purpose ? <Property label={t("Purpose")}>{row.purpose}</Property> : null}
      </PropertyList>
    </Peek>
  )
}

function reconcileParams(searchParams: URLSearchParams): {
  view: View
  account: string | null
  outcome: BankRowResolution | null
  page: number
  peekId: number | null
} {
  const view: View = searchParams.get("view") === "resolved" ? "resolved" : "open"
  const account = searchParams.get("account")
  const outcomeParam = searchParams.get("outcome")
  const outcome = outcomeParam === "matched" || outcomeParam === "created" || outcomeParam === "ignored" ? outcomeParam : null
  const page = Math.max(1, Number(searchParams.get("page")) || 1)
  const peekId = Number(searchParams.get("peek")) || null
  return { view, account, outcome, page, peekId }
}

function matchedTitle(row: BankStatementRow): string {
  return row.suggested_transaction ? candidateTitle(row.suggested_transaction) : bankRowTitle(row)
}

function ImportStatementButton({ disabled, onClick }: { disabled?: boolean; onClick?: () => void }) {
  const isDesktop = useIsDesktop()
  return (
    <Button variant="primary" icon={UploadSimpleIcon} aria-label={t("Import statement")} disabled={disabled} onClick={onClick}>
      {isDesktop ? t("Import statement") : t("Import")}
    </Button>
  )
}

function pastLastPage(data: BankRowsPage, page: number, placeholder: boolean, pendingCount: number): boolean {
  return !data.items.length && page > 1 && data.total > 0 && !placeholder && pendingCount === 0
}

function rowsToReview(view: View, rows: BankRowsPage | undefined, openCount: BankRowsPage | undefined): number | undefined {
  return (view === "open" && rows ? rows : openCount)?.total
}

function ReconcileViewRow({
  view,
  account,
  outcome,
  accounts,
  openTotal,
  loading,
  onUpdate,
}: {
  view: View
  account: string | null
  outcome: BankRowResolution | null
  accounts: BankAccount[]
  openTotal: number | undefined
  loading: boolean
  onUpdate: (changes: Record<string, string | null>) => void
}) {
  const isDesktop = useIsDesktop()
  const latestImport = [...accounts]
    .filter((entry) => entry.last_import_at && (!account || entry.label === account))
    .sort((a, b) => (b.last_import_at ?? "").localeCompare(a.last_import_at ?? ""))[0]
  return (
    <ViewRow end={isDesktop && latestImport?.last_import_at ? t("{label} last imported {value}", { label: latestImport.label, value: shortDateLabel(latestImport.last_import_at.slice(0, 10)) }) : null}>
      <SegmentedControl
        label={t("Reconcile view")}
        value={view}
        options={[
          { value: "open", label: t("To review"), count: openTotal ?? "–" },
          { value: "resolved", label: t("Resolved") },
        ]}
        onChange={(next) => onUpdate({ view: next === "open" ? null : next, outcome: null, page: null, peek: null })}
      />
      {accounts.length || loading ? (
        <Menu
          label={t("Account")}
          align="start"
          trigger={
            <Pill icon={BankIcon} set={account !== null}>
              {account ?? t("All accounts")}
            </Pill>
          }
        >
          <MenuItem checked={account === null} onSelect={() => onUpdate({ account: null, page: null, peek: null })}>{t("All accounts")}</MenuItem>
          {accounts.map((entry) => (
            <MenuItem
              key={entry.label}
              checked={account === entry.label}
              onSelect={() => onUpdate({ account: entry.label, page: null, peek: null })}
            >
              {entry.label}
            </MenuItem>
          ))}
        </Menu>
      ) : null}
      {view === "resolved" ? (
        <Menu
          label={t("Outcome")}
          align="start"
          trigger={
            <Pill icon={FunnelIcon} set={outcome !== null} aria-label={t("Outcome: {value}", { value: outcome ? OUTCOMES[outcome].label : t("All outcomes") })}>
              {isDesktop || outcome ? (outcome ? OUTCOMES[outcome].label : t("All outcomes")) : null}
            </Pill>
          }
        >
          <MenuItem checked={outcome === null} onSelect={() => onUpdate({ outcome: null, page: null, peek: null })}>{t("All outcomes")}</MenuItem>
          {(Object.keys(OUTCOMES) as BankRowResolution[]).map((key) => (
            <MenuItem
              key={key}
              icon={OUTCOMES[key].icon}
              checked={outcome === key}
              onSelect={() => onUpdate({ outcome: key, page: null, peek: null })}
            >
              {OUTCOMES[key].label}
            </MenuItem>
          ))}
        </Menu>
      ) : null}
    </ViewRow>
  )
}

function reconcileFooter({
  items,
  total,
  page,
  placeholder,
  hasAccounts,
  view,
  outcome,
  onUpdate,
  onImport,
}: {
  items: BankStatementRow[]
  total: number
  page: number
  placeholder: boolean
  hasAccounts: boolean
  view: View
  outcome: BankRowResolution | null
  onUpdate: (changes: Record<string, string | null>) => void
  onImport: () => void
}): ReactNode {
  const first = (page - 1) * PAGE_SIZE + 1
  return items.length ? (
    total > items.length || page > 1 ? (
      <ListFooter paged>
        {first}–{first + items.length - 1} {t("of")} {total}
        <IconButton icon={CaretLeftIcon} label={t("Previous page")} disabled={page <= 1} onClick={() => onUpdate({ page: String(page - 1), peek: null })} />
        <IconButton
          icon={CaretRightIcon}
          label={t("Next page")}
          disabled={first + items.length - 1 >= total}
          onClick={() => onUpdate({ page: String(page + 1), peek: null })}
        />
      </ListFooter>
    ) : null
  ) : placeholder ? null : !hasAccounts ? (
    <EmptyState
      icon={BankIcon}
      action={
        <Button variant="quiet" icon={UploadSimpleIcon} onClick={onImport}>{t("Import statement")}</Button>
      }
    >{t("Import a bank statement to check it against your transactions")}</EmptyState>
  ) : view === "open" ? (
    <EmptyState
      icon={CheckCircleIcon}
      action={
        <Button variant="quiet" onClick={() => onUpdate({ view: "resolved", page: null, peek: null })}>{t("Show resolved")}</Button>
      }
    >{t("Nothing to review")}</EmptyState>
  ) : (
    <EmptyState>{outcome ? OUTCOMES[outcome].empty : t("No resolved rows")}</EmptyState>
  )
}

function ReconciliationPage() {
  const isDesktop = useIsDesktop()
  const categoryColors = useCategoryColors()
  const queryClient = useQueryClient()
  const [searchParams, setSearchParams] = useSearchParams()
  const { view, account, outcome, page, peekId } = reconcileParams(searchParams)
  const [importing, setImporting] = useState(false)
  const [creating, setCreating] = useState<BankStatementRow | null>(null)
  const [ignoring, setIgnoring] = useState<BankStatementRow | null>(null)
  const [reopening, setReopening] = useState<BankStatementRow | null>(null)
  const [dialogError, setDialogError] = useState<string | null>(null)
  const [pendingIds, setPendingIds] = useState<ReadonlySet<number>>(new Set())
  const actionQueue = useRef(Promise.resolve())
  const leaving = useRef(0)
  const transactionsChanged = useRef(false)

  const listParams = (forView: View, forPage: number, limit: number) => {
    const params = new URLSearchParams({ view: forView, page: String(forPage), limit: String(limit) })
    if (account) params.set("account", account)
    if (forView === "resolved" && outcome) params.set("outcome", outcome)
    return params.toString()
  }
  const rowsParams = listParams(view, page, PAGE_SIZE)
  const rows = useQuery({
    queryKey: ["reconciliation", "rows", view, rowsParams],
    queryFn: () => apiFetch<BankRowsPage>(`/api/reconciliation/bank-rows?${rowsParams}`),
    placeholderData: (previous, previousQuery) => (previousQuery?.queryKey[2] === view ? previous : undefined),
  })
  const openParams = listParams("open", 1, 1)
  const openCount = useQuery({
    queryKey: ["reconciliation", "rows", "open", openParams],
    queryFn: () => apiFetch<BankRowsPage>(`/api/reconciliation/bank-rows?${openParams}`),
  })
  const accountsQuery = useQuery({
    queryKey: ["reconciliation", "accounts"],
    queryFn: () => apiFetch<{ accounts: BankAccount[] }>("/api/reconciliation/accounts"),
  })

  const update = (changes: Record<string, string | null>, replace = false) => {
    const next = new URLSearchParams(searchParams)
    for (const [key, value] of Object.entries(changes)) {
      if (value === null) next.delete(key)
      else next.set(key, value)
    }
    setSearchParams(next, { replace })
  }
  const accounts = accountsQuery.data?.accounts ?? []
  const openTotal = rowsToReview(view, rows.data, openCount.data)
  const viewRow = (
    <ReconcileViewRow view={view} account={account} outcome={outcome} accounts={accounts} openTotal={openTotal} loading={accountsQuery.isLoading} onUpdate={update} />
  )
  const loadingActions = (
    <>
      <ImportStatementButton disabled />
      <IconButton icon={DotsThreeIcon} label={t("More actions")} disabled />
    </>
  )
  const loadingPanel = (
    <Panel title={t("Reconcile")} actions={loadingActions} viewRow={viewRow}>
      <LoadingBody label={t("Loading bank rows…")} />
    </Panel>
  )

  if (rows.isLoading || accountsQuery.isLoading) return loadingPanel
  if (rows.error || accountsQuery.error || !rows.data || !accountsQuery.data) {
    return (
      <Panel title={t("Reconcile")} viewRow={viewRow}>
        <ErrorBody message={t("Unable to load bank rows.")} />
      </Panel>
    )
  }

  const { items, total } = rows.data
  if (pastLastPage(rows.data, page, rows.isPlaceholderData, pendingIds.size)) {
    const next = new URLSearchParams(searchParams)
    next.set("page", String(Math.ceil(total / PAGE_SIZE)))
    return (
      <>
        <Navigate replace to={{ search: next.toString() }} />
        {loadingPanel}
      </>
    )
  }
  const openPeek = (id: number) => update({ peek: String(id) }, peekId !== null)
  const closePeek = () => update({ peek: null }, true)

  const refresh = (transactions: boolean) => {
    transactionsChanged.current ||= transactions
    if (leaving.current > 0) return
    void queryClient.invalidateQueries({ queryKey: ["reconciliation"] })
    if (transactionsChanged.current) invalidateTransactionData(queryClient)
    transactionsChanged.current = false
  }
  const post = (path: string, body?: unknown) =>
    apiFetch<{ status: string; transaction_id?: number | null; previous_amount_cents?: number | null }>(
      `/api/reconciliation/bank-rows/${path}`,
      { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) }
    )
  const reopen = (
    rowId: number,
    reversing: { resolution: BankRowResolution; transactionId?: number; restoreAmountCents?: number } | undefined,
    trashCreatedTransaction: boolean
  ) =>
    post(`${rowId}/reopen`, {
      trash_created_transaction: trashCreatedTransaction,
      expected_resolution: reversing?.resolution,
      expected_transaction_id: reversing?.transactionId,
      restore_amount_cents: reversing?.restoreAmountCents,
    })
  const reopenMany = async (
    rows: Array<{ row_id: number; expected_resolution: "matched" | "ignored"; expected_transaction_id?: number }>
  ) => {
    for (let start = 0; start < rows.length; start += 500) {
      await post("reopen", { rows: rows.slice(start, start + 500) })
    }
  }

  const settleRows = (resolvedIds: number[]) => {
    const current = new URLSearchParams(window.location.search)
    const openId = Number(current.get("peek")) || null
    const currentWithoutPeek = new URLSearchParams(current)
    currentWithoutPeek.delete("peek")
    const startedWithoutPeek = new URLSearchParams(searchParams)
    startedWithoutPeek.delete("peek")
    const sameFilter = currentWithoutPeek.toString() === startedWithoutPeek.toString()
    const liveItems = queryClient.getQueryData<BankRowsPage>(["reconciliation", "rows", view, rowsParams])?.items ?? items
    const liveShown =
      view === "open" ? BANDS.flatMap((band) => liveItems.filter((row) => row.status === band.status)) : liveItems
    if (sameFilter && openId !== null && resolvedIds.includes(openId)) {
      const index = liveShown.findIndex((row) => row.id === openId)
      const remaining = (entry: BankStatementRow) => !resolvedIds.includes(entry.id)
      const next =
        view === "open" && index >= 0
          ? (liveShown.slice(index + 1).find(remaining) ?? liveShown.slice(0, index).reverse().find(remaining))
          : undefined
      if (next) current.set("peek", String(next.id))
      else current.delete("peek")
      setSearchParams(current, { replace: true })
    }
    queryClient.setQueryData<BankRowsPage>(["reconciliation", "rows", view, rowsParams], (data) => {
      if (!data) return data
      const kept = data.items.filter((row) => !resolvedIds.includes(row.id))
      return { ...data, items: kept, total: data.total - (data.items.length - kept.length) }
    })
  }

  const enqueue = async <T,>(task: () => Promise<T>): Promise<T> => {
    const previous = actionQueue.current
    let release!: () => void
    actionQueue.current = new Promise<void>((resolve) => {
      release = resolve
    })
    try {
      await previous
      return await task()
    } finally {
      release()
    }
  }

  const act = async ({
    rows: acting,
    run,
    message,
    undo,
    resolved,
    transactions = false,
  }: {
    rows: BankStatementRow[]
    run: () => Promise<string | void>
    message: string
    undo: (() => Promise<unknown>) | null
    resolved?: () => number[]
    transactions?: boolean
  }): Promise<string | null> => {
    const ids = acting.map((row) => row.id)
    setPendingIds((current) => new Set([...current, ...ids]))
    const rowsKey = ["reconciliation", "rows", view, rowsParams]
    const optimistic = !resolved
    const before = queryClient.getQueryData<BankRowsPage>(rowsKey)
    const pathBefore = window.location.pathname
    const peekBefore = new URLSearchParams(window.location.search).get("peek")
    let peekAfter = peekBefore
    if (optimistic) {
      leaving.current += 1
      await queryClient.cancelQueries({ queryKey: rowsKey, exact: true })
      settleRows(ids)
      peekAfter = new URLSearchParams(window.location.search).get("peek")
    }
    let finalMessage = message
    try {
      finalMessage = (await enqueue(run)) || message
    } catch (failure) {
      if (optimistic) {
        const order = new Map((before?.items ?? []).map((row, index) => [row.id, index]))
        queryClient.setQueryData<BankRowsPage>(rowsKey, (data) => {
          if (!data) return data
          const missing = acting.filter((row) => !data.items.some((entry) => entry.id === row.id))
          const restored = [...data.items, ...missing].sort((a, b) => (order.get(a.id) ?? order.size) - (order.get(b.id) ?? order.size))
          return { ...data, items: restored, total: data.total + missing.length }
        })
        const current = new URLSearchParams(window.location.search)
        if (window.location.pathname === pathBefore && peekBefore !== peekAfter && current.get("peek") === peekAfter) {
          if (peekBefore) current.set("peek", peekBefore)
          else current.delete("peek")
          setSearchParams(current, { replace: true })
        }
        leaving.current -= 1
        refresh(false)
      }
      return getApiErrorMessage(failure, t("Unable to update this bank row."))
    } finally {
      setPendingIds((current) => new Set([...current].filter((id) => !ids.includes(id))))
    }
    if (optimistic) leaving.current -= 1
    settleRows(resolved ? resolved() : ids)
    refresh(transactions)
    showToast({
      message: finalMessage,
      action: undo
        ? {
            label: t("Undo"),
            onClick: async () => {
              try {
                await enqueue(undo)
              } catch (failure) {
                showToast({ message: getApiErrorMessage(failure, t("Unable to undo the change.")) })
              }
              refresh(transactions)
            },
          }
        : undefined,
    })
    return null
  }
  const reportFailure = (error: string | null) => {
    if (error) showToast({ message: error })
  }

  const matchSuggestion = async (row: BankStatementRow) => {
    const candidate = row.suggested_transaction ?? row.candidates[0]
    let matchedId: number | undefined
    reportFailure(
      await act({
        rows: [row],
        run: async () => {
          matchedId = (await post(`${row.id}/accept-suggestion`)).transaction_id ?? undefined
        },
        message: t("Matched with {value}.", { value: candidate ? candidateTitle(candidate) : bankRowTitle(row) }),
        undo: () => reopen(row.id, { resolution: "matched", transactionId: matchedId }, false),
      })
    )
  }
  const matchAll = async (band: BankStatementRow[]) => {
    let matches: Array<{ row_id: number; transaction_id: number }> = []
    reportFailure(
      await act({
        rows: band,
        run: async () => {
          const result = await apiFetch<{ matches: typeof matches }>("/api/reconciliation/bank-rows/accept-suggestions", {
            method: "POST",
            body: JSON.stringify({ row_ids: band.map((row) => row.id) }),
          })
          matches = result.matches
          return t("Matched {value}.", { value: rowCount(matches.length) })
        },
        message: t("Matched."),
        resolved: () => matches.map((match) => match.row_id),
        undo: () =>
          reopenMany(
            matches.map((match) => ({
              row_id: match.row_id,
              expected_resolution: "matched" as const,
              expected_transaction_id: match.transaction_id,
            }))
          ),
      })
    )
  }
  const ignoreRemaining = async () => {
    const rows = rowCount(openTotal ?? 0)
    const confirmed = await confirmDialog({
      title: account
        ? t("Ignore {rows} to review in {account}?", { rows, account })
        : t("Ignore {rows} to review?", { rows }),
      description: t("They move to Resolved, where you can reopen them."),
      confirmLabel: t("Ignore all"),
      tone: "primary",
    })
    if (!confirmed) return
    let rowIds: number[] = []
    reportFailure(
      await act({
        rows: view === "open" ? items : [],
        run: async () => {
          const result = await apiFetch<{ row_ids: number[] }>("/api/reconciliation/bank-rows/ignore-open", {
            method: "POST",
            body: JSON.stringify({ account }),
          })
          rowIds = result.row_ids
          return t("Ignored {value}.", { value: rowCount(rowIds.length) })
        },
        message: t("Ignored."),
        resolved: () => (view === "open" ? rowIds : []),
        undo: () => reopenMany(rowIds.map((id) => ({ row_id: id, expected_resolution: "ignored" as const }))),
      })
    )
  }
  const matchTransaction = async (row: BankStatementRow, transaction: BankReconciliationTransaction, setAmount: boolean) => {
    let replacedAmount: number | undefined
    reportFailure(
      await act({
        rows: [row],
        run: async () => {
          const result = await post(`${row.id}/match-transaction`, {
            transaction_id: transaction.id,
            update_amount_to_bank: setAmount,
          })
          replacedAmount = result.previous_amount_cents ?? undefined
        },
        message: t("Matched with {value}.", { value: candidateTitle(transaction) }),
        undo: () =>
          reopen(row.id, { resolution: "matched", transactionId: transaction.id, restoreAmountCents: replacedAmount }, false),
        resolved: () => [row.id],
        transactions: setAmount,
      })
    )
  }
  const ignore = async (row: BankStatementRow, reason: string | null) =>
    act({
      rows: [row],
      run: () => post(`${row.id}/ignore`, { reason }).then(() => {}),
      message: t("Ignored."),
      undo: () => reopen(row.id, { resolution: "ignored" }, false),
    })
  const createFromRow = async (row: BankStatementRow, payload: CreateFromRowPayload, receipt: File | null) => {
    setDialogError(null)
    let createdId: number | undefined
    const error = await act({
      rows: [row],
      run: async () => {
        const created = await post(`${row.id}/create-transaction`, payload)
        createdId = created.transaction_id ?? undefined
        if (!receipt || !created.transaction_id) return
        try {
          const form = new FormData()
          form.append("file", receipt)
          await apiFetchFormData(`/api/transactions/${created.transaction_id}/attachments`, { method: "POST", body: form })
        } catch {
          return t("Created {title}, but the receipt could not be uploaded.", { title: payload.title })
        }
      },
      message: t("Created {title}.", { title: payload.title }),
      undo: () => reopen(row.id, { resolution: "created", transactionId: createdId }, true),
      transactions: true,
    })
    if (error) setDialogError(error)
    else setCreating(null)
  }
  const reopenRow = async (row: BankStatementRow, trashCreatedTransaction: boolean) => {
    const transaction = row.suggested_transaction
    const { resolution, ignore_reason: reason } = row
    const error = await act({
      rows: [row],
      run: () =>
        reopen(row.id, resolution ? { resolution, transactionId: transaction?.id } : undefined, trashCreatedTransaction).then(
          () => {}
        ),
      message: trashCreatedTransaction ? t("Moved back to review. The transaction is in Trash.") : t("Moved back to review."),
      undo:
        resolution === "ignored"
          ? () => post(`${row.id}/ignore`, { reason })
          : resolution && transaction
            ? () => post(`${row.id}/match-transaction`, { transaction_id: transaction.id, resolution })
            : null,
      transactions: trashCreatedTransaction,
    })
    reportFailure(error)
    setReopening(null)
  }
  const startCreate = (row: BankStatementRow) => {
    setDialogError(null)
    setCreating(row)
  }
  const startIgnore = (row: BankStatementRow) => {
    setDialogError(null)
    setIgnoring(row)
  }

  const peekRow = items.find((row) => row.id === peekId) ?? null
  const footer = reconcileFooter({
    items,
    total,
    page,
    placeholder: rows.isPlaceholderData,
    hasAccounts: accounts.length > 0,
    view,
    outcome,
    onUpdate: update,
    onImport: () => setImporting(true),
  })

  const suggestedPair = (row: BankStatementRow, own: BankReconciliationTransaction) => (
    <PairRow
      key={row.id}
      label={bankRowTitle(row)}
      selected={row.id === peekId}
      onOpen={() => openPeek(row.id)}
      first={{ glyph: <IconGlyph icon={BankIcon} />, title: bankRowName(row) }}
      second={{
        glyph: <CategoryGlyph color={categoryColors(own.category_id)} icon={own.category_icon} name={own.category} />,
        title: candidateTitle(own),
      }}
      amount={<BankAmount row={row} />}
    />
  )

  const openRow = (row: BankStatementRow, status: OpenStatus) => (
    <Row key={row.id} {...OPEN_COLUMNS} label={bankRowTitle(row)} selected={row.id === peekId} onOpen={() => openPeek(row.id)}>
      <IconGlyph icon={BANDS.find((band) => band.status === status)?.icon ?? CircleDashedIcon} />
      <Cell strong>{bankRowTitle(row)}</Cell>
      <Cell tone="muted" hide="mobile">
        {shortDateLabel(row.booking_date)}
      </Cell>
      {status === "suggested" && row.suggested_transaction ? (
        <Cell
          hide="narrow"
          detail={row.suggested_transaction.date_delta_days ? dayDistance(row.suggested_transaction.date_delta_days) : undefined}
        >
          <CategoryGlyph
            inline
            color={categoryColors(row.suggested_transaction.category_id)}
            icon={row.suggested_transaction.category_icon}
            name={row.suggested_transaction.category}
          />
          {candidateTitle(row.suggested_transaction)}
        </Cell>
      ) : status === "ambiguous" ? (
        <Cell tone="muted" hide="narrow">{t("{candidateCount} possible matches", { candidateCount: row.candidate_count })}</Cell>
      ) : (
        <Cell tone="faint" hide="narrow">{t("No transaction with this amount")}</Cell>
      )}
      <Cell hide="tight">
        <RowActions>
          <IgnoreMenu
            trigger={ignoreTrigger(pendingIds.has(row.id))}
            onIgnore={(reason) => void ignore(row, reason).then(reportFailure)}
            onOtherReason={() => startIgnore(row)}
          />
          {status === "suggested" ? (
            <Button variant="quiet" disabled={pendingIds.has(row.id)} onClick={() => void matchSuggestion(row)}>{t("Match")}</Button>
          ) : status === "ambiguous" ? (
            <Button variant="quiet" onClick={() => openPeek(row.id)}>{t("Choose")}</Button>
          ) : (
            <Button variant="quiet" disabled={pendingIds.has(row.id)} onClick={() => startCreate(row)}>{t("Create…")}</Button>
          )}
        </RowActions>
      </Cell>
      <AmountCell>
        <BankAmount row={row} />
      </AmountCell>
    </Row>
  )

  const resolvedRow = (row: BankStatementRow) => {
    const resolution = row.resolution ?? "matched"
    const transaction = row.suggested_transaction
    return (
      <Row key={row.id} {...RESOLVED_COLUMNS} label={bankRowTitle(row)} selected={row.id === peekId} onOpen={() => openPeek(row.id)}>
        <IconGlyph icon={OUTCOMES[resolution].icon} label={OUTCOMES[resolution].label} />
        <Cell strong>{bankRowTitle(row)}</Cell>
        <Cell tone="muted" hide="mobile">
          {shortDateLabel(row.booking_date)}
        </Cell>
        {resolution === "ignored" || !transaction ? (
          <Cell tone="muted" hide="narrow">
            {row.ignore_reason ? ignoreReasonText(row.ignore_reason) : OUTCOMES[resolution].label}
          </Cell>
        ) : (
          <Cell hide="narrow">
            <CategoryGlyph inline color={categoryColors(transaction.category_id)} icon={transaction.category_icon} name={transaction.category} />
            {candidateTitle(transaction)}
          </Cell>
        )}
        <AmountCell>
          <BankAmount row={row} />
        </AmountCell>
      </Row>
    )
  }

  return (
    <Panel
      title={t("Reconcile")}
      peekOpen={peekRow !== null}
      layout="fill"
      actions={
        <>
          <ImportStatementButton onClick={() => setImporting(true)} />
          <Menu label={t("More actions")} trigger={<IconButton icon={DotsThreeIcon} label={t("More actions")} />}>
            <MenuItem
              icon={EyeSlashIcon}
              disabled={!openTotal || pendingIds.size > 0 || rows.isPlaceholderData || openCount.isPlaceholderData}
              end={openTotal || undefined}
              onSelect={() => void ignoreRemaining()}
            >{t("Ignore remaining rows…")}</MenuItem>
          </Menu>
        </>
      }
      viewRow={viewRow}
    >
      <PeekLayout
        main={
          <List label={view === "open" ? t("Bank rows to review") : t("Resolved bank rows")} footer={footer} restoreScroll>
            {view === "open"
              ? BANDS.map((band) => {
                  const bandRows = items.filter((row) => row.status === band.status)
                  if (!bandRows.length) return null
                  return [
                    <DayBand
                      key={band.status}
                      label={band.label}
                      count={bandRows.length}
                      end={
                        band.status === "suggested" ? (
                          <Button
                            variant="ghost"
                            icon={ChecksIcon}
                            disabled={bandRows.some((row) => pendingIds.has(row.id))}
                            onClick={() => void matchAll(bandRows)}
                          >{t("Match all")}</Button>
                        ) : undefined
                      }
                    />,
                    ...bandRows.map((row) =>
                      !isDesktop && band.status === "suggested" && row.suggested_transaction
                        ? suggestedPair(row, row.suggested_transaction)
                        : openRow(row, band.status)
                    ),
                  ]
                })
              : items.map(resolvedRow)}
          </List>
        }
        peek={
          peekRow ? (
            view === "open" ? (
              <OpenRowPeek
                key={peekRow.id}
                row={peekRow}
                pending={pendingIds.has(peekRow.id)}
                onClose={closePeek}
                onMatch={(transaction, setAmount) => void matchTransaction(peekRow, transaction, setAmount)}
                onCreate={() => startCreate(peekRow)}
                onIgnore={(reason) => void ignore(peekRow, reason).then(reportFailure)}
                onOtherReason={() => startIgnore(peekRow)}
              />
            ) : (
              <ResolvedRowPeek
                key={peekRow.id}
                row={peekRow}
                pending={pendingIds.has(peekRow.id)}
                onClose={closePeek}
                onReopen={() => (peekRow.resolution === "created" ? setReopening(peekRow) : void reopenRow(peekRow, false))}
              />
            )
          ) : null
        }
      />
      {importing ? (
        <ImportStatementDialog
          accounts={accounts}
          onClose={() => setImporting(false)}
          onImported={(imported, duplicates) => {
            setImporting(false)
            void queryClient.invalidateQueries({ queryKey: ["reconciliation"] })
            update({ view: null, outcome: null, page: null, peek: null })
            showToast({
              message: duplicates
                ? t("Imported {value} and skipped {duplicates} already imported.", { value: rowCount(imported), duplicates })
                : t("Imported {value}.", { value: rowCount(imported) }),
            })
          }}
        />
      ) : null}
      {creating ? (
        <CreateFromRowDialog
          key={creating.id}
          row={creating}
          pending={pendingIds.has(creating.id)}
          error={dialogError}
          onClose={() => setCreating(null)}
          onSubmit={(payload, receipt) => void createFromRow(creating, payload, receipt)}
        />
      ) : null}
      {ignoring ? (
        <IgnoreReasonDialog
          key={ignoring.id}
          row={ignoring}
          pending={pendingIds.has(ignoring.id)}
          error={dialogError}
          onClose={() => setIgnoring(null)}
          onSubmit={(reason) =>
            void ignore(ignoring, reason).then((error) => {
              if (error) setDialogError(error)
              else setIgnoring(null)
            })
          }
        />
      ) : null}
      {reopening ? (
        <ReopenCreatedDialog
          transactionTitle={matchedTitle(reopening)}
          pending={pendingIds.has(reopening.id)}
          onClose={() => setReopening(null)}
          onReopen={(trash) => void reopenRow(reopening, trash)}
        />
      ) : null}
    </Panel>
  )
}

export default ReconciliationPage
