import { t } from "../i18n/messages"
import { categoryLabel } from "./categories"
import { useRef, useState, type FormEvent, type ReactNode } from "react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { ArrowBendUpLeftIcon } from "@phosphor-icons/react/ArrowBendUpLeft"
import { CalendarBlankIcon } from "@phosphor-icons/react/CalendarBlank"
import { PaperclipIcon } from "@phosphor-icons/react/Paperclip"
import { ShapesIcon } from "@phosphor-icons/react/Shapes"
import { TagIcon } from "@phosphor-icons/react/Tag"
import { useNavigate } from "react-router-dom"
import { CategoryPicker } from "../components/CategoryPicker"
import { TagPicker } from "../components/TagPicker"
import { Button } from "../components/ui/Button"
import { CategoryGlyph } from "../components/ui/CategoryGlyph"
import { EntryAmount, EntryChips, EntryDialog, EntryName, EntryNotes } from "../components/ui/EntryDialog"
import { Pill } from "../components/ui/Pill"
import { Popover, PopoverActions, PopoverChoices } from "../components/ui/Popover"
import { RECEIPT_ACCEPT } from "../components/ui/receipt-file"
import { SegmentedControl } from "../components/ui/SegmentedControl"
import { Field, FieldGrid, TextField } from "../components/ui/TextField"
import { showToast } from "../components/ui/toast-store"
import { formatAmountInput } from "./format"
import { apiFetch, apiFetchFormData, getApiErrorMessage } from "./api"
import type { CategoriesResponse, TagsResponse, TemplateRow, TemplatesResponse } from "./api-types"
import {
  currentLocalDateTime,
  daysAgo,
  invalidateTransactionData,
  occurredChipLabel,
  parseAmountCents,
  relativeDayLabel,
  useSettledSearch,
  type TransactionType,
} from "./transactions"
import type { components } from "./api-schema"

type TitleSuggestion = components["schemas"]["TitleSuggestionOut"]
type FieldErrors = { amount?: string; title?: string; form?: string }

function sameName(a: string, b: string): boolean {
  return a.toLowerCase() === b.toLowerCase()
}

function tagsAccessibleName(tags: string[]): string | undefined {
  return tags.length ? t("Tags {value}", { value: tags.join(", ") }) : undefined
}

function tagsPillLabel(tags: string[]): string {
  if (tags.length === 1) return tags[0]
  return tags.length ? t("{length} tags", { length: tags.length }) : t("Tags")
}

function TemplatePills({
  templates,
  onApply,
  onManage,
}: {
  templates: TemplateRow[]
  onApply: (template: TemplateRow) => void
  onManage: () => void
}) {
  return (
    <>
      {templates.map((template) => (
        <Pill
          key={template.id}
          leading={
            <CategoryGlyph
              color={template.category?.color}
              icon={template.category?.icon}
              name={template.category?.name ?? template.name}
            />
          }
          onClick={() => onApply(template)}
        >
          {template.name}
        </Pill>
      ))}
      <Button variant="ghost" onClick={onManage}>{t("Manage")}</Button>
    </>
  )
}

function useTitlePills({
  open,
  type,
  title,
  categoryId,
  categories,
  onApply,
}: {
  open: boolean
  type: TransactionType
  title: string
  categoryId: number | null
  categories: CategoriesResponse["categories"]
  onApply: (suggestion: TitleSuggestion) => void
}): ReactNode {
  const [shown, setShown] = useState(false)
  const search = useSettledSearch(title)
  const { data } = useQuery({
    queryKey: ["transactions", "titles", type, search],
    queryFn: () =>
      apiFetch<components["schemas"]["TitleSuggestionsOut"]>(`/api/transactions/titles?${new URLSearchParams({ type, q: search })}`),
    enabled: open && search.length > 1,
    placeholderData: (previous, previousQuery) => (previousQuery?.queryKey[2] === type ? previous : undefined),
  })
  const typed = title.length > 1 && search.length > 1 && categories.length > 0
  const suggestions = typed ? (data?.titles ?? []).filter((entry) => entry.title !== title || entry.category_id !== categoryId) : []
  const keepRow = open && (shown || suggestions.length > 0)
  if (keepRow !== shown) setShown(keepRow)
  if (!keepRow) return undefined
  if (!suggestions.length) return null
  return suggestions.map((suggestion) => {
    const category = categories.find((entry) => entry.id === suggestion.category_id)
    return (
      <Pill
        key={suggestion.title}
        leading={<CategoryGlyph color={category?.color} icon={category?.icon} name={category?.name ?? suggestion.title} />}
        onClick={() => onApply(suggestion)}
      >
        {suggestion.title}
      </Pill>
    )
  })
}

function DateChip({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState(value)
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    event.stopPropagation()
    if (draft) onChange(draft)
    setOpen(false)
  }
  return (
    <Popover
      form
      label={t("Date")}
      open={open}
      onOpenChange={(next) => {
        if (next) setDraft(value)
        setOpen(next)
      }}
      trigger={
        <Pill icon={CalendarBlankIcon} aria-label={t("Date {value}", { value: occurredChipLabel(value) })}>
          {occurredChipLabel(value)}
        </Pill>
      }
    >
      <form onSubmit={submit}>
        <PopoverChoices>
          {[0, 1, 2].map(daysAgo).map((day) => (
            <Pill
              key={day}
              set={value.startsWith(day)}
              aria-pressed={value.startsWith(day)}
              onClick={() => {
                onChange(`${day}${value.slice(10)}`)
                setOpen(false)
              }}
            >
              {relativeDayLabel(day)}
            </Pill>
          ))}
        </PopoverChoices>
        <FieldGrid narrow>
          <Field label={t("Date")}>
            <TextField type="datetime-local" required autoFocus value={draft} onChange={(event) => setDraft(event.target.value)} />
          </Field>
        </FieldGrid>
        <PopoverActions>
          <Button type="submit" variant="primary" size="small" disabled={!draft}>{t("Done")}</Button>
        </PopoverActions>
      </form>
    </Popover>
  )
}

function AddTransactionDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const amountRef = useRef<HTMLInputElement | null>(null)
  const fileRef = useRef<HTMLInputElement | null>(null)

  const [type, setType] = useState<TransactionType>("expense")
  const [occurredAt, setOccurredAt] = useState(currentLocalDateTime)
  const [amount, setAmount] = useState("")
  const [title, setTitle] = useState("")
  const [categoryId, setCategoryId] = useState<number | null>(null)
  const [explicitTags, setExplicitTags] = useState<string[]>([])
  const [excludedScheduledTags, setExcludedScheduledTags] = useState<string[]>([])
  const [isReimbursement, setIsReimbursement] = useState(false)
  const [notes, setNotes] = useState("")
  const [receipt, setReceipt] = useState<File | null>(null)
  const [errors, setErrors] = useState<FieldErrors>({})
  const [pending, setPending] = useState(false)

  const { data: categoriesData } = useQuery({
    queryKey: ["categories", "options"],
    queryFn: () => apiFetch<CategoriesResponse>("/api/categories/options"),
    enabled: open,
  })
  const { data: templatesData } = useQuery({
    queryKey: ["templates"],
    queryFn: () => apiFetch<TemplatesResponse>("/api/templates"),
    enabled: open,
  })
  const { data: tagsData, isError: tagsFailed, isFetching: tagsLoading } = useQuery({
    queryKey: ["tags", "options"],
    queryFn: () => apiFetch<TagsResponse>("/api/tags/options"),
    enabled: open,
  })

  const categories = (categoriesData?.categories ?? []).filter(
    (category) => category.archived_at === null && category.type === type
  )
  const category = categories.find((entry) => entry.id === categoryId) ?? null
  const templates = templatesData?.templates ?? []

  const applySuggestion = (suggestion: TitleSuggestion) => {
    setTitle(suggestion.title)
    setCategoryId(categories.some((entry) => entry.id === suggestion.category_id) ? suggestion.category_id : null)
    setErrors((current) => ({ ...current, title: undefined }))
    if (!amount) window.setTimeout(() => amountRef.current?.focus(), 0)
  }
  const titlePills = useTitlePills({ open, type, title: title.trim(), categoryId, categories, onApply: applySuggestion })

  const date = occurredAt.slice(0, 10)
  const scheduledTags = (tagsData?.tags ?? [])
    .filter((tag) => tag.auto_attach_period && tag.auto_attach_period.start <= date && tag.auto_attach_period.end >= date)
    .map((tag) => tag.name)
  const tags = explicitTags.filter((name) => !excludedScheduledTags.some((excluded) => sameName(excluded, name)))
  for (const name of scheduledTags) {
    if (!excludedScheduledTags.some((excluded) => sameName(excluded, name)) && !tags.some((entry) => sameName(entry, name))) {
      tags.push(name)
    }
  }
  const changeTags = (next: string[]) => {
    const removed = tags.filter((name) => !next.some((entry) => sameName(entry, name)))
    const added = next.filter((name) => !tags.some((entry) => sameName(entry, name)))
    setExplicitTags((current) => [
      ...current.filter((name) => !removed.some((entry) => sameName(entry, name))),
      ...added.filter((name) => !current.some((entry) => sameName(entry, name))),
    ])
    setExcludedScheduledTags((current) => [
      ...current.filter((name) => !added.some((entry) => sameName(entry, name))),
      ...removed.filter((name) => scheduledTags.some((entry) => sameName(entry, name))),
    ])
  }

  const applyTemplate = (template: TemplateRow) => {
    setType(template.type === "income" ? "income" : "expense")
    setCategoryId(template.category_id)
    if (template.title) setTitle(template.title)
    setExplicitTags(template.tags)
    setErrors({})
    if (template.type !== "income") setIsReimbursement(false)
    if (template.default_amount_cents !== null) {
      setAmount(formatAmountInput(template.default_amount_cents))
    }
    window.setTimeout(() => amountRef.current?.focus(), 0)
  }

  const submit = async () => {
    const next: FieldErrors = {}
    const amountCents = parseAmountCents(amount)
    if (!amount.trim()) next.amount = t("Enter an amount.")
    else if (!amountCents) next.amount = t("Enter a valid amount.")
    if (!title.trim()) next.title = t("Enter a title.")
    if (!occurredAt) next.form = t("Date and time are required")
    else if (!tagsData || tagsLoading || tagsFailed) next.form = t("Wait for tags to load before adding the transaction")
    setErrors(next)
    if (next.amount || next.title || next.form || !amountCents) return

    setPending(true)
    let createdId: number
    try {
      const created = await apiFetch<{ id: number }>("/api/transactions", {
        method: "POST",
        body: JSON.stringify({
          date,
          occurred_at: `${occurredAt}:00`,
          type,
          amount_cents: amountCents,
          category_id: categoryId,
          title: title.trim(),
          description: notes.trim() || null,
          is_reimbursement: type === "income" ? isReimbursement : false,
          tags,
        } satisfies components["schemas"]["TransactionIn"]),
      })
      createdId = created.id
    } catch (error) {
      setErrors({ form: getApiErrorMessage(error, t("Unable to add transaction.")) })
      setPending(false)
      return
    }
    let receiptFailed = false
    if (receipt) {
      try {
        const form = new FormData()
        form.append("file", receipt)
        await apiFetchFormData(`/api/transactions/${createdId}/attachments`, { method: "POST", body: form })
      } catch {
        receiptFailed = true
      }
    }
    setPending(false)
    invalidateTransactionData(queryClient)
    showToast({
      message: receiptFailed ? t("Transaction added, but the receipt could not be uploaded.") : t("Transaction added."),
      action: { label: t("Open"), onClick: () => navigate(`/transactions?peek=${createdId}`) },
    })
    onClose()
  }

  return (
    <EntryDialog
      open={open}
      onOpenChange={(next) => {
        if (!next) onClose()
      }}
      title={t("Add transaction")}
      direction={
        <SegmentedControl
          label={t("Transaction type")}
          value={type}
          options={[
            { value: "expense", label: t("Expense") },
            { value: "income", label: t("Income") },
          ]}
          onChange={(next) => {
            setType(next)
            setCategoryId(null)
            if (next === "expense") setIsReimbursement(false)
          }}
        />
      }
      templates={
        titlePills ||
        (templates.length ? (
          <TemplatePills
            templates={templates}
            onApply={applyTemplate}
            onManage={() => {
              onClose()
              navigate("/templates")
            }}
          />
        ) : (
          titlePills
        ))
      }
      submitLabel={t("Add transaction")}
      onSubmit={() => void submit()}
      pending={pending}
      error={errors.form}
    >
      <EntryAmount
        ref={amountRef}
        autoFocus
        income={type === "income"}
        placeholder="0,00 €"
        value={amount}
        error={errors.amount}
        onChange={(event) => setAmount(event.target.value)}
      />
      <EntryName
        aria-label={t("Title")}
        placeholder={t("Title")}
        value={title}
        error={errors.title}
        onChange={(event) => setTitle(event.target.value)}
      />
      <EntryChips>
        <DateChip value={occurredAt} onChange={setOccurredAt} />
        <CategoryPicker
          allowNone
          categories={categories}
          selectedId={categoryId}
          onSelect={setCategoryId}
          trigger={
            <Pill
              icon={category ? undefined : ShapesIcon}
              leading={category ? <CategoryGlyph color={category.color} icon={category.icon} name={category.name} /> : undefined}
              set={Boolean(category)}
              aria-label={category ? t("Category {name}", { name: categoryLabel(category.name) }) : undefined}
            >
              {categoryLabel(category?.name) ?? t("Category")}
            </Pill>
          }
        />
        <TagPicker
          options={(tagsData?.tags ?? []).map((tag) => tag.name)}
          selected={tags}
          onChange={changeTags}
          trigger={
            <Pill icon={TagIcon} set={tags.length > 0} aria-label={tagsAccessibleName(tags)}>
              {tagsPillLabel(tags)}
            </Pill>
          }
        />
        {type === "income" ? (
          <Pill
            icon={ArrowBendUpLeftIcon}
            set={isReimbursement}
            aria-pressed={isReimbursement}
            onClick={() => setIsReimbursement(!isReimbursement)}
          >{t("Reimbursement")}</Pill>
        ) : null}
        <Pill
          icon={PaperclipIcon}
          set={Boolean(receipt)}
          onClick={() => fileRef.current?.click()}
          onClear={receipt ? () => setReceipt(null) : undefined}
          clearLabel={t("Remove receipt")}
          aria-label={receipt ? t("Receipt {name}", { name: receipt.name }) : undefined}
        >
          {receipt?.name ?? t("Receipt")}
        </Pill>
        <input
          ref={fileRef}
          type="file"
          accept={RECEIPT_ACCEPT}
          hidden
          onChange={(event) => {
            setReceipt(event.target.files?.[0] ?? null)
            event.target.value = ""
          }}
        />
      </EntryChips>
      <EntryNotes value={notes} onChange={(event) => setNotes(event.target.value)} />
    </EntryDialog>
  )
}

export default AddTransactionDialog
