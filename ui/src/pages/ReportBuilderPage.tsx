import { formatLocale, t } from "../i18n/messages"
import { categoryLabel } from "../app/categories"
import { useEffect, useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { DownloadSimpleIcon } from "@phosphor-icons/react/DownloadSimple"
import { FilePdfIcon } from "@phosphor-icons/react/FilePdf"
import { useSearchParams } from "react-router-dom"
import { apiFetch, apiFetchBlob, getApiErrorMessage } from "../app/api"
import type { CategoriesResponse } from "../app/api-types"
import { formatDateRange } from "../app/format"
import { Button } from "../components/ui/Button"
import { CheckboxField, CheckGroup } from "../components/ui/Checkbox"
import { Combobox } from "../components/ui/Combobox"
import { useIsDesktop } from "../components/ui/layout-state"
import { Menu, MenuItem } from "../components/ui/Menu"
import { Panel } from "../components/ui/Panel"
import { PeekSection } from "../components/ui/Peek"
import { Pill } from "../components/ui/Pill"
import { Popover } from "../components/ui/Popover"
import { Property, PropertyButton, PropertyList } from "../components/ui/PropertyList"
import { SegmentedControl } from "../components/ui/SegmentedControl"
import { FileRow, FormCard } from "../components/ui/Sheet"
import { Switch } from "../components/ui/Switch"
import { Field, FieldError, FieldGrid, TextArea, TextField } from "../components/ui/TextField"

type ReportTag = { id: number; name: string; is_hidden_from_filters: boolean; archived_at: string | null }
type SectionKey = "summary" | "category_breakdown" | "top_categories" | "trend" | "recent_transactions" | "recurring_upcoming"
type DateRange = { start: string; end: string }
type GeneratedFile = { url: string; filename: string; at: Date }

const SECTIONS: ReadonlyArray<{ key: SectionKey; label: string }> = [
  { key: "summary", label: t("Summary") },
  { key: "category_breakdown", label: t("Category breakdown") },
  { key: "top_categories", label: t("Top categories") },
  { key: "trend", label: t("Trend") },
  { key: "recent_transactions", label: t("Transactions") },
  { key: "recurring_upcoming", label: t("Upcoming recurring") },
]
const DEFAULT_SECTIONS: ReadonlyArray<SectionKey> = ["summary", "category_breakdown", "recent_transactions"]
const TIME = new Intl.DateTimeFormat(formatLocale("en-GB"), { hour: "2-digit", minute: "2-digit" })

function isoDate(value: Date): string {
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, "0")}-${String(value.getDate()).padStart(2, "0")}`
}

function isIsoDate(value: string | null): value is string {
  return value !== null && /^\d{4}-\d{2}-\d{2}$/.test(value)
}

// This month, unless the link names a range (start and end).
function initialRange(params: URLSearchParams): DateRange {
  const start = params.get("start")
  const end = params.get("end")
  if (isIsoDate(start) && isIsoDate(end)) return { start, end }
  const today = new Date()
  return {
    start: isoDate(new Date(today.getFullYear(), today.getMonth(), 1)),
    end: isoDate(new Date(today.getFullYear(), today.getMonth() + 1, 0)),
  }
}

type Missing = { sections: string | null; categories: string | null; tags: string | null }
const NOTHING_MISSING: Missing = { sections: null, categories: null, tags: null }

// The choices a report needs before it can be generated, as the message for each group.
function missingChoices(sections: number, categoryMode: "all" | "selected", categories: number, tagMode: "all" | "include" | "exclude", tags: number): Missing {
  return {
    sections: sections ? null : t("Select at least one report section."),
    categories: categoryMode === "selected" && !categories ? t("Select at least one category.") : null,
    tags: tagMode !== "all" && !tags ? t("Select at least one tag.") : null,
  }
}

// Like the rest of the form, the range applies as soon as both dates make one.
function RangePopover({ value, onChange }: { value: DateRange; onChange: (next: DateRange) => void }) {
  const [draft, setDraft] = useState(value)
  const edit = (next: DateRange) => {
    setDraft(next)
    if (next.start && next.end && next.start <= next.end) onChange(next)
  }
  const reversed = Boolean(draft.start && draft.end && draft.end < draft.start)
  return (
    <Popover
      form
      label={t("Date range")}
      onOpenChange={(open) => {
        if (open) setDraft(value)
      }}
      trigger={<PropertyButton>{formatDateRange(value.start, value.end)}</PropertyButton>}
    >
      <FieldGrid narrow>
        <Field label={t("From")}>
          <TextField type="date" autoFocus value={draft.start} onChange={(event) => edit({ ...draft, start: event.target.value })} />
        </Field>
        <Field label={t("Until")} error={reversed ? t("The end must not be before the start.") : null}>
          <TextField type="date" value={draft.end} onChange={(event) => edit({ ...draft, end: event.target.value })} />
        </Field>
      </FieldGrid>
    </Popover>
  )
}

function ReportBuilderPage() {
  const isDesktop = useIsDesktop()
  const [searchParams] = useSearchParams()
  const [range, setRange] = useState(() => initialRange(searchParams))
  const [sections, setSections] = useState<ReadonlyArray<SectionKey>>(DEFAULT_SECTIONS)
  const [transactionType, setTransactionType] = useState<"all" | "income" | "expense">("all")
  const [sort, setSort] = useState<"newest" | "oldest">("newest")
  const [runningBalance, setRunningBalance] = useState(false)
  const [categorySubtotals, setCategorySubtotals] = useState(false)
  const [includeCents, setIncludeCents] = useState(true)
  const [notes, setNotes] = useState("")
  const [categoryMode, setCategoryMode] = useState<"all" | "selected">("all")
  const [categoryIds, setCategoryIds] = useState<number[]>([])
  const [tagMode, setTagMode] = useState<"all" | "include" | "exclude">("all")
  const [tagIds, setTagIds] = useState<number[]>([])
  const [generating, setGenerating] = useState(false)
  // Missing choices show at their groups once Generate has been tried.
  const [checked, setChecked] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [file, setFile] = useState<GeneratedFile | null>(null)

  const categories = useQuery({
    queryKey: ["categories", "options"],
    queryFn: () => apiFetch<CategoriesResponse>("/api/categories/options"),
  })
  const tags = useQuery({
    queryKey: ["tags", "options", "archived"],
    queryFn: () => apiFetch<{ tags: ReportTag[] }>("/api/tags/options?include_archived=1"),
  })
  useEffect(() => {
    return () => {
      if (file) URL.revokeObjectURL(file.url)
    }
  }, [file])

  const activeCategories = (categories.data?.categories ?? []).filter((category) => category.archived_at === null)
  // Archived tags stay choosable for past periods; they sort last.
  const filterTags = (tags.data?.tags ?? [])
    .filter((tag) => !tag.is_hidden_from_filters)
    .sort((a, b) => Number(Boolean(a.archived_at)) - Number(Boolean(b.archived_at)) || a.name.localeCompare(b.name))
  const toggle = <T,>(values: ReadonlyArray<T>, value: T): T[] =>
    values.includes(value) ? values.filter((entry) => entry !== value) : [...values, value]
  const missing = missingChoices(
    sections.length,
    categoryMode,
    categoryIds.filter((id) => activeCategories.some((category) => category.id === id)).length,
    tagMode,
    tagIds.filter((id) => filterTags.some((tag) => tag.id === id)).length
  )
  const shownMissing = checked ? missing : NOTHING_MISSING

  const generate = async () => {
    setError(null)
    if (missing.sections || missing.categories || missing.tags) {
      setChecked(true)
      return
    }
    const activeIds = activeCategories.map((category) => category.id)
    const chosenCategories = categoryIds.filter((id) => activeIds.includes(id))
    const chosenTags = tagIds.filter((id) => filterTags.some((tag) => tag.id === id))
    // Opened before the request so the browser treats it as a response to the click.
    const popup = window.open("about:blank", "_blank")
    if (popup) popup.opener = null
    setGenerating(true)
    try {
      const { blob, filename } = await apiFetchBlob("/api/reports/pdf", {
        method: "POST",
        body: JSON.stringify({
          start: range.start,
          end: range.end,
          sections: SECTIONS.map((section) => section.key).filter((key) => sections.includes(key)),
          include_cents: includeCents,
          notes: notes.trim() || null,
          transaction_type: transactionType === "all" ? null : transactionType,
          category_ids:
            categoryMode === "selected" && chosenCategories.length && chosenCategories.length < activeIds.length ? chosenCategories : null,
          tag_ids: tagMode === "include" ? chosenTags : [],
          excluded_tag_ids: tagMode === "exclude" ? chosenTags : [],
          transactions_sort: runningBalance ? "oldest" : sort,
          show_running_balance: runningBalance,
          include_category_subtotals: categorySubtotals,
        }),
      })
      const url = URL.createObjectURL(blob)
      setFile({ url, filename: filename ?? "expense_report.pdf", at: new Date() })
      if (popup) {
        popup.location.href = url
      } else {
        const link = document.createElement("a")
        link.href = url
        link.target = "_blank"
        link.rel = "noopener noreferrer"
        document.body.appendChild(link)
        link.click()
        link.remove()
      }
    } catch (failure) {
      popup?.close()
      setError(getApiErrorMessage(failure, t("Unable to generate report.")))
    } finally {
      setGenerating(false)
    }
  }

  const download = () => {
    if (!file) return
    const link = document.createElement("a")
    link.href = file.url
    link.download = file.filename
    document.body.appendChild(link)
    link.click()
    link.remove()
  }

  return (
    <Panel
      title={t("Reports")}
      actions={
        <Button
          variant="primary"
          icon={FilePdfIcon}
          aria-label={t("Generate PDF")}
          disabled={generating}
          aria-busy={generating || undefined}
          onClick={() => void generate()}
        >
          {isDesktop ? t("Generate PDF") : t("Generate")}
        </Button>
      }
    >
      <FormCard
        top={
          file || error ? (
            <>
              {file ? (
                <FileRow
                  icon={FilePdfIcon}
                  name={file.filename}
                  meta={t("Generated {time}", { time: TIME.format(file.at) })}
                  action={
                    <Button variant="ghost" size="small" icon={DownloadSimpleIcon} onClick={download}>
                      {t("Download")}
                    </Button>
                  }
                />
              ) : null}
              {error ? <FieldError>{error}</FieldError> : null}
            </>
          ) : undefined
        }
        main={
          <PropertyList wide keepRows>
            <Property label={t("Date range")} editable>
              <RangePopover value={range} onChange={setRange} />
            </Property>
            <Property label={t("Type")}>
              <SegmentedControl
                label={t("Type")}
                value={transactionType}
                options={[
                  { value: "all", label: t("All") },
                  { value: "income", label: t("Income") },
                  { value: "expense", label: t("Expense") },
                ]}
                onChange={setTransactionType}
              />
            </Property>
            {runningBalance ? (
              <Property label={t("Sort")}>{t("Oldest first, for the running balance")}</Property>
            ) : (
              <Property label={t("Sort")} editable>
                <Menu label={t("Sort")} align="start" trigger={<PropertyButton>{sort === "newest" ? t("Newest first") : t("Oldest first")}</PropertyButton>}>
                  <MenuItem checked={sort === "newest"} onSelect={() => setSort("newest")}>{t("Newest first")}</MenuItem>
                  <MenuItem checked={sort === "oldest"} onSelect={() => setSort("oldest")}>{t("Oldest first")}</MenuItem>
                </Menu>
              </Property>
            )}
            <Property label={t("Running balance")}>
              <Switch label={t("Running balance")} checked={runningBalance} onCheckedChange={setRunningBalance} />
            </Property>
            <Property label={t("Category subtotals")}>
              <Switch label={t("Category subtotals")} checked={categorySubtotals} onCheckedChange={setCategorySubtotals} />
            </Property>
            <Property label={t("Cents in tables")}>
              <Switch label={t("Cents in tables")} checked={includeCents} onCheckedChange={setIncludeCents} />
            </Property>
          </PropertyList>
        }
        side={
          <>
            <PeekSection title={t("Sections")}>
              <CheckGroup label={t("Sections")}>
                {SECTIONS.map((section) => (
                  <CheckboxField
                    key={section.key}
                    checked={sections.includes(section.key)}
                    onCheckedChange={() => setSections(toggle(sections, section.key))}
                  >
                    {section.label}
                  </CheckboxField>
                ))}
              </CheckGroup>
              {shownMissing.sections ? <FieldError>{shownMissing.sections}</FieldError> : null}
            </PeekSection>
            <PeekSection title={t("Scope")}>
              <PropertyList wide keepRows>
                <Property label={t("Categories")} error={shownMissing.categories}>
                  <SegmentedControl
                    label={t("Categories")}
                    value={categoryMode}
                    options={[
                      { value: "all", label: t("All") },
                      { value: "selected", label: t("Selected") },
                    ]}
                    onChange={setCategoryMode}
                  />
                  {categoryMode === "selected" ? (
                    <Combobox
                      multiple
                      label={t("Categories")}
                      selected={categoryIds}
                      onSelect={(id) => setCategoryIds(toggle(categoryIds, id))}
                      options={activeCategories.map((category) => ({
                        value: category.id,
                        label: categoryLabel(category.name),
                        group: category.type === "income" ? t("Income") : t("Expense"),
                      }))}
                      trigger={
                        <Pill set={categoryIds.length > 0} aria-label={t("Choose categories, {length} chosen", { length: categoryIds.length })}>
                          {categoryIds.length ? t("{count} chosen", { count: categoryIds.length }) : t("Choose")}
                        </Pill>
                      }
                    />
                  ) : null}
                </Property>
                <Property label={t("Tags")} error={shownMissing.tags}>
                  <SegmentedControl
                    label={t("Tags")}
                    value={tagMode}
                    options={[
                      { value: "all", label: t("All") },
                      { value: "include", label: t("Only include") },
                      { value: "exclude", label: t("Exclude") },
                    ]}
                    onChange={setTagMode}
                  />
                  {tagMode === "all" ? null : (
                    <Combobox
                      multiple
                      label={t("Tags")}
                      selected={tagIds}
                      onSelect={(id) => setTagIds(toggle(tagIds, id))}
                      options={filterTags.map((tag) => ({ value: tag.id, label: tag.name, end: tag.archived_at ? t("Archived") : undefined }))}
                      trigger={
                        <Pill set={tagIds.length > 0} aria-label={t("Choose tags, {length} chosen", { length: tagIds.length })}>
                          {tagIds.length ? t("{count} chosen", { count: tagIds.length }) : t("Choose")}
                        </Pill>
                      }
                    />
                  )}
                </Property>
              </PropertyList>
            </PeekSection>
          </>
        }
        wide={
          <PeekSection title={t("Notes")}>
            <TextArea aria-label={t("Notes")} placeholder={t("Tax year 2026, prepared for my accountant")} rows={3} value={notes} onChange={(event) => setNotes(event.target.value)} />
          </PeekSection>
        }
      />
    </Panel>
  )
}

export default ReportBuilderPage
