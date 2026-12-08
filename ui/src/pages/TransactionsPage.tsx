import { t } from "../i18n/messages"
import { categoryLabel } from "../app/categories"
import { Fragment, lazy, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { ArrowsDownUpIcon } from "@phosphor-icons/react/ArrowsDownUp"
import { ArrowsOutSimpleIcon } from "@phosphor-icons/react/ArrowsOutSimple"
import { CaretLeftIcon } from "@phosphor-icons/react/CaretLeft"
import { CaretRightIcon } from "@phosphor-icons/react/CaretRight"
import { CheckSquareIcon } from "@phosphor-icons/react/CheckSquare"
import { ChecksIcon } from "@phosphor-icons/react/Checks"
import { DotsThreeIcon } from "@phosphor-icons/react/DotsThree"
import { DownloadSimpleIcon } from "@phosphor-icons/react/DownloadSimple"
import { EraserIcon } from "@phosphor-icons/react/Eraser"
import { EyeSlashIcon } from "@phosphor-icons/react/EyeSlash"
import { FunnelIcon } from "@phosphor-icons/react/Funnel"
import { MagnifyingGlassIcon } from "@phosphor-icons/react/MagnifyingGlass"
import { MinusIcon } from "@phosphor-icons/react/Minus"
import { PlusIcon } from "@phosphor-icons/react/Plus"
import { PrinterIcon } from "@phosphor-icons/react/Printer"
import { ShapesIcon } from "@phosphor-icons/react/Shapes"
import { SwapIcon } from "@phosphor-icons/react/Swap"
import { TagIcon } from "@phosphor-icons/react/Tag"
import { TrashIcon } from "@phosphor-icons/react/Trash"
import { XIcon } from "@phosphor-icons/react/X"
import { useLocation, useNavigate, useOutletContext, useSearchParams } from "react-router-dom"
import { apiFetch, getApiErrorMessage } from "../app/api"
import type { TagsResponse, TemplatesResponse, TransactionsResponse, TransactionsSummary } from "../app/api-types"
import type { AppShellOutletContext } from "../app/AppShell"
import { setPrivacy, usePrivacy } from "../app/privacy"
import { dayNet, groupByDay, invalidateTransactionData, reimbursementOf, relativeDayLabel, rowTitle, useSettledSearch } from "../app/transactions"
import { CategoryPicker } from "../components/CategoryPicker"
import { confirmDialog } from "../components/confirm"
import { TagFilterOptions, type TagMode } from "../components/TagFilterOptions"
import { TagPicker } from "../components/TagPicker"
import { Amount } from "../components/ui/Amount"
import { BulkBar } from "../components/ui/BulkBar"
import { Button, IconButton } from "../components/ui/Button"
import { CategoryGlyph } from "../components/ui/CategoryGlyph"
import { DayBand } from "../components/ui/DayBand"
import { Dialog } from "../components/ui/Dialog"
import { EmptyState } from "../components/ui/EmptyState"
import { EntryChips } from "../components/ui/EntryDialog"
import { useIsDesktop } from "../components/ui/layout-state"
import { LedgerRow, List, ListFooter, TransactionAmount } from "../components/ui/LedgerRow"
import { Menu, MenuItem, MenuLink, MenuSeparator } from "../components/ui/Menu"
import { ErrorBody, LoadingBody, Panel, ViewRow } from "../components/ui/Panel"
import { PeekLayout, PeekLoader } from "../components/ui/Peek"
import { PeriodControl } from "../components/ui/PeriodControl"
import { periodFromSearch, writePeriodToSearch, type PeriodSelection } from "../components/ui/period"
import { Pill } from "../components/ui/Pill"
import { Popover } from "../components/ui/Popover"
import { PrintLedger } from "../components/ui/PrintLedger"
import { SegmentedControl } from "../components/ui/SegmentedControl"
import { TagChip } from "../components/ui/TagChip"
import { Field, FieldGrid, TextField } from "../components/ui/TextField"
import { showToast } from "../components/ui/toast-store"
import { buildSearchParams } from "../lib/searchParams"
import { canonicalizeTagScope, parseTagIds, serializeTagIds } from "../lib/tagFilters"
import { transactionDetailQuery, trashTransaction } from "./transaction-record"
import type { components } from "../app/api-schema"

type TypeFilter = "income" | "expense"

type BulkOperation = {
  set_category_id: number | null
  tag_patch: null | { mode: "add" | "remove" | "replace" | "clear"; tags: string[] }
  lifecycle: "none" | "soft_delete" | "restore"
}

type BulkResponse = {
  resolved_count: number
  eligible_count: number
  skipped_count: number
  changes?: { deleted?: number }
}

// Every selected row, or every row matching the filters across pages.
type Selection = { mode: "ids"; ids: number[] } | { mode: "query" }

type TagPatchMode = "add" | "remove" | "replace"

const LIST_KEYS = ["period", "start", "end", "type", "category", "tag", "tags", "exclude_tags", "q", "page"]
// Pages whose chart marks open the ledger scoped to a slice (`from` in the URL); the
// breadcrumb leads back to them.
const ORIGINS = {
  dashboard: { label: t("Dashboard"), to: "/" },
  insights: { label: t("Insights"), to: "/insights" },
  categories: { label: t("Categories"), to: "/categories" },
  digest: { label: t("Digest"), to: "/digest" },
}
const DEFAULT_PERIOD: PeriodSelection = { slug: "all" }
const MAC = navigator.userAgent.includes("Mac")
const OPEN_LAYER = "[role='dialog'][data-state='open'], [role='alertdialog'], [data-radix-popper-content-wrapper]"

const loadTransactionRecord = () => import("./TransactionRecord")
const TransactionPeek = lazy(() => loadTransactionRecord().then((module) => ({ default: module.TransactionPeek })))

const TAG_PATCH_COPY: Record<TagPatchMode, { title: string; verb: string }> = {
  add: { title: t("Add tags"), verb: t("Add tags to") },
  remove: { title: t("Remove tags"), verb: t("Remove tags from") },
  replace: { title: t("Replace tags"), verb: t("Replace tags on") },
}

function countLabel(count: number): string {
  return (count === 1 ? t("{count} transaction", { count }) : t("{count} transactions", { count }))
}

// oxlint-disable-next-line complexity
function TransactionsPage() {
  const { openAddTransaction } = useOutletContext<AppShellOutletContext>()
  const queryClient = useQueryClient()
  const location = useLocation()
  const navigate = useNavigate()
  const isDesktop = useIsDesktop()
  const amountsHidden = usePrivacy()
  const [searchParams, setSearchParams] = useSearchParams()
  const peekId = Number(searchParams.get("peek")) || null
  const searchQuery = searchParams.get("q") ?? ""
  // Typed text shows at once; the URL follows a moment later and would reset a fast typist's field.
  const [searchDraft, setSearchDraft] = useState<string | null>(null)
  if (searchDraft !== null && searchDraft === searchQuery) setSearchDraft(null)
  const searchText = searchDraft ?? searchQuery
  const [searchOpen, setSearchOpen] = useState(false)
  const [tagPatch, setTagPatch] = useState<{ mode: TagPatchMode; tags: string[] } | null>(null)
  const [bulkPending, setBulkPending] = useState(false)
  const searchInputRef = useRef<HTMLInputElement | null>(null)
  const searchButtonRef = useRef<HTMLButtonElement | null>(null)

  // The server sees only the list's own parameters, never the open peek.
  const listParams = useMemo(() => {
    const params = new URLSearchParams()
    for (const key of LIST_KEYS) {
      const value = searchParams.get(key)
      if (value) params.set(key, value)
    }
    const canonical = canonicalizeTagScope(params)
    if (!canonical.get("period")) canonical.set("period", "all")
    return canonical
  }, [searchParams])
  const settledSearch = useSettledSearch(searchQuery)
  const queryString = useMemo(() => {
    const params = new URLSearchParams(listParams)
    if (settledSearch) params.set("q", settledSearch)
    else params.delete("q")
    if (!params.get("page")) params.set("page", "1")
    return params.toString()
  }, [listParams, settledSearch])

  useEffect(() => {
    if (!searchParams.has("exclude_tags") || (!searchParams.has("tag") && !searchParams.has("tags"))) return
    setSearchParams(canonicalizeTagScope(searchParams), { replace: true })
  }, [searchParams, setSearchParams])

  // A selection belongs to the filters and page it was made on; a change starts a new one.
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
  // The URL holds no tag mode while no tag is chosen, so the chosen mode is kept here.
  const [emptyTagMode, setEmptyTagMode] = useState<TagMode>("include")

  const { data, isLoading, isFetching, isPlaceholderData, error } = useQuery({
    queryKey: ["transactions", queryString],
    queryFn: () => apiFetch<TransactionsResponse>(`/api/transactions?${queryString}`),
  })
  const { data: tagsData } = useQuery({
    queryKey: ["tags", "options"],
    queryFn: () => apiFetch<TagsResponse>("/api/tags/options"),
  })
  // Loaded ahead for the add dialog, whose templates row would otherwise appear after it opens and move the form.
  useQuery({
    queryKey: ["templates"],
    queryFn: () => apiFetch<TemplatesResponse>("/api/templates"),
  })
  // Query-wide bulk edits trust only a count fetched for the current filters.
  const settled = isFetching || isPlaceholderData ? undefined : data

  useEffect(() => {
    if (searchOpen) searchInputRef.current?.focus()
  }, [searchOpen])

  // / opens the search from anywhere on the page outside a field, dialog, or menu.
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "/" || event.metaKey || event.ctrlKey || event.altKey) return
      const target = event.target instanceof HTMLElement ? event.target : null
      if (target?.isContentEditable || target?.closest("input, textarea, select") || document.querySelector(OPEN_LAYER)) return
      event.preventDefault()
      setSearchOpen(true)
      searchInputRef.current?.focus()
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [])

  // Shift held while a checkbox toggles selects the range from the last toggled row. The checkbox
  // reports only its new state, so the key is read from the event before it reaches the checkbox.
  const shiftHeld = useRef(false)
  const rangeAnchor = useRef<{ key: string; id: number } | null>(null)
  useEffect(() => {
    const track = (event: MouseEvent | KeyboardEvent) => {
      shiftHeld.current = event.shiftKey
    }
    window.addEventListener("click", track, true)
    window.addEventListener("keydown", track, true)
    return () => {
      window.removeEventListener("click", track, true)
      window.removeEventListener("keydown", track, true)
    }
  }, [])

  // Resting on a row loads its record and the peek's code, so a click opens it filled in.
  const prefetchTimer = useRef(0)
  useEffect(() => () => window.clearTimeout(prefetchTimer.current), [])
  const warmPeek = (id: number) => {
    window.clearTimeout(prefetchTimer.current)
    void loadTransactionRecord()
    void queryClient.prefetchQuery(transactionDetailQuery(id))
  }
  const warmPeekSoon = (id: number) => {
    window.clearTimeout(prefetchTimer.current)
    prefetchTimer.current = window.setTimeout(() => warmPeek(id), 100)
  }

  // Back restores the list's scroll offset; a peek opened without one (a link or a reload) brings its row into view once.
  const revealedPeek = useRef(false)
  useEffect(() => {
    if (revealedPeek.current || !data) return
    revealedPeek.current = true
    if (isDesktop && peekId !== null) {
      document.querySelector("[role='listitem'][data-selected]")?.scrollIntoView({ block: "nearest" })
    }
  }, [data, isDesktop, peekId])

  // Printing loads every row for the filters first; the ledger then opens the print dialog.
  const [printout, setPrintout] = useState<{ list: TransactionsResponse; summary: TransactionsSummary } | "loading" | null>(
    null
  )
  const endPrint = useCallback(() => setPrintout(null), [])
  const startPrint = useCallback(async () => {
    setPrintout("loading")
    const params = new URLSearchParams(listParams)
    params.delete("page")
    const listAll = async () => {
      const pages: TransactionsResponse[] = []
      do {
        const pageParams = new URLSearchParams(params)
        pageParams.set("page", String(pages.length + 1))
        pageParams.set("limit", "1000")
        pages.push(await apiFetch<TransactionsResponse>(`/api/transactions?${pageParams.toString()}`))
      } while (pages[pages.length - 1].has_more)
      return { ...pages[0], items: pages.flatMap((entry) => entry.items) }
    }
    try {
      const [list, summary] = await Promise.all([
        listAll(),
        apiFetch<TransactionsSummary>(`/api/transactions/summary?${params.toString()}`),
      ])
      setPrintout({ list, summary })
    } catch (failure) {
      setPrintout(null)
      showToast({ message: getApiErrorMessage(failure, t("Unable to prepare the printout.")) })
    }
  }, [listParams])
  // Cmd+P (Ctrl+P off the Mac, where Ctrl+P moves the text cursor) prints the whole ledger
  // rather than the screen, once there is a ledger to print.
  const printable = !error && (data?.total ?? 0) > 0
  useEffect(() => {
    if (!printable) return
    const onKeyDown = (event: KeyboardEvent) => {
      const command = MAC ? event.metaKey : event.ctrlKey
      if (event.key.toLowerCase() !== "p" || !command || event.altKey || event.shiftKey) return
      event.preventDefault()
      if (printout === null) void startPrint()
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [printable, printout, startPrint])

  // The header and period control stay, so a period that fails to load can be left.
  const addButton = (
    <Button key="add" variant="primary" icon={PlusIcon} aria-label={t("Add transaction")} onClick={openAddTransaction}>
      {isDesktop ? t("Add transaction") : t("Add")}
    </Button>
  )
  const loadingViewRow = (
    <ViewRow>
      <PeriodControl
        value={periodFromSearch(searchParams, DEFAULT_PERIOD)}
        onChange={(next) => setSearchParams(buildSearchParams(writePeriodToSearch(searchParams, next), { page: "1" }))}
        loading={isPlaceholderData}
      />
    </ViewRow>
  )
  // Search and ⋯ hold their places until the list arrives, so Add does not move.
  const loadingActions = (
    <>
      <IconButton icon={MagnifyingGlassIcon} label={t("Search")} disabled />
      {addButton}
      <IconButton icon={DotsThreeIcon} label={t("More actions")} disabled />
    </>
  )
  if (isLoading) {
    return (
      <Panel title={t("Transactions")} actions={loadingActions} viewRow={loadingViewRow}>
        <LoadingBody label={t("Loading transactions…")} />
      </Panel>
    )
  }
  if (error || !data) {
    return (
      <Panel title={t("Transactions")} actions={loadingActions} viewRow={loadingViewRow}>
        <ErrorBody message={t("Unable to load transactions.")} />
      </Panel>
    )
  }

  const { items, has_more, page, limit, total, categories, tags } = data
  // Filters come from the URL, so controls show a change, and each tag tick builds on the last, before the list refetches.
  const typeParam = listParams.get("type")
  const typeFilter: TypeFilter | null = typeParam === "income" || typeParam === "expense" ? typeParam : null
  const categoryId = Number(listParams.get("category")) || null
  const categoryFilter = categoryId ? (categories.find((category) => category.id === categoryId) ?? null) : null
  const includedTagIds = parseTagIds(listParams, ["tag", "tags"])
  const excludedTagIds = parseTagIds(listParams, ["exclude_tags"])
  const tagMode: TagMode = excludedTagIds.length ? "exclude" : includedTagIds.length ? "include" : emptyTagMode
  const tagIds = tagMode === "exclude" ? excludedTagIds : includedTagIds
  const filterCount = (typeFilter ? 1 : 0) + (categoryId ? 1 : 0) + (tagIds.length ? 1 : 0)
  const period = periodFromSearch(searchParams, DEFAULT_PERIOD)
  const fromParam = searchParams.get("from")
  const origin =
    fromParam === "dashboard" || fromParam === "insights" || fromParam === "categories" || fromParam === "digest"
      ? ORIGINS[fromParam]
      : null
  // A drill-down names its category, such as "Travel"; the period pill below shows the period.
  const title = (origin && categoryLabel(categoryFilter?.name)) || t("Transactions")
  const searchVisible = searchOpen || Boolean(searchQuery)

  const updateList = (updates: Record<string, string | null>, replace = false) =>
    setSearchParams(buildSearchParams(searchParams, { ...updates, page: "1" }), { replace })
  const setTypeFilter = (value: TypeFilter | null) => updateList({ type: value })
  const setCategoryFilter = (value: number | null) => updateList({ category: value ? String(value) : null })
  const setTagFilter = (mode: TagMode, ids: number[]) => {
    setEmptyTagMode(mode)
    updateList({
      tag: null,
      tags: mode === "include" ? serializeTagIds(ids) : null,
      exclude_tags: mode === "exclude" ? serializeTagIds(ids) : null,
    })
  }
  const setSearch = (value: string) => {
    setSearchDraft(value)
    updateList({ q: value || null }, true)
  }
  const clearFilters = () => {
    setSearchDraft(null)
    updateList({ type: null, category: null, tag: null, tags: null, exclude_tags: null, q: null })
  }
  const setPeriod = (next: PeriodSelection) => {
    const params = writePeriodToSearch(searchParams, next)
    params.set("page", "1")
    setSearchParams(params)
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
  // The full view's breadcrumb, and a delete there, return to the list without reopening the peek.
  const listSearch = new URLSearchParams(searchParams)
  listSearch.delete("peek")
  const listHref = `${location.pathname}${listSearch.toString() ? `?${listSearch.toString()}` : ""}`
  const peekLink = (id: number) => {
    const next = new URLSearchParams(searchParams)
    next.set("peek", String(id))
    return `${location.pathname}?${next.toString()}`
  }

  const exportParams = new URLSearchParams(listParams)
  exportParams.delete("page")
  const exportHref = `/api/transactions/export.csv?${exportParams.toString()}`

  // Selection. Rows that left the list since they were checked drop out of it.
  const selectedIds = selection.mode === "ids" ? selection.ids.filter((id) => items.some((row) => row.id === id)) : []
  const selectionCount = selection.mode === "ids" ? selectedIds.length : total
  const isChecked = (id: number) => selection.mode === "query" || selectedIds.includes(id)
  // Rows by day, in the order shown.
  const groups = groupByDay(items)
  const setChecked = (id: number, checked: boolean) => {
    const current = selection.mode === "ids" ? selectedIds : items.map((row) => row.id)
    const shown = groups.flatMap((group) => group.rows.map((row) => row.id))
    const from = shiftHeld.current && rangeAnchor.current?.key === selectionKey ? shown.indexOf(rangeAnchor.current.id) : -1
    const to = shown.indexOf(id)
    const range = from >= 0 && to >= 0 ? shown.slice(Math.min(from, to), Math.max(from, to) + 1) : [id]
    rangeAnchor.current = { key: selectionKey, id }
    const rest = current.filter((value) => !range.includes(value))
    setSelection({ mode: "ids", ids: checked ? [...rest, ...range] : rest })
  }
  const clearSelection = () => {
    setSelection({ mode: "ids", ids: [] })
    setSelectMode(false)
  }

  const bulkPayload = (operation: BulkOperation): components["schemas"]["BulkEditRequestIn"] | null => {
    if (selection.mode === "ids") {
      return { selection: { mode: "ids", transaction_ids: selectedIds }, operation }
    }
    if (!settled) return null
    const settledTagMode: TagMode = settled.filters.excluded_tag_ids.length ? "exclude" : "include"
    return {
      selection: {
        mode: "query",
        query: {
          period: settled.period.slug,
          start: settled.period.slug === "custom" ? settled.period.start : null,
          end: settled.period.slug === "custom" ? settled.period.end : null,
          type: settled.filters.type === "income" || settled.filters.type === "expense" ? settled.filters.type : null,
          category: settled.filters.category_id,
          tag: null,
          tags: settledTagMode === "include" ? settled.filters.included_tag_ids : [],
          exclude_tags: settled.filters.excluded_tag_ids,
          q: settled.filters.query || null,
        },
      },
      operation,
    }
  }

  // Previews the change, confirms it with the affected count, then applies it.
  const runBulk = async (operation: BulkOperation, verb: string, confirmLabel: string, detail?: string): Promise<boolean> => {
    const payload = bulkPayload(operation)
    if (!payload) return false
    // Undo restores the rows it moved to Trash; a query-wide selection does not list them.
    const trashedIds = operation.lifecycle === "soft_delete" && selection.mode === "ids" ? selectedIds : null
    setBulkPending(true)
    try {
      const preview = await apiFetch<BulkResponse>("/api/transactions/bulk/preview", {
        method: "POST",
        body: JSON.stringify(payload),
      })
      const confirmed = await confirmDialog({
        title: `${verb} ${countLabel(preview.eligible_count)}?`,
        description:
          [
            detail ?? null,
            operation.lifecycle === "soft_delete" ? t("They move to Trash.") : null,
            preview.skipped_count ? t("{value} will be skipped.", { value: countLabel(preview.skipped_count) }) : null,
          ]
            .filter(Boolean)
            .join(" ") || undefined,
        tone: operation.lifecycle === "soft_delete" ? "danger" : "primary",
        confirmLabel,
      })
      if (!confirmed) return false
      const result = await apiFetch<BulkResponse>("/api/transactions/bulk/apply", {
        method: "POST",
        body: JSON.stringify(payload),
      })
      clearSelection()
      invalidateTransactionData(queryClient)
      showToast({
        message:
          operation.lifecycle === "soft_delete"
            ? t("Moved {value} to Trash.", { value: countLabel(result.eligible_count) })
            : t("Updated {value}.", { value: countLabel(result.eligible_count) }),
        action:
          trashedIds &&
          result.skipped_count === 0 &&
          result.eligible_count === trashedIds.length &&
          (result.changes?.deleted === undefined || result.changes.deleted === trashedIds.length)
            ? {
                label: t("Undo"),
                onClick: () => {
                  void apiFetch("/api/transactions/deleted/restore", { method: "POST", body: JSON.stringify({ ids: trashedIds }) })
                    .then(() => invalidateTransactionData(queryClient))
                    .catch((failure) => showToast({ message: getApiErrorMessage(failure, t("Unable to restore the transactions.")) }))
                },
              }
            : undefined,
      })
      return true
    } catch (failure) {
      showToast({ message: getApiErrorMessage(failure, t("Unable to apply the bulk change.")) })
      return false
    } finally {
      setBulkPending(false)
    }
  }
  const bulkCategory = (categoryId: number | null) =>
    void runBulk(
      { set_category_id: categoryId, tag_patch: null, lifecycle: "none" },
      t("Change the category of"),
      t("Apply"),
      t("New category: {value}.", { value: categoryLabel(categories.find((entry) => entry.id === categoryId)?.name) ?? t("Uncategorized") })
    )
  const bulkClearTags = () =>
    void runBulk({ set_category_id: null, tag_patch: { mode: "clear", tags: [] }, lifecycle: "none" }, t("Clear tags on"), t("Clear tags"))
  const bulkDelete = () =>
    void runBulk({ set_category_id: null, tag_patch: null, lifecycle: "soft_delete" }, t("Delete"), t("Delete"))
  const applyTagPatch = async () => {
    if (!tagPatch) return
    const applied = await runBulk(
      { set_category_id: null, tag_patch: { mode: tagPatch.mode, tags: tagPatch.tags }, lifecycle: "none" },
      TAG_PATCH_COPY[tagPatch.mode].verb,
      t("Apply")
    )
    if (applied) setTagPatch(null)
  }

  // The bands holding the page's first and last rows may continue on the previous or next
  // page, so they show no net rather than a partial one. So may a band with a row whose
  // time falls on another day, when there are other pages.
  const bandNet = (index: number): ReactNode => {
    const rows = groups[index].rows
    if ((page > 1 && rows.includes(items[0])) || (has_more && rows.includes(items[items.length - 1]))) return null
    if ((page > 1 || has_more) && rows.some((row) => row.occurred_at.slice(0, 10) !== row.date)) return null
    return <Amount cents={dayNet(rows)} kind="signed" />
  }

  const searchField = searchVisible ? (
    <TextField
      ref={searchInputRef}
      type="search"
      icon={MagnifyingGlassIcon}
      aria-label={t("Search transactions")}
      placeholder={t("Search")}
      value={searchText}
      onChange={(event) => setSearch(event.target.value)}
      onClear={() => setSearch("")}
      onBlur={() => setSearchOpen(false)}
      onKeyDown={(event) => {
        if (event.key !== "Escape") return
        event.preventDefault()
        if (searchText) {
          // The first Esc clears; the field stays open for a second Esc, even when the query came from the URL.
          setSearchOpen(true)
          setSearch("")
        } else {
          setSearchOpen(false)
          searchButtonRef.current?.focus()
        }
      }}
    />
  ) : null

  const typePill = (
    <Menu
      label={t("Type")}
      align="start"
      trigger={
        <Pill
          icon={ArrowsDownUpIcon}
          set={Boolean(typeFilter)}
          onClear={typeFilter ? () => setTypeFilter(null) : undefined}
          clearLabel={t("Clear type filter")}
        >
          {typeFilter === "income" ? t("Income") : typeFilter === "expense" ? t("Expense") : t("Type")}
        </Pill>
      }
    >
      <MenuItem checked={typeFilter === null} onSelect={() => setTypeFilter(null)}>{t("All types")}</MenuItem>
      <MenuItem checked={typeFilter === "expense"} onSelect={() => setTypeFilter("expense")}>{t("Expense")}</MenuItem>
      <MenuItem checked={typeFilter === "income"} onSelect={() => setTypeFilter("income")}>{t("Income")}</MenuItem>
    </Menu>
  )
  const categoryPill = (
    <CategoryPicker
      grouped
      label={t("Category filter")}
      categories={categories}
      selectedId={categoryId}
      onSelect={setCategoryFilter}
      trigger={
        <Pill
          icon={categoryFilter ? undefined : ShapesIcon}
          leading={
            categoryFilter ? (
              <CategoryGlyph color={categoryFilter.color} icon={categoryFilter.icon} name={categoryFilter.name} />
            ) : undefined
          }
          set={Boolean(categoryFilter)}
          onClear={categoryFilter ? () => setCategoryFilter(null) : undefined}
          clearLabel={t("Clear category filter")}
        >
          {categoryLabel(categoryFilter?.name) ?? t("Category")}
        </Pill>
      }
    />
  )
  const tagLabel =
    tagIds.length === 1
      ? `${tagMode === "include" ? t("Only") : t("Excluding")}: ${tags.find((tag) => tag.id === tagIds[0])?.name ?? t("1 tag")}`
      : tagMode === "include"
        ? t("Only: {count} tags", { count: tagIds.length })
        : t("Excluding: {count} tags", { count: tagIds.length })
  const tagPill = (
    <Popover
      form
      label={t("Tag filter")}
      trigger={
        <Pill
          icon={TagIcon}
          set={tagIds.length > 0}
          onClear={tagIds.length ? () => setTagFilter(tagMode, []) : undefined}
          clearLabel={t("Clear tag filter")}
        >
          {tagIds.length ? tagLabel : t("Tag")}
        </Pill>
      }
    >
      <TagFilterOptions tags={tags} mode={tagMode} ids={tagIds} onChange={setTagFilter} />
    </Popover>
  )
  const filterSheet = (
    <Popover
      form
      label={t("Filter")}
      align="end"
      trigger={
        <Pill icon={FunnelIcon} set={filterCount > 0}>{t("Filter")}</Pill>
      }
    >
      <FieldGrid narrow>
        <Field label={t("Type")}>
          <SegmentedControl
            label={t("Type")}
            fullWidth
            value={typeFilter ?? "all"}
            options={[
              { value: "all", label: t("All") },
              { value: "expense", label: t("Expense") },
              { value: "income", label: t("Income") },
            ]}
            onChange={(next) => setTypeFilter(next === "all" ? null : next)}
          />
        </Field>
        <Field label={t("Category")}>{categoryPill}</Field>
        <Field label={t("Tags")}>
          <TagFilterOptions tags={tags} mode={tagMode} ids={tagIds} onChange={setTagFilter} />
        </Field>
      </FieldGrid>
    </Popover>
  )

  const deleteRow = async (id: number) => {
    if (!(await confirmDialog({ title: t("Delete this transaction?"), description: t("It moves to Trash.") }))) return
    try {
      await trashTransaction(queryClient, id)
    } catch (failure) {
      showToast({ message: getApiErrorMessage(failure, t("Unable to delete transaction.")) })
      return
    }
    if (peekId === id) closePeek()
  }
  const peekRow = items.find((row) => row.id === peekId)

  const first = (page - 1) * limit + 1
  const tagOptions = (tagsData?.tags ?? []).map((tag) => tag.name)

  return (
    <Panel
      title={title}
      parents={origin ? [origin] : undefined}
      peekOpen={peekId !== null}
      layout="fill"
      actions={
        <>
          <IconButton
            icon={MagnifyingGlassIcon}
            ref={searchButtonRef}
            label={t("Search")}
            aria-expanded={searchVisible}
            onClick={() => {
              setSearchOpen(true)
              searchInputRef.current?.focus()
            }}
          />
          {addButton}
          <Menu label={t("More actions")} trigger={<IconButton icon={DotsThreeIcon} label={t("More actions")} />}>
            {isDesktop ? null : (
              <MenuItem icon={CheckSquareIcon} onSelect={() => setSelectMode(true)}>{t("Select")}</MenuItem>
            )}
            <MenuLink to="/transactions/deleted" icon={TrashIcon}>{t("Trash")}</MenuLink>
            <MenuItem icon={DownloadSimpleIcon} onSelect={() => window.location.assign(exportHref)}>{t("Export CSV")}</MenuItem>
            <MenuItem icon={PrinterIcon} disabled={printout !== null || total === 0} onSelect={() => void startPrint()}>{t("Print…")}</MenuItem>
            <MenuItem icon={EyeSlashIcon} checked={amountsHidden} onSelect={() => setPrivacy(!amountsHidden)}>{t("Hide amounts")}</MenuItem>
          </Menu>
        </>
      }
      viewRow={
        <ViewRow end={isDesktop ? null : filterSheet}>
          {searchField}
          <PeriodControl value={period} onChange={setPeriod} loading={isPlaceholderData} />
          {isDesktop ? (
            <>
              {typePill}
              {categoryPill}
              {tagPill}
              {filterCount || searchQuery ? (
                <Button variant="ghost" onClick={clearFilters}>{t("Clear")}</Button>
              ) : null}
            </>
          ) : (
            <>
              {typeFilter ? typePill : null}
              {categoryFilter ? categoryPill : null}
              {tagIds.length ? tagPill : null}
            </>
          )}
        </ViewRow>
      }
    >
      <PeekLayout
        main={
          <List
            label={t("Transactions")}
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
              ) : filterCount || searchQuery || period.slug !== "all" ? (
                <EmptyState
                  action={
                    filterCount || searchQuery ? (
                      <Button variant="quiet" onClick={clearFilters}>{t("Clear filters")}</Button>
                    ) : (
                      <Button variant="quiet" onClick={() => setPeriod(DEFAULT_PERIOD)}>{t("Show all time")}</Button>
                    )
                  }
                >{t("No matching transactions")}</EmptyState>
              ) : (
                <EmptyState>{t("No transactions yet")}</EmptyState>
              )
            }
          >
            {groups.map((group, index) => (
              <Fragment key={`${group.date}-${index}`}>
                <DayBand ledger label={relativeDayLabel(group.date)} end={bandNet(index)} />
                {group.rows.map((row) => (
                  <LedgerRow
                    key={row.id}
                    glyph={<CategoryGlyph color={row.category?.color} icon={row.category?.icon} name={row.category?.name} />}
                    title={rowTitle(row)}
                    category={categoryLabel(row.category?.name) ?? t("Uncategorized")}
                    tags={row.tags.map((tag) => tag.name)}
                    receipt={Boolean(row.has_attachments)}
                    location={row.latitude != null && row.longitude != null}
                    reimbursement={reimbursementOf(row)}
                    amount={<TransactionAmount row={row} markerColumn />}
                    selected={row.id === peekId}
                    checked={isChecked(row.id)}
                    selecting={selecting}
                    onCheckedChange={(checked) => setChecked(row.id, checked)}
                    onOpen={() => openPeek(row.id)}
                    onPointerEnter={() => warmPeekSoon(row.id)}
                    onPointerDown={() => warmPeek(row.id)}
                    contextMenu={
                      <>
                        <MenuItem
                          icon={ArrowsOutSimpleIcon}
                          onSelect={() => navigate(`/transactions/${row.id}`, { state: { returnTo: listHref } })}
                        >{t("Open in full view")}</MenuItem>
                        <MenuSeparator />
                        <MenuItem icon={TrashIcon} danger onSelect={() => void deleteRow(row.id)}>{t("Delete")}</MenuItem>
                      </>
                    }
                  />
                ))}
              </Fragment>
            ))}
          </List>
        }
        peek={
          peekId ? (
            <PeekLoader parent={t("Transactions")} title={peekRow ? rowTitle(peekRow) : t("Transaction")} onClose={closePeek}>
              <TransactionPeek
                key={peekId}
                id={peekId}
                onClose={closePeek}
                linkTo={peekLink}
                fullViewTo={`/transactions/${peekId}`}
                fullViewState={{ returnTo: listHref }}
                seed={
                  peekRow ? { title: rowTitle(peekRow), amount_cents: peekRow.amount_cents, type: peekRow.type } : undefined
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
        {/* Bulk edits move rows to a category; they cannot clear one. */}
        <CategoryPicker
          grouped
          label={t("Set category")}
          categories={categories}
          selectedId={undefined}
          onSelect={bulkCategory}
          trigger={
            <Button icon={ShapesIcon} aria-label={t("Category")} disabled={bulkPending || selectionCount === 0}>
              {isDesktop ? t("Category") : null}
            </Button>
          }
        />
        <Menu
          label={t("Tags")}
          align="start"
          trigger={
            <Button icon={TagIcon} aria-label={t("Tags")} disabled={bulkPending || selectionCount === 0}>
              {isDesktop ? t("Tags") : null}
            </Button>
          }
        >
          <MenuItem icon={PlusIcon} onSelect={() => setTagPatch({ mode: "add", tags: [] })}>{t("Add tags")}</MenuItem>
          <MenuItem icon={MinusIcon} onSelect={() => setTagPatch({ mode: "remove", tags: [] })}>{t("Remove tags")}</MenuItem>
          <MenuItem icon={SwapIcon} onSelect={() => setTagPatch({ mode: "replace", tags: [] })}>{t("Replace tags")}</MenuItem>
          <MenuSeparator />
          <MenuItem icon={EraserIcon} onSelect={bulkClearTags}>{t("Clear tags")}</MenuItem>
        </Menu>
        <Button icon={TrashIcon} aria-label={t("Delete")} disabled={bulkPending || selectionCount === 0} onClick={bulkDelete}>
          {isDesktop ? t("Delete") : null}
        </Button>
      </BulkBar>
      <Dialog
        open={tagPatch !== null}
        onOpenChange={(open) => {
          if (!open) setTagPatch(null)
        }}
        title={tagPatch ? TAG_PATCH_COPY[tagPatch.mode].title : t("Tags")}
        size="narrow"
        footer={
          <>
            <Button variant="ghost" onClick={() => setTagPatch(null)}>{t("Cancel")}</Button>
            <Button
              variant="primary"
              disabled={!tagPatch?.tags.length || bulkPending}
              onClick={() => void applyTagPatch()}
            >{t("Apply")}</Button>
          </>
        }
      >
        {tagPatch ? (
          <EntryChips>
            {tagPatch.tags.map((name) => (
              <TagChip
                key={name}
                onRemove={() => setTagPatch({ ...tagPatch, tags: tagPatch.tags.filter((entry) => entry !== name) })}
              >
                {name}
              </TagChip>
            ))}
            <TagPicker
              options={tagOptions}
              selected={tagPatch.tags}
              onChange={(next) => setTagPatch({ ...tagPatch, tags: next })}
              trigger={<Pill icon={TagIcon}>{t("Choose tags")}</Pill>}
            />
          </EntryChips>
        ) : null}
      </Dialog>
      {printout !== null && printout !== "loading" ? (
        <PrintLedger list={printout.list} summary={printout.summary} onDone={endPrint} />
      ) : null}
    </Panel>
  )
}

export default TransactionsPage
