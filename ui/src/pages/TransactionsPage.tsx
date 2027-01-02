import { t } from "../i18n/messages"
import { categoryLabel } from "../app/categories"
import { Fragment, lazy, memo, useCallback, useMemo, useRef, useState, type ReactNode, type MutableRefObject } from "react"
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
import { Navigate, useLocation, useNavigate, useOutletContext, useSearchParams } from "react-router-dom"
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
import { useLatest, useSearchKey, useTimeout, useWindowKeyDown } from "../components/ui/hooks"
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

type Selection = { mode: "ids"; ids: number[] } | { mode: "query" }

type TagPatchMode = "add" | "remove" | "replace"

const LIST_KEYS = ["period", "start", "end", "type", "category", "tag", "tags", "exclude_tags", "q", "page"]
const ORIGINS = {
  dashboard: { label: t("Dashboard"), to: "/" },
  insights: { label: t("Insights"), to: "/insights" },
  categories: { label: t("Categories"), to: "/categories" },
  digest: { label: t("Digest"), to: "/digest" },
}
const DEFAULT_PERIOD: PeriodSelection = { slug: "all" }
const MAC = navigator.userAgent.includes("Mac")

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

type Category = TransactionsResponse["categories"][number]
type TagPatch = { mode: TagPatchMode; tags: string[] }

type PrintoutState = { list: TransactionsResponse; summary: TransactionsSummary } | "loading" | null

function isPrintable(error: Error | null, data: TransactionsResponse | undefined): boolean {
  return !error && (data?.total ?? 0) > 0
}

function selectionIn(selection: Selection, items: TransactionsResponse["items"], total: number) {
  const selectedIds = selection.mode === "ids" ? selection.ids.filter((id) => items.some((row) => row.id === id)) : []
  const selectionCount = selection.mode === "ids" ? selectedIds.length : total
  return { selectedIds, selectionCount }
}

function AddTransactionButton({ onClick }: { onClick: () => void }) {
  return useIsDesktop() ? (
    <Button variant="primary" icon={PlusIcon} onClick={onClick}>{t("Add transaction")}</Button>
  ) : null
}

function Printout({ printout, onDone }: { printout: PrintoutState; onDone: () => void }) {
  return printout !== null && printout !== "loading" ? (
    <PrintLedger list={printout.list} summary={printout.summary} onDone={onDone} />
  ) : null
}

function listFilters(listParams: URLSearchParams, data: TransactionsResponse | undefined, emptyTagMode: TagMode) {
  const categories = data?.categories ?? []
  const typeParam = listParams.get("type")
  const typeFilter: TypeFilter | null = typeParam === "income" || typeParam === "expense" ? typeParam : null
  const categoryId = Number(listParams.get("category")) || null
  const categoryFiltered = categoryId !== null && (!data || categories.some((category) => category.id === categoryId))
  const categoryFilter = categoryId ? (categories.find((category) => category.id === categoryId) ?? null) : null
  const includedTagIds = parseTagIds(listParams, ["tag", "tags"])
  const excludedTagIds = parseTagIds(listParams, ["exclude_tags"])
  const tagMode: TagMode = excludedTagIds.length ? "exclude" : includedTagIds.length ? "include" : emptyTagMode
  const tagIds = tagMode === "exclude" ? excludedTagIds : includedTagIds
  const filterCount = (typeFilter ? 1 : 0) + (categoryId ? 1 : 0) + (tagIds.length ? 1 : 0)
  return { categories, tags: data?.tags ?? [], typeFilter, categoryId, categoryFiltered, categoryFilter, tagMode, tagIds, filterCount }
}

function transactionsOrigin(fromParam: string | null) {
  return fromParam === "dashboard" || fromParam === "insights" || fromParam === "categories" || fromParam === "digest"
    ? ORIGINS[fromParam]
    : null
}

function transactionsTitle(origin: ReturnType<typeof transactionsOrigin>, categoryFilter: Category | null): string {
  return (origin && categoryLabel(categoryFilter?.name)) || t("Transactions")
}

function pathWithSearch(pathname: string, search: URLSearchParams): string {
  return `${pathname}${search.toString() ? `?${search.toString()}` : ""}`
}

function TypeFilterMenu({ typeFilter, onChange }: { typeFilter: TypeFilter | null; onChange: (value: TypeFilter | null) => void }) {
  return (
    <Menu
      label={t("Type")}
      align="start"
      trigger={
        <Pill
          icon={ArrowsDownUpIcon}
          set={Boolean(typeFilter)}
          onClear={typeFilter ? () => onChange(null) : undefined}
          clearLabel={t("Clear type filter")}
        >
          {typeFilter === "income" ? t("Income") : typeFilter === "expense" ? t("Expense") : t("Type")}
        </Pill>
      }
    >
      <MenuItem checked={typeFilter === null} onSelect={() => onChange(null)}>{t("All types")}</MenuItem>
      <MenuItem checked={typeFilter === "expense"} onSelect={() => onChange("expense")}>{t("Expense")}</MenuItem>
      <MenuItem checked={typeFilter === "income"} onSelect={() => onChange("income")}>{t("Income")}</MenuItem>
    </Menu>
  )
}

function CategoryFilterPicker({
  categories,
  categoryId,
  filtered,
  categoryFilter,
  disabled,
  onChange,
}: {
  categories: Category[]
  categoryId: number | null
  filtered: boolean
  categoryFilter: Category | null
  disabled: boolean
  onChange: (value: number | null) => void
}) {
  return (
    <CategoryPicker
      grouped
      label={t("Category filter")}
      categories={categories}
      selectedId={categoryId}
      onSelect={onChange}
      trigger={
        <Pill
          icon={categoryFilter ? undefined : ShapesIcon}
          leading={
            categoryFilter ? (
              <CategoryGlyph color={categoryFilter.color} icon={categoryFilter.icon} name={categoryFilter.name} />
            ) : undefined
          }
          set={filtered}
          disabled={disabled}
          onClear={filtered ? () => onChange(null) : undefined}
          clearLabel={t("Clear category filter")}
        >
          {categoryLabel(categoryFilter?.name) ?? t("Category")}
        </Pill>
      }
    />
  )
}

function TagFilterPill({
  tags,
  tagMode,
  tagIds,
  disabled,
  onChange,
}: {
  tags: TransactionsResponse["tags"]
  tagMode: TagMode
  tagIds: number[]
  disabled: boolean
  onChange: (mode: TagMode, ids: number[]) => void
}) {
  const tagLabel =
    tagIds.length === 1
      ? `${tagMode === "include" ? t("Only") : t("Excluding")}: ${tags.find((tag) => tag.id === tagIds[0])?.name ?? t("1 tag")}`
      : tagMode === "include"
        ? t("Only: {count} tags", { count: tagIds.length })
        : t("Excluding: {count} tags", { count: tagIds.length })
  return (
    <Popover
      form
      label={t("Tag filter")}
      trigger={
        <Pill
          icon={TagIcon}
          disabled={disabled}
          set={tagIds.length > 0}
          onClear={tagIds.length ? () => onChange(tagMode, []) : undefined}
          clearLabel={t("Clear tag filter")}
        >
          {tagIds.length ? tagLabel : t("Tag")}
        </Pill>
      }
    >
      <TagFilterOptions tags={tags} mode={tagMode} ids={tagIds} onChange={onChange} />
    </Popover>
  )
}

function FilterSheet({
  typeFilter,
  filterCount,
  categoryPill,
  tags,
  tagMode,
  tagIds,
  disabled,
  onTypeChange,
  onTagsChange,
  onClear,
}: {
  typeFilter: TypeFilter | null
  filterCount: number
  categoryPill: ReactNode
  tags: TransactionsResponse["tags"]
  tagMode: TagMode
  tagIds: number[]
  disabled: boolean
  onTypeChange: (value: TypeFilter | null) => void
  onTagsChange: (mode: TagMode, ids: number[]) => void
  onClear: () => void
}) {
  return (
    <Popover
      form
      label={t("Filter")}
      sheetHeading={{ onClear: filterCount ? onClear : undefined }}
      align="end"
      trigger={
        <Pill icon={FunnelIcon} set={filterCount > 0} disabled={disabled}>{t("Filter")}</Pill>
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
            onChange={(next) => onTypeChange(next === "all" ? null : next)}
          />
        </Field>
        <Field label={t("Category")}>{categoryPill}</Field>
        <Field label={t("Tags")}>
          <TagFilterOptions tags={tags} mode={tagMode} ids={tagIds} onChange={onTagsChange} />
        </Field>
      </FieldGrid>
    </Popover>
  )
}

function MoreActionsMenu({
  exportHref,
  printDisabled,
  amountsHidden,
  onSelectMode,
  onPrint,
}: {
  exportHref: string
  printDisabled: boolean
  amountsHidden: boolean
  onSelectMode: () => void
  onPrint: () => void
}) {
  const isDesktop = useIsDesktop()
  return (
    <Menu label={t("More actions")} trigger={<IconButton icon={DotsThreeIcon} label={t("More actions")} />}>
      {isDesktop ? null : (
        <MenuItem icon={CheckSquareIcon} onSelect={onSelectMode}>{t("Select")}</MenuItem>
      )}
      <MenuLink to="/transactions/deleted" icon={TrashIcon}>{t("Trash")}</MenuLink>
      <MenuItem icon={DownloadSimpleIcon} onSelect={() => window.location.assign(exportHref)}>{t("Export CSV")}</MenuItem>
      <MenuItem icon={PrinterIcon} disabled={printDisabled} onSelect={onPrint}>{t("Print…")}</MenuItem>
      <MenuItem icon={EyeSlashIcon} checked={amountsHidden} onSelect={() => setPrivacy(!amountsHidden)}>{t("Hide amounts")}</MenuItem>
    </Menu>
  )
}

function ViewRowFilters({
  typePill,
  categoryPill,
  tagPill,
  typeFiltered,
  categoryFiltered,
  tagFiltered,
  clearable,
  onClear,
}: {
  typePill: ReactNode
  categoryPill: ReactNode
  tagPill: ReactNode
  typeFiltered: boolean
  categoryFiltered: boolean
  tagFiltered: boolean
  clearable: boolean
  onClear: () => void
}) {
  const isDesktop = useIsDesktop()
  return isDesktop ? (
    <>
      {typePill}
      {categoryPill}
      {tagPill}
      {clearable ? (
        <Button variant="ghost" onClick={onClear}>{t("Clear")}</Button>
      ) : null}
    </>
  ) : (
    <>
      {typeFiltered ? typePill : null}
      {categoryFiltered ? categoryPill : null}
      {tagFiltered ? tagPill : null}
    </>
  )
}

function transactionsFooter({
  data,
  filtered,
  period,
  onPage,
  onClearFilters,
  onShowAll,
}: {
  data: TransactionsResponse
  filtered: boolean
  period: PeriodSelection
  onPage: (page: number) => void
  onClearFilters: () => void
  onShowAll: () => void
}): ReactNode {
  const { items, has_more, page, limit, total } = data
  const first = (page - 1) * limit + 1
  const paged = page > 1 || has_more
  return items.length ? (
    <ListFooter paged={paged}>
      {paged ? (
        <>
          {first}–{first + items.length - 1} {t("of")} {total}
          <IconButton icon={CaretLeftIcon} label={t("Previous page")} disabled={page <= 1} onClick={() => onPage(page - 1)} />
          <IconButton icon={CaretRightIcon} label={t("Next page")} disabled={!has_more} onClick={() => onPage(page + 1)} />
        </>
      ) : (
        countLabel(total)
      )}
    </ListFooter>
  ) : filtered || period.slug !== "all" ? (
    <EmptyState
      action={
        filtered ? (
          <Button variant="quiet" onClick={onClearFilters}>{t("Clear filters")}</Button>
        ) : (
          <Button variant="quiet" onClick={onShowAll}>{t("Show all time")}</Button>
        )
      }
    >{t("No matching transactions")}</EmptyState>
  ) : (
    <EmptyState>{t("No transactions yet")}</EmptyState>
  )
}

type TransactionActions = {
  setChecked: (id: number, checked: boolean, shiftKey: boolean) => void
  openPeek: (id: number) => void
  warmPeekSoon: (id: number) => void
  warmPeek: (id: number) => void
  openFullView: (id: number) => void
  deleteRow: (id: number) => void
}

const TransactionRow = memo(function TransactionRow({
  row,
  selected,
  checked,
  selecting,
  actions,
}: {
  row: TransactionsResponse["items"][number]
  selected: boolean
  checked: boolean
  selecting: boolean
  actions: MutableRefObject<TransactionActions>
}) {
  return (
    <LedgerRow
      glyph={<CategoryGlyph color={row.category?.color} icon={row.category?.icon} name={row.category?.name} />}
      title={rowTitle(row)}
      category={categoryLabel(row.category?.name) ?? t("Uncategorized")}
      tags={row.tags.map((tag) => tag.name)}
      receipt={Boolean(row.has_attachments)}
      location={row.latitude != null && row.longitude != null}
      reimbursement={reimbursementOf(row)}
      amount={<TransactionAmount row={row} markerColumn />}
      selected={selected}
      checked={checked}
      selecting={selecting}
      onCheckedChange={(checked, { shiftKey }) => actions.current.setChecked(row.id, checked, shiftKey)}
      onOpen={() => actions.current.openPeek(row.id)}
      onPointerEnter={() => actions.current.warmPeekSoon(row.id)}
      onPointerDown={() => actions.current.warmPeek(row.id)}
      contextMenu={
        <>
          <MenuItem
            icon={ArrowsOutSimpleIcon}
            onSelect={() => actions.current.openFullView(row.id)}
          >{t("Open in full view")}</MenuItem>
          <MenuSeparator />
          <MenuItem icon={TrashIcon} danger onSelect={() => actions.current.deleteRow(row.id)}>{t("Delete")}</MenuItem>
        </>
      }
    />
  )
})

function TransactionRows({
  groups,
  peekId,
  selecting,
  isChecked,
  bandNet,
  ...handlers
}: TransactionActions & {
  groups: ReturnType<typeof groupByDay>
  peekId: number | null
  selecting: boolean
  isChecked: (id: number) => boolean
  bandNet: (index: number) => ReactNode
}) {
  const actions = useLatest(handlers)
  return groups.map((group, index) => (
    <Fragment key={`${group.date}-${index}`}>
      <DayBand ledger label={relativeDayLabel(group.date)} end={bandNet(index)} />
      {group.rows.map((row) => (
        <TransactionRow
          key={row.id}
          row={row}
          selected={row.id === peekId}
          checked={isChecked(row.id)}
          selecting={selecting}
          actions={actions}
        />
      ))}
    </Fragment>
  ))
}

function TransactionsPeek({
  peekId,
  row,
  linkTo,
  listHref,
  onClose,
}: {
  peekId: number
  row: TransactionsResponse["items"][number] | undefined
  linkTo: (id: number) => string
  listHref: string
  onClose: () => void
}) {
  return (
    <PeekLoader parent={t("Transactions")} title={row ? rowTitle(row) : t("Transaction")} onClose={onClose}>
      <TransactionPeek
        key={peekId}
        id={peekId}
        onClose={onClose}
        linkTo={linkTo}
        fullViewTo={`/transactions/${peekId}`}
        fullViewState={{ returnTo: listHref }}
        seed={
          row ? { title: rowTitle(row), amount_cents: row.amount_cents, type: row.type } : undefined
        }
      />
    </PeekLoader>
  )
}

function TransactionsBulkBar({
  count,
  total,
  canSelectAll,
  settled,
  selecting,
  pending,
  categories,
  onSelectAll,
  onClear,
  onCategory,
  onTagPatch,
  onClearTags,
  onDelete,
}: {
  count: number
  total: number
  canSelectAll: boolean
  settled: boolean
  selecting: boolean
  pending: boolean
  categories: Category[]
  onSelectAll: () => void
  onClear: () => void
  onCategory: (categoryId: number | null) => void
  onTagPatch: (mode: TagPatchMode) => void
  onClearTags: () => void
  onDelete: () => void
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
        categories={categories}
        selectedId={undefined}
        onSelect={onCategory}
        trigger={
          <Button icon={ShapesIcon} aria-label={t("Category")} disabled={pending || count === 0}>
            {isDesktop ? t("Category") : null}
          </Button>
        }
      />
      <Menu
        label={t("Tags")}
        align="start"
        trigger={
          <Button icon={TagIcon} aria-label={t("Tags")} disabled={pending || count === 0}>
            {isDesktop ? t("Tags") : null}
          </Button>
        }
      >
        <MenuItem icon={PlusIcon} onSelect={() => onTagPatch("add")}>{t("Add tags")}</MenuItem>
        <MenuItem icon={MinusIcon} onSelect={() => onTagPatch("remove")}>{t("Remove tags")}</MenuItem>
        <MenuItem icon={SwapIcon} onSelect={() => onTagPatch("replace")}>{t("Replace tags")}</MenuItem>
        <MenuSeparator />
        <MenuItem icon={EraserIcon} onSelect={onClearTags}>{t("Clear tags")}</MenuItem>
      </Menu>
      <Button icon={TrashIcon} aria-label={t("Delete")} disabled={pending || count === 0} onClick={onDelete}>
        {isDesktop ? t("Delete") : null}
      </Button>
    </BulkBar>
  )
}

function TagPatchDialog({
  tagPatch,
  pending,
  tags,
  onChange,
  onApply,
}: {
  tagPatch: TagPatch | null
  pending: boolean
  tags: TagsResponse["tags"] | undefined
  onChange: (next: TagPatch | null) => void
  onApply: () => void
}) {
  return (
    <Dialog
      open={tagPatch !== null}
      onOpenChange={(open) => {
        if (!open) onChange(null)
      }}
      title={tagPatch ? TAG_PATCH_COPY[tagPatch.mode].title : t("Tags")}
      size="narrow"
      footer={
        <>
          <Button variant="ghost" onClick={() => onChange(null)}>{t("Cancel")}</Button>
          <Button
            variant="primary"
            disabled={!tagPatch?.tags.length || pending}
            onClick={onApply}
          >{t("Apply")}</Button>
        </>
      }
    >
      {tagPatch ? (
        <EntryChips>
          {tagPatch.tags.map((name) => (
            <TagChip
              key={name}
              onRemove={() => onChange({ ...tagPatch, tags: tagPatch.tags.filter((entry) => entry !== name) })}
            >
              {name}
            </TagChip>
          ))}
          <TagPicker
            options={(tags ?? []).map((tag) => tag.name)}
            selected={tagPatch.tags}
            onChange={(next) => onChange({ ...tagPatch, tags: next })}
            trigger={<Pill icon={TagIcon}>{t("Choose tags")}</Pill>}
          />
        </EntryChips>
      ) : null}
    </Dialog>
  )
}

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
  const [searchDraft, setSearchDraft] = useState<string | null>(null)
  if (searchDraft === searchQuery) setSearchDraft(null)
  const searchText = searchDraft ?? searchQuery
  const [searchOpen, setSearchOpen] = useState(false)
  const [tagPatch, setTagPatch] = useState<TagPatch | null>(null)
  const [bulkPending, setBulkPending] = useState(false)
  const searchInputRef = useRef<HTMLInputElement | null>(null)
  const searchButtonRef = useRef<HTMLButtonElement | null>(null)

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

  const canonicalSearch = canonicalizeTagScope(searchParams).toString()
  const canonicalRedirect =
    canonicalSearch === searchParams.toString() ? null : <Navigate to={`?${canonicalSearch}`} replace />

  const selectionKey = `${queryString}\n${searchQuery}`
  const [selectionState, setSelectionState] = useState<{ query: string; selection: Selection }>({
    query: selectionKey,
    selection: { mode: "ids", ids: [] },
  })
  const selection: Selection = selectionState.query === selectionKey ? selectionState.selection : { mode: "ids", ids: [] }
  const setSelection = (next: Selection) => setSelectionState({ query: selectionKey, selection: next })
  const [selectMode, setSelectMode] = useState(false)
  const selecting = selectMode && !isDesktop
  const [emptyTagMode, setEmptyTagMode] = useState<TagMode>("include")

  const { data, isLoading, isFetching, isPlaceholderData, error } = useQuery({
    queryKey: ["transactions", queryString],
    queryFn: () => apiFetch<TransactionsResponse>(`/api/transactions?${queryString}`),
  })
  const { data: tagsData } = useQuery({
    queryKey: ["tags", "options"],
    queryFn: () => apiFetch<TagsResponse>("/api/tags/options"),
  })
  useQuery({
    queryKey: ["templates"],
    queryFn: () => apiFetch<TemplatesResponse>("/api/templates"),
  })
  const settled = isFetching || isPlaceholderData ? undefined : data

  useSearchKey(() => {
    setSearchOpen(true)
    searchInputRef.current?.focus()
  })

  const [revealPeek, setRevealPeek] = useState(true)

  const rangeAnchor = useRef<{ key: string; id: number } | null>(null)

  const prefetchTimer = useTimeout()
  const warmPeek = (id: number) => {
    prefetchTimer.clear()
    void loadTransactionRecord()
    void queryClient.prefetchQuery(transactionDetailQuery(id))
  }
  const warmPeekSoon = (id: number) => prefetchTimer.start(() => warmPeek(id), 100)

  const [printout, setPrintout] = useState<PrintoutState>(null)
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
  const printable = isPrintable(error, data)
  useWindowKeyDown((event) => {
    const command = MAC ? event.metaKey : event.ctrlKey
    if (event.key.toLowerCase() !== "p" || !command || event.altKey || event.shiftKey) return
    event.preventDefault()
    if (printout === null) void startPrint()
  }, printable)

  const addButton = <AddTransactionButton key="add" onClick={openAddTransaction} />
  const { categories, tags, typeFilter, categoryId, categoryFiltered, categoryFilter, tagMode, tagIds, filterCount } = listFilters(listParams, data, emptyTagMode)
  const period = periodFromSearch(searchParams, DEFAULT_PERIOD)
  const origin = transactionsOrigin(searchParams.get("from"))
  const parents = origin ? [origin] : undefined
  const title = transactionsTitle(origin, categoryFilter)
  const searchVisible = searchOpen || Boolean(searchQuery)
  const filtered = Boolean(filterCount || searchQuery)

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
    setSearchOpen(false)
    updateList({ type: null, category: null, tag: null, tags: null, exclude_tags: null, q: null })
  }
  const setPeriod = (next: PeriodSelection) => {
    const params = writePeriodToSearch(searchParams, next)
    params.set("page", "1")
    setSearchParams(params)
  }
  const searchField = searchVisible ? (
    <TextField
      ref={searchInputRef}
      autoFocus={searchOpen}
      type="search"
      icon={MagnifyingGlassIcon}
      aria-label={t("Search transactions")}
      placeholder={t("Search")}
      value={searchText}
      onChange={(event) => setSearch(event.target.value)}
      onClear={() => {
        setSearchOpen(true)
        setSearch("")
        searchInputRef.current?.focus()
      }}
      onFocus={() => setSearchOpen(true)}
      onKeyDown={(event) => {
        if (event.key !== "Escape") return
        event.preventDefault()
        if (searchText) {
          setSearch("")
        } else {
          setSearchOpen(false)
          searchButtonRef.current?.focus()
        }
      }}
    />
  ) : null

  const typePill = <TypeFilterMenu typeFilter={typeFilter} onChange={setTypeFilter} />
  const categoryPill = (
    <CategoryFilterPicker disabled={!data} categories={categories} categoryId={categoryId} filtered={categoryFiltered} categoryFilter={categoryFilter} onChange={setCategoryFilter} />
  )
  const tagPill = <TagFilterPill disabled={!data} tags={tags} tagMode={tagMode} tagIds={tagIds} onChange={setTagFilter} />
  const filterSheet = (
    <FilterSheet
      disabled={!data}
      typeFilter={typeFilter}
      filterCount={filterCount}
      categoryPill={categoryPill}
      tags={tags}
      tagMode={tagMode}
      tagIds={tagIds}
      onTypeChange={setTypeFilter}
      onTagsChange={setTagFilter}
      onClear={() => updateList({ type: null, category: null, tag: null, tags: null, exclude_tags: null })}
    />
  )

  const searchButton = (
    <IconButton
      icon={MagnifyingGlassIcon}
      ref={searchButtonRef}
      label={t("Search")}
      aria-expanded={searchVisible}
      onClick={() => {
        if (searchVisible && !searchText) {
          setSearchOpen(false)
          return
        }
        setSearchOpen(true)
        searchInputRef.current?.focus()
      }}
    />
  )
  const viewRow = (
    <ViewRow end={isDesktop ? null : filterSheet}>
      {searchField}
      <PeriodControl value={period} onChange={setPeriod} loading={isPlaceholderData} />
      <ViewRowFilters
        typePill={typePill}
        categoryPill={categoryPill}
        tagPill={tagPill}
        typeFiltered={Boolean(typeFilter)}
        categoryFiltered={categoryFiltered}
        tagFiltered={tagIds.length > 0}
        clearable={filtered}
        onClear={clearFilters}
      />
    </ViewRow>
  )
  const loadingActions = (
    <>
      {searchButton}
      {addButton}
      <IconButton icon={DotsThreeIcon} label={t("More actions")} disabled />
    </>
  )
  if (isLoading) {
    return (
      <Panel title={title} parents={parents} actions={loadingActions} viewRow={viewRow}>
        <LoadingBody label={t("Loading transactions…")} />
        {canonicalRedirect}
      </Panel>
    )
  }
  if (error || !data) {
    return (
      <Panel title={title} parents={parents} actions={loadingActions} viewRow={viewRow}>
        <ErrorBody message={t("Unable to load transactions.")} />
        {canonicalRedirect}
      </Panel>
    )
  }

  const { items, has_more, page, total } = data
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
  const listSearch = new URLSearchParams(searchParams)
  listSearch.delete("peek")
  const listHref = pathWithSearch(location.pathname, listSearch)
  const peekLink = (id: number) => {
    const next = new URLSearchParams(searchParams)
    next.set("peek", String(id))
    return `${location.pathname}?${next.toString()}`
  }

  const exportParams = new URLSearchParams(listParams)
  exportParams.delete("page")
  const exportHref = `/api/transactions/export.csv?${exportParams.toString()}`

  const { selectedIds, selectionCount } = selectionIn(selection, items, total)
  const isChecked = (id: number) => selection.mode === "query" || selectedIds.includes(id)
  const groups = groupByDay(items)
  const setChecked = (id: number, checked: boolean, shiftKey: boolean) => {
    const current = selection.mode === "ids" ? selectedIds : items.map((row) => row.id)
    const shown = groups.flatMap((group) => group.rows.map((row) => row.id))
    const from = shiftKey && rangeAnchor.current?.key === selectionKey ? shown.indexOf(rangeAnchor.current.id) : -1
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

  const runBulk = async (operation: BulkOperation, verb: string, confirmLabel: string, detail?: string): Promise<boolean> => {
    const payload = bulkPayload(operation)
    if (!payload) return false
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

  const bandNet = (index: number): ReactNode => {
    const rows = groups[index].rows
    if ((page > 1 && rows.includes(items[0])) || (has_more && rows.includes(items[items.length - 1]))) return null
    if ((page > 1 || has_more) && rows.some((row) => row.occurred_at.slice(0, 10) !== row.date)) return null
    return <Amount cents={dayNet(rows)} kind="signed" />
  }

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

  return (
    <Panel
      title={title}
      parents={parents}
      peekOpen={peekId !== null}
      layout="fill"
      actions={
        <>
          {searchButton}
          {addButton}
          <MoreActionsMenu
            exportHref={exportHref}
            printDisabled={printout !== null || total === 0}
            amountsHidden={amountsHidden}
            onSelectMode={() => setSelectMode(true)}
            onPrint={() => void startPrint()}
          />
        </>
      }
      viewRow={viewRow}
    >
      <PeekLayout
        main={
          <List
            label={t("Transactions")}
            restoreScroll
            revealSelected={revealPeek && isDesktop && peekId !== null}
            onShown={() => setRevealPeek(false)}
            hasSelection={selectionCount > 0 || selecting}
            footer={transactionsFooter({
              data,
              filtered,
              period,
              onPage: changePage,
              onClearFilters: clearFilters,
              onShowAll: () => setPeriod(DEFAULT_PERIOD),
            })}
          >
            <TransactionRows
              groups={groups}
              peekId={peekId}
              selecting={selecting}
              isChecked={isChecked}
              bandNet={bandNet}
              setChecked={setChecked}
              openPeek={openPeek}
              warmPeekSoon={warmPeekSoon}
              warmPeek={warmPeek}
              openFullView={(id) => navigate(`/transactions/${id}`, { state: { returnTo: listHref } })}
              deleteRow={(id) => void deleteRow(id)}
            />
          </List>
        }
        peek={
          peekId ? <TransactionsPeek peekId={peekId} row={peekRow} linkTo={peekLink} listHref={listHref} onClose={closePeek} /> : null
        }
      />
      <TransactionsBulkBar
        count={selectionCount}
        total={total}
        canSelectAll={selection.mode === "ids" && total > selectionCount}
        settled={settled !== undefined}
        selecting={selecting}
        pending={bulkPending}
        categories={categories}
        onSelectAll={() => setSelection({ mode: "query" })}
        onClear={clearSelection}
        onCategory={bulkCategory}
        onTagPatch={(mode) => setTagPatch({ mode, tags: [] })}
        onClearTags={bulkClearTags}
        onDelete={bulkDelete}
      />
      <TagPatchDialog
        tagPatch={tagPatch}
        pending={bulkPending}
        tags={tagsData?.tags}
        onChange={setTagPatch}
        onApply={() => void applyTagPatch()}
      />
      <Printout printout={printout} onDone={endPrint} />
      {canonicalRedirect}
    </Panel>
  )
}

export default TransactionsPage
