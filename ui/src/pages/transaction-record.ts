import { t } from "../i18n/messages"
import { useEffect, useRef, useState } from "react"
import { useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query"
import { apiFetch, apiFetchFormData, getApiErrorMessage, isApiErrorStatus } from "../app/api"
import type {
  CategoriesResponse,
  CategorySummary,
  ReceiptAttachment,
  TagsResponse,
  TransactionDetail,
  TransactionListItem,
  TransactionReimbursements,
} from "../app/api-types"
import {
  applyTransactionChanges,
  invalidateTransactionData,
  transactionPayload,
  type TransactionChanges,
} from "../app/transactions"
import { confirmDialog } from "../components/confirm"
import type { ReceiptFile } from "../components/ui/receipt-file"
import { showToast } from "../components/ui/toast-store"
import type { components } from "../app/api-schema"

export type RecordField = "title" | "amount" | "type" | "date" | "category" | "tags" | "notes" | "reimbursement" | "durable"

export type DurableInput = components["schemas"]["DurablePurchaseIn"]

// Pickers show their entered value while it saves and after it fails. Text editors keep
// their own draft instead, so the stored value stays what the draft is compared with.
const PICKER_FIELDS: ReadonlySet<RecordField> = new Set(["type", "date", "category", "tags", "reimbursement"])

const FIELD_LABELS: Record<RecordField, string> = {
  title: t("Title"),
  amount: t("Amount"),
  type: t("Type"),
  date: t("Date"),
  category: t("Category"),
  tags: t("Tags"),
  notes: t("Notes"),
  reimbursement: t("Reimbursement"),
  durable: t("Durable"),
}

// What a list row already knows, shown while the full record loads. It is never edited or saved.
export type TransactionSeed = Pick<TransactionListItem, "title" | "amount_cents" | "type">

// Shared by the record and by lists that load it ahead of a click.
export function transactionDetailQuery(id: number) {
  return {
    queryKey: ["transaction", String(id)],
    queryFn: () => apiFetch<TransactionDetail>(`/api/transactions/${id}`),
  }
}

// Drops transactions from every cached list at once, ahead of the lists' refetch.
function dropFromTransactionLists(queryClient: QueryClient, ids: number[]) {
  queryClient.setQueriesData({ queryKey: ["transactions"] }, (data: unknown) => {
    if (!data || typeof data !== "object" || !("items" in data) || !Array.isArray(data.items)) return data
    const list = data as { items: Array<{ id: number }>; total?: number }
    const items = list.items.filter((item) => !ids.includes(item.id))
    if (items.length === list.items.length) return data
    const removed = list.items.length - items.length
    return { ...list, items, ...(typeof list.total === "number" ? { total: list.total - removed } : {}) }
  })
}

// Moves a transaction to Trash; the toast offers Undo. Throws when the delete fails.
export async function trashTransaction(queryClient: QueryClient, id: number): Promise<void> {
  await apiFetch(`/api/transactions/${id}`, { method: "DELETE" })
  dropFromTransactionLists(queryClient, [id])
  queryClient.removeQueries({ queryKey: ["transaction", String(id)] })
  invalidateTransactionData(queryClient)
  showToast({
    message: t("Moved to Trash."),
    action: {
      label: t("Undo"),
      onClick: () => {
        void apiFetch("/api/transactions/deleted/restore", { method: "POST", body: JSON.stringify({ ids: [id] }) })
          .then(() => invalidateTransactionData(queryClient))
          .catch((error) => showToast({ message: getApiErrorMessage(error, t("Unable to restore the transaction.")) }))
      },
    },
  })
}

// One transaction as a peek or full view edits it. Each change saves at once with the
// full PUT body; saves run one after another so each builds on the last.
export function useTransactionRecord(id: number, seed?: TransactionSeed) {
  const queryClient = useQueryClient()
  const key = ["transaction", String(id)]
  const detailQuery = useQuery({
    ...transactionDetailQuery(id),
    // Never show another record while this one loads.
    placeholderData: undefined,
    // The server reads receipts in the background; check back until each one is done.
    refetchInterval: (query) =>
      query.state.data?.attachments.some((attachment) => attachment.items_status === "reading") ? 2000 : false,
  })
  // A save that fails after the record closed, such as a blur save when another row opened, reports in a toast.
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])
  const categoriesQuery = useQuery({
    queryKey: ["categories", "options"],
    queryFn: () => apiFetch<CategoriesResponse>("/api/categories/options"),
  })
  const tagsQuery = useQuery({
    queryKey: ["tags", "options"],
    queryFn: () => apiFetch<TagsResponse>("/api/tags/options"),
  })
  const stored = detailQuery.data?.id === id ? detailQuery.data : undefined
  const reimbursementsQuery = useQuery({
    queryKey: ["transaction", String(id), "reimbursements"],
    queryFn: () => apiFetch<TransactionReimbursements>(`/api/transactions/${id}/reimbursements`),
    enabled: Boolean(stored && (stored.type === "expense" ? stored.reimbursed_total_cents > 0 : stored.is_reimbursement)),
    placeholderData: undefined,
  })

  // Values entered in pickers, shown while they save and kept with the error when they fail.
  const [entered, setEntered] = useState<Partial<Record<RecordField, TransactionChanges>>>({})
  const [errors, setErrors] = useState<Partial<Record<RecordField, string>>>({})
  const [receiptError, setReceiptError] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  // The ⋯ menu opens the durable editor, which lives in the properties.
  const [durableOpen, setDurableOpen] = useState(false)
  const queue = useRef<Promise<unknown>>(Promise.resolve())

  const setError = (field: RecordField, message: string | null) =>
    setErrors((current) => ({ ...current, [field]: message ?? undefined }))

  const save = (field: RecordField, changes: TransactionChanges): Promise<boolean> => {
    if (PICKER_FIELDS.has(field)) setEntered((current) => ({ ...current, [field]: changes }))
    setError(field, null)
    const run = async () => {
      const current = queryClient.getQueryData<TransactionDetail>(key)
      if (!current) return false
      try {
        await apiFetch(`/api/transactions/${id}`, {
          method: "PUT",
          // The server refuses the save when the record changed since this version loaded.
          body: JSON.stringify({ ...transactionPayload(current, changes), expected_updated_at: current.updated_at }),
        })
      } catch (error) {
        const message = getApiErrorMessage(error, t("Unable to save the change."))
        if (!mounted.current) showToast({ message: t("{value} not saved: {message}", { value: FIELD_LABELS[field], message }) })
        setError(field, message)
        // Load the newer version under the kept entry, so saving it again applies to that version.
        if (isApiErrorStatus(error, 409)) await queryClient.refetchQueries({ queryKey: key, exact: true })
        return false
      }
      queryClient.setQueryData(key, applyTransactionChanges(current, changes))
      // Saves run in order, so this one supersedes an earlier failure of the field.
      setError(field, null)
      // A newer value entered while this one saved stays shown.
      setEntered((current) => {
        if (current[field] !== changes) return current
        const next = { ...current }
        delete next[field]
        return next
      })
      invalidateTransactionData(queryClient, { tagsChanged: changes.tags !== undefined })
      return true
    }
    const result = queue.current.then(run)
    // The next save sends the version this one stored, so it waits for the record to reload.
    queue.current = result.then((saved) =>
      saved ? queryClient.refetchQueries({ queryKey: key, exact: true }, { cancelRefetch: false }) : undefined
    )
    return result
  }

  const view = stored
    ? Object.values(entered).reduce<TransactionDetail>((record, changes) => applyTransactionChanges(record, changes), stored)
    : undefined
  const categories = categoriesQuery.data?.categories ?? []
  const category: CategorySummary | null = view
    ? (categories.find((entry) => entry.id === view.category_id) ??
      (stored?.category && stored.category.id === view.category_id ? stored.category : null))
    : null

  const saveDurable = async (input: DurableInput | null): Promise<boolean> => {
    setError("durable", null)
    try {
      await apiFetch(`/api/transactions/${id}/durable`, {
        method: input ? "POST" : "DELETE",
        body: input ? JSON.stringify(input) : undefined,
      })
    } catch (error) {
      setError(
        "durable",
        getApiErrorMessage(error, input ? t("Unable to save durable tracking.") : t("Unable to stop tracking this durable purchase."))
      )
      return false
    }
    // Durables change Insights and the forecast too.
    invalidateTransactionData(queryClient)
    void queryClient.invalidateQueries({ queryKey: ["durable-purchases"] })
    return true
  }

  const refreshReceipts = () => {
    void queryClient.invalidateQueries({ queryKey: key })
    void queryClient.invalidateQueries({ queryKey: ["transactions"] })
  }
  // A replacement swaps the file in one request, so it also works at the attachment limit.
  const uploadReceipt = async (file: File, replaces?: ReceiptFile): Promise<boolean> => {
    setReceiptError(null)
    setUploading(true)
    try {
      const form = new FormData()
      form.append("file", file)
      if (replaces) form.append("replaces_attachment_id", String(replaces.id))
      await apiFetchFormData<ReceiptAttachment>(`/api/transactions/${id}/attachments`, { method: "POST", body: form })
      refreshReceipts()
      return true
    } catch (error) {
      setReceiptError(getApiErrorMessage(error, t("Unable to upload the receipt.")))
      return false
    } finally {
      setUploading(false)
    }
  }
  const replaceReceipt = async (target: ReceiptFile, file: File) => {
    await uploadReceipt(file, target)
  }
  const removeReceipt = async (target: ReceiptFile) => {
    if (!(await confirmDialog({ title: t("Remove this receipt?"), description: target.name, confirmLabel: t("Remove") }))) return
    setReceiptError(null)
    try {
      await apiFetch(`/api/attachments/${target.id}`, { method: "DELETE" })
    } catch (error) {
      setReceiptError(getApiErrorMessage(error, t("Unable to remove the receipt.")))
      return
    }
    refreshReceipts()
  }
  const readReceiptItems = async (target: ReceiptFile) => {
    setReceiptError(null)
    let reading: ReceiptAttachment
    try {
      reading = await apiFetch<ReceiptAttachment>(`/api/attachments/${target.id}/items/read`, { method: "POST" })
    } catch (error) {
      setReceiptError(getApiErrorMessage(error, t("Unable to read the receipt.")))
      return
    }
    // The attachment now reads as reading, which starts the polling above.
    storeAttachment(reading)
  }
  // Returns the error to show at the item, or null once renamed.
  const renameReceiptItem = async (attachmentId: number, itemId: number, product: string) => {
    let renamed: ReceiptAttachment
    try {
      renamed = await apiFetch<ReceiptAttachment>(`/api/attachments/${attachmentId}/items/${itemId}`, {
        method: "PUT",
        body: JSON.stringify({ product }),
      })
    } catch (error) {
      return getApiErrorMessage(error, t("Unable to rename the item."))
    }
    storeAttachment(renamed)
    // Items with the same label on other receipts, also of this transaction, took the name too.
    void queryClient.invalidateQueries({ queryKey: ["transaction"] })
    return null
  }
  const storeAttachment = (updated: ReceiptAttachment) => {
    queryClient.setQueryData<TransactionDetail>(
      key,
      (current) =>
        current && {
          ...current,
          attachments: current.attachments.map((attachment) => (attachment.id === updated.id ? updated : attachment)),
        }
    )
  }

  const removeAllocation = async (allocationId: number) => {
    if (!(await confirmDialog({ title: t("Remove this reimbursement allocation?"), confirmLabel: t("Remove") }))) return
    setActionError(null)
    try {
      await apiFetch(`/api/reimbursements/allocations/${allocationId}`, { method: "DELETE" })
    } catch (error) {
      setActionError(getApiErrorMessage(error, t("Unable to remove the allocation.")))
      return
    }
    invalidateTransactionData(queryClient)
  }

  // Moves the transaction to Trash; the toast offers Undo. Returns whether it was deleted.
  const deleteRecord = async (): Promise<boolean> => {
    if (!(await confirmDialog({ title: t("Delete this transaction?"), description: t("It moves to Trash.") }))) return false
    setActionError(null)
    try {
      await trashTransaction(queryClient, id)
    } catch (error) {
      setActionError(getApiErrorMessage(error, t("Unable to delete transaction.")))
      return false
    }
    return true
  }

  const copyLink = async () => {
    try {
      await navigator.clipboard.writeText(`${window.location.origin}/transactions/${id}`)
      showToast({ message: t("Link copied.") })
    } catch {
      showToast({ message: t("Unable to copy the link.") })
    }
  }

  return {
    id,
    query: detailQuery,
    view,
    // Only while the record loads; editing waits for `view`.
    seed: stored ? undefined : seed,
    category,
    categories,
    tagOptions: (tagsQuery.data?.tags ?? []).map((tag) => tag.name),
    reimbursements: reimbursementsQuery.data?.mode ? reimbursementsQuery.data : undefined,
    reimbursementsQuery,
    errors,
    setError,
    save,
    saveDurable,
    durableOpen,
    setDurableOpen,
    receipts: { uploading, error: receiptError, upload: uploadReceipt, replace: replaceReceipt, remove: removeReceipt, readItems: readReceiptItems, renameItem: renameReceiptItem },
    removeAllocation,
    actionError,
    deleteRecord,
    copyLink,
  }
}

export type TransactionRecordState = ReturnType<typeof useTransactionRecord>
