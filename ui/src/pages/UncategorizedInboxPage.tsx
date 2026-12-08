import { t } from "../i18n/messages"
import { categoryLabel } from "../app/categories"
import { lazy, useMemo, useState } from "react"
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

// Every selected row, or every row matching the search and period across pages.
type Selection = { mode: "ids"; ids: number[] } | { mode: "query" }

const LIST_KEYS = ["period", "start", "end", "q", "page"]
const DEFAULT_PERIOD: PeriodSelection = { slug: "all" }

// Suggestions add the Confidence and accept/reject columns. A narrow list, such as on a laptop or
// beside the peek, drops the date and suggestion but keeps accept/reject usable.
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

// oxlint-disable-next-line complexity
function UncategorizedInboxPage() {
  const queryClient = useQueryClient()
  const location = useLocation()
  const isDesktop = useIsDesktop()
  const [searchParams, setSearchParams] = useSearchParams()
  const peekId = Number(searchParams.get("peek")) || null
  const searchQuery = searchParams.get("q") ?? ""
  // Typed text shows at once; the URL follows a moment later and would reset a fast typist's field.
  const [searchDraft, setSearchDraft] = useState<string | null>(null)
  if (searchDraft !== null && searchDraft === searchQuery) setSearchDraft(null)
  const [bulkPending, setBulkPending] = useState(false)
  // Rows with an accept or reject on its way; only their buttons wait.
  const [pendingIds, setPendingIds] = useState<ReadonlySet<number>>(new Set())

  // The server sees only the list's own parameters, never the open peek.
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

  // A selection belongs to the search and page it was made on; a change starts a new one.
  // The typed search counts at once, before the debounced query catches up.
  const selectionKey = `${queryString}\n${searchQuery}`
  const [selectionState, setSelectionState] = useState<{ query: string; selection: Selection }>({
    query: selectionKey,
    selection: { mode: "ids", ids: [] },
  })
  const selection: Selection = selectionState.query === selectionKey ? selectionState.selection : { mode: "ids", ids: [] }
  const setSelection = (next: Selection) => setSelectionState({ query: selectionKey, selection: next })
  // Mobile rows have no hover checkbox; Select in the ⋯ menu turns row taps into toggles.
  const [selectMode, setSelectMode] = useState(false)
  const selecting = selectMode && !isDesktop

  const { data, isLoading, isFetching, isPlaceholderData, error } = useQuery({
    queryKey: ["transactions", "uncategorized", queryString],
    queryFn: () => apiFetch<InboxResponse>(`/api/transactions/uncategorized?${queryString}`),
  })
  // Suggestions come from local automatic categorization; while it is off, every row offers the Category pill.
  const autoCategorization = useQuery({
    queryKey: ["settings", "auto-categorization"],
    queryFn: () => apiFetch<{ enabled: boolean }>("/api/settings/auto-categorization"),
  })
  // Query-wide bulk edits trust only a count fetched for the current search.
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
  // An empty queue has nothing to search. It is judged on a settled answer for all time with no
  // search, so a search typed into a full queue never loses its field.
  const queueEmpty =
    settled !== undefined && settled.total === 0 && !settled.filters.query && settled.period.slug === "all" && !searchQuery
  // The breadcrumb and view row stay in every state, so the page does not move when the list arrives.
  const parents = [{ label: t("Transactions"), to: "/transactions" }]
  const viewRow = (
    <ViewRow>
      <PeriodControl value={period} onChange={setPeriod} loading={isPlaceholderData} />
      {queueEmpty ? null : (
        <TextField
          type="search"
          icon={MagnifyingGlassIcon}
          aria-label={t("Search uncategorized transactions")}
          placeholder={t("Search")}
          value={searchDraft ?? searchQuery}
          onChange={(event) => setSearch(event.target.value)}
          onClear={() => setSearch("")}
        />
      )}
    </ViewRow>
  )
  const loadingPanel = (
    <Panel title={t("Uncategorized")} parents={parents} viewRow={viewRow}>
      <LoadingBody label={t("Loading uncategorized transactions…")} />
    </Panel>
  )

  if (isLoading || autoCategorization.isLoading) return loadingPanel
  if (error || !data) {
    return (
      <Panel title={t("Uncategorized")} parents={parents} viewRow={viewRow}>
        <ErrorBody message={t("Unable to load uncategorized transactions.")} />
      </Panel>
    )
  }

  const { items, has_more, page, limit, total, categories, definition } = data
  // Categorizing the last rows of a later page moves to the last page that has rows.
  if (!items.length && page > 1 && total > 0 && !isPlaceholderData) {
    return (
      <>
        <Navigate replace to={{ search: buildSearchParams(searchParams, { page: String(Math.ceil(total / limit)) }).toString() }} />
        {loadingPanel}
      </>
    )
  }
  const suggestionsOn = autoCategorization.data?.enabled === true
  const columns = suggestionsOn ? SUGGESTION_COLUMNS : CATEGORY_COLUMNS
  // Moving a row to Uncategorized would leave it here, so pickers never offer it.
  const targets = categories.filter((category) => !definition.matched_category_ids.includes(category.id))
  const targetsFor = (row: InboxItem) => targets.filter((category) => category.type === row.type)
  const suggestionFor = (row: InboxItem): { category: CategorySummary; confidence: number } | null => {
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
  // The full view's breadcrumb returns to this list without reopening the peek.
  const listSearch = new URLSearchParams(searchParams)
  listSearch.delete("peek")
  const listHref = `${location.pathname}${listSearch.toString() ? `?${listSearch.toString()}` : ""}`

  const setRowPending = (id: number, pending: boolean) =>
    setPendingIds((current) => {
      const next = new Set(current)
      if (pending) next.add(id)
      else next.delete(id)
      return next
    })
  const updateCachedList = (change: (data: InboxResponse) => InboxResponse) =>
    queryClient.setQueryData<InboxResponse>(["transactions", "uncategorized", queryString], (data) => data && change(data))
  // A triaged row in the peek hands the peek to the next row, or the previous one at the end.
  const advancePeek = (row: InboxItem) => {
    // The URL as it is now: the peek or filters may have moved while the change saved.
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

  // Undo passes the category it set, so a newer change elsewhere is left alone.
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

  // Files one row under a category; Undo puts it back under Uncategorized unless it changed since.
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
  // Keeps the row here and stops suggesting that category for it.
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

  // Selection. Rows that left the list since they were checked drop out of it.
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
  // Previews the change, confirms it with the affected count, then applies it.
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
    <CategoryPicker
      grouped={false}
      categories={targetsFor(row)}
      selectedId={undefined}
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
  const first = (page - 1) * limit + 1
  const filtered = Boolean(searchQuery) || period.slug !== "all"

  return (
    <Panel
      title={t("Uncategorized")}
      parents={parents}
      peekOpen={peekId !== null}
      layout="fill"
      actions={
        isDesktop ? null : (
          <Menu label={t("More actions")} trigger={<IconButton icon={DotsThreeIcon} label={t("More actions")} />}>
            <MenuItem icon={CheckSquareIcon} onSelect={() => setSelectMode(true)}>{t("Select")}</MenuItem>
          </Menu>
        )
      }
      viewRow={viewRow}
    >
      <PeekLayout
        main={
          <List
            label={t("Uncategorized transactions")}
            restoreScroll
            hasSelection={selectionCount > 0 || selecting}
            footer={
              items.length ? (
                <ListFooter>
                  {/* One page needs no range or paging, only the count. */}
                  {page > 1 || has_more ? (
                    <>
                      {first}–{first + items.length - 1} {t("of")} {total}
                      <IconButton icon={CaretLeftIcon} label={t("Previous page")} disabled={page <= 1} onClick={() => changePage(page - 1)} />
                      <IconButton icon={CaretRightIcon} label={t("Next page")} disabled={!has_more} onClick={() => changePage(page + 1)} />
                    </>
                  ) : (
                    countLabel(total)
                  )}
                </ListFooter>
              ) : isPlaceholderData ? null : filtered ? (
                <EmptyState
                  action={
                    searchQuery ? (
                      <Button variant="quiet" onClick={() => setSearch("")}>{t("Clear search")}</Button>
                    ) : (
                      <Button variant="quiet" onClick={() => setPeriod(DEFAULT_PERIOD)}>{t("Show all time")}</Button>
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
          >
            {items.length ? (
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
            ) : null}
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
            <PeekLoader parent={t("Uncategorized")} title={peekRow ? rowTitle(peekRow) : t("Transaction")} onClose={closePeek}>
              <TransactionPeek
                key={peekId}
                id={peekId}
                seed={peekRow ? { title: rowTitle(peekRow), amount_cents: peekRow.amount_cents, type: peekRow.type } : undefined}
                parent={t("Uncategorized")}
                onClose={closePeek}
                linkTo={peekLink}
                fullViewTo={`/transactions/${peekId}`}
                fullViewState={{ returnTo: listHref, returnLabel: t("Uncategorized") }}
                lead={
                  peekRow && peekSuggestion ? (
                    <SuggestionBox
                      leading={
                        <CategoryGlyph
                          color={peekSuggestion.category.color}
                          icon={peekSuggestion.category.icon}
                          name={peekSuggestion.category.name}
                        />
                      }
                      name={categoryLabel(peekSuggestion.category.name)}
                      confidence={peekSuggestion.confidence}
                    >
                      <Button
                        variant="primary"
                        icon={CheckIcon}
                        disabled={pendingIds.has(peekRow.id)}
                        onClick={() => void categorize(peekRow, peekSuggestion.category)}
                      >
                        {t("Accept")}
                      </Button>
                      <Button
                        variant="quiet"
                        disabled={pendingIds.has(peekRow.id)}
                        onClick={() => void reject(peekRow, peekSuggestion.category)}
                      >{t("Reject")}</Button>
                    </SuggestionBox>
                  ) : null
                }
              />
            </PeekLoader>
          ) : null
        }
      />
      <BulkBar
        count={selectionCount}
        active={selecting}
        onClear={clearSelection}
        selectionMenu={
          <>
            {selection.mode === "ids" && total > selectionCount ? (
              <MenuItem icon={ChecksIcon} disabled={!settled} onSelect={() => setSelection({ mode: "query" })}>{t("Select all {total} matching", { total })}</MenuItem>
            ) : null}
            <MenuItem icon={XIcon} onSelect={clearSelection}>{t("Clear selection")}</MenuItem>
          </>
        }
      >
        <CategoryPicker
          grouped
          label={t("Set category")}
          categories={targets}
          selectedId={undefined}
          onSelect={(categoryId) => void bulkCategory(categoryId)}
          trigger={
            <Button icon={ShapesIcon} aria-label={t("Category")} disabled={bulkPending || selectionCount === 0}>
              {isDesktop ? t("Category") : null}
            </Button>
          }
        />
      </BulkBar>
    </Panel>
  )
}

export default UncategorizedInboxPage
