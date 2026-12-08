import { t } from "../i18n/messages"
import { categoryLabel } from "../app/categories"
import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { DotsThreeIcon } from "@phosphor-icons/react/DotsThree"
import { useNavigate, useParams, useSearchParams } from "react-router-dom"
import { apiFetch, isApiErrorStatus } from "../app/api"
import type { TransactionListItem } from "../app/api-types"
import { formatPercent, formatShortDate } from "../app/format"
import { foldCategories, useCategoryColors } from "../app/category-colors"
import { ValuePopover } from "../components/FormPopover"
import { Amount } from "../components/ui/Amount"
import { IconButton } from "../components/ui/Button"
import { CategoryGlyph } from "../components/ui/CategoryGlyph"
import { ChartCard, ChartTable, ChartTooltip } from "../components/ui/ChartCard"
import { CardRow, CardStack, Donut } from "../components/ui/Charts"
import { EmptyState } from "../components/ui/EmptyState"
import { AmountCell, Cell, List, Row, TransactionAmount, type Columns } from "../components/ui/LedgerRow"
import { Menu } from "../components/ui/Menu"
import { Panel, PanelError, PanelLoading, ViewRow } from "../components/ui/Panel"
import { PeriodControl } from "../components/ui/PeriodControl"
import { periodFromSearch, writePeriodToSearch, type PeriodSelection } from "../components/ui/period"
import { Property, PropertyButton } from "../components/ui/PropertyList"
import { MetricStrip, Sheet } from "../components/ui/Sheet"
import { showToast } from "../components/ui/toast-store"
import { categoryColor } from "../components/ui/tokens"
import { useTagLifecycle, useTagSave, type TagRecord } from "./tag-record"
import { TagMenuItems, TagMergeDialog, TagSettingsList } from "./TagSettings"

type BreakdownItem = { id: number; name: string; amount_cents: number; percent: number }

type TagDetailResponse = {
  tag: TagRecord
  period: { slug: string; start: string; end: string }
  kpis: { income: number; expenses: number; balance: number }
  donut: { expense_breakdown: BreakdownItem[]; income_breakdown: BreakdownItem[] }
  // The tag's latest transactions, without the attachment, location and version fields of the ledger.
  transactions: Omit<TransactionListItem, "updated_at" | "has_attachments" | "latitude" | "longitude">[]
}

const DEFAULT_PERIOD: PeriodSelection = { slug: "all" }
const PARENTS = [{ label: t("Tags"), to: "/tags" }]
const TRANSACTION_COLUMNS: Columns = {
  columns: "18px minmax(0, 1fr) 96px auto",
  mobileColumns: "18px minmax(0, 1fr) auto",
}

function BreakdownCard({ title, items, empty }: { title: string; items: BreakdownItem[]; empty: string }) {
  const total = items.reduce((sum, item) => sum + item.amount_cents, 0)
  const categoryColors = useCategoryColors()
  const fold = foldCategories(items, (item) => item.id)
  const otherCents = fold.other.reduce((sum, item) => sum + item.amount_cents, 0)
  return (
    <ChartCard
      title={title}
      empty={items.length ? undefined : empty}
      table={
        <ChartTable
          label={t("{title} by category", { title })}
          columns={[t("Category"), t("Amount"), t("Share")]}
          rows={items.map((item) => ({
            key: String(item.id),
            cells: [categoryLabel(item.name), <Amount cents={item.amount_cents} />, formatPercent(item.percent, { share: true })],
          }))}
        />
      }
    >
      {(focus) => (
        <Donut
          focus={focus}
          center={<Amount cents={total} decimals={false} />}
          items={[
            ...fold.named.map((item) => ({
              key: String(item.id),
              label: categoryLabel(item.name),
              value: item.amount_cents,
              color: categoryColor(categoryColors(item.id)),
              amount: <Amount cents={item.amount_cents} />,
              share: formatPercent(item.percent, { share: true }),
            })),
            ...(fold.other.length
              ? [
                  {
                    key: "other",
                    label: t("Other"),
                    value: otherCents,
                    color: categoryColor(null),
                    amount: <Amount cents={otherCents} />,
                    share: formatPercent(fold.other.reduce((sum, item) => sum + item.percent, 0), { share: true }),
                  },
                ]
              : []),
          ]}
          tooltip={(item) => <ChartTooltip rows={[{ key: item.key, label: item.label, value: item.amount, color: item.color }]} />}
        />
      )}
    </ChartCard>
  )
}

function TagDetail({
  data,
  period,
  loading,
  onPeriodChange,
}: {
  data: TagDetailResponse
  period: PeriodSelection
  loading: boolean
  onPeriodChange: (next: PeriodSelection) => void
}) {
  const navigate = useNavigate()
  const { tag, kpis, donut, transactions } = data
  const [merging, setMerging] = useState(false)
  const { view, errors, setError, save } = useTagSave(tag)
  const { archive, restore, confirmDelete } = useTagLifecycle(tag, () => {
    navigate("/tags", { replace: true })
  })
  const tags = useQuery({
    queryKey: ["tags", "options"],
    queryFn: () => apiFetch<{ tags: TagRecord[] }>("/api/tags/options"),
  })
  const mergeTargets = tags.data?.tags.filter((entry) => entry.id !== tag.id) ?? []

  return (
    <Panel
      title={tag.name}
      parents={PARENTS}
      actions={
        <Menu label={t("More actions")} trigger={<IconButton icon={DotsThreeIcon} label={t("More actions")} />}>
          <TagMenuItems
            archived={Boolean(tag.archived_at)}
            onMerge={mergeTargets.length ? () => setMerging(true) : undefined}
            onArchive={archive}
            onRestore={restore}
            onDelete={() => void confirmDelete()}
          />
        </Menu>
      }
      viewRow={
        <ViewRow>
          <PeriodControl value={period} onChange={onPeriodChange} loading={loading} />
        </ViewRow>
      }
    >
      <MetricStrip
        metrics={[
          { label: t("Spent"), value: <Amount cents={kpis.expenses} /> },
          { label: t("Income"), value: <Amount cents={kpis.income} kind="income" /> },
          {
            label: t("Net"),
            value: <Amount cents={kpis.balance} kind="signed" tone={kpis.balance > 0 ? "income" : undefined} />,
          },
        ]}
      />
      <CardRow wide>
        {transactions.length ? (
          <List scroll={false} label={t("Transactions")}>
            {transactions.map((item) => {
              const title = item.title || categoryLabel(item.category?.name) || t("Untitled")
              return (
                <Row key={item.id} {...TRANSACTION_COLUMNS} label={title} onOpen={() => navigate(`/transactions/${item.id}`)}>
                  <CategoryGlyph color={item.category?.color} icon={item.category?.icon} name={item.category?.name ?? t("Uncategorized")} />
                  <Cell strong detail={formatShortDate(item.date)} detailOn="mobile">
                    {title}
                  </Cell>
                  <Cell tone="muted" hide="mobile">
                    {formatShortDate(item.date)}
                  </Cell>
                  <AmountCell>
                    <TransactionAmount row={item} />
                  </AmountCell>
                </Row>
              )
            })}
          </List>
        ) : (
          <Sheet>
            <EmptyState inline>{t("No transactions in this period")}</EmptyState>
          </Sheet>
        )}
        <CardStack>
          <Sheet title={t("Settings")}>
            <TagSettingsList
              tag={view}
              errors={errors}
              save={save}
              lead={
                <Property label={t("Name")} editable error={errors.name}>
                  <ValuePopover
                    label={t("Name")}
                    value={view.name}
                    onSave={(next) => {
                      if (!next.trim()) return t("Enter a tag name.")
                      setError("name", null)
                      void save("name", { name: next.trim() })
                      return null
                    }}
                    trigger={<PropertyButton>{view.name}</PropertyButton>}
                  />
                </Property>
              }
            >
              <Property label={t("Created")}>{formatShortDate(tag.created_at)}</Property>
              {tag.archived_at ? <Property label={t("Archived")}>{formatShortDate(tag.archived_at)}</Property> : null}
            </TagSettingsList>
          </Sheet>
          <BreakdownCard title={t("Expenses")} items={donut.expense_breakdown} empty={t("No spending in this period")} />
          {donut.income_breakdown.length ? (
            <BreakdownCard title={t("Income")} items={donut.income_breakdown} empty={t("No income in this period")} />
          ) : null}
        </CardStack>
      </CardRow>
      {merging ? (
        <TagMergeDialog
          source={tag}
          targets={mergeTargets}
          onClose={() => setMerging(false)}
          onMerged={(target) => {
            setMerging(false)
            showToast({ message: t("Merged {name} into {name2}.", { name: tag.name, name2: target.name }) })
            navigate(`/tags/${target.id}`, { replace: true })
          }}
        />
      ) : null}
    </Panel>
  )
}

function TagDetailPage() {
  const { tagId } = useParams()
  const [searchParams, setSearchParams] = useSearchParams()
  const period = periodFromSearch(searchParams, DEFAULT_PERIOD)
  const queryString = writePeriodToSearch(new URLSearchParams(), period).toString()
  const { data, isLoading, isPlaceholderData, error } = useQuery({
    queryKey: ["tag", Number(tagId), queryString],
    queryFn: () => apiFetch<TagDetailResponse>(`/api/tags/${tagId}?${queryString}`),
    enabled: Boolean(tagId),
    // Keep the shown tag while its period changes, never another tag's data (e.g. after a merge).
    placeholderData: (previous, previousQuery) => (previousQuery?.queryKey[1] === Number(tagId) ? previous : undefined),
  })

  if (!tagId || isApiErrorStatus(error, 404)) {
    return <PanelError title={t("Tag")} parents={PARENTS} message={t("Tag not found.")} returnTo={{ label: t("Back to tags"), to: "/tags" }} />
  }
  if (isLoading) return <PanelLoading title={t("Tag")} parents={PARENTS} label={t("Loading tag…")} />
  if (error || !data) return <PanelError title={t("Tag")} parents={PARENTS} message={t("Unable to load tag.")} />

  return (
    <TagDetail
      key={data.tag.id}
      data={data}
      period={period}
      loading={isPlaceholderData}
      onPeriodChange={(next) => setSearchParams(writePeriodToSearch(searchParams, next))}
    />
  )
}

export default TagDetailPage
