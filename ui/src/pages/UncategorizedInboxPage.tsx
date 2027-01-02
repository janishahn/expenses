import { t } from "../i18n/messages"
import { categoryLabel } from "../app/categories"
import { lazy, useMemo, useState, type ReactNode } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { CaretLeftIcon } from "@phosphor-icons/react/CaretLeft"
import { CaretRightIcon } from "@phosphor-icons/react/CaretRight"
import { CheckIcon } from "@phosphor-icons/react/Check"
import { CheckSquareIcon } from "@phosphor-icons/react/CheckSquare"
import { ChecksIcon } from "@phosphor-icons/react/Checks"
import { DotsThreeIcon } from "@phosphor-icons/react/DotsThree"
import { MagnifyingGlassIcon } from "@phosphor-icons/react/MagnifyingGlass"
import { ShapesIcon } from "@phosphor-icons/react/Shapes"
import { XIcon } from "@phosphor-icons/react/X"
import { Navigate, useLocation, useSearchParams } from "react-router-dom"
import { apiFetch, getApiErrorMessage } from "../app/api"
import type { CategorySummary, TransactionListItem, TransactionsResponse } from "../app/api-types"
import { dayLabel, invalidateTransactionData, useSettledSearch } from "../app/transactions"
import { CategoryPicker } from "../components/CategoryPicker"
import { confirmDialog } from "../components/confirm"
import { Amount } from "../components/ui/Amount"
import { BulkBar } from "../components/ui/BulkBar"
import { Button, IconButton, LinkButton } from "../components/ui/Button"
import { CategoryGlyph, UnknownGlyph } from "../components/ui/CategoryGlyph"
import { Combobox } from "../components/ui/Combobox"
import { EmptyState } from "../components/ui/EmptyState"
import { useIsDesktop } from "../components/ui/layout-state"
import {
  AmountCell,
  Cell,
  List,
  ListFooter,
  ListHead,
  Row,
  RowActions,
  RowLead,
  type Columns,
} from "../components/ui/LedgerRow"
import { Menu, MenuItem } from "../components/ui/Menu"
import { ErrorBody, LoadingBody, Panel, ViewRow } from "../components/ui/Panel"
import { PeekLayout, PeekLoader } from "../components/ui/Peek"
import { PeriodControl } from "../components/ui/PeriodControl"
import { periodFromSearch, writePeriodToSearch, type PeriodSelection } from "../components/ui/period"
import { Pill } from "../components/ui/Pill"
import { Confidence, SuggestionBox } from "../components/ui/SuggestionBox"
import { TextField } from "../components/ui/TextField"
import { showToast } from "../components/ui/toast-store"
import { buildSearchParams } from "../lib/searchParams"
import type { components } from "../app/api-schema"

type Suggestion = { category_id: number; confidence: number }

const TransactionPeek = lazy(() => import("./TransactionRecord").then((module) => ({ default: module.TransactionPeek })))

type InboxItem = TransactionListItem & { suggestion: Suggestion | null }

type InboxResponse = Omit<TransactionsResponse, "items"> & {
  items: InboxItem[]
  definition: { category_name: string; matched_category_ids: number[] }
}

type BulkResponse = { eligible_count: number; skipped_count: number; changes?: { category_changed?: number } }

type Selection = { mode: "ids"; ids: number[] } | { mode: "query" }

const LIST_KEYS = ["period", "start", "end", "q", "page"]
const DEFAULT_PERIOD: PeriodSelection = { slug: "all" }

const SUGGESTION_COLUMNS: Columns = {
  columns: "14px 18px minmax(160px, 1fr) 80px 170px 76px 60px 110px",
  narrowColumns: "14px 18px minmax(0, 1fr) 72px 60px 110px",
  mobileColumns: "18px minmax(0, 1fr) 72px auto",
}
const CATEGORY_COLUMNS: Columns = {
  columns: "14px 18px minmax(160px, 1fr) 80px 170px 110px",
  narrowColumns: "14px 18px minmax(0, 1fr) 110px",
  mobileColumns: "18px minmax(0, 1fr) auto",
}

function rowTitle(row: InboxItem): string {
  return row.title || t("Untitled")
}

function countLabel(count: number): string {
  return (count === 1 ? t("{count} transaction", { count }) : t("{count} transactions", { count }))
}

function isQueueEmpty(data: InboxResponse | undefined, isPlaceholderData: boolean, searchQuery: string): boolean {
  return data !== undefined && !isPlaceholderData && data.total === 0 && !data.filters.query && data.period.slug === "all" && !searchQuery
}

function pastLastPage(data: InboxResponse, isPlaceholderData: boolean): boolean {
  return !data.items.length && data.page > 1 && data.total > 0 && !isPlaceholderData
}

function pathWithSearch(pathname: string, search: URLSearchParams): string {
  return `${pathname}${search.toString() ? `?${search.toString()}` : ""}`
}

function InboxActions({ disabled = false, onSelectMode }: { disabled?: boolean; onSelectMode?: () => void }) {
  const isDesktop = useIsDesktop()
  return isDesktop ? null : (
    <Menu label={t("More actions")} trigger={<IconButton icon={DotsThreeIcon} label={t("More actions")} disabled={disabled} />}>
      <MenuItem icon={CheckSquareIcon} onSelect={onSelectMode}>{t("Select")}</MenuItem>
    </Menu>
  )
}

function InboxViewRow({
  period,
  loading,
  searchDisabled,
  search,
  onPeriod,
  onSearch,
}: {
  period: PeriodSelection
  loading: boolean
  searchDisabled: boolean
  search: string
  onPeriod: (next: PeriodSelection) => void
  onSearch: (value: string) => void
}) {
  return (
    <ViewRow>
      <PeriodControl value={period} onChange={onPeriod} loading={loading} />
      <TextField
        type="search"
        icon={MagnifyingGlassIcon}
        aria-label={t("Search uncategorized transactions")}
        placeholder={t("Search")}
        disabled={searchDisabled}
        value={search}
        onChange={(event) => onSearch(event.target.value)}
        onClear={() => onSearch("")}
      />
    </ViewRow>
  )
}

function inboxFooter(
  data: InboxResponse,
  isPlaceholderData: boolean,
  searchQuery: string,
  period: PeriodSelection,
  onPage: (page: number) => void,
  onClearSearch: () => void,
  onShowAll: () => void,
): ReactNode {
  if (data.items.length) {
    return <InboxPager page={data.page} hasMore={data.has_more} limit={data.limit} count={data.items.length} total={data.total} onPage={onPage} />
  }
  if (isPlaceholderData) return null
  return (
    <InboxEmpty
      searched={Boolean(searchQuery)}
      filtered={Boolean(searchQuery) || period.slug !== "all"}
      onClearSearch={onClearSearch}
      onShowAll={onShowAll}
    />
  )
}

function InboxPager({
  page,
  hasMore,
  limit,
  count,
  total,
  onPage,
}: {
  page: number
  hasMore: boolean
  limit: number
  count: number
  total: number
  onPage: (page: number) => void
}) {
  const first = (page - 1) * limit + 1
  return (
    <ListFooter paged={page > 1 || hasMore}>
      {page > 1 || hasMore ? (
        <>
          {first}–{first + count - 1} {t("of")} {total}
          <IconButton icon={CaretLeftIcon} label={t("Previous page")} disabled={page <= 1} onClick={() => onPage(page - 1)} />
          <IconButton icon={CaretRightIcon} label={t("Next page")} disabled={!hasMore} onClick={() => onPage(page + 1)} />
        </>
      ) : (
        countLabel(total)
      )}
    </ListFooter>
  )
}

function InboxEmpty({
  searched,
  filtered,
  onClearSearch,
  onShowAll,
}: {
  searched: boolean
  filtered: boolean
  onClearSearch: () => void
  onShowAll: () => void
}) {
  return filtered ? (
    <EmptyState
      action={
        searched ? (
          <Button variant="quiet" onClick={onClearSearch}>{t("Clear search")}</Button>
        ) : (
          <Button variant="quiet" onClick={onShowAll}>{t("Show all time")}</Button>
        )
      }
    >{t("No matching transactions")}</EmptyState>
  ) : (
    <EmptyState
      action={
        <LinkButton variant="quiet" to="/transactions">{t("Open transactions")}</LinkButton>
      }
    >{t("No uncategorized transactions")}</EmptyState>
  )
}

function InboxListHead({ columns, suggestionsOn }: { columns: Columns; suggestionsOn: boolean }) {
  return (
    <ListHead {...columns}>
      <Cell hide="mobile" />
      <span />
      <span>{t("Title")}</span>
      <Cell hide="narrow">{t("Date")}</Cell>
      <Cell hide="narrow">{suggestionsOn ? t("Suggestion") : t("Category")}</Cell>
      {suggestionsOn ? (
        <>
          <Cell align="right">{t("Confidence")}</Cell>
          <Cell hide="mobile" />
        </>
      ) : null}
      <Cell align="right">{t("Amount")}</Cell>
    </ListHead>
  )
}

type InboxSuggestion = { category: CategorySummary; confidence: number }

function InboxPeek({
  peekId,
  row,
  suggestion,
  pendingIds,
  linkTo,
  listHref,
  onAccept,
  onReject,
  onClose,
}: {
  peekId: number
  row: InboxItem | undefined
  suggestion: InboxSuggestion | null
  pendingIds: ReadonlySet<number>
  linkTo: (id: number) => string
  listHref: string
  onAccept: (row: InboxItem, category: CategorySummary) => void
  onReject: (row: InboxItem, category: CategorySummary) => void
  onClose: () => void
}) {
  return (
    <PeekLoader parent={t("Uncategorized")} title={row ? rowTitle(row) : t("Transaction")} onClose={onClose}>
      <TransactionPeek
        key={peekId}
        id={peekId}
        seed={row ? { title: rowTitle(row), amount_cents: row.amount_cents, type: row.type } : undefined}
        parent={t("Uncategorized")}
        onClose={onClose}
        linkTo={linkTo}
        fullViewTo={`/transactions/${peekId}`}
        fullViewState={{ returnTo: listHref, returnLabel: t("Uncategorized") }}
        lead={
          row && suggestion ? (
            <SuggestionBox
              leading={
                <CategoryGlyph
                  color={suggestion.category.color}
                  icon={suggestion.category.icon}
                  name={suggestion.category.name}
                />
              }
              name={categoryLabel(suggestion.category.name)}
              confidence={suggestion.confidence}
            >
              <Button
                variant="primary"
                icon={CheckIcon}
                disabled={pendingIds.has(row.id)}
                onClick={() => onAccept(row, suggestion.category)}
              >
                {t("Accept")}
              </Button>
              <Button
                variant="quiet"
                disabled={pendingIds.has(row.id)}
                onClick={() => onReject(row, suggestion.category)}
              >{t("Reject")}</Button>
            </SuggestionBox>
          ) : null
        }
      />
    </PeekLoader>
  )
}

function InboxBulkBar({
  count,
  total,
  canSelectAll,
  settled,
  selecting,
  pending,
  targets,
  onSelectAll,
  onClear,
  onCategory,
}: {
  count: number
  total: number
  canSelectAll: boolean
  settled: boolean
  selecting: boolean
  pending: boolean
  targets: CategorySummary[]
  onSelectAll: () => void
  onClear: () => void
  onCategory: (categoryId: number | null) => void
}) {
  const isDesktop = useIsDesktop()
  return (
    <BulkBar
      count={count}
      active={selecting}
      onClear={onClear}
      selectionMenu={
        <>
          {canSelectAll ? (
            <MenuItem icon={ChecksIcon} disabled={!settled} onSelect={onSelectAll}>{t("Select all {total} matching", { total })}</MenuItem>
          ) : null}
          <MenuItem icon={XIcon} onSelect={onClear}>{t("Clear selection")}</MenuItem>
        </>
      }
    >
      <CategoryPicker
        grouped
        label={t("Set category")}
        categories={targets}
        selectedId={undefined}
        onSelect={onCategory}
        trigger={
          <Button icon={ShapesIcon} aria-label={t("Category")} disabled={pending || count === 0}>
            {isDesktop ? t("Category") : null}
          </Button>
        }
      />
    </BulkBar>
  )
}

function UncategorizedInboxPage() {
  const queryClient = useQueryClient()
  const location = useLocation()
  const isDesktop = useIsDesktop()
  const [searchParams, setSearchParams] = useSearchParams()
  const peekId = Number(searchParams.get("peek")) || null
  const searchQuery = searchParams.get("q") ?? ""
  const [searchDraft, setSearchDraft] = useState<string | null>(null)
  if (searchDraft === searchQuery) setSearchDraft(null)
  const [bulkPending, setBulkPending] = useState(false)
  const [pendingIds, setPendingIds] = useState<ReadonlySet<number>>(new Set())

  const settledSearch = useSettledSearch(searchQuery)
  const queryString = useMemo(() => {
    const params = new URLSearchParams()
    for (const key of LIST_KEYS) {
      const value = searchParams.get(key)
      if (value) params.set(key, value)
    }
    if (settledSearch) params.set("q", settledSearch)
    else params.delete("q")
    if (!params.get("period")) params.set("period", "all")
    if (!params.get("page")) params.set("page", "1")
    return params.toString()
  }, [searchParams, settledSearch])

  const selectionKey = `${queryString}\n${searchQuery}`
  const [selectionState, setSelectionState] = useState<{ query: string; selection: Selection }>({
    query: selectionKey,
    selection: { mode: "ids", ids: [] },
  })
  const selection: Selection = selectionState.query === selectionKey ? selectionState.selection : { mode: "ids", ids: [] }
  const setSelection = (next: Selection) => setSelectionState({ query: selectionKey, selection: next })
  const [selectMode, setSelectMode] = useState(false)
  const selecting = selectMode && !isDesktop

  const { data, isLoading, isFetching, isPlaceholderData, error } = useQuery({
    queryKey: ["transactions", "uncategorized", queryString],
    queryFn: () => apiFetch<InboxResponse>(`/api/transactions/uncategorized?${queryString}`),
  })
  const autoCategorization = useQuery({
    queryKey: ["settings", "auto-categorization"],
    queryFn: () => apiFetch<{ enabled: boolean }>("/api/settings/auto-categorization"),
  })
  const settled = isFetching || isPlaceholderData ? undefined : data

  const period = periodFromSearch(searchParams, DEFAULT_PERIOD)
  const updateList = (updates: Record<string, string | null>, replace = false) =>
    setSearchParams(buildSearchParams(searchParams, { ...updates, page: "1" }), { replace })
  const setPeriod = (next: PeriodSelection) => {
    const params = writePeriodToSearch(searchParams, next)
    params.set("page", "1")
    setSearchParams(params)
  }
  const setSearch = (value: string) => {
    setSearchDraft(value)
    updateList({ q: value || null }, true)
  }
  const queueEmpty = isQueueEmpty(data, isPlaceholderData, searchQuery)
  const parents = [{ label: t("Transactions"), to: "/transactions" }]
  const viewRow = (
    <InboxViewRow
      period={period}
      loading={isPlaceholderData}
      searchDisabled={queueEmpty}
      search={searchDraft ?? searchQuery}
      onPeriod={setPeriod}
      onSearch={setSearch}
    />
  )
  const loadingPanel = (
    <Panel title={t("Uncategorized")} parents={parents} actions={<InboxActions disabled />} viewRow={viewRow}>
      <LoadingBody label={t("Loading uncategorized transactions…")} />
    </Panel>
  )

  if (isLoading || autoCategorization.isLoading) return loadingPanel
  if (error || !data) {
    return (
      <Panel title={t("Uncategorized")} parents={parents} actions={<InboxActions disabled />} viewRow={viewRow}>
        <ErrorBody message={t("Unable to load uncategorized transactions.")} />
      </Panel>
    )
  }

  const { items, limit, total, categories, definition } = data
  if (pastLastPage(data, isPlaceholderData)) {
    return (
      <>
        <Navigate replace to={{ search: buildSearchParams(searchParams, { page: String(Math.ceil(total / limit)) }).toString() }} />
        {loadingPanel}
      </>
    )
  }
  const suggestionsOn = autoCategorization.data?.enabled === true
  const columns = suggestionsOn ? SUGGESTION_COLUMNS : CATEGORY_COLUMNS
  const targets = categories.filter((category) => !definition.matched_category_ids.includes(category.id))
  const optionsFor = (type: InboxItem["type"]) => targets.filter((category) => category.type === type).map((category) => ({
    value: category.id,
    label: categoryLabel(category.name),
    leading: <CategoryGlyph color={category.color} icon={category.icon} name={category.name} />,
  }))
  const options = { expense: optionsFor("expense"), income: optionsFor("income") }
  const suggestionFor = (row: InboxItem): InboxSuggestion | null => {
    const category = row.suggestion ? targets.find((entry) => entry.id === row.suggestion?.category_id) : undefined
    return row.suggestion && category ? { category, confidence: row.suggestion.confidence } : null
  }
  const changePage = (nextPage: number) => setSearchParams(buildSearchParams(searchParams, { page: String(nextPage) }))

  const openPeek = (id: number) => {
    const next = new URLSearchParams(searchParams)
    next.set("peek", String(id))
    setSearchParams(next, { replace: peekId !== null })
  }
  const closePeek = () => {
    const next = new URLSearchParams(searchParams)
    next.delete("peek")
    setSearchParams(next, { replace: true })
  }
  const peekLink = (id: number) => {
    const next = new URLSearchParams(searchParams)
    next.set("peek", String(id))
    return `${location.pathname}?${next.toString()}`
  }
  const listSearch = new URLSearchParams(searchParams)
  listSearch.delete("peek")
  const listHref = pathWithSearch(location.pathname, listSearch)

  const setRowPending = (id: number, pending: boolean) =>
    setPendingIds((current) => {
      const next = new Set(current)
      if (pending) next.add(id)
      else next.delete(id)
      return next
    })
  const updateCachedList = (change: (data: InboxResponse) => InboxResponse) =>
    queryClient.setQueryData<InboxResponse>(["transactions", "uncategorized", queryString], (data) => data && change(data))
  const advancePeek = (row: InboxItem) => {
    const current = new URLSearchParams(window.location.search)
    if (current.get("peek") !== String(row.id)) return
    const currentWithoutPeek = new URLSearchParams(current)
    currentWithoutPeek.delete("peek")
    if (currentWithoutPeek.toString() !== listSearch.toString()) return
    const liveItems = queryClient.getQueryData<InboxResponse>(["transactions", "uncategorized", queryString])?.items ?? items
    const index = liveItems.findIndex((entry) => entry.id === row.id)
    const next = index >= 0 ? (liveItems[index + 1] ?? liveItems[index - 1]) : liveItems[0]
    if (next) current.set("peek", String(next.id))
    else current.delete("peek")
    setSearchParams(current, { replace: true })
  }

  const applyCategory = (ids: number[], categoryId: number, expectedCategoryId: number | null) =>
    apiFetch<BulkResponse>("/api/transactions/bulk/apply", {
      method: "POST",
      body: JSON.stringify({
        selection: { mode: "ids", transaction_ids: ids },
        operation: {
          set_category_id: categoryId,
          tag_patch: null,
          lifecycle: "none",
          expected_category_id: expectedCategoryId,
        },
      }),
    })

  const categorize = async (row: InboxItem, category: CategorySummary) => {
    if (pendingIds.has(row.id)) return
    const previousId = row.category?.id
    setRowPending(row.id, true)
    let applied: BulkResponse
    try {
      applied = await applyCategory([row.id], category.id, previousId ?? null)
    } catch (failure) {
      showToast({ message: getApiErrorMessage(failure, t("Unable to categorize the transaction.")) })
      return
    } finally {
      setRowPending(row.id, false)
    }
    if (applied.eligible_count === 0 || applied.changes?.category_changed === 0) {
      invalidateTransactionData(queryClient)
      showToast({ message: t("The transaction changed since, so it was left as it is.") })
      return
    }
    advancePeek(row)
    updateCachedList((data) => ({ ...data, items: data.items.filter((entry) => entry.id !== row.id), total: data.total - 1 }))
    invalidateTransactionData(queryClient)
    showToast({
      message: t("Moved to {name}.", { name: categoryLabel(category.name) }),
      action:
        previousId === undefined
          ? undefined
          : {
              label: t("Undo"),
              onClick: async () => {
                let result: BulkResponse
                try {
                  result = await applyCategory([row.id], previousId, category.id)
                } catch (failure) {
                  showToast({ message: getApiErrorMessage(failure, t("Unable to undo the change.")) })
                  return
                }
                invalidateTransactionData(queryClient)
                if (result.skipped_count) {
                  showToast({ message: t("The transaction changed since, so it was left as it is.") })
                }
              },
            },
    })
  }
  const reject = async (row: InboxItem, category: CategorySummary) => {
    setRowPending(row.id, true)
    try {
      await apiFetch(`/api/transactions/${row.id}/category-suggestion/dismiss`, {
        method: "POST",
        body: JSON.stringify({ category_id: category.id }),
      })
    } catch (failure) {
      showToast({ message: getApiErrorMessage(failure, t("Unable to reject the suggestion.")) })
      return
    } finally {
      setRowPending(row.id, false)
    }
    advancePeek(row)
    updateCachedList((data) => ({
      ...data,
      items: data.items.map((entry) => (entry.id === row.id ? { ...entry, suggestion: null } : entry)),
    }))
    void queryClient.invalidateQueries({ queryKey: ["transactions", "uncategorized"] })
    showToast({ message: t("Stopped suggesting {name}.", { name: categoryLabel(category.name) }) })
  }

  const selectedIds = selection.mode === "ids" ? selection.ids.filter((id) => items.some((row) => row.id === id)) : []
  const selectionCount = selection.mode === "ids" ? selectedIds.length : total
  const isChecked = (id: number) => selection.mode === "query" || selectedIds.includes(id)
  const setChecked = (id: number, checked: boolean) => {
    const current = selection.mode === "ids" ? selectedIds : items.map((row) => row.id)
    setSelection({
      mode: "ids",
      ids: checked ? [...current.filter((value) => value !== id), id] : current.filter((value) => value !== id),
    })
  }
  const clearSelection = () => {
    setSelection({ mode: "ids", ids: [] })
    setSelectMode(false)
  }
  const bulkSelection = (): components["schemas"]["BulkSelectionIn"] | null => {
    if (selection.mode === "ids") return { mode: "ids", transaction_ids: selectedIds }
    if (!settled) return null
    return {
      mode: "query",
      query: {
        period: settled.period.slug,
        start: settled.period.slug === "custom" ? settled.period.start : null,
        end: settled.period.slug === "custom" ? settled.period.end : null,
        type: null,
        category: null,
        matched_category_ids: settled.definition.matched_category_ids,
        tag: null,
        q: settled.filters.query || null,
      },
    }
  }
  const bulkCategory = async (categoryId: number | null) => {
    const bulk = bulkSelection()
    if (categoryId === null || !bulk) return
    const payload = {
      selection: bulk,
      operation: { set_category_id: categoryId, tag_patch: null, lifecycle: "none" },
    } satisfies components["schemas"]["BulkEditRequestIn"]
    setBulkPending(true)
    try {
      const preview = await apiFetch<BulkResponse>("/api/transactions/bulk/preview", {
        method: "POST",
        body: JSON.stringify(payload),
      })
      const confirmed = await confirmDialog({
        title: t("Change the category of {value}?", { value: countLabel(preview.eligible_count) }),
        description: preview.skipped_count ? t("{value} will be skipped.", { value: countLabel(preview.skipped_count) }) : undefined,
        tone: "primary",
        confirmLabel: t("Apply"),
      })
      if (!confirmed) return
      const result = await apiFetch<BulkResponse>("/api/transactions/bulk/apply", {
        method: "POST",
        body: JSON.stringify(payload),
      })
      clearSelection()
      invalidateTransactionData(queryClient)
      showToast({ message: t("Updated {value}.", { value: countLabel(result.eligible_count) }) })
    } catch (failure) {
      showToast({ message: getApiErrorMessage(failure, t("Unable to apply the bulk change.")) })
    } finally {
      setBulkPending(false)
    }
  }

  const categoryPill = (row: InboxItem, suggested: CategorySummary | null) => (
    <Combobox
      label={t("Category")}
      options={options[row.type]}
      selected={[]}
      onSelect={(categoryId) => {
        const category = targets.find((entry) => entry.id === categoryId)
        if (category) void categorize(row, category)
      }}
      trigger={
        suggested ? (
          <Pill
            leading={<CategoryGlyph color={suggested.color} icon={suggested.icon} name={suggested.name} inline />}
            aria-label={t("Suggested category {name}, change", { name: categoryLabel(suggested.name) })}
          >
            {categoryLabel(suggested.name)}
          </Pill>
        ) : (
          <Pill icon={ShapesIcon}>{t("Category")}</Pill>
        )
      }
    />
  )

  const peekRow = items.find((row) => row.id === peekId)
  const peekSuggestion = peekRow && suggestionsOn ? suggestionFor(peekRow) : null

  return (
    <Panel
      title={t("Uncategorized")}
      parents={parents}
      peekOpen={peekId !== null}
      layout="fill"
      actions={<InboxActions onSelectMode={() => setSelectMode(true)} />}
      viewRow={viewRow}
    >
      <PeekLayout
        main={
          <List
            label={t("Uncategorized transactions")}
            restoreScroll
            hasSelection={selectionCount > 0 || selecting}
            footer={inboxFooter(data, isPlaceholderData, searchQuery, period, changePage, () => setSearch(""), () => setPeriod(DEFAULT_PERIOD))}
          >
            {items.length ? <InboxListHead columns={columns} suggestionsOn={suggestionsOn} /> : null}
            {items.map((row) => {
              const suggestion = suggestionsOn ? suggestionFor(row) : null
              const title = rowTitle(row)
              return (
                <Row
                  key={row.id}
                  {...columns}
                  label={title}
                  selected={row.id === peekId || isChecked(row.id)}
                  onOpen={selecting ? () => setChecked(row.id, !isChecked(row.id)) : () => openPeek(row.id)}
                >
                  <RowLead
                    glyph={
                      suggestion ? (
                        <CategoryGlyph
                          color={suggestion.category.color}
                          icon={suggestion.category.icon}
                          name={suggestion.category.name}
                        />
                      ) : (
                        <UnknownGlyph />
                      )
                    }
                    title={title}
                    checked={isChecked(row.id)}
                    selecting={selecting}
                    onCheckedChange={(checked) => setChecked(row.id, checked)}
                  />
                  <Cell strong>{title}</Cell>
                  <Cell tone="muted" hide="narrow">
                    {dayLabel(row.date)}
                  </Cell>
                  <Cell hide="narrow">{categoryPill(row, suggestion?.category ?? null)}</Cell>
                  {suggestionsOn ? (
                    <>
                      <Confidence value={suggestion?.confidence ?? null} />
                      <Cell hide="mobile">
                        {suggestion ? (
                          <RowActions>
                            <IconButton
                              icon={CheckIcon}
                              label={t("Accept")}
                              disabled={pendingIds.has(row.id)}
                              onClick={() => void categorize(row, suggestion.category)}
                            />
                            <IconButton
                              icon={XIcon}
                              label={t("Reject")}
                              disabled={pendingIds.has(row.id)}
                              onClick={() => void reject(row, suggestion.category)}
                            />
                          </RowActions>
                        ) : null}
                      </Cell>
                    </>
                  ) : null}
                  <AmountCell>
                    <Amount cents={row.amount_cents} kind={row.type === "income" ? "income" : "expense"} />
                  </AmountCell>
                </Row>
              )
            })}
          </List>
        }
        peek={
          peekId ? (
            <InboxPeek
              peekId={peekId}
              row={peekRow}
              suggestion={peekSuggestion}
              pendingIds={pendingIds}
              linkTo={peekLink}
              listHref={listHref}
              onAccept={(row, category) => void categorize(row, category)}
              onReject={(row, category) => void reject(row, category)}
              onClose={closePeek}
            />
          ) : null
        }
      />
      <InboxBulkBar
        count={selectionCount}
        total={total}
        canSelectAll={selection.mode === "ids" && total > selectionCount}
        settled={settled !== undefined}
        selecting={selecting}
        pending={bulkPending}
        targets={targets}
        onSelectAll={() => setSelection({ mode: "query" })}
        onClear={clearSelection}
        onCategory={(categoryId) => void bulkCategory(categoryId)}
      />
    </Panel>
  )
}

export default UncategorizedInboxPage
