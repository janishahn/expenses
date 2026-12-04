import { Fragment, useEffect, useRef, useState } from "react"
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
import { UploadSimpleIcon } from "@phosphor-icons/react/UploadSimple"
import { useSearchParams } from "react-router-dom"
import type { PortfolioAccount, PortfolioTransaction, PortfolioTransactionKind } from "../app/api-types"
import { formatCount, formatPricePrivate, formatQuantity } from "../app/format"
import { usePrivacy } from "../app/privacy"
import {
  BOOKING_KIND_LABEL,
  bookedInstruments,
  bookingTitle,
  depotName,
  instrumentName,
  useBookings,
  useDepots,
} from "../app/portfolio"
import { Amount } from "../components/ui/Amount"
import { Button, IconButton } from "../components/ui/Button"
import { IconGlyph, InstrumentGlyph } from "../components/ui/CategoryGlyph"
import { Combobox } from "../components/ui/Combobox"
import { DayBand } from "../components/ui/DayBand"
import { EmptyState } from "../components/ui/EmptyState"
import { useIsDesktop } from "../components/ui/layout-state"
import { AmountCell, Cell, List, ListFooter, Row, RowFlags, type Columns } from "../components/ui/LedgerRow"
import { Menu, MenuItem } from "../components/ui/Menu"
import { ErrorBody, LoadingBody, Panel, ViewRow } from "../components/ui/Panel"
import { PeekLayout } from "../components/ui/Peek"
import { Pill } from "../components/ui/Pill"
import { TextField } from "../components/ui/TextField"
import { buildSearchParams } from "../lib/searchParams"
import { BookingAmount, BookingDialog, BookingMenuItems } from "./BookingDialog"
import { PortfolioImportDialog } from "./PortfolioImportDialog"

// Pages end on a whole month, so a month's band always sums the rows below it.
const PAGE_SIZE = 100

// The empty first column keeps titles in line with the ledger's bands, which indent past a checkbox.
const COLUMNS: Columns = {
  columns: "14px 18px minmax(160px, 1fr) 52px 140px minmax(0, 200px) 120px 20px 140px",
  narrowColumns: "14px 18px minmax(0, 1fr) 52px 140px 140px",
  // On phones the security keeps room for its name and the day and amount stay whole; the type
  // gives way first.
  mobileColumns: "18px minmax(80px, 1fr) max-content minmax(0, max-content) max-content",
}

// en-US, because en-GB writes September as "Sept".
const SHORT_MONTH = new Intl.DateTimeFormat("en-US", { month: "short", timeZone: "UTC" })
const LONG_MONTH = new Intl.DateTimeFormat("en-US", { month: "long", timeZone: "UTC" })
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
  csv: { icon: FileCsvIcon, label: "Imported from a CSV file" },
  consorsbank_pdf: { icon: FilePdfIcon, label: "Imported from a PDF" },
  ing_pdf: { icon: FilePdfIcon, label: "Imported from a PDF" },
}

const plural = (count: number, word: string) => `${formatCount(count)} ${word}${count === 1 ? "" : "s"}`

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

// Bookings by month, newest first, cut into pages of whole months.
function monthPages(bookings: PortfolioTransaction[]): Array<Array<{ month: string; rows: PortfolioTransaction[] }>> {
  const pages: Array<Array<{ month: string; rows: PortfolioTransaction[] }>> = []
  let count = PAGE_SIZE
  for (const booking of bookings) {
    let page = pages[pages.length - 1]
    const group = page?.[page.length - 1]
    const month = booking.occurred_on.slice(0, 7)
    if (group?.month === month) {
      group.rows.push(booking)
    } else {
      if (count >= PAGE_SIZE) {
        page = []
        pages.push(page)
        count = 0
      }
      page.push({ month, rows: [booking] })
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
        {booking.quantity_e8 && booking.price_micros
          ? `${formatQuantity(booking.quantity_e8)} × ${formatPricePrivate(booking.price_micros)}`
          : null}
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

// Period (all time or a year with bookings), type, depot and security; each set pill clears with ✕.
function FilterPills({
  filters,
  bookings,
  accounts,
  update,
}: {
  filters: Filters
  bookings: PortfolioTransaction[]
  accounts: PortfolioAccount[] | undefined
  update: (changes: Record<string, string | null>) => void
}) {
  const years = [...new Set(bookings.map((booking) => booking.occurred_on.slice(0, 4)))]
  const instruments = bookedInstruments(bookings)
  const security = instruments.find((instrument) => instrument.id === filters.security)
  return (
    <>
      <Menu
        label="Period"
        align="start"
        trigger={
          <Pill
            icon={CalendarBlankIcon}
            set={Boolean(filters.year)}
            onClear={filters.year ? () => update({ year: null }) : undefined}
            clearLabel="Show all time"
          >
            {filters.year ?? "All time"}
          </Pill>
        }
      >
        <MenuItem checked={filters.year === null} onSelect={() => update({ year: null })}>
          All time
        </MenuItem>
        {years.map((year) => (
          <MenuItem key={year} checked={filters.year === year} onSelect={() => update({ year })}>
            {year}
          </MenuItem>
        ))}
      </Menu>
      <Menu
        label="Type"
        align="start"
        trigger={
          <Pill
            icon={ArrowsLeftRightIcon}
            set={Boolean(filters.kind)}
            onClear={filters.kind ? () => update({ kind: null }) : undefined}
            clearLabel="Clear type filter"
          >
            {filters.kind ? BOOKING_KIND_LABEL[filters.kind] : "Type"}
          </Pill>
        }
      >
        <MenuItem checked={filters.kind === null} onSelect={() => update({ kind: null })}>
          All types
        </MenuItem>
        {KINDS.map((kind) => (
          <MenuItem key={kind} checked={filters.kind === kind} onSelect={() => update({ kind })}>
            {BOOKING_KIND_LABEL[kind]}
          </MenuItem>
        ))}
      </Menu>
      <Menu
        label="Depot"
        align="start"
        trigger={
          <Pill
            icon={BankIcon}
            set={Boolean(filters.depot)}
            onClear={filters.depot ? () => update({ depot: null }) : undefined}
            clearLabel="Clear depot filter"
          >
            {filters.depot ? depotName(accounts, filters.depot) : "Depot"}
          </Pill>
        }
      >
        <MenuItem checked={filters.depot === null} onSelect={() => update({ depot: null })}>
          All depots
        </MenuItem>
        {(accounts ?? []).map((depot) => (
          <MenuItem key={depot.id} checked={filters.depot === depot.id} onSelect={() => update({ depot: String(depot.id) })}>
            {depotName(accounts, depot.id)}
          </MenuItem>
        ))}
      </Menu>
      <Combobox
        label="Security"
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
            clearLabel="Clear security filter"
          >
            {security ? instrumentName(security) : "Security"}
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
  const [editing, setEditing] = useState<PortfolioTransaction | "new" | null>(null)
  const [importing, setImporting] = useState(false)
  const [searchOpen, setSearchOpen] = useState(false)
  const searchInputRef = useRef<HTMLInputElement | null>(null)
  const searchButtonRef = useRef<HTMLButtonElement | null>(null)
  const filters = readFilters(searchParams)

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
    <Button variant="primary" icon={PlusIcon} onClick={() => setEditing("new")}>
      Add booking
    </Button>
  ) : (
    <Button variant="primary" icon={PlusIcon} aria-label="Add booking" onClick={() => setEditing("new")}>
      Add
    </Button>
  )
  const importButton = isDesktop ? (
    <Button variant="quiet" icon={UploadSimpleIcon} onClick={() => setImporting(true)}>
      Import
    </Button>
  ) : (
    <IconButton icon={UploadSimpleIcon} label="Import" onClick={() => setImporting(true)} />
  )
  const searchVisible = searchOpen || Boolean(filters.query)
  const actions = (
    <>
      <IconButton
        icon={MagnifyingGlassIcon}
        ref={searchButtonRef}
        label="Search"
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
        <BookingDialog booking={editing === "new" ? undefined : editing} preferredDepot={filters.depot} onClose={() => setEditing(null)} />
      ) : null}
      {importing ? <PortfolioImportDialog preferredDepot={filters.depot} onClose={() => setImporting(false)} /> : null}
    </>
  )

  const all = bookings.data ?? []

  const searchField = searchVisible ? (
    <TextField
      ref={searchInputRef}
      type="search"
      icon={MagnifyingGlassIcon}
      aria-label="Search bookings"
      placeholder="Search"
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
      <FilterPills filters={filters} bookings={all} accounts={depots.data} update={update} />
      {isDesktop && (filterCount || filters.query) ? (
        <Button variant="ghost" onClick={clearFilters}>
          Clear
        </Button>
      ) : null}
    </ViewRow>
  )

  // A month's net needs to know which depots are paper ones.
  if (bookings.isLoading || depots.isLoading) {
    return (
      <Panel title="Activity" actions={actions} viewRow={viewRow}>
        <LoadingBody label="Loading bookings…" />
        {dialogs}
      </Panel>
    )
  }
  if (bookings.error || !bookings.data || !depots.data) {
    return (
      <Panel title="Activity" actions={actions} viewRow={viewRow}>
        <ErrorBody message="Unable to load bookings." />
        {dialogs}
      </Panel>
    )
  }

  const shown = all.filter((booking) => matches(booking, filters, depots.data))
  // A month's net counts real depots only, unless the list shows one depot.
  const paperIds = new Set((depots.data ?? []).filter((depot) => depot.kind === "paper").map((depot) => depot.id))
  const counted = (booking: PortfolioTransaction) => filters.depot !== null || !paperIds.has(booking.account_id)
  const pages = monthPages(shown)
  const pageNumber = Math.min(Math.max(Number(searchParams.get("page")) || 1, 1), Math.max(pages.length, 1))
  const months = pages[pageNumber - 1] ?? []
  const first = pages.slice(0, pageNumber - 1).reduce((total, page) => total + page.reduce((sum, group) => sum + group.rows.length, 0), 0) + 1
  const last = first - 1 + months.reduce((sum, group) => sum + group.rows.length, 0)
  const changePage = (next: number) => setSearchParams(buildSearchParams(searchParams, { page: String(next) }))

  const footer = shown.length ? (
    <ListFooter>
      {pages.length > 1 ? (
        <>
          {first}–{last} of {formatCount(shown.length)}
          <IconButton icon={CaretLeftIcon} label="Previous page" disabled={pageNumber <= 1} onClick={() => changePage(pageNumber - 1)} />
          <IconButton
            icon={CaretRightIcon}
            label="Next page"
            disabled={pageNumber >= pages.length}
            onClick={() => changePage(pageNumber + 1)}
          />
        </>
      ) : (
        plural(shown.length, "booking")
      )}
    </ListFooter>
  ) : all.length ? (
    <EmptyState
      action={
        <Button variant="quiet" onClick={clearFilters}>
          Clear filters
        </Button>
      }
    >
      No matching bookings
    </EmptyState>
  ) : (
    <EmptyState
      action={
        <>
          <Button variant="quiet" icon={UploadSimpleIcon} onClick={() => setImporting(true)}>
            Import statements
          </Button>
          <Button variant="quiet" icon={PlusIcon} onClick={() => setEditing("new")}>
            Add booking
          </Button>
        </>
      }
    >
      No bookings yet
    </EmptyState>
  )

  return (
    <Panel title="Activity" layout="fill" actions={actions} viewRow={viewRow}>
      <PeekLayout
        peek={null}
        main={
          <List label="Bookings" restoreScroll footer={footer}>
            {months.map((group) => (
              <Fragment key={group.month}>
                <DayBand
                  ledger
                  label={monthLabel(group.month)}
                  end={
                    // Transfers and splits move no cash; a month of only those has no net.
                    group.rows.some((row) => counted(row) && row.net_cents !== 0) ? (
                      <Amount cents={group.rows.filter(counted).reduce((total, row) => total + row.net_cents, 0)} kind="signed" />
                    ) : null
                  }
                />
                {group.rows.map((booking) => (
                  <ActivityRow key={booking.id} booking={booking} accounts={depots.data} onOpen={() => setEditing(booking)} />
                ))}
              </Fragment>
            ))}
          </List>
        }
      />
      {dialogs}
    </Panel>
  )
}

export default PortfolioActivityPage
