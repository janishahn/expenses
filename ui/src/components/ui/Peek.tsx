import { t } from "../../i18n/messages"
import { Component, Suspense, useEffect, useRef, type ReactNode } from "react"
import { ArrowsOutSimpleIcon } from "@phosphor-icons/react/ArrowsOutSimple"
import { CaretLeftIcon } from "@phosphor-icons/react/CaretLeft"
import { CaretRightIcon } from "@phosphor-icons/react/CaretRight"
import { DotsThreeIcon } from "@phosphor-icons/react/DotsThree"
import { XIcon } from "@phosphor-icons/react/X"
import { useNavigate } from "react-router-dom"
import clsx from "clsx"
import { IconButton } from "./Button"
import { Menu } from "./Menu"
import { restoreRowFocus } from "./row-focus"
import { Status } from "./EmptyState"
import s from "./kit.module.css"

// The list and its docked peek, side by side. On mobile the peek replaces the list.
// `scroll` mains hold cards (a strip, a chart, a list) and scroll as one column.
// `flush` mains run to the panel's edges, as the Assistant's conversation does.
export function PeekLayout({
  main,
  peek,
  scroll = false,
  flush = false,
}: {
  main: ReactNode
  peek: ReactNode
  scroll?: boolean
  flush?: boolean
}) {
  return (
    <div className={clsx(s.split, flush && s.splitFlush)}>
      <div className={clsx(s.splitMain, scroll && s.splitScroll)}>{main}</div>
      {peek}
    </div>
  )
}

// Cards beside a fixed-width side card, such as What If's adjustments; both scroll together.
// On mobile the side card follows the cards.
export function AsideLayout({ main, aside }: { main: ReactNode; aside: ReactNode }) {
  return (
    <div className={clsx(s.split, s.splitAside)}>
      <div className={s.splitMain}>{main}</div>
      <div className={s.aside}>{aside}</div>
    </div>
  )
}

const FOCUSABLE = "button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex='-1'])"

const FLOATING_LAYER = "[data-radix-popper-content-wrapper], [role='dialog'], [role='alertdialog']"

// A dialog that unmounts as it closes is gone before this listener runs, so the key's target counts too.
function floatingLayerOpen(event: KeyboardEvent): boolean {
  return Boolean(
    (event.target instanceof Element && event.target.closest(FLOATING_LAYER)) ||
      document.querySelector("[data-radix-popper-content-wrapper], [role='dialog'][data-state='open'], [role='alertdialog']")
  )
}

export function Peek({
  parent,
  title,
  onClose,
  fullViewTo,
  fullViewState,
  menu,
  footer,
  footerEnd,
  children,
}: {
  // The list's name, shown in the breadcrumb and on the mobile back button.
  parent: string
  title: string
  onClose: () => void
  fullViewTo?: string
  // Router state for the full view, such as where its breadcrumb returns to.
  fullViewState?: unknown
  menu?: ReactNode
  footer?: ReactNode
  // Right end of the footer, such as Ignore in a triage peek.
  footerEnd?: ReactNode
  children: ReactNode
}) {
  const navigate = useNavigate()
  const peekRef = useRef<HTMLElement>(null)
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      // F6 moves focus between the list and the peek: into the peek's body, or back to the last row used.
      if (event.key === "F6" && !floatingLayerOpen(event)) {
        const peek = peekRef.current
        if (!peek) return
        event.preventDefault()
        if (peek.contains(document.activeElement)) {
          restoreRowFocus()
          if (peek.contains(document.activeElement)) {
            peek.previousElementSibling
              ?.querySelector<HTMLElement>('[role="listitem"][data-selected], [role="listitem"][tabindex="0"]')
              ?.focus()
          }
        } else {
          ;(peek.querySelector<HTMLElement>(`.${s.pkBody} :is(${FOCUSABLE})`) ?? peek.querySelector<HTMLElement>(FOCUSABLE))?.focus()
        }
        return
      }
      // Esc first closes menus, pickers, and dialogs; only then the peek.
      if (event.key !== "Escape" || floatingLayerOpen(event)) return
      onClose()
    }
    document.addEventListener("keydown", onKeyDown)
    return () => document.removeEventListener("keydown", onKeyDown)
  }, [onClose])

  return (
    <aside ref={peekRef} className={s.peek} aria-label={title}>
      <div className={s.pkBar}>
        <span className={s.pkCrumb}>
          <span>{parent}</span>
          <CaretRightIcon aria-hidden="true" />
          <b>{title}</b>
        </span>
        <button type="button" className={s.pkBack} onClick={onClose}>
          <CaretLeftIcon aria-hidden="true" />
          {parent}
        </button>
        <span className={s.sp} />
        {fullViewTo ? (
          <IconButton
            icon={ArrowsOutSimpleIcon}
            label={t("Open full view")}
            onClick={() => navigate(fullViewTo, { state: fullViewState })}
            className={s.hideMobile}
          />
        ) : null}
        {menu ? (
          <Menu label={t("More actions")} trigger={<IconButton icon={DotsThreeIcon} label={t("More actions")} />}>
            {menu}
          </Menu>
        ) : null}
        <IconButton icon={XIcon} label={t("Close")} onClick={onClose} className={s.hideMobile} />
      </div>
      <div className={s.pkBody}>{children}</div>
      {footer || footerEnd ? (
        <div className={s.pkFoot}>
          {footer}
          {footerEnd ? (
            <>
              <span className={s.sp} />
              {footerEnd}
            </>
          ) : null}
        </div>
      ) : null}
    </aside>
  )
}

// A titled section inside a peek or full view; `action` sits at the right (Upload, a link to the full list).
export function PeekSection({
  title,
  action,
  children,
}: {
  title: ReactNode
  action?: ReactNode
  children?: ReactNode
}) {
  return (
    <section>
      <div className={s.pkSec}>
        <h3>{title}</h3>
        <span className={s.sp} />
        {action}
      </div>
      {children}
    </section>
  )
}

// The name and headline figure of a record that is not renamed in place, such as a budget:
// its glyph and name, then any figure with its limit ("249,00 € of 250,00 €").
export function PeekHeadline({
  glyph,
  title,
  figure,
  detail,
}: {
  glyph?: ReactNode
  // Left out when an InlineText above edits the title.
  title?: ReactNode
  figure?: ReactNode
  detail?: ReactNode
}) {
  return (
    <>
      {title != null ? (
        <h2 className={clsx(s.pkTitle, s.pkTitleStatic)}>
          {glyph}
          {title}
        </h2>
      ) : null}
      {figure != null ? (
        <div className={s.pkAmt}>
          {figure}
          {detail != null ? <span className={s.pkAmtDetail}> {detail}</span> : null}
        </div>
      ) : null}
    </>
  )
}

// Under the headline amount: its cadence, limit, or usual amount, in ink-2.
export function PeekSubline({ children }: { children: ReactNode }) {
  return <div className={s.pkSub}>{children}</div>
}

// The peek's content at page width: a main column and a side column (320px; 360px for
// transactions, which keep location and receipts there).
export function FullView({
  main,
  side,
  transaction = false,
}: {
  main: ReactNode
  side?: ReactNode
  transaction?: boolean
}) {
  return (
    <div className={clsx(s.full, transaction && s.fullTx)}>
      <div className={clsx(s.card, s.fullMain)}>{main}</div>
      {side ? <div className={clsx(s.card, s.fullSide)}>{side}</div> : null}
    </div>
  )
}

class PeekErrorBoundary extends Component<
  { parent: string; title: string; onClose: () => void; children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    if (!this.state.failed) return this.props.children
    return (
      <Peek parent={this.props.parent} title={this.props.title} onClose={this.props.onClose}>
        <Status tone="bad">{t("Couldn’t load this view.")}</Status>
      </Peek>
    )
  }
}

// Keeps a closable peek shell mounted while a lazy peek chunk loads, and contains load failures.
export function PeekLoader({
  parent,
  title,
  onClose,
  children,
}: {
  parent: string
  title: string
  onClose: () => void
  children: ReactNode
}) {
  return (
    <PeekErrorBoundary parent={parent} title={title} onClose={onClose}>
      <Suspense
        fallback={
          <Peek parent={parent} title={title} onClose={onClose}>
            <Status>{t("Loading…")}</Status>
          </Peek>
        }
      >
        {children}
      </Suspense>
    </PeekErrorBoundary>
  )
}
