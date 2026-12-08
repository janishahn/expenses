import { formatLocale, t } from "../i18n/messages"
import { useEffect, useRef, useState } from "react"
import { useQueryClient } from "@tanstack/react-query"
import { ArrowsLeftRightIcon } from "@phosphor-icons/react/ArrowsLeftRight"
import { BankIcon } from "@phosphor-icons/react/Bank"
import { CalendarBlankIcon } from "@phosphor-icons/react/CalendarBlank"
import { CaretLeftIcon } from "@phosphor-icons/react/CaretLeft"
import { CaretRightIcon } from "@phosphor-icons/react/CaretRight"
import { FileCsvIcon } from "@phosphor-icons/react/FileCsv"
import { FilePdfIcon } from "@phosphor-icons/react/FilePdf"
import { MagnifyingGlassIcon } from "@phosphor-icons/react/MagnifyingGlass"
import { PlusIcon } from "@phosphor-icons/react/Plus"
import { StackIcon } from "@phosphor-icons/react/Stack"
import { TrashIcon } from "@phosphor-icons/react/Trash"
import { UploadSimpleIcon } from "@phosphor-icons/react/UploadSimple"
import { WarningIcon } from "@phosphor-icons/react/Warning"
import { useSearchParams } from "react-router-dom"
import { apiFetch, getApiErrorMessage } from "../app/api"
import type {
  PortfolioAccount,
  PortfolioDerivedEntry,
  PortfolioHolding,
  PortfolioInstrument,
  PortfolioSnapshot,
  PortfolioTransaction,
  PortfolioTransactionKind,
} from "../app/api-types"
import { formatCount, formatQuantity, formatShortDate } from "../app/format"
import { usePrivacy } from "../app/privacy"
import {
  BOOKING_KIND_LABEL,
  DERIVED_LABEL,
  bookingTitle,
  depotName,
  holdingPath,
  instrumentName,
  invalidatePortfolio,
  missingBookings,
  useBookings,
  useCorrections,
  useDepots,
  useHoldings,
  useOpenHolding,
} from "../app/portfolio"
import { confirmDialog } from "../components/confirm"
import { Amount } from "../components/ui/Amount"
import { Button, IconButton } from "../components/ui/Button"
import { IconGlyph, InstrumentGlyph } from "../components/ui/CategoryGlyph"
import { Combobox } from "../components/ui/Combobox"
import { DayBand } from "../components/ui/DayBand"
import { Dialog } from "../components/ui/Dialog"
import { EmptyState, Status } from "../components/ui/EmptyState"
import { useIsDesktop } from "../components/ui/layout-state"
import { AmountCell, Cell, List, ListFooter, ListHead, Row, RowFlags, type Columns } from "../components/ui/LedgerRow"
import { Menu, MenuItem } from "../components/ui/Menu"
import { ErrorBody, LoadingBody, Panel, ViewRow } from "../components/ui/Panel"
import { PeekLayout } from "../components/ui/Peek"
import { Pill } from "../components/ui/Pill"
import { Property, PropertyList } from "../components/ui/PropertyList"
import { SettingRow } from "../components/ui/SettingsShell"
import { Sheet } from "../components/ui/Sheet"
import { TextField } from "../components/ui/TextField"
import { showToast } from "../components/ui/toast-store"
import { buildSearchParams } from "../lib/searchParams"
import { BookingAmount, BookingDialog, BookingMenuItems, type BookingDraft } from "./BookingDialog"
import { useOpenImport } from "./portfolio-import"
import { Price } from "./Price"

// Pages end on a whole month, so a month's band always sums the rows below it.
const PAGE_SIZE = 100

// The empty first column keeps titles in line with the ledger's bands, which indent past a checkbox.
const COLUMNS: Columns = {
  columns: "14px 18px minmax(160px, 1fr) 52px 200px minmax(0, 160px) 120px 20px 140px",
  narrowColumns: "14px 18px minmax(0, 1fr) 52px 200px 140px",
  // On phones the security keeps room for its name and the day and amount stay whole; the type
  // gives way first.
  mobileColumns: "18px minmax(80px, 1fr) max-content minmax(0, max-content) max-content",
}

// en-US, because en-GB writes September as "Sept".
const SHORT_MONTH = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "short", timeZone: "UTC" })
const LONG_MONTH = new Intl.DateTimeFormat(formatLocale("en-US"), { month: "long", timeZone: "UTC" })
const utcDate = (iso: string) => new Date(`${iso.slice(0, 10)}T00:00:00Z`)
// "3 Dec": the row's day, under a band that names the month and year.
const dayLabel = (iso: string) => `${Number(iso.slice(8, 10))} ${SHORT_MONTH.format(utcDate(iso))}`
// "December", or "December 2025" outside the current year.
function monthLabel(month: string): string {
  const name = LONG_MONTH.format(utcDate(`${month}-01`))
  return month.startsWith(String(new Date().getFullYear())) ? name : `${name} ${month.slice(0, 4)}`
}

const KINDS = Object.keys(BOOKING_KIND_LABEL) as PortfolioTransactionKind[]
const SOURCE_MARK: Partial<Record<PortfolioTransaction["source"], { icon: typeof FilePdfIcon; label: string }>> = {
  csv: { icon: FileCsvIcon, label: t("Imported from a CSV file") },
  consorsbank_pdf: { icon: FilePdfIcon, label: t("Imported from a PDF") },
  ing_pdf: { icon: FilePdfIcon, label: t("Imported from a PDF") },
}


// "12 bookings", or "14 entries" once the ledger's own entries are among them.
const countText = (rows: number, bookings: number) =>
  rows === bookings
    ? (rows === 1 ? t("1 booking") : t("{count} bookings", { count: formatCount(rows) }))
    : (rows === 1 ? t("1 entry") : t("{count} entries", { count: formatCount(rows) }))

// The missing bookings list shows this many before "All N"; the phone shows one, so the ledger
// stays in its first screen.
const MISSING_SHOWN = 3
const MISSING_SHOWN_MOBILE = 1
const SNAPSHOT_TITLE = t("Holdings from the bank file")
// Fixed figure tracks, so the column labels sit over every row's figures.
const SNAPSHOT_POSITION_COLUMNS: Columns = {
  columns: "18px minmax(0, 1fr) 120px 120px",
  mobileColumns: "18px minmax(0, 1fr) 72px 100px",
}

type Filters = { year: string | null; kind: PortfolioTransactionKind | null; depot: number | null; security: number | null; query: string }

function readFilters(params: URLSearchParams): Filters {
  const kind = params.get("kind")
  return {
    year: /^\d{4}$/.test(params.get("year") ?? "") ? params.get("year") : null,
    kind: kind && kind in BOOKING_KIND_LABEL ? (kind as PortfolioTransactionKind) : null,
    depot: Number(params.get("depot")) || null,
    security: Number(params.get("security")) || null,
    query: params.get("q") ?? "",
  }
}

function matches(booking: PortfolioTransaction, filters: Filters, accounts: PortfolioAccount[] | undefined): boolean {
  if (filters.year && !booking.occurred_on.startsWith(filters.year)) return false
  if (filters.kind && booking.kind !== filters.kind) return false
  if (filters.depot && booking.account_id !== filters.depot) return false
  if (filters.security && booking.instrument?.id !== filters.security) return false
  const needle = filters.query.trim().toLowerCase()
  if (!needle) return true
  const haystack = [
    booking.instrument ? instrumentName(booking.instrument) : "",
    booking.instrument?.isin ?? "",
    depotName(accounts, booking.account_id),
    BOOKING_KIND_LABEL[booking.kind],
    booking.note ?? "",
  ]
  return haystack.some((text) => text.toLowerCase().includes(needle))
}

function entryMatches(entry: PortfolioDerivedEntry, filters: Filters, accounts: PortfolioAccount[] | undefined): boolean {
  if (filters.year && !entry.occurred_on.startsWith(filters.year)) return false
  if (filters.kind && entry.kind !== filters.kind) return false
  if (filters.depot && entry.account_id !== filters.depot) return false
  if (filters.security && entry.instrument.id !== filters.security) return false
  const needle = filters.query.trim().toLowerCase()
  if (!needle) return true
  const haystack = [instrumentName(entry.instrument), entry.instrument.isin, depotName(accounts, entry.account_id), DERIVED_LABEL[entry.reason]]
  return haystack.some((text) => text.toLowerCase().includes(needle))
}

// A holdings file is not a booking type, so a Type filter hides it. The Security filter is applied
// where its entries are known (see `filtered`).
function snapshotMatches(snapshot: PortfolioSnapshot, filters: Filters, accounts: PortfolioAccount[] | undefined): boolean {
  if (filters.year && !snapshot.taken_on.startsWith(filters.year)) return false
  if (filters.kind) return false
  if (filters.depot && snapshot.account_id !== filters.depot) return false
  const needle = filters.query.trim().toLowerCase()
  if (!needle) return true
  const haystack = [
    SNAPSHOT_TITLE,
    depotName(accounts, snapshot.account_id),
    ...snapshot.positions.flatMap((position) => [instrumentName(position.instrument), position.instrument.isin]),
  ]
  return haystack.some((text) => text.toLowerCase().includes(needle))
}

type Item =
  | { type: "booking"; key: string; on: string; booking: PortfolioTransaction }
  // `transfer`: missing shares before a transfer out rather than a sale.
  | { type: "derived"; key: string; on: string; entry: PortfolioDerivedEntry; transfer: boolean }
  | { type: "snapshot"; key: string; on: string; snapshot: PortfolioSnapshot }

const bookingItem = (booking: PortfolioTransaction): Item => ({ type: "booking", key: `b${booking.id}`, on: booking.occurred_on, booking })
const derivedItem = (entry: PortfolioDerivedEntry, transfersOut: Set<number>): Item => ({
  type: "derived",
  key: `d${entry.id}`,
  on: entry.occurred_on,
  entry,
  transfer: entry.sale_id !== null && transfersOut.has(entry.sale_id),
})

// Bookings newest first, with the ledger's own entries where the ledger puts them: a holdings
// file and what it explains at the end of its day, so above that day's bookings, and missing
// shares just before their sale, so below it.
function activityItems(
  bookings: PortfolioTransaction[],
  entries: PortfolioDerivedEntry[],
  snapshots: PortfolioSnapshot[],
  // Every transfer out, also those the filters hide.
  transfersOut: Set<number>
): Item[] {
  const derived = (entry: PortfolioDerivedEntry) => derivedItem(entry, transfersOut)
  const shownSales = new Set(bookings.map((booking) => booking.id))
  const afterSale = new Map<number, PortfolioDerivedEntry[]>()
  const shownSnapshots = new Set(snapshots.map((snapshot) => snapshot.id))
  // Items that open their day, newest first.
  const dayTops: Item[][] = snapshots.map((snapshot) => [
    { type: "snapshot", key: `s${snapshot.id}`, on: snapshot.taken_on, snapshot },
    ...entries.filter((entry) => entry.snapshot_id === snapshot.id).map(derived),
  ])
  for (const entry of entries) {
    if (entry.sale_id !== null && shownSales.has(entry.sale_id)) {
      afterSale.set(entry.sale_id, [...(afterSale.get(entry.sale_id) ?? []), entry])
    } else if (entry.snapshot_id === null || !shownSnapshots.has(entry.snapshot_id)) {
      dayTops.push([derived(entry)])
    }
  }
  // Newest first; on one day, the file the ledger applies last first.
  const order = (item: Item) => (item.type === "snapshot" ? item.snapshot.id : 0)
  const tops = dayTops.sort((a, b) => b[0].on.localeCompare(a[0].on) || order(b[0]) - order(a[0]))
  const items: Item[] = []
  let next = 0
  for (const booking of bookings) {
    while (next < tops.length && tops[next][0].on >= booking.occurred_on) items.push(...tops[next++])
    items.push(bookingItem(booking), ...(afterSale.get(booking.id) ?? []).map(derived))
  }
  while (next < tops.length) items.push(...tops[next++])
  return items
}

// The years and securities the filters offer: those of the bookings and of the holdings files.
function filterChoices(bookings: PortfolioTransaction[], snapshots: PortfolioSnapshot[]): { days: string[]; instruments: PortfolioInstrument[] } {
  const instruments = new Map<number, PortfolioInstrument>()
  for (const booking of bookings) if (booking.instrument) instruments.set(booking.instrument.id, booking.instrument)
  for (const snapshot of snapshots) for (const position of snapshot.positions) instruments.set(position.instrument.id, position.instrument)
  return {
    days: [...bookings.map((booking) => booking.occurred_on), ...snapshots.map((snapshot) => snapshot.taken_on)],
    instruments: [...instruments.values()].sort((a, b) => instrumentName(a).localeCompare(instrumentName(b))),
  }
}

// What the filters leave: the bookings, every row of the list, and the entries a missing booking
// would explain for the depot and security shown, oldest first.
function filtered(
  bookings: PortfolioTransaction[],
  corrections: { entries: PortfolioDerivedEntry[]; snapshots: PortfolioSnapshot[] },
  filters: Filters,
  accounts: PortfolioAccount[]
): { shownBookings: PortfolioTransaction[]; shown: Item[]; missing: PortfolioDerivedEntry[]; transfersOut: Set<number> } {
  const shownBookings = bookings.filter((booking) => matches(booking, filters, accounts))
  const entries = corrections.entries.filter((entry) => entryMatches(entry, filters, accounts))
  // A file shows with the entries it explains, such as a security the bank no longer holds, and
  // else by its own day, depot and securities.
  const snapshots = corrections.snapshots.filter(
    (snapshot) =>
      entries.some((entry) => entry.snapshot_id === snapshot.id) ||
      (snapshotMatches(snapshot, filters, accounts) &&
        (!filters.security || snapshot.positions.some((position) => position.instrument.id === filters.security)))
  )
  const transfersOut = new Set(bookings.filter((booking) => booking.kind === "transfer_out").map((booking) => booking.id))
  const shown = activityItems(shownBookings, entries, snapshots, transfersOut)
  // As on the Portfolio page: all depots means the real ones.
  const paper = new Set(accounts.filter((account) => account.kind === "paper").map((account) => account.id))
  const missing = missingBookings(corrections.entries)
    .filter((entry) => (filters.depot ? entry.account_id === filters.depot : !paper.has(entry.account_id)))
    .filter((entry) => !filters.security || entry.instrument.id === filters.security)
    .sort((a, b) => a.occurred_on.localeCompare(b.occurred_on))
  return { shownBookings, shown, missing, transfersOut }
}

// The page the URL asks for, within the pages there are.
const pageParam = (params: URLSearchParams, pages: number) => Math.min(Math.max(Number(params.get("page")) || 1, 1), Math.max(pages, 1))

// Items by month, newest first, cut into pages of whole months.
function monthPages(items: Item[]): Array<Array<{ month: string; rows: Item[] }>> {
  const pages: Array<Array<{ month: string; rows: Item[] }>> = []
  let count = PAGE_SIZE
  for (const item of items) {
    let page = pages[pages.length - 1]
    const group = page?.[page.length - 1]
    const month = item.on.slice(0, 7)
    if (group?.month === month) {
      group.rows.push(item)
    } else {
      if (count >= PAGE_SIZE) {
        page = []
        pages.push(page)
        count = 0
      }
      page.push({ month, rows: [item] })
    }
    count += 1
  }
  return pages
}

function ActivityRow({
  booking,
  accounts,
  onOpen,
}: {
  booking: PortfolioTransaction
  accounts: PortfolioAccount[] | undefined
  onOpen: () => void
}) {
  const mark = SOURCE_MARK[booking.source]
  const title = bookingTitle(booking, accounts)
  return (
    <Row {...COLUMNS} label={title} onOpen={onOpen} contextMenu={<BookingMenuItems booking={booking} onEdit={onOpen} />}>
      <Cell hide="mobile" />
      {booking.instrument ? (
        <InstrumentGlyph instrument={booking.instrument} />
      ) : (
        <IconGlyph icon={BankIcon} />
      )}
      <Cell strong>{title}</Cell>
      <Cell tone="muted">{dayLabel(booking.occurred_on)}</Cell>
      <Cell tone="muted">{BOOKING_KIND_LABEL[booking.kind]}</Cell>
      <Cell align="right" tone="muted" hide="narrow">
        {booking.quantity_e8 && booking.price_micros ? (
          <>
            {formatQuantity(booking.quantity_e8)} × <Price micros={booking.price_micros} />
          </>
        ) : null}
      </Cell>
      <Cell tone="muted" hide="narrow">
        {depotName(accounts, booking.account_id)}
      </Cell>
      <Cell hide="narrow">
        {mark ? (
          <RowFlags>
            <mark.icon aria-label={mark.label} role="img" />
          </RowFlags>
        ) : null}
      </Cell>
      <AmountCell>
        <BookingAmount booking={booking} />
      </AmountCell>
    </Row>
  )
}

// An entry the ledger derives: not editable, so it opens its security in that depot.
function DerivedRow({ entry, transfer, accounts }: { entry: PortfolioDerivedEntry; transfer: boolean; accounts: PortfolioAccount[] | undefined }) {
  const openHolding = useOpenHolding()
  const name = instrumentName(entry.instrument)
  return (
    <Row {...COLUMNS} label={name} onOpen={() => openHolding(holdingPath(entry.instrument.id, entry.account_id))}>
      <Cell hide="mobile" />
      <InstrumentGlyph instrument={entry.instrument} />
      <Cell strong>{name}</Cell>
      <Cell tone="muted">{dayLabel(entry.occurred_on)}</Cell>
      <Cell tone="muted">{transfer ? t("Shares missing before this transfer") : DERIVED_LABEL[entry.reason]}</Cell>
      <Cell hide="narrow" />
      <Cell tone="muted" hide="narrow">
        {depotName(accounts, entry.account_id)}
      </Cell>
      <Cell hide="narrow" />
      <AmountCell>
        <BookingAmount booking={{ kind: entry.kind, net_cents: 0, quantity_e8: entry.quantity_e8 }} />
      </AmountCell>
    </Row>
  )
}

// Removing a holdings file is never refused; what only it explained then shows as missing shares.
async function removeSnapshot(id: number, onRemoved: () => Promise<void>): Promise<void> {
  const confirmed = await confirmDialog({
    title: t("Remove these holdings?"),
    description: t("Sales that only this file explains will then have missing shares."),
    confirmLabel: t("Remove"),
  })
  if (!confirmed) return
  try {
    await apiFetch(`/api/portfolio/snapshots/${id}`, { method: "DELETE" })
  } catch (failure) {
    showToast({ message: getApiErrorMessage(failure, t("Unable to remove the holdings.")) })
    return
  }
  await onRemoved()
}

function SnapshotRow({
  snapshot,
  accounts,
  onOpen,
  onRemove,
}: {
  snapshot: PortfolioSnapshot
  accounts: PortfolioAccount[] | undefined
  onOpen: () => void
  onRemove: () => void
}) {
  return (
    <Row
      {...COLUMNS}
      label={`${SNAPSHOT_TITLE}, ${formatShortDate(snapshot.taken_on)}`}
      onOpen={onOpen}
      contextMenu={
        <MenuItem icon={TrashIcon} danger onSelect={onRemove}>{t("Remove")}</MenuItem>
      }
    >
      <Cell hide="mobile" />
      <IconGlyph icon={FileCsvIcon} />
      <Cell strong>{SNAPSHOT_TITLE}</Cell>
      <Cell tone="muted">{dayLabel(snapshot.taken_on)}</Cell>
      <Cell tone="muted" />
      <Cell align="right" tone="muted" hide="narrow">
        {snapshot.positions.length === 1 ? t("1 security") : t("{count} securities", { count: formatCount(snapshot.positions.length) })}
      </Cell>
      <Cell tone="muted" hide="narrow">
        {depotName(accounts, snapshot.account_id)}
      </Cell>
      <Cell hide="narrow" />
      <AmountCell>{null}</AmountCell>
    </Row>
  )
}

// A holdings file's positions as the bank listed them, with Remove.
function SnapshotDialog({
  snapshot,
  accounts,
  onClose,
}: {
  snapshot: PortfolioSnapshot
  accounts: PortfolioAccount[] | undefined
  onClose: () => void
}) {
  const queryClient = useQueryClient()
  const onRemove = () =>
    void removeSnapshot(snapshot.id, async () => {
      // Closed only once the list no longer holds the file.
      await invalidatePortfolio(queryClient)
      onClose()
    })
  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (!next) onClose()
      }}
      title={SNAPSHOT_TITLE}
      footerStart={
        <Button variant="danger" onClick={onRemove}>{t("Remove")}</Button>
      }
      footer={
        <Button variant="primary" onClick={onClose}>{t("Done")}</Button>
      }
    >
      <PropertyList>
        <Property label={t("Depot")}>{depotName(accounts, snapshot.account_id)}</Property>
        <Property label={t("Holdings on")}>{formatShortDate(snapshot.taken_on)}</Property>
      </PropertyList>
      <ListHead flat {...SNAPSHOT_POSITION_COLUMNS}>
        <span />
        <span>{t("Security")}</span>
        <Cell align="right">{t("Shares")}</Cell>
        <Cell align="right">{t("Cost")}</Cell>
      </ListHead>
      <List flat scroll={false} label={t("Positions")}>
        {snapshot.positions.map((position) => (
          <Row key={position.instrument.id} {...SNAPSHOT_POSITION_COLUMNS}>
            <InstrumentGlyph instrument={position.instrument} />
            <Cell>{instrumentName(position.instrument)}</Cell>
            <Cell align="right">{formatQuantity(position.quantity_e8)}</Cell>
            <AmountCell>
              <Amount cents={position.cost_cents} />
            </AmountCell>
          </Row>
        ))}
      </List>
    </Dialog>
  )
}

// What a derived entry asks for, in words, and the booking that would explain it. The user adds
// the cost of shares bought, or the price of shares sold; the type stays switchable.
function missingBooking(
  entry: PortfolioDerivedEntry,
  transfersOut: Set<number>,
  // The split the entry's depot held into without booking it, if any.
  split: PortfolioHolding["pending_split"] | undefined
): { text: string; action: string; draft: BookingDraft } {
  const shares = formatQuantity(entry.quantity_e8)
  const draft: BookingDraft = {
    account_id: entry.account_id,
    isin: entry.instrument.isin,
    occurred_on: entry.occurred_on,
    quantity_e8: entry.quantity_e8,
  }
  const day = formatShortDate(entry.occurred_on)
  if (entry.reason === "missing_shares") {
    const moved = entry.sale_id !== null && transfersOut.has(entry.sale_id) ? t("Transferred out") : t("Sold")
    return { text: t("{moved} {shares} more shares than booked on {day}", { moved, shares, day }), action: t("Add the purchase"), draft: { ...draft, kind: "transfer_in" } }
  }
  // A forward split the depot has not booked leaves the file with more shares: booking it explains them.
  if (entry.reason === "not_in_history" && split && split.on <= entry.occurred_on && split.account_ids.includes(entry.account_id)) {
    const [numerator, denominator] = split.ratio.split(":").map(Number)
    return {
      text: t("The bank file of {day} shows {shares} more shares than booked, as the {ratio} split on {shortdate} is not booked", { day, shares, ratio: split.ratio, shortdate: formatShortDate(split.on) }),
      action: t("Book the split"),
      draft: { account_id: entry.account_id, isin: entry.instrument.isin, kind: "split", occurred_on: split.on, split_numerator: numerator, split_denominator: denominator },
    }
  }
  if (entry.kind === "transfer_in") {
    return { text: t("The bank file of {day} shows {shares} more shares than booked", { day, shares }), action: t("Add the purchase"), draft: { ...draft, kind: "transfer_in" } }
  }
  return { text: t("The bank file of {day} shows {shares} fewer shares than booked", { day, shares }), action: t("Add the sale"), draft: { ...draft, kind: "sell" } }
}

// Above the ledger: each entry that a missing booking would explain, with the booking to add.
function MissingBookings({
  depotId,
  entries,
  transfersOut,
  expanded,
  onExpand,
  onAdd,
}: {
  // The depot the list shows, or null for all of them.
  depotId: number | null
  entries: PortfolioDerivedEntry[]
  // The bookings that move shares out without a sale.
  transfersOut: Set<number>
  expanded: boolean
  onExpand: () => void
  onAdd: (draft: BookingDraft) => void
}) {
  const isDesktop = useIsDesktop()
  const shown = expanded ? entries : entries.slice(0, isDesktop ? MISSING_SHOWN : MISSING_SHOWN_MOBILE)
  // Pending splits, which explain a file's extra shares; until they load the purchase is offered.
  const holdings = useHoldings(depotId)
  if (!entries.length) return null
  return (
    <Sheet
      title={t("Missing bookings")}
      meta={entries.length}
      actions={
        shown.length < entries.length ? (
          <Button variant="ghost" size="small" onClick={onExpand}>{t("All {length}", { length: entries.length })}</Button>
        ) : null
      }
      body="flush"
    >
      {shown.map((entry) => {
        const split = holdings.data?.holdings.find((holding) => holding.instrument.id === entry.instrument.id)?.pending_split
        const missing = missingBooking(entry, transfersOut, split)
        return (
          <SettingRow
            key={entry.id}
            label={
              <Status icon={WarningIcon} wrap>
                <strong>{instrumentName(entry.instrument)}</strong>: {missing.text}
              </Status>
            }
          >
            <Button variant="quiet" onClick={() => onAdd(missing.draft)}>
              {missing.action}
            </Button>
          </SettingRow>
        )
      })}
    </Sheet>
  )
}

// A month's band with its net and its rows: bookings, derived entries and holdings files.
function MonthRows({
  month,
  rows,
  accounts,
  counted,
  onEdit,
  onSnapshot,
  onRemoved,
}: {
  month: string
  rows: Item[]
  accounts: PortfolioAccount[]
  // The bookings the month's net counts.
  counted: (item: Item) => item is Extract<Item, { type: "booking" }>
  onEdit: (booking: PortfolioTransaction) => void
  onSnapshot: (snapshot: PortfolioSnapshot) => void
  onRemoved: () => Promise<void>
}) {
  const cash = rows.filter(counted)
  return (
    <>
      <DayBand
        ledger
        label={monthLabel(month)}
        end={
          // Transfers and splits move no cash; a month of only those has no net.
          cash.some((row) => row.booking.net_cents !== 0) ? (
            <Amount cents={cash.reduce((total, row) => total + row.booking.net_cents, 0)} kind="signed" />
          ) : null
        }
      />
      {rows.map((item) =>
        item.type === "booking" ? (
          <ActivityRow key={item.key} booking={item.booking} accounts={accounts} onOpen={() => onEdit(item.booking)} />
        ) : item.type === "derived" ? (
          <DerivedRow key={item.key} entry={item.entry} transfer={item.transfer} accounts={accounts} />
        ) : (
          <SnapshotRow
            key={item.key}
            snapshot={item.snapshot}
            accounts={accounts}
            onOpen={() => onSnapshot(item.snapshot)}
            onRemove={() => void removeSnapshot(item.snapshot.id, onRemoved)}
          />
        )
      )}
    </>
  )
}

// Paging or the count below the list, else why it is empty.
function ActivityFooter({
  rows,
  bookings,
  range,
  anything,
  onPage,
  onClear,
  onImport,
  onAdd,
}: {
  rows: number
  bookings: number
  range: { first: number; last: number; page: number; pages: number } | null
  anything: boolean
  onPage: (page: number) => void
  onClear: () => void
  onImport: () => void
  onAdd: () => void
}) {
  if (rows) {
    return (
      <ListFooter>
        {range ? (
          <>
            {range.first}–{range.last} {t("of")} {formatCount(rows)}
            <IconButton icon={CaretLeftIcon} label={t("Previous page")} disabled={range.page <= 1} onClick={() => onPage(range.page - 1)} />
            <IconButton icon={CaretRightIcon} label={t("Next page")} disabled={range.page >= range.pages} onClick={() => onPage(range.page + 1)} />
          </>
        ) : (
          countText(rows, bookings)
        )}
      </ListFooter>
    )
  }
  return anything ? (
    <EmptyState
      action={
        <Button variant="quiet" onClick={onClear}>{t("Clear filters")}</Button>
      }
    >{t("No matching bookings")}</EmptyState>
  ) : (
    <EmptyState
      action={
        <>
          <Button variant="quiet" icon={UploadSimpleIcon} onClick={onImport}>{t("Import statements")}</Button>
          <Button variant="quiet" icon={PlusIcon} onClick={onAdd}>{t("Add booking")}</Button>
        </>
      }
    >{t("No bookings yet")}</EmptyState>
  )
}

// Period (all time or a year with bookings), type, depot and security; each set pill clears with ✕.
function FilterPills({
  filters,
  days,
  instruments,
  accounts,
  update,
}: {
  filters: Filters
  // The days of the bookings and holdings files, newest first.
  days: string[]
  instruments: PortfolioInstrument[]
  accounts: PortfolioAccount[] | undefined
  update: (changes: Record<string, string | null>) => void
}) {
  const years = [...new Set(days.map((day) => day.slice(0, 4)))].sort().reverse()
  const security = instruments.find((instrument) => instrument.id === filters.security)
  return (
    <>
      <Menu
        label={t("Period")}
        align="start"
        trigger={
          <Pill
            icon={CalendarBlankIcon}
            set={Boolean(filters.year)}
            onClear={filters.year ? () => update({ year: null }) : undefined}
            clearLabel={t("Show all time")}
          >
            {filters.year ?? t("All time")}
          </Pill>
        }
      >
        <MenuItem checked={filters.year === null} onSelect={() => update({ year: null })}>{t("All time")}</MenuItem>
        {years.map((year) => (
          <MenuItem key={year} checked={filters.year === year} onSelect={() => update({ year })}>
            {year}
          </MenuItem>
        ))}
      </Menu>
      <Menu
        label={t("Type")}
        align="start"
        trigger={
          <Pill
            icon={ArrowsLeftRightIcon}
            set={Boolean(filters.kind)}
            onClear={filters.kind ? () => update({ kind: null }) : undefined}
            clearLabel={t("Clear type filter")}
          >
            {filters.kind ? BOOKING_KIND_LABEL[filters.kind] : t("Type")}
          </Pill>
        }
      >
        <MenuItem checked={filters.kind === null} onSelect={() => update({ kind: null })}>{t("All types")}</MenuItem>
        {KINDS.map((kind) => (
          <MenuItem key={kind} checked={filters.kind === kind} onSelect={() => update({ kind })}>
            {BOOKING_KIND_LABEL[kind]}
          </MenuItem>
        ))}
      </Menu>
      <Menu
        label={t("Depot")}
        align="start"
        trigger={
          <Pill
            icon={BankIcon}
            set={Boolean(filters.depot)}
            onClear={filters.depot ? () => update({ depot: null }) : undefined}
            clearLabel={t("Clear depot filter")}
          >
            {filters.depot ? depotName(accounts, filters.depot) : t("Depot")}
          </Pill>
        }
      >
        <MenuItem checked={filters.depot === null} onSelect={() => update({ depot: null })}>{t("All depots")}</MenuItem>
        {(accounts ?? []).map((depot) => (
          <MenuItem key={depot.id} checked={filters.depot === depot.id} onSelect={() => update({ depot: String(depot.id) })}>
            {depotName(accounts, depot.id)}
          </MenuItem>
        ))}
      </Menu>
      <Combobox
        label={t("Security")}
        options={instruments.map((instrument) => ({
          value: instrument.id,
          label: instrumentName(instrument),
          leading: <InstrumentGlyph instrument={instrument} />,
        }))}
        selected={filters.security ? [filters.security] : []}
        onSelect={(id) => update({ security: id === filters.security ? null : String(id) })}
        trigger={
          <Pill
            icon={security ? undefined : StackIcon}
            leading={security ? <InstrumentGlyph instrument={security} /> : undefined}
            set={Boolean(security)}
            onClear={security ? () => update({ security: null }) : undefined}
            clearLabel={t("Clear security filter")}
          >
            {security ? instrumentName(security) : t("Security")}
          </Pill>
        }
      />
    </>
  )
}

function PortfolioActivityPage() {
  const isDesktop = useIsDesktop()
  // Prices hide with amounts; rows read privacy as they render.
  usePrivacy()
  const bookings = useBookings()
  const depots = useDepots()
  const [searchParams, setSearchParams] = useSearchParams()
  const filters = readFilters(searchParams)
  const queryClient = useQueryClient()
  // Every depot's holdings files and derived entries, paper ones included, as their bookings are listed.
  const corrections = useCorrections((depots.data ?? []).map((depot) => depot.id))
  // A booking to edit, or a new one, prefilled from a draft.
  const [editing, setEditing] = useState<{ booking?: PortfolioTransaction; draft?: BookingDraft } | null>(null)
  const [openSnapshot, setOpenSnapshot] = useState<PortfolioSnapshot | null>(null)
  const [allMissing, setAllMissing] = useState(false)
  const openImport = useOpenImport()
  const [searchOpen, setSearchOpen] = useState(false)
  const searchInputRef = useRef<HTMLInputElement | null>(null)
  const searchButtonRef = useRef<HTMLButtonElement | null>(null)

  useEffect(() => {
    if (searchOpen) searchInputRef.current?.focus()
  }, [searchOpen])
  // / opens the search from anywhere on the page outside a field, dialog, or menu.
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "/" || event.metaKey || event.ctrlKey || event.altKey) return
      const target = event.target as HTMLElement | null
      if (target?.closest("input, textarea, select, [contenteditable='true'], [role='dialog'], [role='menu']")) return
      event.preventDefault()
      setSearchOpen(true)
      searchInputRef.current?.focus()
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [])

  const update = (changes: Record<string, string | null>, replace = false) =>
    setSearchParams(buildSearchParams(searchParams, { ...changes, page: null }), { replace })
  const filterCount = [filters.year, filters.kind, filters.depot, filters.security].filter(Boolean).length
  const clearFilters = () => update({ year: null, kind: null, depot: null, security: null, q: null })

  const addButton = isDesktop ? (
    <Button variant="primary" icon={PlusIcon} onClick={() => setEditing({})}>{t("Add booking")}</Button>
  ) : (
    <Button variant="primary" icon={PlusIcon} aria-label={t("Add booking")} onClick={() => setEditing({})}>{t("Add")}</Button>
  )
  const importButton = isDesktop ? (
    <Button variant="quiet" icon={UploadSimpleIcon} onClick={() => openImport()}>{t("Import")}</Button>
  ) : (
    <IconButton icon={UploadSimpleIcon} label={t("Import")} onClick={() => openImport()} />
  )
  const searchVisible = searchOpen || Boolean(filters.query)
  const actions = (
    <>
      <IconButton
        icon={MagnifyingGlassIcon}
        ref={searchButtonRef}
        label={t("Search")}
        aria-expanded={searchVisible}
        onClick={() => {
          setSearchOpen(true)
          searchInputRef.current?.focus()
        }}
      />
      {importButton}
      {addButton}
    </>
  )
  // While the list shows one active depot, new bookings and imports go there.
  const dialogs = (
    <>
      {editing ? (
        <BookingDialog
          booking={editing.booking}
          draft={editing.draft}
          preferredDepot={filters.depot}
          onClose={() => setEditing(null)}
        />
      ) : null}
      {openSnapshot ? (
        <SnapshotDialog snapshot={openSnapshot} accounts={depots.data} onClose={() => setOpenSnapshot(null)} />
      ) : null}
    </>
  )

  const all = bookings.data ?? []

  const searchField = searchVisible ? (
    <TextField
      ref={searchInputRef}
      type="search"
      icon={MagnifyingGlassIcon}
      aria-label={t("Search bookings")}
      placeholder={t("Search")}
      value={filters.query}
      onChange={(event) => update({ q: event.target.value || null }, true)}
      onClear={() => update({ q: null }, true)}
      onBlur={() => setSearchOpen(false)}
      onKeyDown={(event) => {
        if (event.key !== "Escape") return
        event.preventDefault()
        if (filters.query) {
          setSearchOpen(true)
          update({ q: null }, true)
        } else {
          setSearchOpen(false)
          searchButtonRef.current?.focus()
        }
      }}
    />
  ) : null

  const viewRow = (
    <ViewRow>
      {searchField}
      <FilterPills filters={filters} {...filterChoices(all, corrections.snapshots)} accounts={depots.data} update={update} />
      {isDesktop && (filterCount || filters.query) ? (
        <Button variant="ghost" onClick={clearFilters}>{t("Clear")}</Button>
      ) : null}
    </ViewRow>
  )

  // A month's net needs to know which depots are paper ones. The dialogs stay beside the panel in
  // every state, so one opened while the list loads keeps what was entered.
  if (bookings.isLoading || depots.isLoading || corrections.isLoading) {
    return (
      <>
        <Panel title={t("Activity")} actions={actions} viewRow={viewRow}>
          <LoadingBody label={t("Loading bookings…")} />
        </Panel>
        {dialogs}
      </>
    )
  }
  if (bookings.error || !bookings.data || !depots.data || corrections.isError) {
    return (
      <>
        <Panel title={t("Activity")} actions={actions} viewRow={viewRow}>
          <ErrorBody message={t("Unable to load bookings.")} />
        </Panel>
        {dialogs}
      </>
    )
  }

  const { shownBookings, shown, missing, transfersOut } = filtered(all, corrections, filters, depots.data)
  // A month's net counts real depots only, unless the list shows one depot.
  const paperIds = new Set(depots.data.filter((depot) => depot.kind === "paper").map((depot) => depot.id))
  const counted = (item: Item): item is Extract<Item, { type: "booking" }> =>
    item.type === "booking" && (filters.depot !== null || !paperIds.has(item.booking.account_id))
  const pages = monthPages(shown)
  const pageNumber = pageParam(searchParams, pages.length)
  // Missing bookings open the first page, and scroll with the ledger so neither squeezes the other.
  const warnings = pageNumber === 1 && missing.length > 0
  const months = pages[pageNumber - 1] ?? []
  const first = pages.slice(0, pageNumber - 1).reduce((total, page) => total + page.reduce((sum, group) => sum + group.rows.length, 0), 0) + 1
  const last = first - 1 + months.reduce((sum, group) => sum + group.rows.length, 0)
  const changePage = (next: number) => setSearchParams(buildSearchParams(searchParams, { page: String(next) }))

  const footer = (
    <ActivityFooter
      rows={shown.length}
      bookings={shownBookings.length}
      range={pages.length > 1 ? { first, last, page: pageNumber, pages: pages.length } : null}
      // Filters hide what there is; else there is nothing yet.
      anything={all.length > 0 || corrections.snapshots.length > 0}
      onPage={changePage}
      onClear={clearFilters}
      onImport={() => openImport()}
      onAdd={() => setEditing({})}
    />
  )

  return (
    <>
      <Panel title={t("Activity")} layout="fill" actions={actions} viewRow={viewRow}>
        <PeekLayout
          peek={null}
          scroll={warnings}
          main={
            <>
              {warnings ? (
                <MissingBookings
                  depotId={filters.depot}
                  entries={missing}
                  transfersOut={transfersOut}
                  expanded={allMissing}
                  onExpand={() => setAllMissing(true)}
                  onAdd={(draft) => setEditing({ draft })}
                />
              ) : null}
              <List label={t("Bookings")} restoreScroll scroll={!warnings} footer={footer}>
                {months.map((group) => (
                  <MonthRows
                    key={group.month}
                    month={group.month}
                    rows={group.rows}
                    accounts={depots.data}
                    counted={counted}
                    onEdit={(booking) => setEditing({ booking })}
                    onSnapshot={setOpenSnapshot}
                    onRemoved={() => invalidatePortfolio(queryClient)}
                  />
                ))}
              </List>
            </>
          }
        />
      </Panel>
      {dialogs}
    </>
  )
}

export default PortfolioActivityPage
