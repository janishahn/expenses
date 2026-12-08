import { t } from "../i18n/messages"
import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { CalendarIcon } from "@phosphor-icons/react/Calendar"
import { FunnelIcon } from "@phosphor-icons/react/Funnel"
import { LightningIcon } from "@phosphor-icons/react/Lightning"
import { PlusIcon } from "@phosphor-icons/react/Plus"
import { ProhibitIcon } from "@phosphor-icons/react/Prohibit"
import { TagIcon } from "@phosphor-icons/react/Tag"
import { WalletIcon } from "@phosphor-icons/react/Wallet"
import { useNavigate, useSearchParams } from "react-router-dom"
import { apiFetch, getApiErrorMessage } from "../app/api"
import type { components } from "../app/api-schema"
import { formatCount, formatDateRange, formatShortDate } from "../app/format"
import { shortDateLabel } from "../app/transactions"
import type { TransactionsResponse } from "../app/api-types"
import { Amount } from "../components/ui/Amount"
import { Button } from "../components/ui/Button"
import { CategoryGlyph } from "../components/ui/CategoryGlyph"
import { DayBand } from "../components/ui/DayBand"
import { EmptyState } from "../components/ui/EmptyState"
import { EntryChips, EntryDialog, EntryName } from "../components/ui/EntryDialog"
import { useIsDesktop } from "../components/ui/layout-state"
import { AmountCell, AmountPrefix, Cell, List, Row, RowFlags, TransactionAmount, type Columns } from "../components/ui/LedgerRow"
import { ErrorBody, LoadingBody, Panel, ViewRow } from "../components/ui/Panel"
import { Peek, PeekHeadline, PeekLayout, PeekSection, PeekSubline } from "../components/ui/Peek"
import { PeriodControl } from "../components/ui/PeriodControl"
import { periodFromSearch, writePeriodToSearch, type PeriodSelection } from "../components/ui/period"
import { Pill } from "../components/ui/Pill"
import { InlineText, Property } from "../components/ui/PropertyList"
import { SortMenu, type SortDirection, type SortKey } from "../components/ui/SortMenu"
import { TagChip } from "../components/ui/TagChip"
import { showToast } from "../components/ui/toast-store"
import { Tooltip } from "../components/ui/Tooltip"
import { buildSearchParams } from "../lib/searchParams"
import {
  autoAddStatus,
  useTagLifecycle,
  useTagSave,
  type DateRange,
  type TagRecord,
} from "./tag-record"
import { AutoAddPopover, TagMenuItems, TagMergeDialog, TagSettingsList } from "./TagSettings"

type TagRow = TagRecord & { usage_count: number; expense_cents: number; income_cents: number }
type TagsResponse = components["schemas"]["TagsResponseOut"]
type SortField = "spent" | "usage" | "name" | "created"

const DEFAULT_PERIOD: PeriodSelection = { slug: "all" }

// Tags that add themselves now or later carry a flag; an ended period shows only in the peek.
function autoAddFlag(tag: TagRecord, now: Date) {
  const period = tag.auto_attach_period
  if (!period || tag.archived_at) return null
  const status = autoAddStatus(period, now)
  if (status === "ended") return null
  const label =
    status === "active"
      ? t("Auto-add until {value}", { value: shortDateLabel(period.end, now) })
      : t("Auto-add from {value} to {value2}", { value: shortDateLabel(period.start, now), value2: shortDateLabel(period.end, now) })
  return (
    <Tooltip label={label}>
      <LightningIcon role="img" aria-label={label} />
    </Tooltip>
  )
}

const TAG_COLUMNS: Columns = {
  columns: "minmax(0, 340px) minmax(0, 1fr) minmax(24px, auto) 72px 190px",
  narrowColumns: "minmax(0, 1fr) minmax(24px, auto) auto",
  mobileColumns: "minmax(0, 1fr) minmax(24px, auto) auto",
}
const RECENT_COLUMNS = "18px minmax(0, 1fr) auto auto"
const SORT_KEYS: ReadonlyArray<SortKey<SortField>> = [
  { key: "spent", label: t("Spent"), directions: { asc: t("Lowest first"), desc: t("Highest first") }, defaultDirection: "desc" },
  { key: "usage", label: t("Usage"), directions: { asc: t("Least used first"), desc: t("Most used first") }, defaultDirection: "desc" },
  { key: "name", label: t("Name"), directions: { asc: t("A to Z"), desc: t("Z to A") }, defaultDirection: "asc" },
  { key: "created", label: t("Date created"), directions: { asc: t("Oldest first"), desc: t("Newest first") }, defaultDirection: "asc" },
]

function usesText(count: number): string {
  return (count === 1 ? t("{count} use", { count: count }) : t("{count} uses", { count: count }))
}

function sortTags(rows: TagRow[], field: SortField, direction: SortDirection): TagRow[] {
  const sign = direction === "asc" ? 1 : -1
  return [...rows].sort((a, b) => {
    const order =
      field === "spent"
        ? a.expense_cents - b.expense_cents
        : field === "usage"
          ? a.usage_count - b.usage_count
          : field === "created"
            ? a.created_at.localeCompare(b.created_at)
            : a.name.localeCompare(b.name)
    return order ? sign * order : a.name.localeCompare(b.name)
  })
}

// Spending in ink; income, when present, as a smaller + figure before it (desktop only), or alone.
function TagAmount({ tag }: { tag: TagRow }) {
  if (!tag.expense_cents && tag.income_cents) return <Amount cents={tag.income_cents} kind="income" />
  return (
    <>
      {tag.income_cents ? (
        <AmountPrefix>
          <Amount cents={tag.income_cents} kind="income" />
        </AmountPrefix>
      ) : null}
      <Amount cents={tag.expense_cents} />
    </>
  )
}

function AddTagDialog({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient()
  const [name, setName] = useState("")
  const [excluded, setExcluded] = useState(false)
  const [hiddenFromFilters, setHiddenFromFilters] = useState(false)
  const [autoAdd, setAutoAdd] = useState<DateRange | null>(null)
  const [error, setError] = useState<string | null>(null)
  const create = useMutation({
    mutationFn: () =>
      apiFetch<TagRecord>("/api/tags", {
        method: "POST",
        body: JSON.stringify({
          name: name.trim(),
          is_hidden_from_budget: excluded,
          is_hidden_from_filters: hiddenFromFilters,
          auto_attach_period: autoAdd,
        }),
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["tags"] })
      onClose()
    },
    onError: (failure) => setError(getApiErrorMessage(failure, t("Unable to create tag."))),
  })
  const submit = () => {
    setError(null)
    if (!name.trim()) return setError(t("Enter a tag name."))
    create.mutate()
  }
  return (
    <EntryDialog
      open
      onOpenChange={(next) => {
        if (!next) onClose()
      }}
      title={t("Add tag")}
      submitLabel={t("Add tag")}
      onSubmit={submit}
      pending={create.isPending}
      error={error}
    >
      <EntryName autoFocus aria-label={t("Name")} placeholder={t("Name")} value={name} onChange={(event) => setName(event.target.value)} />
      <EntryChips>
        <Pill icon={WalletIcon} set={excluded} aria-pressed={excluded} onClick={() => setExcluded(!excluded)}>
          {excluded ? t("Excluded from budgets") : t("In budgets")}
        </Pill>
        <Pill icon={FunnelIcon} set={hiddenFromFilters} aria-pressed={hiddenFromFilters} onClick={() => setHiddenFromFilters(!hiddenFromFilters)}>
          {hiddenFromFilters ? t("Hidden from filter menus") : t("In filter menus")}
        </Pill>
        <AutoAddPopover
          value={autoAdd}
          onSave={setAutoAdd}
          trigger={
            <Pill icon={CalendarIcon} set={autoAdd !== null} aria-label={autoAdd ? t("Auto-add {value}", { value: formatDateRange(autoAdd.start, autoAdd.end) }) : t("Auto-add off")}>
              {autoAdd ? t("Auto-add {daterange}", { daterange: formatDateRange(autoAdd.start, autoAdd.end) }) : t("Auto-add")}
            </Pill>
          }
        />
      </EntryChips>
    </EntryDialog>
  )
}

// The peek's ⋯ menu and the row's context menu. The hooks live in the menu, so they run only while it is open.
function TagMenu({ tag, onMerge, onDeleted }: { tag: TagRow; onMerge?: () => void; onDeleted: () => void }) {
  const { archive, restore, confirmDelete } = useTagLifecycle(tag, onDeleted)
  return (
    <TagMenuItems
      archived={Boolean(tag.archived_at)}
      onMerge={onMerge}
      onArchive={archive}
      onRestore={restore}
      onDelete={() => void confirmDelete()}
    />
  )
}

function mergeTargetsOf(tag: TagRow, tags: TagRow[]): TagRow[] {
  return tags.filter((entry) => entry.id !== tag.id && !entry.archived_at)
}

function TagPeek({
  tag,
  tags,
  period,
  onClose,
  onMerge,
}: {
  tag: TagRow
  tags: TagRow[]
  period: PeriodSelection
  onClose: () => void
  onMerge: () => void
}) {
  const navigate = useNavigate()
  const { view, errors, setError, save } = useTagSave(tag, ["name"])
  const periodParams = writePeriodToSearch(new URLSearchParams(), period)
  const fullView = `/tags/${tag.id}?${periodParams.toString()}`
  const recentParams = writePeriodToSearch(new URLSearchParams({ tags: String(tag.id), limit: "5" }), period)
  const recent = useQuery({
    queryKey: ["transactions", "tag-recent", tag.id, recentParams.toString()],
    queryFn: () => apiFetch<TransactionsResponse>(`/api/transactions?${recentParams.toString()}`),
  })
  const recentItems = recent.data?.items ?? []

  return (
    <Peek
      parent={t("Tags")}
      title={tag.name}
      onClose={onClose}
      fullViewTo={fullView}
      menu={<TagMenu tag={tag} onMerge={mergeTargetsOf(tag, tags).length ? onMerge : undefined} onDeleted={onClose} />}
    >
      <InlineText
        variant="title"
        label={t("Name")}
        value={tag.name}
        error={errors.name}
        onCancel={() => setError("name", null)}
        onSave={(next) => {
          if (!next.trim()) {
            setError("name", t("Enter a tag name."))
            return false
          }
          return save("name", { name: next.trim() })
        }}
      />
      <PeekHeadline figure={<Amount cents={tag.expense_cents} />} detail={t("spent")} />
      {tag.income_cents ? (
        <PeekSubline>
          <Amount cents={tag.income_cents} kind="income" /> {t("income")}</PeekSubline>
      ) : null}
      <TagSettingsList tag={view} errors={errors} save={save}>
        <Property label={t("Uses")}>{formatCount(tag.usage_count)}</Property>
        <Property label={t("Created")}>{formatShortDate(tag.created_at)}</Property>
        {tag.archived_at ? <Property label={t("Archived")}>{formatShortDate(tag.archived_at)}</Property> : null}
      </TagSettingsList>
      <PeekSection
        title={t("Recent")}
        action={
          // The tag page also has its totals and breakdown, and on mobile this is the only way there.
          recent.data?.total ? (
            <Button variant="ghost" size="small" onClick={() => navigate(fullView)}>{t("All {total}", { total: recent.data.total })}</Button>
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
                <CategoryGlyph color={item.category?.color} icon={item.category?.icon} name={item.category?.name ?? t("Uncategorized")} />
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

function TagsPage() {
  const isDesktop = useIsDesktop()
  const [searchParams, setSearchParams] = useSearchParams()
  const [adding, setAdding] = useState(false)
  const [merging, setMerging] = useState<TagRow | null>(null)
  const [sort, setSort] = useState<{ field: SortField; direction: SortDirection }>({ field: "spent", direction: "desc" })
  const [now] = useState(() => new Date())
  const period = periodFromSearch(searchParams, DEFAULT_PERIOD)
  const peekId = Number(searchParams.get("peek")) || null
  const queryParams = writePeriodToSearch(new URLSearchParams(), period)
  queryParams.set("include_archived", "1")
  const queryString = queryParams.toString()

  const { data, isLoading, isPlaceholderData, error } = useQuery({
    queryKey: ["tags", queryString],
    queryFn: () => apiFetch<TagsResponse>(`/api/tags?${queryString}`),
  })

  // The header and view row stay in every state, so the page does not move when the list arrives,
  // and a period that fails to load can be left.
  const addButton = (
    <Button variant="primary" icon={PlusIcon} aria-label={t("Add tag")} onClick={() => setAdding(true)}>
      {isDesktop ? t("Add tag") : t("Add")}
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
  const addDialog = adding ? <AddTagDialog onClose={() => setAdding(false)} /> : null
  if (isLoading) {
    return (
      <Panel title={t("Tags")} actions={addButton} viewRow={viewRow}>
        <LoadingBody label={t("Loading tags…")} />
        {addDialog}
      </Panel>
    )
  }
  if (error || !data) {
    return (
      <Panel title={t("Tags")} actions={addButton} viewRow={viewRow}>
        <ErrorBody message={t("Unable to load tags.")} />
        {addDialog}
      </Panel>
    )
  }

  const update = (values: Record<string, string | null>, replace = false) =>
    setSearchParams(buildSearchParams(searchParams, values), { replace })
  const bands = [
    { label: t("Active"), rows: sortTags(data.tags.filter((tag) => !tag.archived_at), sort.field, sort.direction) },
    { label: t("Archived"), rows: sortTags(data.tags.filter((tag) => tag.archived_at), "name", "asc") },
  ].filter((band) => band.rows.length)
  const peekTag = data.tags.find((tag) => tag.id === peekId)
  const peek = peekTag ? (
    <TagPeek
      key={peekTag.id}
      tag={peekTag}
      tags={data.tags}
      period={period}
      onClose={() => update({ peek: null }, true)}
      onMerge={() => setMerging(peekTag)}
    />
  ) : null

  const main = bands.length ? (
    <List label={t("Tags")} restoreScroll>
      {bands.map((band) => [
        <DayBand key={`band-${band.label}`} label={band.label} end={band.rows.length} />,
        ...band.rows.map((tag) => (
          <Row
            key={tag.id}
            {...TAG_COLUMNS}
            label={tag.name}
            dim={Boolean(tag.archived_at)}
            selected={tag.id === peekId}
            onOpen={() => update({ peek: String(tag.id) })}
            contextMenu={
              <TagMenu
                tag={tag}
                onMerge={mergeTargetsOf(tag, data.tags).length ? () => setMerging(tag) : undefined}
                onDeleted={() => {
                  if (tag.id === peekId) update({ peek: null }, true)
                }}
              />
            }
          >
            <Cell>
              <TagChip>{tag.name}</TagChip>
            </Cell>
            <Cell tone="muted" hide="narrow">
              {tag.archived_at ? t("Archived {shortdate}", { shortdate: formatShortDate(tag.archived_at) }) : null}
            </Cell>
            <RowFlags>
              {autoAddFlag(tag, now)}
              {tag.is_hidden_from_budget ? (
                <Tooltip label={t("Excluded from budgets")}>
                  <ProhibitIcon role="img" aria-label={t("Excluded from budgets")} />
                </Tooltip>
              ) : null}
            </RowFlags>
            <Cell align="right" tone="muted" hide="narrow">
              {usesText(tag.usage_count)}
            </Cell>
            <AmountCell>
              <TagAmount tag={tag} />
            </AmountCell>
          </Row>
        )),
      ])}
    </List>
  ) : (
    <EmptyState
      icon={TagIcon}
      action={
        <Button variant="primary" icon={PlusIcon} onClick={() => setAdding(true)}>{t("Add tag")}</Button>
      }
    >{t("No tags yet.")}</EmptyState>
  )

  return (
    <Panel title={t("Tags")} layout="fill" peekOpen={peek !== null} actions={addButton} viewRow={viewRow}>
      <PeekLayout peek={peek} main={main} />
      {addDialog}
      {merging ? (
        <TagMergeDialog
          source={merging}
          targets={mergeTargetsOf(merging, data.tags)}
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

export default TagsPage
