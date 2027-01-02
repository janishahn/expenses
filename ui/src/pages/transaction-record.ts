import { t } from "../i18n/messages"
import { useRef, useState } from "react"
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
import { useIsMounted } from "../components/ui/hooks"
import type { components } from "../app/api-schema"

export type RecordField = "title" | "amount" | "type" | "date" | "category" | "tags" | "notes" | "reimbursement" | "durable"

export type DurableInput = components["schemas"]["DurablePurchaseIn"]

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

export type TransactionSeed = Pick<TransactionListItem, "title" | "amount_cents" | "type">

export function transactionDetailQuery(id: number) {
  return {
    queryKey: ["transaction", String(id)],
    queryFn: () => apiFetch<TransactionDetail>(`/api/transactions/${id}`),
  }
}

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

export function useTransactionRecord(id: number, seed?: TransactionSeed) {
  const queryClient = useQueryClient()
  const key = ["transaction", String(id)]
  const detailQuery = useQuery({
    ...transactionDetailQuery(id),
    placeholderData: undefined,
    refetchInterval: (query) =>
      query.state.data?.attachments.some((attachment) => attachment.items_status === "reading") ? 2000 : false,
  })
  const isMounted = useIsMounted()
  const categoriesQuery = useQuery({
    queryKey: ["categories", "options"],
    queryFn: () => apiFetch<CategoriesResponse>("/api/categories/options"),
  })
  const tagsQuery = useQuery({
    queryKey: ["tags", "options"],
    queryFn: () => apiFetch<TagsResponse>("/api/tags/options"),
  })
  const stored = detailQuery.data?.id === id ? detailQuery.data : undefined
  const hasReimbursements = Boolean(stored && (stored.type === "expense" ? stored.reimbursed_total_cents > 0 : stored.is_reimbursement))
  const reimbursementsQuery = useQuery({
    queryKey: ["transaction", String(id), "reimbursements"],
    queryFn: () => apiFetch<TransactionReimbursements>(`/api/transactions/${id}/reimbursements`),
    enabled: hasReimbursements,
    placeholderData: undefined,
  })

  const [entered, setEntered] = useState<Partial<Record<RecordField, TransactionChanges>>>({})
  const [errors, setErrors] = useState<Partial<Record<RecordField, string>>>({})
  const [receiptError, setReceiptError] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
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
          body: JSON.stringify({ ...transactionPayload(current, changes), expected_updated_at: current.updated_at }),
        })
      } catch (error) {
        const message = getApiErrorMessage(error, t("Unable to save the change."))
        if (!isMounted()) showToast({ message: t("{value} not saved: {message}", { value: FIELD_LABELS[field], message }) })
        setError(field, message)
        if (isApiErrorStatus(error, 409)) await queryClient.refetchQueries({ queryKey: key, exact: true })
        return false
      }
      queryClient.setQueryData(key, applyTransactionChanges(current, changes))
      setError(field, null)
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
    invalidateTransactionData(queryClient)
    void queryClient.invalidateQueries({ queryKey: ["durable-purchases"] })
    return true
  }

  const refreshReceipts = () => {
    void queryClient.invalidateQueries({ queryKey: key })
    void queryClient.invalidateQueries({ queryKey: ["transactions"] })
  }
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
    storeAttachment(reading)
  }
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
    seed: stored ? undefined : seed,
    category,
    categories,
    tagOptions: (tagsQuery.data?.tags ?? []).map((tag) => tag.name),
    reimbursements: hasReimbursements && reimbursementsQuery.data?.mode ? reimbursementsQuery.data : undefined,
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
