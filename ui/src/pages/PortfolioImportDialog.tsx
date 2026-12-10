import { t } from "../i18n/messages"
import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { CheckCircleIcon } from "@phosphor-icons/react/CheckCircle"
import { FileCsvIcon } from "@phosphor-icons/react/FileCsv"
import { WarningIcon } from "@phosphor-icons/react/Warning"
import { apiFetch, apiFetchFormData, getApiErrorMessage, isApiErrorStatus } from "../app/api"
import type { PortfolioImportPreview, PortfolioImportResult } from "../app/api-types"
import { formatCount, formatDateRange, formatQuantity } from "../app/format"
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
import { AmountCell, Cell, CellControls, List, ListFooter, ListHead, Row, type Columns } from "../components/ui/LedgerRow"
import { Property, PropertyList } from "../components/ui/PropertyList"
import { Field, FieldError, FieldGrid, Select, TextField } from "../components/ui/TextField"
import { showToast } from "../components/ui/toast-store"
import { BookingAmount } from "./BookingDialog"
import { IMPORT_ACCEPT, IMPORT_LABEL, importPrompt } from "./portfolio-import"
import { Price } from "./Price"

const PREVIEW_COLUMNS: Columns = { columns: "56px minmax(0, 1fr) auto auto" }
// Fixed figure tracks, so the column labels sit over every row's figures.
const HOLDING_COLUMNS: Columns = { columns: "minmax(0, 1fr) 120px 96px 120px", mobileColumns: "minmax(0, 1fr) 88px 112px" }
// An unresolved holding's ISIN field, on a full row of its own below the holding.
const ISIN_COLUMNS: Columns = { columns: "minmax(0, 1fr)" }
const ISIN_PATTERN = /^[A-Z]{2}[A-Z0-9]{9}\d$/
const PREVIEW_ROWS = 3
const PREVIEW_ERRORS = 5
const NEW_DEPOT = "new"

const bookingsLabel = (count: number) => (count === 1 ? t("1 booking") : t("{count} bookings", { count: formatCount(count) }))
const moreSkippedLabel = (count: number) => (count === 1 ? t("Show 1 more skipped file") : t("Show {count} more skipped files", { count: formatCount(count) }))
const moreProblemsLabel = (count: number) => (count === 1 ? t("1 more problem") : t("{count} more problems", { count: formatCount(count) }))
const moreBookingsLabel = (count: number) => (count === 1 ? t("1 more booking") : t("{count} more bookings", { count: formatCount(count) }))

// "2 ZIP archives and 5 PDFs", or the CSV file's name.
function filesLabel(files: File[]): string {
  const named = (ending: string) => files.filter((file) => file.name.toLowerCase().endsWith(ending))
  const csv = named(".csv")
  const zips = named(".zip").length
  const pdfs = files.length - csv.length - zips
  const parts = [
    ...csv.map((file) => file.name),
    zips ? (zips === 1 ? t("1 ZIP archive") : t("{count} ZIP archives", { count: formatCount(zips) })) : null,
    pdfs ? (pdfs === 1 ? t("1 PDF") : t("{count} PDFs", { count: formatCount(pdfs) })) : null,
  ].filter((part): part is string => part !== null)
  return parts.length > 1 ? t("{first} and {last}", { first: parts.slice(0, -1).join(", "), last: parts[parts.length - 1] }) : parts[0]
}

// The server's reason. A proxy may answer 413 with a page of its own, so that fallback names the cause.
function failureMessage(previewError: Error | null, commitError: Error | null, undoError: Error | null): string | null {
  if (undoError) return getApiErrorMessage(undoError, t("Unable to undo the import."))
  const failed = previewError ?? commitError
  if (!failed) return null
  if (isApiErrorStatus(failed, 413)) return getApiErrorMessage(failed, t("These files are too large to upload at once. Import fewer files."))
  return getApiErrorMessage(failed, previewError ? t("Unable to read these files.") : t("Unable to import these files."))
}

type ImportRow = PortfolioImportPreview["rows"][number]

function PreviewRow({ row, names }: { row: ImportRow; names: Map<string, string> }) {
  return (
    <Row {...PREVIEW_COLUMNS}>
      <Cell tone="muted">{shortDateLabel(row.occurred_on)}</Cell>
      <Cell wrap>
        {row.isin ? (names.get(row.isin) ?? row.isin) : t("No security")}
        {row.quantity_e8 && row.price_micros ? (
          <>
            <br />
            {formatQuantity(row.quantity_e8)} × <Price micros={row.price_micros} />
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
        <Cell wrap>{holding.resolved_name ?? holding.file_name}</Cell>
        <Cell tone="muted" hide="mobile">
          {holding.isin}
        </Cell>
        <Cell tone="muted" align="right">
          {formatQuantity(holding.quantity_e8)}
        </Cell>
        <AmountCell>
          <Amount cents={holding.cost_cents} />
        </AmountCell>
      </Row>
      {holding.isin ? null : (
        <Row {...ISIN_COLUMNS} controls>
          <CellControls>
            <TextField
              aria-label={t("ISIN of {fileName}", { fileName: holding.file_name })}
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
            {unreachable === 1 ? t("Consorsbank didn't answer for 1 security") : t("Consorsbank didn't answer for {count} securities", { count: formatCount(unreachable) })}
          </Status>
          <Button onClick={onRetry}>{t("Try again")}</Button>
        </>
      ) : null}
      {unknown ? (
        <Status tone="ink" wrap>
          {unknown === 1
            ? t("Consorsbank doesn't know 1 WKN. Enter its ISIN from a statement.")
            : t("Consorsbank doesn't know {count} WKNs. Enter their ISINs from a statement.", { count: formatCount(unknown) })}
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
          {differences === 1 ? t("1 holding differs from your bookings") : t("{count} holdings differ from your bookings", { count: formatCount(differences) })}
        </Status>
      ) : null}
      {missing ? (
        <Status tone="ink" wrap>
          {missing === 1 ? t("1 booking has missing shares") : t("{count} bookings have missing shares", { count: formatCount(missing) })}
        </Status>
      ) : null}
      {starting ? (
        <Status wrap>{starting === 1 ? t("1 security starts from the holdings file") : t("{count} securities start from the holdings file", { count: formatCount(starting) })}</Status>
      ) : null}
    </>
  )
}

// The files an upload leaves out: another depot's documents as one line per depot, the others with
// their reasons (the first five, then Show more), and documents without bookings as one count.
function SkippedFiles({ data }: { data: PortfolioImportPreview }) {
  const [allSkipped, setAllSkipped] = useState(false)
  const skipped = allSkipped ? data.skipped : data.skipped.slice(0, PREVIEW_ERRORS)
  return (
    <>
      {data.other_depots.map((other) => (
        <Status key={other.number_ending} icon={WarningIcon} tone="bad" wrap>
          {other.document_count === 1
            ? t("1 document belongs to another depot ({numberEnding})", { numberEnding: other.number_ending })
            : t("{count} documents belong to another depot ({numberEnding})", { count: formatCount(other.document_count), numberEnding: other.number_ending })}
        </Status>
      ))}
      {skipped.map((document, index) => (
        <Status key={index} icon={WarningIcon} tone="bad" wrap>
          {`${document.file_name}: ${document.reason}`}
        </Status>
      ))}
      {data.skipped.length > skipped.length ? (
        <Button variant="ghost" onClick={() => setAllSkipped(true)}>
          {moreSkippedLabel(data.skipped.length - skipped.length)}
        </Button>
      ) : null}
      {data.not_booking_count ? <Status wrap>{data.not_booking_count === 1 ? t("Skipped 1 document without bookings, such as account statements") : t("Skipped {count} documents without bookings, such as account statements", { count: formatCount(data.not_booking_count) })}</Status> : null}
    </>
  )
}

// What an import stored, once done: what it imported and skipped, the depot (marked new when the
// import created it), the files and their dates, the files left out and why, and the gaps the
// ledger now fills, which Activity lists.
function ImportDone({ data, files, result, typedName }: { data: PortfolioImportPreview; files: File[]; result: PortfolioImportResult; typedName: string }) {
  const dates = data.rows.map((row) => row.occurred_on).sort()
  const depot = (newDepot(data) && typedName.trim()) || data.depot.name
  return (
    <>
      <Status icon={CheckCircleIcon} tone="ok" wrap>
        {importedMessage(result)}
      </Status>
      <PropertyList>
        <Property label={t("Depot")}>{result.depot_created ? t("{depot} (new)", { depot }) : depot}</Property>
        <Property label={t("Files")}>{filesLabel(files)}</Property>
        {dates.length ? <Property label={t("Dates")}>{formatDateRange(dates[0], dates[dates.length - 1])}</Property> : null}
      </PropertyList>
      <SkippedFiles data={data} />
      {data.derived ? <DerivedLines derived={data.derived} /> : null}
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
  const names = new Map(bookedInstruments(bookings.data).map((instrument) => [instrument.isin, instrumentName(instrument)]))
  const fresh = data.rows.filter((row) => !row.duplicate && row.matches_transaction_id === null)
  const booked = data.rows.filter((row) => row.matches_transaction_id !== null)
  const dates = data.rows.map((row) => row.occurred_on).sort()
  return (
    <>
      <PropertyList>
        {data.depot.number_ending ? <Property label={t("Depot number")}>{data.depot.number_ending}</Property> : null}
        <Property label={t("Files")}>{filesLabel(files)}</Property>
        {dates.length ? <Property label={t("Dates")}>{formatDateRange(dates[0], dates[dates.length - 1])}</Property> : null}
        {data.errors.length ? null : (
          <>
            {data.duplicate_count ? <Property label={t("Already imported")}>{formatCount(data.duplicate_count)}</Property> : null}
            {data.matched_count ? <Property label={t("Already booked")}>{formatCount(data.matched_count)}</Property> : null}
          </>
        )}
      </PropertyList>
      {data.errors.slice(0, PREVIEW_ERRORS).map((message, index) => (
        <Status key={index} icon={WarningIcon} tone="bad" wrap>
          {message}
        </Status>
      ))}
      {data.errors.length > PREVIEW_ERRORS ? <Status>{moreProblemsLabel(data.errors.length - PREVIEW_ERRORS)}</Status> : null}
      <SkippedFiles data={data} />
      {data.derived && !data.errors.length ? <DerivedLines derived={data.derived} /> : null}
      {data.holdings?.already_imported ? <Status wrap>{t("These holdings were imported before.")}</Status> : null}
      {data.holdings && !data.holdings.already_imported && !data.errors.length ? (
        <>
          <IsinLookupLines positions={data.holdings.positions} onRetry={onRetry} />
          <List flat label={t("Holdings")}>
            <DayBand label={t("Holdings on {daterange}", { daterange: formatDateRange(data.holdings.taken_on, data.holdings.taken_on) })} end={formatCount(data.holdings.positions.length)} />
            <ListHead flat {...HOLDING_COLUMNS}>
              <span>{t("Security")}</span>
              <Cell hide="mobile">ISIN</Cell>
              <Cell align="right">{t("Shares")}</Cell>
              <Cell align="right">{t("Cost")}</Cell>
            </ListHead>
            {data.holdings.positions.map((holding) => (
              <HoldingRow key={holding.wkn} holding={holding} typed={typed[holding.wkn]} onIsin={(isin) => onIsin(holding.wkn, isin)} />
            ))}
          </List>
        </>
      ) : null}
      {data.errors.length ? null : fresh.length ? (
        <List
          flat
          label={t("New bookings")}
          footer={fresh.length > PREVIEW_ROWS ? <ListFooter>{moreBookingsLabel(fresh.length - PREVIEW_ROWS)}</ListFooter> : null}
        >
          <DayBand label={t("New")} end={formatCount(fresh.length)} />
          {fresh.slice(0, PREVIEW_ROWS).map((row, index) => (
            <PreviewRow key={index} row={row} names={names} />
          ))}
        </List>
      ) : data.duplicate_count && !booked.length ? (
        <Status>{t("Every booking in these files was imported before.")}</Status>
      ) : null}
      {booked.length ? (
        <List flat label={t("Already booked")}>
          <DayBand label={t("Already booked")} end={formatCount(booked.length)} />
          {booked.map((row, index) => (
            <PreviewRow key={index} row={row} names={names} />
          ))}
        </List>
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
    result.duplicate_count ? t("{count} already imported", { count: formatCount(result.duplicate_count) }) : null,
    result.matched_count ? t("{count} already booked", { count: formatCount(result.matched_count) }) : null,
    result.skipped.length ? (result.skipped.length === 1 ? t("1 file") : t("{count} files", { count: formatCount(result.skipped.length) })) : null,
  ].filter((part): part is string => part !== null)
  const listed = skipped.length > 1 ? t("{first} and {last}", { first: skipped.slice(0, -1).join(", "), last: skipped[skipped.length - 1] }) : skipped[0]
  const bookings = bookingsLabel(result.imported_count)
  const imported = result.holdings_imported
    ? result.imported_count ? t("holdings and {bookings}", { bookings }) : t("holdings")
    : bookings
  return listed
    ? t("Imported {imported}, skipped {skipped}", { imported, skipped: listed })
    : t("Imported {imported}", { imported })
}

// Files dropped elsewhere are previewed as soon as the dialog opens and is `ready`, once.
function useDroppedFiles(files: File[] | undefined, ready: boolean, choose: (files: File[]) => void) {
  useQuery({
    queryKey: ["portfolio-import-dropped", files?.map((file) => [file.name, file.size, file.lastModified])],
    queryFn: () => {
      if (files) choose(files)
      return null
    },
    enabled: Boolean(files?.length) && ready,
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
  })
}

// Consorsbank or ING statements (PDF), ZIP archives of them, or one CSV file: choose (or start with
// `files`, such as files dropped on a portfolio page), preview the bookings they hold and the depot
// they go to, then import the new ones. The depot follows the depot number the statements name;
// without one, `preferredDepot` while it is active, else the likely one. When the first preview
// leaves nothing to decide, the files are imported at once; otherwise the preview's Depot select
// changes the depot, New depot names one the import creates, and Import stores them. Either way the
// dialog ends on what was imported, with Undo. The CSV template shows the columns the CSV reader
// takes. Files the reader cannot use are named with the reason; row errors block the import.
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
  // The first preview left nothing to decide: the files are imported without a review, or nothing in
  // them is new.
  const [atOnce, setAtOnce] = useState<"import" | "nothing new" | null>(null)

  const preview = useMutation({ mutationFn: (next: Batch) => upload<PortfolioImportPreview>("preview", next) })
  const commit = useMutation({
    mutationFn: ({ batch: next, isins }: { batch: Batch; isins?: Record<string, string> }) => upload<PortfolioImportResult>("commit", next, isins),
    onSuccess: async (result) => {
      await invalidatePortfolio(queryClient)
      if (result.imported_count || result.holdings_imported) refreshAfterLookup(queryClient)
    },
  })
  const undo = useMutation({
    mutationFn: (result: PortfolioImportResult) =>
      apiFetch("/api/portfolio/imports/undo", {
        method: "POST",
        body: JSON.stringify({
          account_id: result.account_id,
          transaction_ids: result.transaction_ids,
          snapshot_id: result.snapshot_id,
          depot_created: result.depot_created,
          depot_number_set: result.depot_number_set,
        }),
      }),
    onSuccess: async () => {
      await invalidatePortfolio(queryClient)
      showToast({ message: t("Import undone") })
      onClose()
    },
  })
  const pending = preview.isPending || commit.isPending || undo.isPending
  // Reading stores nothing, so it can be cancelled; its result then lands on a closed dialog.
  const storing = commit.isPending || undo.isPending
  const data = batch ? preview.data : undefined
  // The same upload was imported meanwhile: its counts are stale, so it is previewed again.
  const stale = isApiErrorStatus(commit.error, 409) && !newDepot(data)
  const name = newName ?? data?.depot.name ?? ""
  const stage = stageOf(batch, data, commit.data, preview.isPending, atOnce, commit.isPending)

  const store = (next: Batch, previewed: PortfolioImportPreview, isins: Record<string, string>, depotName: string) =>
    commit.mutate({
      batch: {
        files: next.files,
        choice: newDepot(previewed) ? { newName: depotName } : { accountId: previewed.depot.account_id as number },
      },
      isins: previewed.holdings ? holdingIsins(previewed, isins) : undefined,
    })
  const run = (next: Batch, onPreviewed?: (previewed: PortfolioImportPreview) => void) => {
    setBatch(next)
    setAtOnce(null)
    commit.reset()
    preview.mutate(next, { onSuccess: onPreviewed })
  }
  // The first preview of chosen files imports them at once when it leaves nothing to decide.
  const choose = (chosen: File[]) => {
    const next: Batch = { files: chosen, choice: { suggested: likelyDepot(bookings.data, depots.data, preferredDepot) } }
    run(next, (previewed) => {
      const decided = atOnceFor(previewed)
      setAtOnce(decided)
      if (decided === "import") store(next, previewed, {}, previewed.depot.name)
    })
  }
  // The likely depot needs the depots and bookings.
  useDroppedFiles(initialFiles, !depots.isLoading && !bookings.isLoading, choose)
  const chooseOther = () => {
    setBatch(null)
    setNewName(null)
    setTyped({})
    setAtOnce(null)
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
    if (batch && data) store(batch, data, typed, name.trim())
  }
  // A taken name shows at the name field.
  const nameTaken = newDepot(data) && isApiErrorStatus(commit.error, 409)
  const failure = nameTaken ? null : failureMessage(preview.error, commit.error, undo.error)

  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (!next && !storing) onClose()
      }}
      title={t("Import bookings")}
      size="wide"
      footerStart={<FooterStart stage={stage} data={data} disabled={pending} onOther={chooseOther} />}
      footer={
        stage === "done" || stage === "nothing new" ? (
          <DoneFooter result={commit.data} undoing={undo.isPending} onUndo={undo.mutate} onDone={onClose} />
        ) : (
          <ReviewFooter
            data={stage === "review" ? data : undefined}
            stale={stale}
            ready={canImport(data, name, typed)}
            pending={pending}
            importing={commit.isPending}
            onCancel={onClose}
            onOther={chooseOther}
            onPreviewAgain={previewAgain}
            onImport={importNow}
          />
        )
      }
    >
      {stage === "review" && data && batch ? (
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
      ) : stage !== "choose" && batch ? (
        <Outcome stage={stage} files={batch.files} data={data} result={commit.data} typedName={name} />
      ) : (
        <FileDrop multiple accept={IMPORT_ACCEPT} label={IMPORT_LABEL} disabled={pending} onFiles={choose}>
          {importPrompt(isDesktop)}
        </FileDrop>
      )}
      {failure ? <FieldError>{failure}</FieldError> : null}
    </Dialog>
  )
}

type Stage = "choose" | "reading" | "importing" | "review" | "done" | "nothing new"

// Choosing files; reading them; importing them without a review; the review; done; or nothing new.
function stageOf(
  batch: Batch | null,
  data: PortfolioImportPreview | undefined,
  result: PortfolioImportResult | undefined,
  reading: boolean,
  atOnce: "import" | "nothing new" | null,
  storing: boolean
): Stage {
  if (!batch) return "choose"
  if (data && result) return "done"
  if (atOnce === "import" && storing) return "importing"
  if (data) return atOnce === "nothing new" ? "nothing new" : "review"
  return reading ? "reading" : "choose"
}

// Nothing to decide (no errors, the depot certain, no other depot's documents, every holding's ISIN
// found): the files are imported at once, or said to be imported before when nothing is new.
function atOnceFor(data: PortfolioImportPreview): "import" | "nothing new" | null {
  if (data.errors.length || data.other_depots.length || !data.depot.certain) return null
  if (!(data.holdings?.positions ?? []).every((holding) => holding.isin)) return null
  return data.new_count > 0 || newHoldings(data) ? "import" : "nothing new"
}

// While the files are read or imported, their names and what happens; then what the import did,
// or that nothing in them is new.
function Outcome({
  stage,
  files,
  data,
  result,
  typedName,
}: {
  stage: Stage
  files: File[]
  data: PortfolioImportPreview | undefined
  result: PortfolioImportResult | undefined
  typedName: string
}) {
  if (stage === "done" && data && result) return <ImportDone data={data} files={files} result={result} typedName={typedName} />
  if (stage === "nothing new" && data) return <NothingNew data={data} files={files} />
  return (
    <>
      <PropertyList>
        <Property label={t("Files")}>{filesLabel(files)}</Property>
      </PropertyList>
      <Status wrap>{stage === "importing" ? t("Importing…") : t("Reading the files and looking up their securities…")}</Status>
    </>
  )
}

// Files the depot holds already: said once, with the depot, the files, and what was left out.
function NothingNew({ data, files }: { data: PortfolioImportPreview; files: File[] }) {
  return (
    <>
      <Status icon={CheckCircleIcon} tone="ok" wrap>{t("Everything in these files was imported before.")}</Status>
      <PropertyList>
        <Property label={t("Depot")}>{data.depot.name}</Property>
        <Property label={t("Files")}>{filesLabel(files)}</Property>
      </PropertyList>
      <SkippedFiles data={data} />
    </>
  )
}

// Cancel, then, once a preview stands, Import (or Choose other files after errors or when nothing is
// new, or Preview again once stale).
function ReviewFooter({
  data,
  stale,
  ready,
  pending,
  importing,
  onCancel,
  onOther,
  onPreviewAgain,
  onImport,
}: {
  data: PortfolioImportPreview | undefined
  stale: boolean
  ready: boolean
  pending: boolean
  importing: boolean
  onCancel: () => void
  onOther: () => void
  onPreviewAgain: () => void
  onImport: () => void
}) {
  return (
    <>
      <Button variant="ghost" disabled={importing} onClick={onCancel}>{t("Cancel")}</Button>
      {!data ? null : !importable(data) ? (
        <Button variant="primary" onClick={onOther}>{t("Choose other files")}</Button>
      ) : stale ? (
        <Button variant="primary" disabled={pending} onClick={onPreviewAgain}>{t("Preview again")}</Button>
      ) : (
        <Button variant="primary" disabled={!ready || pending} aria-busy={importing || undefined} onClick={onImport}>
          {importing ? t("Importing…") : importLabel(data)}
        </Button>
      )}
    </>
  )
}

// Undo, which removes what the import stored (when it stored anything), then Done.
function DoneFooter({
  result,
  undoing,
  onUndo,
  onDone,
}: {
  result: PortfolioImportResult | undefined
  undoing: boolean
  onUndo: (result: PortfolioImportResult) => void
  onDone: () => void
}) {
  return (
    <>
      {result ? (
        <Button variant="ghost" disabled={undoing} onClick={() => onUndo(result)}>
          {undoing ? t("Undoing…") : t("Undo")}
        </Button>
      ) : null}
      <Button variant="primary" disabled={undoing} onClick={onDone}>{t("Done")}</Button>
    </>
  )
}

// Other files once a preview stands; before any files, the CSV template; nothing while reading,
// importing, or done.
function FooterStart({ stage, data, disabled, onOther }: { stage: Stage; data: PortfolioImportPreview | undefined; disabled: boolean; onOther: () => void }) {
  if (stage !== "review" && stage !== "choose") return null
  if (data) {
    return importable(data) ? (
      <Button variant="ghost" disabled={disabled} onClick={onOther}>{t("Other files")}</Button>
    ) : null
  }
  return (
    <Button variant="ghost" icon={FileCsvIcon} onClick={() => window.location.assign("/api/portfolio/imports/template.csv")}>{t("CSV template")}</Button>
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
      <Field label={t("Depot")}>
        <Select value={data.depot.account_id ?? NEW_DEPOT} disabled={disabled} onChange={(event) => onDepot(event.target.value)}>
          {shown.map((depot) => (
            <option key={depot.id} value={depot.id}>
              {depotName(shown, depot.id)}
            </option>
          ))}
          <option value={NEW_DEPOT}>{t("New depot")}</option>
        </Select>
      </Field>
      {newDepot(data) ? (
        <Field label={t("Name")} error={nameError}>
          <TextField value={name} maxLength={120} disabled={disabled} onChange={(event) => onName(event.target.value)} />
        </Field>
      ) : null}
    </FieldGrid>
  )
}

// No errors, and new bookings or new holdings to store.
const importable = (data: PortfolioImportPreview) => !data.errors.length && (data.new_count > 0 || newHoldings(data))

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
  if (!newHoldings(data)) return t("Import {bookings}", { bookings: bookingsLabel(data.new_count) })
  return data.new_count ? t("Import holdings and {bookings}", { bookings: bookingsLabel(data.new_count) }) : t("Import holdings")
}

const newDepot = (data: PortfolioImportPreview | undefined) => data !== undefined && data.depot.account_id === null
