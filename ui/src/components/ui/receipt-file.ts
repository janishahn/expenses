export type ReceiptFile = {
  id: number
  name: string
  sizeBytes: number
  pdf: boolean
  previewUrl: string | null
  fileUrl: string
  itemsStatus: "reading" | "read" | "not_receipt" | "failed" | null
}

export const RECEIPT_ACCEPT = "application/pdf,image/jpeg,image/png,image/webp"

export function downloadFile(file: ReceiptFile) {
  const link = document.createElement("a")
  link.href = file.fileUrl
  link.download = file.name
  document.body.appendChild(link)
  link.click()
  link.remove()
}
