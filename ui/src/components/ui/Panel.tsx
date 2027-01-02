import { t } from "../../i18n/messages"
import { Fragment, useCallback, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react"
import { CaretDownIcon } from "@phosphor-icons/react/CaretDown"
import { CaretRightIcon } from "@phosphor-icons/react/CaretRight"
import { useQueryClient } from "@tanstack/react-query"
import { Link, useLocation, useNavigationType } from "react-router-dom"
import clsx from "clsx"
import { isServerUnreachable, subscribeServerReachability } from "../../app/api"
import { Button, LinkButton } from "./Button"
import { EmptyState } from "./EmptyState"
import { useLoadingDelayElapsed } from "./layout-state"
import { Menu } from "./Menu"
import { ServerReceipt } from "./ServerReceipt"
import s from "./kit.module.css"

export type Crumb = { label: string; to: string }

const savedScrolls = new Map<string, number>()

export function Panel({
  title,
  titleMenu,
  parents,
  actions,
  viewRow,
  layout = "scroll",
  peekOpen = false,
  children,
}: {
  title: ReactNode
  titleMenu?: { label: string; items: ReactNode }
  parents?: Crumb[]
  actions?: ReactNode
  viewRow?: ReactNode
  layout?: "scroll" | "fill"
  peekOpen?: boolean
  children: ReactNode
}) {
  useEffect(() => {
    if (typeof title !== "string") return
    document.title = title
    return () => {
      document.title = "Expenses"
    }
  }, [title])

  const contentRef = useRef<HTMLDivElement>(null)
  const location = useLocation()
  const navigationType = useNavigationType()
  const historyKey = useRef(location.key)
  useLayoutEffect(() => {
    historyKey.current = location.key
  })
  const restoreOnMount = useRef(navigationType === "POP")
  useLayoutEffect(() => {
    const content = contentRef.current
    if (!content) return
    let offset = restoreOnMount.current ? (savedScrolls.get(historyKey.current) ?? 0) : 0
    content.scrollTop = offset
    const track = () => {
      offset = content.scrollTop
    }
    content.addEventListener("scroll", track, { passive: true })
    return () => {
      content.removeEventListener("scroll", track)
      savedScrolls.set(historyKey.current, offset)
    }
  }, [layout])

  return (
    <div className={clsx(s.page, peekOpen && s.peekOpen)}>
      <header className={s.bar}>
        {parents?.length ? (
          <nav aria-label={t("Breadcrumb")} className={s.crumb}>
            {parents.map((crumb) => (
              <Fragment key={crumb.to}>
                <Link to={crumb.to}>{crumb.label}</Link>
                <CaretRightIcon aria-hidden="true" />
              </Fragment>
            ))}
            <h1 tabIndex={-1}>{title}</h1>
          </nav>
        ) : titleMenu ? (
          <h1 tabIndex={-1} className={s.titleMenu}>
            <Menu
              label={titleMenu.label}
              align="start"
              trigger={
                <button type="button" className={s.titleTrigger}>
                  <span className={s.navText}>{title}</span>
                  <CaretDownIcon aria-hidden="true" />
                </button>
              }
            >
              {titleMenu.items}
            </Menu>
          </h1>
        ) : (
          <h1 tabIndex={-1}>{title}</h1>
        )}
        <span className={s.sp} />
        {actions ? <div className={s.barActions}>{actions}</div> : null}
      </header>
      {viewRow}
      {layout === "scroll" ? (
        <div ref={contentRef} className={s.content}>
          {children}
        </div>
      ) : (
        children
      )}
    </div>
  )
}

export function ViewRow({ children, end }: { children?: ReactNode; end?: ReactNode }) {
  return (
    <div className={s.viewrow}>
      {children}
      {end ? <div className={s.viewrowEnd}>{end}</div> : null}
    </div>
  )
}

export function PanelLoading({ title, parents, label }: { title: ReactNode; parents?: Crumb[]; label: string }) {
  return (
    <Panel title={title} parents={parents}>
      <LoadingBody label={label} />
    </Panel>
  )
}

export function LoadingBody({ label }: { label: string }) {
  const visible = useLoadingDelayElapsed()
  if (!visible) return <div data-testid="route-loading" hidden />
  return (
    <div data-testid="route-loading">
      <div aria-busy="true" className={clsx(s.card, s.cbody, s.skeleton)}>
        {[100, 91, 82, 73].map((width) => (
          <span key={width} className={s.skel} style={{ width: `${width}%` }} />
        ))}
      </div>
      <p role="status" className="sr-only">
        {label}
      </p>
    </div>
  )
}

export function PanelError({
  title,
  parents,
  message,
  returnTo,
}: {
  title: ReactNode
  parents?: Crumb[]
  message: string
  returnTo?: Crumb
}) {
  return (
    <Panel title={title} parents={parents}>
      <ErrorBody message={message} returnTo={returnTo} />
    </Panel>
  )
}

export function ErrorBody({ message, returnTo }: { message: string; returnTo?: Crumb }) {
  const queryClient = useQueryClient()
  const unreachable = useSyncExternalStore(subscribeServerReachability, isServerUnreachable)
  const [receipt, setReceipt] = useState<number | null>(null)
  if (unreachable && receipt === null) setReceipt(0)
  const reload = useCallback(async () => {
    await queryClient.refetchQueries({ type: "active", predicate: (query) => query.state.status === "error" })
    setReceipt((current) => (isServerUnreachable() && current !== null ? current + 1 : null))
  }, [queryClient])

  if (receipt !== null) return <ServerReceipt key={receipt} onAnswered={reload} />
  return (
    <section className={s.card}>
      <EmptyState
        action={
          returnTo ? (
            <LinkButton to={returnTo.to} variant="quiet">
              {returnTo.label}
            </LinkButton>
          ) : (
            <Button variant="quiet" onClick={() => window.location.reload()}>{t("Retry")}</Button>
          )
        }
      >
        <span role="alert">{message}</span>
      </EmptyState>
    </section>
  )
}
