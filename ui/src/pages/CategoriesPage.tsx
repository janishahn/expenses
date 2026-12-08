import { t } from "../i18n/messages"
import { categoryLabel } from "../app/categories"
import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { ArchiveIcon } from "@phosphor-icons/react/Archive"
import { ArrowCounterClockwiseIcon } from "@phosphor-icons/react/ArrowCounterClockwise"
import { GitMergeIcon } from "@phosphor-icons/react/GitMerge"
import { ListNumbersIcon } from "@phosphor-icons/react/ListNumbers"
import { PlusIcon } from "@phosphor-icons/react/Plus"
import { ShapesIcon } from "@phosphor-icons/react/Shapes"
import { useNavigate, useSearchParams } from "react-router-dom"
import { apiFetch, getApiErrorMessage } from "../app/api"
import type { CategoriesResponse, CategoryListItem, TransactionsResponse } from "../app/api-types"
import type { components } from "../app/api-schema"
import { formatCount, formatShortDate } from "../app/format"
import { useQueuedSave } from "../app/queued-save"
import { categoryIconName, DEFAULT_CATEGORY_ICON_KEY } from "../components/categoryIconsCatalog"
import { ValuePopover } from "../components/FormPopover"
import { IconPickerPopover } from "../components/IconPickerPopover"
import { MergeDialog } from "../components/MergeDialog"
import { Amount } from "../components/ui/Amount"
import { Button } from "../components/ui/Button"
import { CategoryGlyph } from "../components/ui/CategoryGlyph"
import { DayBand } from "../components/ui/DayBand"
import { EmptyState } from "../components/ui/EmptyState"
import { EntryChips, EntryDialog, EntryName } from "../components/ui/EntryDialog"
import { useIsDesktop } from "../components/ui/layout-state"
import { AmountCell, Cell, List, Row, TransactionAmount, type Columns } from "../components/ui/LedgerRow"
import { MenuItem } from "../components/ui/Menu"
import { ErrorBody, LoadingBody, Panel, ViewRow } from "../components/ui/Panel"
import { Peek, PeekHeadline, PeekLayout, PeekSection } from "../components/ui/Peek"
import { PeriodControl } from "../components/ui/PeriodControl"
import { periodFromSearch, writePeriodToSearch, type PeriodSelection } from "../components/ui/period"
import { Pill } from "../components/ui/Pill"
import { PaletteRadio } from "../components/ui/Radio"
import { InlineText, Property, PropertyButton, PropertyList } from "../components/ui/PropertyList"
import { SegmentedControl } from "../components/ui/SegmentedControl"
import { SortMenu, type SortDirection, type SortKey } from "../components/ui/SortMenu"
import { showToast } from "../components/ui/toast-store"
import { CATEGORY_PALETTE } from "../components/ui/tokens"
import { buildSearchParams } from "../lib/searchParams"

type CategoriesPageResponse = {
  period: { slug: string; start: string; end: string }
  categories: CategoryListItem[]
}
type CategoryField = "name" | "icon" | "color" | "order"
// The body of PUT /api/categories/{id}; the type is fixed once created.
type CategoryPayload = Omit<components["schemas"]["CategoryUpdateIn"], "color"> & { color: number }
type SortField = "usage" | "name"

const DEFAULT_PERIOD: PeriodSelection = { slug: "all" }
const CATEGORY_COLUMNS: Columns = { columns: "18px minmax(0, 1fr) 100px" }
const RECENT_COLUMNS = "minmax(0, 1fr) auto auto"
const SORT_KEYS: ReadonlyArray<SortKey<SortField>> = [
  { key: "usage", label: t("Usage"), directions: { asc: t("Least used first"), desc: t("Most used first") }, defaultDirection: "desc" },
  { key: "name", label: t("Name"), directions: { asc: t("A to Z"), desc: t("Z to A") }, defaultDirection: "asc" },
]

function categoryPayload(category: CategoryListItem): CategoryPayload {
  return { name: category.name, icon: category.icon ?? DEFAULT_CATEGORY_ICON_KEY, color: category.color, order: category.order ?? 0 }
}

const ORDER_ERROR = t("Enter a whole number.")

function parseOrder(raw: string): number | null {
  const value = Number(raw.trim())
  return raw.trim() && Number.isInteger(value) ? value : null
}

function usesText(count: number): string {
  return (count === 1 ? t("{count} use", { count: count }) : t("{count} uses", { count: count }))
}

function sortCategories(rows: CategoryListItem[], field: SortField, direction: SortDirection): CategoryListItem[] {
  const sign = direction === "asc" ? 1 : -1
  return [...rows].sort((a, b) => {
    if (field === "usage" && (a.usage_count ?? 0) !== (b.usage_count ?? 0)) {
      return sign * ((a.usage_count ?? 0) - (b.usage_count ?? 0))
    }
    return (field === "name" ? sign : 1) * a.name.localeCompare(b.name)
  })
}

function invalidateCategories(queryClient: ReturnType<typeof useQueryClient>) {
  void queryClient.invalidateQueries({ queryKey: ["categories"] })
}

// The slot the server gives a new category without one: the least used by active categories
// of its type, the lowest on a tie.
function leastUsedSlot(categories: CategoriesResponse["categories"], type: "expense" | "income"): number {
  const counts = Array.from({ length: CATEGORY_PALETTE.length }, () => 0)
  for (const category of categories) if (category.type === type && !category.archived_at) counts[category.color - 1] += 1
  return counts.indexOf(Math.min(...counts)) + 1
}

function AddCategoryDialog({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient()
  const [type, setType] = useState<"expense" | "income">("expense")
  const [name, setName] = useState("")
  const [icon, setIcon] = useState(DEFAULT_CATEGORY_ICON_KEY)
  const [chosenColor, setChosenColor] = useState<number | null>(null)
  const options = useQuery({
    queryKey: ["categories", "options"],
    queryFn: () => apiFetch<CategoriesResponse>("/api/categories/options"),
  })
  const color = chosenColor ?? leastUsedSlot(options.data?.categories ?? [], type)
  const [order, setOrder] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const create = useMutation({
    mutationFn: (payload: components["schemas"]["CategoryIn"]) =>
      apiFetch<components["schemas"]["CategoryOut"]>("/api/categories", { method: "POST", body: JSON.stringify(payload) }),
    onSuccess: () => {
      invalidateCategories(queryClient)
      onClose()
    },
    onError: (failure) => setError(getApiErrorMessage(failure, t("Unable to create category."))),
  })
  const submit = () => {
    setError(null)
    if (!name.trim()) return setError(t("Enter a category name."))
    // Before the options load, the server picks the same least-used slot.
    create.mutate({ name: name.trim(), type, icon, color: chosenColor ?? (options.data ? color : undefined), order })
  }
  return (
    <EntryDialog
      open
      onOpenChange={(next) => {
        if (!next) onClose()
      }}
      title={t("Add category")}
      direction={
        <SegmentedControl
          label={t("Type")}
          value={type}
          options={[
            { value: "expense", label: t("Expense") },
            { value: "income", label: t("Income") },
          ]}
          onChange={setType}
        />
      }
      submitLabel={t("Add category")}
      onSubmit={submit}
      pending={create.isPending}
      error={error}
    >
      <EntryName autoFocus aria-label={t("Name")} placeholder={t("Name")} value={name} onChange={(event) => setName(event.target.value)} />
      <EntryChips>
        <IconPickerPopover
          value={icon}
          onChange={setIcon}
          trigger={
            <Pill leading={<CategoryGlyph color={color} icon={icon} name={name} />} aria-label={t("Icon {value}", { value: categoryIconName(icon) })}>
              {icon === DEFAULT_CATEGORY_ICON_KEY ? t("Icon") : categoryIconName(icon)}
            </Pill>
          }
        />
        <ValuePopover
          label={t("Order")}
          inputMode="numeric"
          submitLabel={t("Done")}
          value={String(order)}
          onSave={(value) => {
            const next = parseOrder(value)
            if (next === null) return ORDER_ERROR
            setOrder(next)
            return null
          }}
          trigger={
            <Pill icon={ListNumbersIcon} set={order !== 0} aria-label={t("Order {order}", { order })}>{t("Order {order}", { order })}</Pill>
          }
        />
        <PaletteRadio label={t("Color")} value={color} onValueChange={setChosenColor} />
      </EntryChips>
    </EntryDialog>
  )
}

function categoryMergeCounts(counts: Record<string, number>) {
  const count = (key: string) => counts[key] ?? 0
  const plans = count("budget_templates")
  const adjustments = count("budget_overrides")
  return (
    <>
      <Property label={t("Transactions")}>{count("transactions")}</Property>
      <Property label={t("Recurring rules")} empty={!count("recurring_rules")}>
        {count("recurring_rules")}
      </Property>
      <Property label={t("Rule actions")} empty={!count("rules_set_category")}>
        {count("rules_set_category")}
      </Property>
      <Property label={t("Budgets")} empty={!count("budget_templates") && !count("budget_overrides")}>
        {(plans === 1 ? t("{count} plan", { count: plans }) : t("{count} plans", { count: plans }))}, {(adjustments === 1 ? t("{count} adjustment", { count: adjustments }) : t("{count} adjustments", { count: adjustments }))}
      </Property>
    </>
  )
}

// Archive offers Undo. The hooks live in the menu, so they run only while a menu is open.
function useCategoryLifecycle(category: CategoryListItem) {
  const queryClient = useQueryClient()
  const restore = useMutation({
    mutationFn: () => apiFetch(`/api/categories/${category.id}/restore`, { method: "POST" }),
    onSuccess: () => invalidateCategories(queryClient),
    onError: (failure) => showToast({ message: getApiErrorMessage(failure, t("Unable to restore the category.")) }),
  })
  const archive = useMutation({
    mutationFn: () => apiFetch(`/api/categories/${category.id}/archive`, { method: "POST" }),
    onSuccess: () => {
      invalidateCategories(queryClient)
      showToast({ message: t("Archived {name}.", { name: category.name }), action: { label: t("Undo"), onClick: () => restore.mutate() } })
    },
    onError: (failure) => showToast({ message: getApiErrorMessage(failure, t("Unable to archive the category.")) }),
  })
  return { archive: () => archive.mutate(), restore: () => restore.mutate() }
}

// The app files transactions without a category under this one, found by its name.
function isFixedCategory(category: CategoryListItem): boolean {
  return category.name.toLowerCase() === "uncategorized"
}

function mergeTargetsOf(category: CategoryListItem, categories: CategoryListItem[]): CategoryListItem[] {
  return categories.filter((entry) => entry.id !== category.id && entry.type === category.type && !entry.archived_at)
}

// The peek's ⋯ menu and the row's context menu; an active fixed category has none.
function categoryMenu(category: CategoryListItem, categories: CategoryListItem[], onMerge: () => void) {
  if (!category.archived_at && isFixedCategory(category)) return
  return <CategoryMenuItems category={category} onMerge={mergeTargetsOf(category, categories).length ? onMerge : undefined} />
}

// Absent `onMerge` means there is no category to merge into.
function CategoryMenuItems({ category, onMerge }: { category: CategoryListItem; onMerge?: () => void }) {
  const { archive, restore } = useCategoryLifecycle(category)
  if (category.archived_at) {
    return (
      <MenuItem icon={ArrowCounterClockwiseIcon} onSelect={restore}>{t("Restore")}</MenuItem>
    )
  }
  return (
    <>
      {onMerge ? (
        <MenuItem icon={GitMergeIcon} onSelect={onMerge}>{t("Merge into…")}</MenuItem>
      ) : null}
      <MenuItem icon={ArchiveIcon} onSelect={archive}>{t("Archive")}</MenuItem>
    </>
  )
}

function CategoryMergeDialog({
  source,
  targets,
  onClose,
  onMerged,
}: {
  source: CategoryListItem
  targets: CategoryListItem[]
  onClose: () => void
  onMerged: (target: CategoryListItem) => void
}) {
  return (
    <MergeDialog
      source={source}
      targets={targets}
      noun="category"
      errorMessage={t("Unable to merge categories.")}
      endpoint="/api/categories/merge"
      body={(targetId) => ({ source_category_id: source.id, target_category_id: targetId })}
      invalidate={["categories", "transactions", "insights", "budgets", "recurring", "rules"]}
      renderCounts={categoryMergeCounts}
      onClose={onClose}
      onMerged={onMerged}
    />
  )
}

function CategoryPeek({
  category: stored,
  period,
  categories,
  onClose,
  onMerge,
}: {
  category: CategoryListItem
  period: PeriodSelection
  categories: CategoryListItem[]
  onClose: () => void
  onMerge: () => void
}) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const {
    view: category,
    errors,
    setError,
    save,
  } = useQueuedSave<CategoryListItem, CategoryPayload, CategoryField>({
    url: `/api/categories/${stored.id}`,
    source: stored,
    toPayload: categoryPayload,
    onSaved: () => invalidateCategories(queryClient),
    draftFields: ["name"],
  })
  const ledgerParams = writePeriodToSearch(new URLSearchParams({ category: String(category.id) }), period)
  const recent = useQuery({
    queryKey: ["transactions", "category-recent", category.id, ledgerParams.toString()],
    queryFn: () => apiFetch<TransactionsResponse>(`/api/transactions?${ledgerParams.toString()}&limit=5`),
  })
  const fixed = isFixedCategory(category)
  const income = category.type === "income"
  const recentItems = recent.data?.items ?? []
  const fromParams = new URLSearchParams(ledgerParams)
  fromParams.set("from", "categories")

  return (
    <Peek
      parent={t("Categories")}
      title={categoryLabel(category.name)}
      onClose={onClose}
      menu={categoryMenu(category, categories, onMerge)}
    >
      {fixed ? (
        <PeekHeadline title={categoryLabel(category.name)} />
      ) : (
        <InlineText
          variant="title"
          label={t("Name")}
          value={category.name}
          error={errors.name}
          onCancel={() => setError("name", null)}
          onSave={(next) => {
            if (!next.trim()) {
              setError("name", t("Enter a category name."))
              return false
            }
            return save("name", { name: next.trim() })
          }}
        />
      )}
      {/* Uses count reimbursements too, so the amount and the count are separate facts. */}
      <PeekHeadline
        figure={<Amount cents={income ? category.income_cents : category.expense_cents} kind={income ? "income" : "expense"} />}
        detail={income ? "received" : "spent"}
      />
      <PropertyList>
        <Property label={t("Type")}>{category.type === "income" ? t("Income") : t("Expense")}</Property>
        <Property label={t("Icon")} editable error={errors.icon}>
          <IconPickerPopover
            value={category.icon}
            onChange={(icon) => {
              if (icon !== category.icon || errors.icon) void save("icon", { icon })
            }}
            trigger={
              <PropertyButton>
                <CategoryGlyph color={category.color} icon={category.icon} name={category.name} />
                {categoryIconName(category.icon)}
              </PropertyButton>
            }
          />
        </Property>
        <Property label={t("Color")} error={errors.color}>
          <PaletteRadio label={t("Color")} value={category.color} onValueChange={(color) => void save("color", { color })} />
        </Property>
        <Property label={t("Order")} editable error={errors.order}>
          <ValuePopover
            label={t("Order")}
            inputMode="numeric"
            value={String(category.order ?? 0)}
            onSave={(value) => {
              const order = parseOrder(value)
              if (order === null) return ORDER_ERROR
              void save("order", { order })
              return null
            }}
            trigger={<PropertyButton>{category.order ?? 0}</PropertyButton>}
          />
        </Property>
        <Property label={t("Uses")}>{formatCount(category.usage_count ?? 0)}</Property>
        {category.archived_at ? <Property label={t("Archived")}>{formatShortDate(category.archived_at)}</Property> : null}
      </PropertyList>
      <PeekSection
        title={t("Recent")}
        action={
          recent.data && recent.data.total > recentItems.length ? (
            <Button variant="ghost" size="small" onClick={() => navigate(`/transactions?${fromParams.toString()}`)}>{t("All {total}", { total: recent.data.total })}</Button>
          ) : undefined
        }
      >
        {recentItems.length ? (
          <List flat label={t("Recent transactions")}>
            {recentItems.map((item) => (
              <Row
                key={item.id}
                columns={RECENT_COLUMNS}
                label={item.title ?? t("Untitled")}
                onOpen={() => navigate(`/transactions/${item.id}`)}
              >
                <Cell>{item.title ?? t("Untitled")}</Cell>
                <Cell tone="muted">{formatShortDate(item.date)}</Cell>
                <AmountCell>
                  <TransactionAmount row={item} />
                </AmountCell>
              </Row>
            ))}
          </List>
        ) : (
          <EmptyState inline>{recent.isLoading ? t("Loading…") : recent.isError ? t("Unable to load transactions.") : t("None")}</EmptyState>
        )}
      </PeekSection>
    </Peek>
  )
}

function CategoriesPage() {
  const isDesktop = useIsDesktop()
  const [searchParams, setSearchParams] = useSearchParams()
  const [adding, setAdding] = useState(false)
  const [merging, setMerging] = useState<CategoryListItem | null>(null)
  const [sort, setSort] = useState<{ field: SortField; direction: SortDirection }>({ field: "usage", direction: "desc" })
  const period = periodFromSearch(searchParams, DEFAULT_PERIOD)
  const peekId = Number(searchParams.get("peek")) || null
  const queryString = writePeriodToSearch(new URLSearchParams(), period).toString()

  const { data, isLoading, isPlaceholderData, error } = useQuery({
    queryKey: ["categories", queryString],
    queryFn: () => apiFetch<CategoriesPageResponse>(`/api/categories?${queryString}`),
  })

  // The header and view row stay in every state, so the page does not move when the list arrives,
  // and a period that fails to load can be left.
  const addButton = (
    <Button variant="primary" icon={PlusIcon} aria-label={t("Add category")} onClick={() => setAdding(true)}>
      {isDesktop ? t("Add category") : t("Add")}
    </Button>
  )
  const viewRow = (
    <ViewRow
      end={
        <SortMenu
          keys={SORT_KEYS}
          value={sort.field}
          direction={sort.direction}
          onChange={(field, direction) => setSort({ field, direction })}
        />
      }
    >
      <PeriodControl value={period} onChange={(next) => setSearchParams(writePeriodToSearch(searchParams, next))} loading={isPlaceholderData} />
    </ViewRow>
  )
  const addDialog = adding ? <AddCategoryDialog onClose={() => setAdding(false)} /> : null
  if (isLoading) {
    return (
      <Panel title={t("Categories")} actions={addButton} viewRow={viewRow}>
        <LoadingBody label={t("Loading categories…")} />
        {addDialog}
      </Panel>
    )
  }
  if (error || !data) {
    return (
      <Panel title={t("Categories")} actions={addButton} viewRow={viewRow}>
        <ErrorBody message={t("Unable to load categories.")} />
        {addDialog}
      </Panel>
    )
  }

  const update = (values: Record<string, string | null>, replace = false) =>
    setSearchParams(buildSearchParams(searchParams, values), { replace })
  const active = data.categories.filter((category) => !category.archived_at)
  const bands = [
    { label: t("Expenses"), rows: sortCategories(active.filter((category) => category.type !== "income"), sort.field, sort.direction) },
    { label: t("Income"), rows: sortCategories(active.filter((category) => category.type === "income"), sort.field, sort.direction) },
    { label: t("Archived"), rows: sortCategories(data.categories.filter((category) => category.archived_at), "name", "asc") },
  ].filter((band) => band.rows.length)
  const peekCategory = data.categories.find((category) => category.id === peekId)
  const peek = peekCategory ? (
    <CategoryPeek
      key={peekCategory.id}
      category={peekCategory}
      period={period}
      categories={data.categories}
      onClose={() => update({ peek: null }, true)}
      onMerge={() => setMerging(peekCategory)}
    />
  ) : null

  const main = bands.length ? (
    <List label={t("Categories")} restoreScroll>
      {bands.map((band) => [
        <DayBand key={`band-${band.label}`} label={band.label} end={band.rows.length} />,
        ...band.rows.map((category) => (
          <Row
            key={category.id}
            {...CATEGORY_COLUMNS}
            label={categoryLabel(category.name)}
            dim={Boolean(category.archived_at)}
            selected={category.id === peekId}
            onOpen={() => update({ peek: String(category.id) })}
            contextMenu={categoryMenu(category, data.categories, () => setMerging(category))}
          >
            <CategoryGlyph color={category.color} icon={category.icon} name={category.name} />
            <Cell strong>{categoryLabel(category.name)}</Cell>
            <Cell align="right" tone="muted">
              {category.archived_at
                ? t("Archived {shortdate}", { shortdate: formatShortDate(category.archived_at) })
                : usesText(category.usage_count ?? 0)}
            </Cell>
          </Row>
        )),
      ])}
    </List>
  ) : (
    <EmptyState
      icon={ShapesIcon}
      action={
        <Button variant="primary" icon={PlusIcon} onClick={() => setAdding(true)}>{t("Add category")}</Button>
      }
    >{t("No categories yet.")}</EmptyState>
  )

  return (
    <Panel title={t("Categories")} layout="fill" peekOpen={peek !== null} actions={addButton} viewRow={viewRow}>
      <PeekLayout peek={peek} main={main} />
      {addDialog}
      {merging ? (
        <CategoryMergeDialog
          source={merging}
          targets={mergeTargetsOf(merging, data.categories)}
          onClose={() => setMerging(null)}
          onMerged={(target) => {
            setMerging(null)
            showToast({ message: t("Merged {name} into {name2}.", { name: merging.name, name2: target.name }) })
            // A merge from the open peek moves the peek to the target; one from a row leaves it.
            if (merging.id === peekId) update({ peek: String(target.id) }, true)
          }}
        />
      ) : null}
    </Panel>
  )
}

export default CategoriesPage
