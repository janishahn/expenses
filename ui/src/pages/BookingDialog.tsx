import type { PortfolioTransaction, PortfolioTransactionIn } from "../app/api-types"
import { Dialog } from "../components/ui/Dialog"

// Fields a new booking starts with, such as the security and kind when booking a split from a holding.
export type BookingDraft = Partial<PortfolioTransactionIn>

// Adds a booking, or edits `booking`. Placeholder until the Activity work lands.
export function BookingDialog({
  booking,
  draft,
  onClose,
}: {
  booking?: PortfolioTransaction
  draft?: BookingDraft
  onClose: () => void
}) {
  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (!next) onClose()
      }}
      title={booking ? "Edit booking" : draft?.kind === "split" ? "Book split" : "Add booking"}
    />
  )
}
