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
import { Amount } from "../components/ui/Amount"
import { Button } from "../components/ui/Button"
import { DayBand } from "../components/ui/DayBand"
import { Dialog } from "../components/ui/Dialog"
import { Status } from "../components/ui/EmptyState"
import { FileDrop } from "../components/ui/FileDrop"
import { useIsDesktop } from "../components/ui/layout-state"
import { AmountCell, Cell, CellControls, List, ListFooter, Row, type Columns } from "../components/ui/LedgerRow"
import { Property, PropertyList } from "../components/ui/PropertyList"
import { Field, FieldError, FieldGrid, Select, TextField } from "../components/ui/TextField"
import { showToast } from "../components/ui/toast-store"
import { BookingAmount } from "./BookingDialog"
import { IMPORT_ACCEPT, IMPORT_LABEL, importPrompt } from "./portfolio-import"

const PREVIEW_COLUMNS: Columns = { columns: "56px minmax(0, 1fr) auto auto" }
const HOLDING_COLUMNS: Columns = { columns: "minmax(0, 1fr) auto auto auto", mobileColumns: "minmax(0, 1fr) auto auto" }
// An unresolved holding's ISIN field, on a full row of its own below the holding.
const ISIN_COLUMNS: Columns = { columns: "minmax(0, 1fr)" }
const ISIN_PATTERN = /^[A-Z]{2}[A-Z0-9]{9}\d$/
const PREVIEW_ROWS = 3
const PREVIEW_ERRORS = 5
const NEW_DEPOT = "new"

const plural = (count: number, word: string, words = `${word}s`) => `${formatCount(count)} ${count === 1 ? word : words}`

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

type Holding = NonNullable<PortfolioImportPreview["holdings"]>["positions"][number]

// A position of the bank's holdings file on one line: the security's name where its ISIN was found,
// else the file's, the ISIN (not on the phone), shares and cost; without an ISIN, a row below holds
// an ISIN field.
function HoldingRow({ holding, typed, onIsin }: { holding: Holding; typed: string | undefined; onIsin: (isin: string) => void }) {
  return (
    <>
      <Row {...HOLDING_COLUMNS}>
        <Cell>{holding.resolved_name ?? holding.file_name}</Cell>
        <Cell tone="muted" hide="mobile">
          {holding.isin}
        </Cell>
        <Cell tone="muted">{formatQuantity(holding.quantity_e8)}</Cell>
        <AmountCell>
          <Amount cents={holding.cost_cents} />
        </AmountCell>
      </Row>
      {holding.isin ? null : (
        <Row {...ISIN_COLUMNS} controls>
          <CellControls>
            <TextField
              aria-label={`ISIN of ${holding.file_name}`}
              placeholder="ISIN"
              value={typed ?? ""}
              maxLength={12}
              onChange={(event) => onIsin(event.target.value.trim().toUpperCase())}
            />
          </CellControls>
        </Row>
      )}
    </>
  )
}

// Why holdings lack an ISIN: Consorsbank failed to answer, which may pass on another try, or it
// doesn't know the WKN, so only the user can enter it.
function IsinLookupLines({ positions, onRetry }: { positions: Holding[]; onRetry: () => void }) {
  const unreachable = positions.filter((holding) => holding.isin_lookup === "unreachable").length
  const unknown = positions.filter((holding) => holding.isin_lookup === "unknown").length
  return (
    <>
      {unreachable ? (
        <>
          <Status icon={WarningIcon} tone="bad" wrap>
            {`Consorsbank didn't answer for ${plural(unreachable, "security", "securities")}`}
          </Status>
          <Button onClick={onRetry}>Try again</Button>
        </>
      ) : null}
      {unknown ? (
        <Status tone="ink" wrap>
          {unknown === 1
            ? "Consorsbank doesn't know 1 WKN. Enter its ISIN from a statement."
            : `Consorsbank doesn't know ${formatCount(unknown)} WKNs. Enter their ISINs from a statement.`}
        </Status>
      ) : null}
    </>
  )
}

// The entries the ledger will derive once imported: starting balances muted, differences and missing
// shares as body text, since they will ask for attention on Activity.
function DerivedLines({ derived }: { derived: NonNullable<PortfolioImportPreview["derived"]> }) {
  const { starting_balances: starting, differences, missing_shares: missing } = derived
  return (
    <>
      {differences ? (
        <Status tone="ink" wrap>
          {differences === 1 ? "1 holding differs from your bookings" : `${formatCount(differences)} holdings differ from your bookings`}
        </Status>
      ) : null}
      {missing ? (
        <Status tone="ink" wrap>
          {missing === 1 ? "1 booking has missing shares" : `${formatCount(missing)} bookings have missing shares`}
        </Status>
      ) : null}
      {starting ? (
        <Status wrap>{starting === 1 ? "1 security starts from the holdings file" : `${formatCount(starting)} securities start from the holdings file`}</Status>
      ) : null}
    </>
  )
}

// What an upload holds: the depot number its documents name, files and their dates, new and already
// imported counts, errors that block the import, the files skipped and why (documents without bookings
// as one count, another depot's as one line each), the first new bookings, then every row that repeats
// a booking the depot holds from another source, which the import skips.
function ImportPreview({
  data,
  files,
  typed,
  onIsin,
  onRetry,
}: {
  data: PortfolioImportPreview
  files: File[]
  typed: Record<string, string>
  onIsin: (wkn: string, isin: string) => void
  onRetry: () => void
}) {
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
            {data.rows.length ? <Property label="New">{formatCount(data.new_count)}</Property> : null}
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
      {data.derived && !data.errors.length ? <DerivedLines derived={data.derived} /> : null}
      {data.holdings?.already_imported ? <Status wrap>These holdings were imported before.</Status> : null}
      {data.holdings && !data.holdings.already_imported && !data.errors.length ? (
        <>
          <IsinLookupLines positions={data.holdings.positions} onRetry={onRetry} />
          <DayBand label={`Holdings on ${formatDateRange(data.holdings.taken_on, data.holdings.taken_on)}`} end={formatCount(data.holdings.positions.length)} />
          <List flat label="Holdings">
            {data.holdings.positions.map((holding) => (
              <HoldingRow key={holding.wkn} holding={holding} typed={typed[holding.wkn]} onIsin={(isin) => onIsin(holding.wkn, isin)} />
            ))}
          </List>
        </>
      ) : null}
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

function upload<T>(path: "preview" | "commit", { files, choice }: Batch, isins?: Record<string, string>): Promise<T> {
  const form = new FormData()
  if (isins) form.append("isins", JSON.stringify(isins))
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
  const imported = result.holdings_imported
    ? `holdings${result.imported_count ? ` and ${plural(result.imported_count, "booking")}` : ""}`
    : plural(result.imported_count, "booking")
  // Holdings alone are a complete start; statements can add the history before them later.
  if (result.holdings_imported && !result.imported_count && !listed) return "Imported holdings. Add order statements any time for the history before them."
  return `Imported ${imported}${listed ? `, skipped ${listed}` : ""}`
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
  // ISINs typed for holdings rows the preview could not resolve, by WKN.
  const [typed, setTyped] = useState<Record<string, string>>({})

  const preview = useMutation({ mutationFn: (next: Batch) => upload<PortfolioImportPreview>("preview", next) })
  const commit = useMutation({
    mutationFn: ({ batch: next, isins }: { batch: Batch; isins?: Record<string, string> }) => upload<PortfolioImportResult>("commit", next, isins),
    onSuccess: async (result) => {
      showToast({ message: importedMessage(result) })
      await invalidatePortfolio(queryClient)
      if (result.imported_count || result.holdings_imported) refreshAfterLookup(queryClient)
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
    setTyped({})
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
      batch: {
        files: batch.files,
        choice: newDepot(data) ? { newName: name.trim() } : { accountId: data.depot.account_id as number },
      },
      isins: data.holdings ? holdingIsins(data, typed) : undefined,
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
      size="wide"
      footerStart={<FooterStart data={data} reading={batch !== null} disabled={pending} onOther={chooseOther} />}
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
              disabled={!canImport(data, name, typed) || pending}
              aria-busy={commit.isPending || undefined}
              onClick={importNow}
            >
              {commit.isPending ? "Importing…" : data ? importLabel(data) : "Import"}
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
          <ImportPreview
            key={JSON.stringify(batch.choice)}
            data={data}
            files={batch.files}
            typed={typed}
            onIsin={(wkn, isin) => setTyped((current) => ({ ...current, [wkn]: isin }))}
            onRetry={previewAgain}
          />
        </>
      ) : batch && preview.isPending ? (
        <>
          <PropertyList>
            <Property label="Files">{filesLabel(batch.files)}</Property>
          </PropertyList>
          <Status wrap>Reading the files and looking up their securities…</Status>
        </>
      ) : (
        <FieldGrid narrow>
          <Field label="Files">
            <FileDrop multiple accept={IMPORT_ACCEPT} label={IMPORT_LABEL} disabled={pending} onFiles={choose}>
              {importPrompt(isDesktop)}
            </FileDrop>
          </Field>
        </FieldGrid>
      )}
      {failure ? <FieldError>{failure}</FieldError> : null}
    </Dialog>
  )
}

// Other files once a preview stands; before any files, the CSV template; nothing while reading.
function FooterStart({ data, reading, disabled, onOther }: { data: PortfolioImportPreview | undefined; reading: boolean; disabled: boolean; onOther: () => void }) {
  if (data) {
    return data.errors.length ? null : (
      <Button variant="ghost" disabled={disabled} onClick={onOther}>
        Other files
      </Button>
    )
  }
  if (reading) return null
  return (
    <Button variant="ghost" icon={FileCsvIcon} onClick={() => window.location.assign("/api/portfolio/imports/template.csv")}>
      CSV template
    </Button>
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

const newHoldings = (data: PortfolioImportPreview) => data.holdings !== null && data.holdings !== undefined && !data.holdings.already_imported

// Every holdings row's ISIN: found by the preview, else typed.
function holdingIsins(data: PortfolioImportPreview, typed: Record<string, string>): Record<string, string> {
  return Object.fromEntries((data.holdings?.positions ?? []).map((holding) => [holding.wkn, holding.isin ?? typed[holding.wkn] ?? ""]))
}

function canImport(data: PortfolioImportPreview | undefined, name: string, typed: Record<string, string>): boolean {
  if (!data || (newDepot(data) && !name.trim())) return false
  if (!newHoldings(data)) return data.new_count > 0
  return Object.values(holdingIsins(data, typed)).every((isin) => ISIN_PATTERN.test(isin))
}

// "Import holdings and 3 bookings", "Import holdings", or "Import 3 bookings".
function importLabel(data: PortfolioImportPreview): string {
  if (!newHoldings(data)) return `Import ${plural(data.new_count, "booking")}`
  return data.new_count ? `Import holdings and ${plural(data.new_count, "booking")}` : "Import holdings"
}

const newDepot = (data: PortfolioImportPreview | undefined) => data !== undefined && data.depot.account_id === null
