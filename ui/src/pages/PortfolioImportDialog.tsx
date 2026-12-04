import { useState } from "react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { FileCsvIcon } from "@phosphor-icons/react/FileCsv"
import { WarningIcon } from "@phosphor-icons/react/Warning"
import { apiFetchFormData, getApiErrorMessage, isApiErrorStatus } from "../app/api"
import type { PortfolioImportPreview, PortfolioImportResult } from "../app/api-types"
import { formatCount, formatDateRange, formatPricePrivate, formatQuantity } from "../app/format"
import {
  BOOKING_KIND_LABEL,
  bookedInstruments,
  depotName,
  instrumentName,
  invalidatePortfolio,
  likelyDepot,
  refreshAfterLookup,
  useBookings,
  useDepots,
} from "../app/portfolio"
import { shortDateLabel } from "../app/transactions"
import { Button } from "../components/ui/Button"
import { DayBand } from "../components/ui/DayBand"
import { Dialog } from "../components/ui/Dialog"
import { Status } from "../components/ui/EmptyState"
import { FileDrop } from "../components/ui/FileDrop"
import { useIsDesktop } from "../components/ui/layout-state"
import { AmountCell, Cell, List, ListFooter, Row, type Columns } from "../components/ui/LedgerRow"
import { Property, PropertyList } from "../components/ui/PropertyList"
import { Field, FieldError, FieldGrid } from "../components/ui/TextField"
import { showToast } from "../components/ui/toast-store"
import { BookingAmount, DepotField } from "./BookingDialog"
import { DepotDialog } from "./DepotSettings"

const PREVIEW_COLUMNS: Columns = { columns: "56px minmax(0, 1fr) auto auto" }
const PREVIEW_ROWS = 3
const PREVIEW_ERRORS = 5
// The server's limit per upload (`_PDF_MAX_FILES` in api/portfolio_routes.py).
const MAX_PDFS = 50

const plural = (count: number, word: string) => `${formatCount(count)} ${word}${count === 1 ? "" : "s"}`

// "5 PDFs", or the CSV file's name.
function filesLabel(files: File[]): string {
  return files.length === 1 && files[0].name.toLowerCase().endsWith(".csv") ? files[0].name : plural(files.length, "PDF")
}

// The server's reason. A proxy may answer 413 with a page of its own, so that fallback names the cause.
function failureMessage(previewError: Error | null, commitError: Error | null): string | null {
  const failed = previewError ?? commitError
  if (!failed) return null
  if (isApiErrorStatus(failed, 413)) return getApiErrorMessage(failed, "These files are too large to upload at once. Import fewer files.")
  return getApiErrorMessage(failed, previewError ? "Unable to read these files." : "Unable to import these files.")
}

type ImportRow = PortfolioImportPreview["rows"][number]

function PreviewRow({ row, names }: { row: ImportRow; names: Map<string, string> }) {
  return (
    <Row {...PREVIEW_COLUMNS}>
      <Cell tone="muted">{shortDateLabel(row.occurred_on)}</Cell>
      <Cell wrap>
        {row.isin ? (names.get(row.isin) ?? row.isin) : "No security"}
        {row.quantity_e8 && row.price_micros ? (
          <>
            <br />
            {`${formatQuantity(row.quantity_e8)} × ${formatPricePrivate(row.price_micros)}`}
          </>
        ) : null}
      </Cell>
      <Cell tone="muted">{BOOKING_KIND_LABEL[row.kind]}</Cell>
      <AmountCell>
        <BookingAmount booking={row} />
      </AmountCell>
    </Row>
  )
}

// What an upload holds: depot, files and their dates, new and already imported counts, the files
// skipped and why, errors that block the import, the first new bookings, then every row that repeats
// a booking the depot holds from another source, which the import skips.
function ImportPreview({ data, files, depot }: { data: PortfolioImportPreview; files: File[]; depot: string }) {
  const bookings = useBookings()
  const names = new Map(bookedInstruments(bookings.data).map((instrument) => [instrument.isin, instrumentName(instrument)]))
  const fresh = data.rows.filter((row) => !row.duplicate && row.matches_transaction_id === null)
  const booked = data.rows.filter((row) => row.matches_transaction_id !== null)
  const dates = data.rows.map((row) => row.occurred_on).sort()
  return (
    <>
      <PropertyList>
        <Property label="Depot">{depot}</Property>
        <Property label="Files">{filesLabel(files)}</Property>
        {dates.length ? <Property label="Dates">{formatDateRange(dates[0], dates[dates.length - 1])}</Property> : null}
        {data.errors.length ? null : (
          <>
            <Property label="New">{formatCount(data.new_count)}</Property>
            {data.duplicate_count ? <Property label="Already imported">{formatCount(data.duplicate_count)}</Property> : null}
            {data.matched_count ? <Property label="Already booked">{formatCount(data.matched_count)}</Property> : null}
          </>
        )}
      </PropertyList>
      {data.errors.slice(0, PREVIEW_ERRORS).map((message, index) => (
        <Status key={index} icon={WarningIcon} tone="bad" wrap>
          {message}
        </Status>
      ))}
      {data.errors.length > PREVIEW_ERRORS ? <Status>{plural(data.errors.length - PREVIEW_ERRORS, "more problem")}</Status> : null}
      {data.skipped.map((skipped, index) => (
        <Status key={index} icon={WarningIcon} tone="bad" wrap>
          {`${skipped.file_name}: ${skipped.reason}`}
        </Status>
      ))}
      {data.errors.length ? null : fresh.length ? (
        <List
          flat
          label="New bookings"
          footer={fresh.length > PREVIEW_ROWS ? <ListFooter>{plural(fresh.length - PREVIEW_ROWS, "more booking")}</ListFooter> : null}
        >
          {fresh.slice(0, PREVIEW_ROWS).map((row, index) => (
            <PreviewRow key={index} row={row} names={names} />
          ))}
        </List>
      ) : data.duplicate_count && !booked.length ? (
        <Status>Every booking in these files was imported before.</Status>
      ) : null}
      {booked.length ? (
        <>
          <DayBand label="Already booked" end={formatCount(booked.length)} />
          <List flat label="Already booked">
            {booked.map((row, index) => (
              <PreviewRow key={index} row={row} names={names} />
            ))}
          </List>
        </>
      ) : null}
    </>
  )
}

type Batch = { files: File[]; accountId: number }

// Consorsbank or ING statements (PDF) or one CSV file into a depot: choose, preview the bookings
// they hold, then import the new ones. The CSV template shows the columns the CSV reader takes. Files the reader cannot use are named with the reason; row errors block the import.
// The depot starts as `preferredDepot` while it is active, else the likely one.
export function PortfolioImportDialog({ preferredDepot = null, onClose }: { preferredDepot?: number | null; onClose: () => void }) {
  const queryClient = useQueryClient()
  const isDesktop = useIsDesktop()
  const depots = useDepots()
  const bookings = useBookings()
  const [chosenAccount, setAccountId] = useState<number | null>(null)
  const accountId = chosenAccount ?? likelyDepot(bookings.data, depots.data, preferredDepot)
  const [depotError, setDepotError] = useState<string | null>(null)
  const [addingDepot, setAddingDepot] = useState(false)
  // The files keep the depot they were previewed for, so the import goes where the preview showed.
  const [batch, setBatch] = useState<Batch | null>(null)

  const upload = <T,>(path: "preview" | "commit", { files, accountId: depot }: Batch) => {
    const form = new FormData()
    form.append("account_id", String(depot))
    for (const file of files) form.append("files", file)
    return apiFetchFormData<T>(`/api/portfolio/imports/${path}`, { method: "POST", body: form })
  }
  const preview = useMutation({ mutationFn: (next: Batch) => upload<PortfolioImportPreview>("preview", next) })
  const commit = useMutation({
    mutationFn: (next: Batch) => upload<PortfolioImportResult>("commit", next),
    onSuccess: async (result) => {
      // "Imported 3 bookings, skipped 1 already imported and 2 files".
      const skipped = [
        result.duplicate_count ? `${formatCount(result.duplicate_count)} already imported` : null,
        result.matched_count ? `${formatCount(result.matched_count)} already booked` : null,
        result.skipped.length ? plural(result.skipped.length, "file") : null,
      ].filter((part): part is string => part !== null)
      const listed = skipped.length > 1 ? `${skipped.slice(0, -1).join(", ")} and ${skipped[skipped.length - 1]}` : skipped[0]
      showToast({ message: `Imported ${plural(result.imported_count, "booking")}${listed ? `, skipped ${listed}` : ""}` })
      await invalidatePortfolio(queryClient)
      if (result.imported_count) refreshAfterLookup(queryClient)
      onClose()
    },
  })
  const pending = preview.isPending || commit.isPending
  const data = batch ? preview.data : undefined
  // The same upload was imported meanwhile: its counts are stale, so it is previewed again.
  const stale = isApiErrorStatus(commit.error, 409)

  const choose = (chosen: File[]) => {
    if (accountId === null) {
      setDepotError("Choose a depot.")
      return
    }
    const next = { files: chosen, accountId }
    setBatch(next)
    commit.reset()
    preview.mutate(next)
  }
  const chooseOther = () => {
    setBatch(null)
    preview.reset()
    commit.reset()
  }
  const previewAgain = () => {
    if (!batch) return
    commit.reset()
    preview.mutate(batch)
  }
  const failure = failureMessage(preview.error, commit.error)

  return (
    <>
      <Dialog
        open
        onOpenChange={(next) => {
          if (!next && !pending) onClose()
        }}
        title="Import bookings"
        size="narrow"
        footerStart={
          data && !data.errors.length ? (
            <Button variant="ghost" disabled={pending} onClick={chooseOther}>
              Choose other files
            </Button>
          ) : data ? undefined : (
            <Button variant="ghost" icon={FileCsvIcon} onClick={() => window.location.assign("/api/portfolio/imports/template.csv")}>
              CSV template
            </Button>
          )
        }
        footer={
          <>
            <Button variant="ghost" disabled={pending} onClick={onClose}>
              Cancel
            </Button>
            {data?.errors.length ? (
              <Button variant="primary" onClick={chooseOther}>
                Choose other files
              </Button>
            ) : stale ? (
              <Button variant="primary" disabled={pending} onClick={previewAgain}>
                Preview again
              </Button>
            ) : (
              <Button
                variant="primary"
                disabled={!data || !batch || pending || data.new_count === 0}
                aria-busy={commit.isPending || undefined}
                onClick={() => batch && commit.mutate(batch)}
              >
                {commit.isPending ? "Importing…" : data ? `Import ${plural(data.new_count, "booking")}` : "Import"}
              </Button>
            )}
          </>
        }
      >
        {data && batch ? (
          <ImportPreview data={data} files={batch.files} depot={depotName(depots.data, batch.accountId)} />
        ) : (
          <FieldGrid narrow>
            <DepotField
              accountId={accountId}
              error={depotError}
              onChange={(id) => {
                setAccountId(id)
                setDepotError(null)
              }}
              onNew={() => setAddingDepot(true)}
            />
            <Field label="Files">
              <FileDrop
                multiple
                accept=".pdf,.csv,application/pdf,text/csv"
                label="Consorsbank or ING statements, or a CSV file"
                disabled={pending}
                onFiles={choose}
              >
                {preview.isPending
                  ? "Reading the files…"
                  : isDesktop
                    ? `Drop up to ${MAX_PDFS} Consorsbank or ING statements (PDF) or one CSV file, or choose them`
                    : `Choose up to ${MAX_PDFS} Consorsbank or ING statements (PDF) or one CSV file`}
              </FileDrop>
            </Field>
          </FieldGrid>
        )}
        {failure ? <FieldError>{failure}</FieldError> : null}
      </Dialog>
      {addingDepot ? (
        <DepotDialog
          depot={null}
          onClose={() => setAddingDepot(false)}
          onSaved={(saved) => {
            setAccountId(saved.id)
            setDepotError(null)
          }}
        />
      ) : null}
    </>
  )
}
