import { useEffect, useRef, useState } from "react"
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
import { Field, FieldError, FieldGrid, Select, TextField } from "../components/ui/TextField"
import { showToast } from "../components/ui/toast-store"
import { BookingAmount } from "./BookingDialog"
import { IMPORT_ACCEPT, IMPORT_LABEL, importPrompt } from "./portfolio-import"

const PREVIEW_COLUMNS: Columns = { columns: "56px minmax(0, 1fr) auto auto" }
const PREVIEW_ROWS = 3
const PREVIEW_ERRORS = 5
const NEW_DEPOT = "new"

const plural = (count: number, word: string) => `${formatCount(count)} ${word}${count === 1 ? "" : "s"}`

// "2 ZIP archives and 5 PDFs", or the CSV file's name.
function filesLabel(files: File[]): string {
  const named = (ending: string) => files.filter((file) => file.name.toLowerCase().endsWith(ending))
  const csv = named(".csv")
  const zips = named(".zip").length
  const pdfs = files.length - csv.length - zips
  const parts = [
    ...csv.map((file) => file.name),
    zips ? plural(zips, "ZIP archive") : null,
    pdfs ? plural(pdfs, "PDF") : null,
  ].filter((part): part is string => part !== null)
  return parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}` : parts[0]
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

// What an upload holds: the depot number its documents name, files and their dates, new and already
// imported counts, errors that block the import, the files skipped and why (documents without bookings
// as one count, another depot's as one line each), the first new bookings, then every row that repeats
// a booking the depot holds from another source, which the import skips.
function ImportPreview({ data, files }: { data: PortfolioImportPreview; files: File[] }) {
  const bookings = useBookings()
  const [allSkipped, setAllSkipped] = useState(false)
  const skipped = allSkipped ? data.skipped : data.skipped.slice(0, PREVIEW_ERRORS)
  const names = new Map(bookedInstruments(bookings.data).map((instrument) => [instrument.isin, instrumentName(instrument)]))
  const fresh = data.rows.filter((row) => !row.duplicate && row.matches_transaction_id === null)
  const booked = data.rows.filter((row) => row.matches_transaction_id !== null)
  const dates = data.rows.map((row) => row.occurred_on).sort()
  return (
    <>
      <PropertyList>
        {data.depot.number_ending ? <Property label="Depot number">{data.depot.number_ending}</Property> : null}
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
      {data.other_depots.map((other) => (
        <Status key={other.number_ending} icon={WarningIcon} tone="bad" wrap>
          {`${plural(other.document_count, "document")} ${other.document_count === 1 ? "belongs" : "belong"} to another depot (${other.number_ending})`}
        </Status>
      ))}
      {skipped.map((document, index) => (
        <Status key={index} icon={WarningIcon} tone="bad" wrap>
          {`${document.file_name}: ${document.reason}`}
        </Status>
      ))}
      {data.skipped.length > skipped.length ? (
        <Button variant="ghost" onClick={() => setAllSkipped(true)}>
          {`Show ${plural(data.skipped.length - skipped.length, "more skipped file")}`}
        </Button>
      ) : null}
      {data.not_booking_count ? <Status wrap>{`Skipped ${plural(data.not_booking_count, "document")} without bookings, such as account statements`}</Status> : null}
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

// The depot an upload goes to: one the user chose, a new one, or (`suggested`) the server's choice
// from the documents' depot numbers, with `suggested` the fallback for files without one.
type Choice = { accountId: number } | { newName: string } | { suggested: number | null }
type Batch = { files: File[]; choice: Choice }

function upload<T>(path: "preview" | "commit", { files, choice }: Batch): Promise<T> {
  const form = new FormData()
  if ("accountId" in choice) form.append("account_id", String(choice.accountId))
  else if ("newName" in choice) form.append("new_depot_name", choice.newName)
  else if (choice.suggested !== null) form.append("suggested_account_id", String(choice.suggested))
  for (const file of files) form.append("files", file)
  return apiFetchFormData<T>(`/api/portfolio/imports/${path}`, { method: "POST", body: form })
}

// "Imported 3 bookings, skipped 1 already imported and 2 files".
function importedMessage(result: PortfolioImportResult): string {
  const skipped = [
    result.duplicate_count ? `${formatCount(result.duplicate_count)} already imported` : null,
    result.matched_count ? `${formatCount(result.matched_count)} already booked` : null,
    result.skipped.length ? plural(result.skipped.length, "file") : null,
  ].filter((part): part is string => part !== null)
  const listed = skipped.length > 1 ? `${skipped.slice(0, -1).join(", ")} and ${skipped[skipped.length - 1]}` : skipped[0]
  return `Imported ${plural(result.imported_count, "booking")}${listed ? `, skipped ${listed}` : ""}`
}

// Consorsbank or ING statements (PDF), ZIP archives of them, or one CSV file: choose (or start with
// `files`, such as files dropped on the empty Portfolio page), preview the bookings they hold and the
// depot they go to, then import the new ones. The depot follows the depot number the statements name;
// without one, `preferredDepot` while it is active, else the likely one. The preview's Depot select
// changes it, and New depot names one the import creates. The CSV template shows the columns the CSV
// reader takes. Files the reader cannot use are named with the reason; row errors block the import.
export function PortfolioImportDialog({
  preferredDepot = null,
  files: initialFiles,
  onClose,
}: {
  preferredDepot?: number | null
  files?: File[]
  onClose: () => void
}) {
  const queryClient = useQueryClient()
  const isDesktop = useIsDesktop()
  const depots = useDepots()
  const bookings = useBookings()
  // The files keep the depot they were previewed for, so the import goes where the preview showed.
  const [batch, setBatch] = useState<Batch | null>(null)
  // A new depot's name as typed; the preview's proposal until then.
  const [newName, setNewName] = useState<string | null>(null)

  const preview = useMutation({ mutationFn: (next: Batch) => upload<PortfolioImportPreview>("preview", next) })
  const commit = useMutation({
    mutationFn: (next: Batch) => upload<PortfolioImportResult>("commit", next),
    onSuccess: async (result) => {
      showToast({ message: importedMessage(result) })
      await invalidatePortfolio(queryClient)
      if (result.imported_count) refreshAfterLookup(queryClient)
      onClose()
    },
  })
  const pending = preview.isPending || commit.isPending
  const data = batch ? preview.data : undefined
  // The same upload was imported meanwhile: its counts are stale, so it is previewed again.
  const stale = isApiErrorStatus(commit.error, 409) && !newDepot(data)
  const name = newName ?? data?.depot.name ?? ""

  const run = (next: Batch) => {
    setBatch(next)
    commit.reset()
    preview.mutate(next)
  }
  const choose = (chosen: File[]) => run({ files: chosen, choice: { suggested: likelyDepot(bookings.data, depots.data, preferredDepot) } })
  // Files dropped elsewhere are previewed as soon as the dialog opens, once.
  const started = useRef(false)
  useEffect(() => {
    if (!initialFiles?.length || started.current || depots.isLoading || bookings.isLoading) return
    started.current = true
    choose(initialFiles)
  })
  const chooseOther = () => {
    setBatch(null)
    setNewName(null)
    preview.reset()
    commit.reset()
  }
  const previewAgain = () => {
    if (!batch) return
    commit.reset()
    preview.mutate(batch)
  }
  const changeDepot = (value: string) => {
    if (!batch || !data) return
    setNewName(null)
    run({ files: batch.files, choice: value === NEW_DEPOT ? { newName: data.depot.new_name } : { accountId: Number(value) } })
  }
  const importNow = () => {
    if (!batch || !data) return
    commit.mutate({
      files: batch.files,
      choice: newDepot(data) ? { newName: name.trim() } : { accountId: data.depot.account_id as number },
    })
  }
  // A taken name shows at the name field.
  const nameTaken = newDepot(data) && isApiErrorStatus(commit.error, 409)
  const failure = nameTaken ? null : failureMessage(preview.error, commit.error)

  return (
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
              disabled={!canImport(data, name) || pending}
              aria-busy={commit.isPending || undefined}
              onClick={importNow}
            >
              {commit.isPending ? "Importing…" : data ? `Import ${plural(data.new_count, "booking")}` : "Import"}
            </Button>
          )}
        </>
      }
    >
      {data && batch ? (
        <>
          <DepotChoice
            data={data}
            name={name}
            nameError={nameTaken ? getApiErrorMessage(commit.error, "") : null}
            disabled={pending}
            onDepot={changeDepot}
            onName={(next) => {
              setNewName(next)
              commit.reset()
            }}
          />
          <ImportPreview key={JSON.stringify(batch.choice)} data={data} files={batch.files} />
        </>
      ) : (
        <FieldGrid narrow>
          <Field label="Files">
            <FileDrop multiple accept={IMPORT_ACCEPT} label={IMPORT_LABEL} disabled={pending} onFiles={choose}>
              {preview.isPending ? "Reading the files…" : importPrompt(isDesktop)}
            </FileDrop>
          </Field>
        </FieldGrid>
      )}
      {failure ? <FieldError>{failure}</FieldError> : null}
    </Dialog>
  )
}

// The previewed depot, which the user can change: an existing one, or New depot with its name.
function DepotChoice({
  data,
  name,
  nameError,
  disabled,
  onDepot,
  onName,
}: {
  data: PortfolioImportPreview
  name: string
  nameError: string | null
  disabled: boolean
  onDepot: (value: string) => void
  onName: (name: string) => void
}) {
  const depots = useDepots()
  const shown = (depots.data ?? []).filter((depot) => !depot.archived_at || depot.id === data.depot.account_id)
  return (
    <FieldGrid narrow>
      <Field label="Depot">
        <Select value={data.depot.account_id ?? NEW_DEPOT} disabled={disabled} onChange={(event) => onDepot(event.target.value)}>
          {shown.map((depot) => (
            <option key={depot.id} value={depot.id}>
              {depotName(shown, depot.id)}
            </option>
          ))}
          <option value={NEW_DEPOT}>New depot</option>
        </Select>
      </Field>
      {newDepot(data) ? (
        <Field label="Name" error={nameError}>
          <TextField value={name} maxLength={120} disabled={disabled} onChange={(event) => onName(event.target.value)} />
        </Field>
      ) : null}
    </FieldGrid>
  )
}

const canImport = (data: PortfolioImportPreview | undefined, name: string) =>
  data !== undefined && data.new_count > 0 && !(newDepot(data) && !name.trim())

const newDepot = (data: PortfolioImportPreview | undefined) => data !== undefined && data.depot.account_id === null
