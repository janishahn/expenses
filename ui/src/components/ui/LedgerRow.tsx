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

const savedScrolls = new Map<string, number>()

function updateTabStops(list: HTMLElement, last: HTMLElement | undefined) {
  const rows = [...list.querySelectorAll<HTMLElement>(CLICKABLE_ROW)]
  const active = last && rows.includes(last) ? last : rows[0]
  for (const row of rows) {
    const tabIndex = row === active ? 0 : -1
    if (row.tabIndex !== tabIndex) row.tabIndex = tabIndex
  }
}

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
  head?: ReactNode
  footer?: ReactNode
  scroll?: boolean
  flat?: boolean
  hasSelection?: boolean
  label?: string
  restoreScroll?: boolean
  revealSelected?: boolean
  onShown?: () => void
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
  useLayoutEffect(() => {
    if (document.activeElement === document.body && lastFocused.current?.isConnected === false) restore.current()
  })
  useLayoutEffect(() => {
    const list = listRef.current
    if (list) updateTabStops(list, lastRow.current?.row)
  })
  const onFocus = (event: FocusEvent<HTMLDivElement>) => {
    const row = (event.target as HTMLElement).closest<HTMLElement>(ROW)
    if (!row) return
    lastRow.current = { row, index: [...event.currentTarget.querySelectorAll(ROW)].indexOf(row) }
    setRowFocusRestorer(restore.current)
    if (row.matches(CLICKABLE_ROW)) updateTabStops(event.currentTarget, row)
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

export function HeadToggle({
  children,
  label,
  onToggle,
  hide,
}: {
  children: ReactNode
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

export function Row({
  children,
  dim = false,
  controls = false,
  stacked = false,
  contextMenu,
  ...props
}: RowProps & {
  controls?: boolean
  stacked?: boolean
  contextMenu?: ReactNode
}) {
  const row = (
    <div className={clsx(s.row, dim && s.rowDim, controls && s.rowControls, stacked && s.rowStacked)} style={columnStyle(props)} {...rowProps(props)}>
      {children}
    </div>
  )
  return contextMenu ? <ContextMenu items={contextMenu}>{row}</ContextMenu> : row
}

const PAIR_COLUMNS: Columns = { columns: "18px minmax(0, 1fr) auto" }

export function PairRow({
  first,
  second,
  amount,
  ...props
}: Omit<RowProps, keyof Columns | "children"> & {
  first: { glyph: ReactNode; title: string }
  second: { glyph: ReactNode; title: string }
  amount: ReactNode
}) {
  return (
    <Row {...PAIR_COLUMNS} {...props} stacked>
      <span className={s.pairLink}>{first.glyph}</span>
      <Cell>{first.title}</Cell>
      <span className={s.pairAmount}>
        <AmountCell>{amount}</AmountCell>
      </span>
      {second.glyph}
      <Cell>{second.title}</Cell>
    </Row>
  )
}

export function RowEndControl({ children }: { children: ReactNode }) {
  return <span className={s.rowEndControl}>{children}</span>
}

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
  hide?: "narrow" | "tight" | "mobile"
  strong?: boolean
  tone?: "muted" | "faint"
  wrap?: boolean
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

export function RowActions({ children, reveal = false }: { children: ReactNode; reveal?: boolean }) {
  return <span className={clsx(s.acts, reveal && s.rowHover)}>{children}</span>
}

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

export function AmountCell({ children }: { children: ReactNode }) {
  return <span className={s.amt}>{children}</span>
}

export function ListFooter({ paged = false, children }: { paged?: boolean; children: ReactNode }) {
  return <div className={clsx(s.lfoot, paged && s.lfootPaged)}>{children}</div>
}

const LEDGER_COLUMNS: Columns = {
  columns: "14px 18px minmax(160px, 1fr) 128px minmax(0, 200px) 44px 150px",
  narrowColumns: "14px 18px minmax(0, 1fr) 110px 150px",
  tightColumns: "14px 18px minmax(0, 1fr) auto",
  mobileColumns: "18px minmax(0, 1fr) auto",
}

const REIMBURSEMENT_LABEL: Record<Reimbursement, string> = { reimbursed: t("Reimbursed"), reimbursement: t("Reimbursement") }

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
  selecting?: boolean
  onCheckedChange: (checked: boolean, toggle: { shiftKey: boolean }) => void
  onOpen: () => void
  contextMenu?: ReactNode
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

export function RowFlags({ children, hide }: { children: ReactNode; hide?: "narrow" }) {
  return <span className={clsx(s.flags, hide === "narrow" && [s.hideNarrow, s.hideMobile])}>{children}</span>
}

export function RowNote({ children }: { children: ReactNode }) {
  return <span className={s.rowNote}>{children}</span>
}

export function AmountPrefix({ children }: { children: ReactNode }) {
  return <span className={clsx(s.amtPrefix, s.hideMobile)}>{children}</span>
}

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
      <Amount cents={row.net_amount_cents} kind="expense" tone={reimbursement && row.net_amount_cents === 0 ? "faint" : undefined} />
    </>
  )
}
