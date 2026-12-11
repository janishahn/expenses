import { t } from "../../i18n/messages"
import { useEffect, useLayoutEffect, useRef, type CSSProperties, type FocusEvent, type KeyboardEvent, type ReactNode } from "react"
import { ArrowsLeftRightIcon } from "@phosphor-icons/react/ArrowsLeftRight"
import { MapPinIcon } from "@phosphor-icons/react/MapPin"
import { PaperclipIcon } from "@phosphor-icons/react/Paperclip"
import clsx from "clsx"
import { useLocation } from "react-router-dom"
import { reimbursementOf, type AmountRow, type Reimbursement } from "../../app/transactions"
import { Amount } from "./Amount"
import { Checkbox } from "./Checkbox"
import { TagChips } from "./TagChip"
import { ContextMenu } from "./Menu"
import { columnAttrs, columnStyle, rowProps, type Columns, type RowProps } from "./row-layout"
import { clearRowFocusRestorer, CLICKABLE_ROW, focusRow, ROW, rovingTarget, setRowFocusRestorer, type LastRow } from "./row-focus"
import { useLatest } from "./hooks"
import s from "./kit.module.css"

export type { Columns }

// Scroll offsets of lists that restore their position, by history entry, so Back returns to the same place.
const savedScrolls = new Map<string, number>()

// A complete, flat list in one sheet. `scroll` lists fill the remaining height and scroll;
// in-flow lists grow with their rows.
export function List({
  children,
  head,
  footer,
  scroll = true,
  flat = false,
  hasSelection = false,
  label,
  restoreScroll = false,
  revealSelected = false,
  onShown,
  minWidth,
}: {
  children: ReactNode
  // A `ListHead` inside the list, so it takes the rows' columns at every width and stops sticking
  // where the rows end, and outside the list role, which holds only rows and bands.
  head?: ReactNode
  // Paging or an empty state below the rows; it stays outside the list role, which holds only rows and bands.
  footer?: ReactNode
  scroll?: boolean
  // Rows inside a card or peek: no surface of their own, since sheets never nest.
  flat?: boolean
  // While any row is selected, every row shows its checkbox.
  hasSelection?: boolean
  label?: string
  // The page has one such list; leaving and coming Back restores its scroll offset.
  restoreScroll?: boolean
  // On mount, the selected row scrolls into view, then `onShown` runs, so the page can ask only once.
  revealSelected?: boolean
  onShown?: () => void
  // Wider than the narrow layout, rows narrower than this scroll sideways instead of squeezing their columns.
  minWidth?: number
}) {
  const scrollRef = useRef<HTMLDivElement>(null)
  const location = useLocation()
  const historyKey = useRef(location.key)
  useLayoutEffect(() => {
    historyKey.current = location.key
  })
  useLayoutEffect(() => {
    const list = scrollRef.current
    if (!restoreScroll || !list) return
    let offset = savedScrolls.get(historyKey.current) ?? 0
    list.scrollTop = offset
    const track = () => {
      offset = list.scrollTop
    }
    list.addEventListener("scroll", track, { passive: true })
    return () => {
      list.removeEventListener("scroll", track)
      savedScrolls.set(historyKey.current, offset)
    }
  }, [restoreScroll])
  const listRef = useRef<HTMLDivElement>(null)
  const reveal = useRef(revealSelected)
  const shown = useLatest(onShown)
  useEffect(() => {
    if (reveal.current) listRef.current?.querySelector("[role='listitem'][data-selected]")?.scrollIntoView({ block: "nearest" })
    shown.current?.()
  }, [shown])
  const lastRow = useRef<LastRow | null>(null)
  const lastFocused = useRef<Element | null>(null)
  const restore = useRef(() => {
    if (listRef.current && lastRow.current) focusRow(listRef.current, lastRow.current)
  })
  useEffect(() => {
    const track = (event: globalThis.FocusEvent) => {
      lastFocused.current = event.target as Element
    }
    const own = restore.current
    document.addEventListener("focusin", track)
    return () => {
      document.removeEventListener("focusin", track)
      clearRowFocusRestorer(own)
    }
  }, [])
  // A render that removed the focused element (a deleted row, a closed peek or bulk bar) returns
  // focus to the list. Focus left on the page by a click stays there.
  useLayoutEffect(() => {
    if (document.activeElement === document.body && lastFocused.current?.isConnected === false) restore.current()
  })
  // Tab stops once on the list's opening rows: the last row used, else the first. Arrows move between rows.
  useLayoutEffect(() => {
    const list = listRef.current
    if (!list) return
    const rows = [...list.querySelectorAll<HTMLElement>(CLICKABLE_ROW)]
    const last = lastRow.current?.row
    const active = last && rows.includes(last) ? last : rows[0]
    for (const row of rows) row.tabIndex = row === active ? 0 : -1
  })
  const onFocus = (event: FocusEvent<HTMLDivElement>) => {
    const row = (event.target as HTMLElement).closest<HTMLElement>(ROW)
    if (!row) return
    lastRow.current = { row, index: [...event.currentTarget.querySelectorAll(ROW)].indexOf(row) }
    setRowFocusRestorer(restore.current)
    if (row.matches(CLICKABLE_ROW)) {
      for (const other of event.currentTarget.querySelectorAll<HTMLElement>(CLICKABLE_ROW)) other.tabIndex = other === row ? 0 : -1
    }
  }
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const row = event.target as HTMLElement
    if (!row.matches(CLICKABLE_ROW)) return
    const next = rovingTarget([...event.currentTarget.querySelectorAll<HTMLElement>(CLICKABLE_ROW)], row, event.key)
    if (!next) return
    event.preventDefault()
    next.focus()
  }
  return (
    <div
      ref={scrollRef}
      className={clsx(s.list, (!scroll || flat) && s.listStatic, flat && s.listFlat, hasSelection && s.hasSel, minWidth && s.listWide)}
      style={minWidth ? ({ "--list-min": `${minWidth}px` } as CSSProperties) : undefined}
      // A sideways scroller takes focus so the keyboard reaches its hidden columns; Safari skips it otherwise.
      {...(minWidth ? { role: "region", "aria-label": label, tabIndex: 0 } : {})}
    >
      {head}
      {/* oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- The list hands focus to its first row and moves it between rows. */}
      <div ref={listRef} role="list" aria-label={label} onFocus={onFocus} onKeyDown={onKeyDown}>
        {children}
      </div>
      {footer}
    </div>
  )
}

// Column labels, only where values would be ambiguous without them. `flat` aligns them with the
// rows of a flat list (`List flat`), whether the head sits just above that list or inside it.
// A head holding a `HeadToggle` stays visible to assistive technology, so its button can be reached.
export function ListHead({
  children,
  flat = false,
  controls = false,
  ...columns
}: Columns & { children: ReactNode; flat?: boolean; controls?: boolean }) {
  return (
    <div
      className={clsx(s.lhead, flat && s.lheadFlat)}
      style={columnStyle(columns)}
      {...columnAttrs(columns)}
      aria-hidden={controls ? undefined : "true"}
    >
      {children}
    </div>
  )
}

// A column head that switches its column between two ways of showing the same figure, such as a
// gain in percent or in euros. The label names the current way; the swap glyph marks it as a switch.
export function HeadToggle({
  children,
  label,
  onToggle,
  hide,
}: {
  children: ReactNode
  // The accessible name: what the column shows and what pressing switches to.
  label: string
  onToggle: () => void
  hide?: "mobile"
}) {
  return (
    <span className={clsx(s.cell, s.cellR, s.headToggleCell, hide === "mobile" && s.hideMobile)}>
      <button type="button" className={s.headToggle} onClick={onToggle} aria-label={label}>
        {children}
        <ArrowsLeftRightIcon aria-hidden="true" />
      </button>
    </span>
  )
}

// `controls` rows hold form controls in their cells, such as per-feature selects; on mobile they may wrap to two lines.
export function Row({
  children,
  dim = false,
  controls = false,
  contextMenu,
  ...props
}: RowProps & {
  controls?: boolean
  // Desktop right-click menu items.
  contextMenu?: ReactNode
}) {
  const row = (
    <div className={clsx(s.row, dim && s.rowDim, controls && s.rowControls)} style={columnStyle(props)} {...rowProps(props)}>
      {children}
    </div>
  )
  return contextMenu ? <ContextMenu items={contextMenu}>{row}</ContextMenu> : row
}

// The last control of a `controls` row; on mobile it moves up beside the row's first cell,
// such as a feature's on switch beside the feature name that labels it.
export function RowEndControl({ children }: { children: ReactNode }) {
  return <span className={s.rowEndControl}>{children}</span>
}

// Two controls side by side in one cell of a `controls` row.
export function CellControls({ children }: { children: ReactNode }) {
  return <span className={s.cellControls}>{children}</span>
}

export function Cell({
  children,
  align = "left",
  hide,
  strong = false,
  tone,
  wrap = false,
  detail,
  detailOn,
}: {
  children?: ReactNode
  align?: "left" | "right"
  // Drop the cell when the list is narrow (peek open), tight (peek open on a laptop screen), or on
  // mobile; narrow and tight also drop it on mobile. Drop it from those columns too.
  hide?: "narrow" | "tight" | "mobile"
  strong?: boolean
  tone?: "muted" | "faint"
  wrap?: boolean
  // One more fact on a muted line under the cell's text. `detailOn="mobile"` shows it only on
  // mobile, for a fact that has its own column on desktop, such as a row's date; `"tight"` also
  // shows it in the tight list, where that column is hidden too.
  detail?: ReactNode
  detailOn?: "mobile" | "tight"
}) {
  return (
    <span
      className={clsx(
        s.cell,
        align === "right" && s.cellR,
        hide === "narrow" && s.hideNarrow,
        hide === "tight" && s.hideTight,
        hide !== undefined && s.hideMobile,
        strong && s.strong,
        tone === "muted" && s.muted,
        tone === "faint" && s.faint,
        wrap && s.cellWrap,
        detail != null && (detailOn === "mobile" ? s.cellTwoLineMobile : detailOn === "tight" ? s.cellTwoLineTight : s.cellTwoLine)
      )}
    >
      {detail != null ? (
        <>
          <span className={s.cellLine}>{children}</span>
          <span
            className={clsx(s.cellLine, s.cellDetail, detailOn === "mobile" && s.cellDetailMobile, detailOn === "tight" && s.cellDetailTight)}
          >
            {detail}
          </span>
        </>
      ) : (
        children
      )}
    </span>
  )
}

// Hover-revealed actions at the end of a row: ✕ on short removable lists, triage accept/reject.
export function RowActions({ children, reveal = false }: { children: ReactNode; reveal?: boolean }) {
  return <span className={clsx(s.acts, reveal && s.rowHover)}>{children}</span>
}

// The selection checkbox and glyph of a selectable row. Desktop shows the checkbox on hover;
// mobile selection mode puts it in the glyph's place.
export function RowLead({
  glyph,
  title,
  checked,
  selecting = false,
  onCheckedChange,
}: {
  glyph: ReactNode
  title: string
  checked: boolean
  selecting?: boolean
  onCheckedChange: (checked: boolean, toggle: { shiftKey: boolean }) => void
}) {
  const checkbox = <Checkbox rowSelect checked={checked} onCheckedChange={onCheckedChange} label={t("Select {title}", { title })} />
  return (
    <>
      <span className={s.hideMobile}>{selecting ? null : checkbox}</span>
      {selecting ? checkbox : glyph}
    </>
  )
}

// The right-aligned amount at the end of a row.
export function AmountCell({ children }: { children: ReactNode }) {
  return <span className={s.amt}>{children}</span>
}

export function ListFooter({ children }: { children: ReactNode }) {
  return <div className={s.lfoot}>{children}</div>
}

const LEDGER_COLUMNS: Columns = {
  columns: "14px 18px minmax(160px, 1fr) 128px minmax(0, 200px) 44px 150px",
  narrowColumns: "14px 18px minmax(0, 1fr) 110px 150px",
  // The category drops, and the amount takes the width it needs.
  tightColumns: "14px 18px minmax(0, 1fr) auto",
  mobileColumns: "18px minmax(0, 1fr) auto",
}

const REIMBURSEMENT_LABEL: Record<Reimbursement, string> = { reimbursed: t("Reimbursed"), reimbursement: t("Reimbursement") }

// One transaction: checkbox (on hover), category glyph, title, category, tags, markers, amount.
export function LedgerRow({
  glyph,
  title,
  category,
  tags,
  receipt = false,
  location = false,
  reimbursement = null,
  amount,
  selected = false,
  checked = false,
  selecting = false,
  onCheckedChange,
  onOpen,
  contextMenu,
  onPointerEnter,
  onPointerDown,
  onFocus,
}: {
  glyph: ReactNode
  title: string
  category: string
  tags: string[]
  receipt?: boolean
  location?: boolean
  reimbursement?: Reimbursement | null
  amount: ReactNode
  selected?: boolean
  checked?: boolean
  // Mobile selection mode: the checkbox takes the glyph's place and a tap toggles the row.
  selecting?: boolean
  onCheckedChange: (checked: boolean, toggle: { shiftKey: boolean }) => void
  onOpen: () => void
  // Desktop right-click menu items.
  contextMenu?: ReactNode
  // Signs the row is about to open, such as for prefetching its peek.
  onPointerEnter?: () => void
  onPointerDown?: () => void
  onFocus?: () => void
}) {
  const row = (
    <div
      className={s.row}
      style={columnStyle(LEDGER_COLUMNS)}
      {...rowProps({
        ...LEDGER_COLUMNS,
        selected: selected || checked,
        onOpen: selecting ? ({ shiftKey }) => onCheckedChange(!checked, { shiftKey }) : onOpen,
        label: title,
      })}
      onPointerEnter={onPointerEnter}
      onPointerDown={onPointerDown}
      onFocus={onFocus}
    >
      <RowLead glyph={glyph} title={title} checked={checked} selecting={selecting} onCheckedChange={onCheckedChange} />
      <span className={s.title}>{title}</span>
      <Cell tone="muted" hide="tight">
        {category}
      </Cell>
      <span className={clsx(s.hideNarrow, s.hideMobile)}>
        <TagChips names={tags} />
      </span>
      <span className={clsx(s.flags, s.hideNarrow, s.hideMobile)}>
        {receipt ? <PaperclipIcon aria-label={t("Receipt")} role="img" /> : null}
        {location ? <MapPinIcon aria-label={t("Location")} role="img" /> : null}
        {reimbursement ? <ArrowsLeftRightIcon aria-label={REIMBURSEMENT_LABEL[reimbursement]} role="img" /> : null}
      </span>
      <AmountCell>{amount}</AmountCell>
    </div>
  )
  return contextMenu ? <ContextMenu items={contextMenu}>{row}</ContextMenu> : row
}

// Small marker icons in a row, such as a tag excluded from budgets; each icon carries its own label
// and a tooltip with the same text. `hide="narrow"` drops them on mobile and with the peek open,
// like a transaction's markers, when the peek shows the same fact.
export function RowFlags({ children, hide }: { children: ReactNode; hide?: "narrow" }) {
  return <span className={clsx(s.flags, hide === "narrow" && [s.hideNarrow, s.hideMobile])}>{children}</span>
}

// A smaller figure before the main amount, such as a tag's income before its spending; hidden on mobile.
export function AmountPrefix({ children }: { children: ReactNode }) {
  return <span className={clsx(s.amtPrefix, s.hideMobile)}>{children}</span>
}

// A transaction's amount in a list. An expense shows what it cost after reimbursements, with its
// struck charge before it except on mobile. Reimbursement income is faint, since its expense already
// counts it. Lists with a markers column show the reimbursement mark here only on mobile, where
// that column is hidden.
export function TransactionAmount({ row, markerColumn = false }: { row: AmountRow; markerColumn?: boolean }) {
  const reimbursement = reimbursementOf(row)
  const mark = reimbursement ? (
    <ArrowsLeftRightIcon
      className={clsx(s.amtMark, markerColumn && s.amtMarkMobile)}
      aria-label={REIMBURSEMENT_LABEL[reimbursement]}
      role="img"
    />
  ) : null
  if (row.type !== "expense") {
    return (
      <>
        {mark}
        <Amount cents={row.amount_cents} kind="income" tone={reimbursement ? "faint" : undefined} />
      </>
    )
  }
  return (
    <>
      {mark}
      {reimbursement ? (
        <s className={clsx(s.amtPrefix, s.hideMobile)}>
          <Amount cents={row.amount_cents} kind="expense" />
          <span className="sr-only"> {t("charged")}</span>
        </s>
      ) : null}
      {/* A fully reimbursed expense costs nothing; its 0,00 € reads as secondary, like the reimbursement. */}
      <Amount cents={row.net_amount_cents} kind="expense" tone={reimbursement && row.net_amount_cents === 0 ? "faint" : undefined} />
    </>
  )
}
