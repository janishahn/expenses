import { t } from "../../i18n/messages"
import { useEffect, useMemo, useState, type CSSProperties, type ReactNode } from "react"
import { CaretDownIcon } from "@phosphor-icons/react/CaretDown"
import { GearIcon } from "@phosphor-icons/react/Gear"
import { ListIcon } from "@phosphor-icons/react/List"
import { PlusIcon } from "@phosphor-icons/react/Plus"
import { ShieldCheckIcon } from "@phosphor-icons/react/ShieldCheck"
import { SignOutIcon } from "@phosphor-icons/react/SignOut"
import { TrayIcon } from "@phosphor-icons/react/Tray"
import { WalletIcon } from "@phosphor-icons/react/Wallet"
import { matchPath, Link, useLocation } from "react-router-dom"
import clsx from "clsx"
import { ConfirmDialogHost } from "./Dialog"
import { FrameSidebarContext } from "./frame-context"
import { useBottomLayerActive } from "./layout-state"
import type { PhoneTab } from "../../app/api-types"
import type { AIFeature } from "../../app/auth-context"
import { preloadRoute } from "../../app/route-preload"
import { GROUPS, PORTFOLIO, PORTFOLIO_ITEMS, PRIMARY, UNCATEGORIZED, balanceBlocks, destinations, isActive, phoneTabs, type Modules, type NavItem } from "./nav"
import { Menu, MenuItem, MenuLink, MenuSeparator } from "./Menu"
import { ToastHost } from "./Toast"
import { TooltipProvider } from "./Tooltip"
import s from "./kit.module.css"

const ADD_PAGES = ["/", "/transactions"]
const TEXT_ENTRY =
  "input:not([type=checkbox]):not([type=radio]):not([type=range]):not([type=button]):not([type=submit]), textarea, select, [contenteditable='true']"

function isTextEntry(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && target.matches(TEXT_ENTRY)
}

export function AppFrame({
  isAdmin,
  aiFeatures,
  modules,
  tabChoice,
  uncategorizedCount,
  onAdd,
  onSignOut,
  children,
}: {
  isAdmin: boolean
  aiFeatures: AIFeature[]
  modules: Modules
  tabChoice: PhoneTab[] | null
  uncategorizedCount: number
  onAdd: () => void
  onSignOut: () => void
  children: ReactNode
}) {
  const { pathname, search } = useLocation()
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set())
  const [sidebarElement, setSidebarElement] = useState<HTMLElement | null>(null)
  const [sidebarOverridden, setSidebarOverridden] = useState(false)
  const [typing, setTyping] = useState(false)
  const bottomLayer = useBottomLayerActive() || typing

  useEffect(() => {
    let pressing = false
    const syncTyping = () => {
      window.setTimeout(() => {
        if (!pressing) setTyping(isTextEntry(document.activeElement))
      }, 0)
    }
    const onPointerDown = () => {
      pressing = true
    }
    const onPointerUp = () => {
      pressing = false
      syncTyping()
    }
    document.addEventListener("focusin", syncTyping)
    document.addEventListener("focusout", syncTyping)
    document.addEventListener("pointerdown", onPointerDown, true)
    document.addEventListener("pointerup", onPointerUp, true)
    document.addEventListener("pointercancel", onPointerUp, true)
    return () => {
      document.removeEventListener("focusin", syncTyping)
      document.removeEventListener("focusout", syncTyping)
      document.removeEventListener("pointerdown", onPointerDown, true)
      document.removeEventListener("pointerup", onPointerUp, true)
      document.removeEventListener("pointercancel", onPointerUp, true)
    }
  }, [])

  const periodSearch = useMemo(() => {
    const input = new URLSearchParams(search)
    const output = new URLSearchParams()
    for (const key of ["period", "start", "end"]) {
      const value = input.get(key)
      if (value) output.set(key, value)
    }
    const query = output.toString()
    return query ? `?${query}` : ""
  }, [search])
  const href = (to: string) => `${to}${periodSearch}`
  const preload = (to: string) => {
    const start = () => preloadRoute(to)
    return { onPointerEnter: start, onFocus: start, onTouchStart: start }
  }

  const groups = modules.expenses
    ? GROUPS.map((group) => ({
        ...group,
        items: group.items.filter((item) => !item.feature || aiFeatures.includes(item.feature)),
      }))
    : []
  const tabs = phoneTabs(tabChoice, modules, aiFeatures)
  const more = destinations(modules, aiFeatures).filter((item) => !tabs.includes(item))
  const inMore = (items: NavItem[]) => items.filter((item) => more.includes(item)).map((item) => ({ ...item, to: href(item.to) }))
  const moreColumns = balanceBlocks([
    {
      items: [
        ...inMore(PRIMARY),
        ...(modules.expenses && uncategorizedCount > 0 ? [{ to: href(UNCATEGORIZED), label: t("Uncategorized"), icon: TrayIcon }] : []),
      ],
    },
    {
      label: t("Portfolio"),
      items: inMore(PORTFOLIO_ITEMS).map((item) => (item.to === href(PORTFOLIO) ? { ...item, label: t("Overview") } : item)),
    },
    ...GROUPS.map((group) => ({ label: group.label, items: inMore(group.items) })),
    {
      items: [
        { to: "/settings", label: t("Settings"), icon: GearIcon },
        ...(isAdmin ? [{ to: "/admin", label: t("Admin"), icon: ShieldCheckIcon }] : []),
      ],
    },
  ])
  const toggleGroup = (label: string) =>
    setCollapsed((current) => {
      const next = new Set(current)
      if (next.has(label)) next.delete(label)
      else next.add(label)
      return next
    })

  const navLink = (item: NavItem, sub = false) => (
    <Link
      key={item.to}
      to={href(item.to)}
      className={clsx(s.nav, sub && s.navSub)}
      aria-current={isActive(item.to, pathname) ? "page" : undefined}
      {...preload(item.to)}
    >
      {sub ? null : <item.icon aria-hidden="true" />}
      {item.label}
    </Link>
  )
  const [portfolio, ...portfolioSubpages] = PORTFOLIO_ITEMS

  const sidebarContext = useMemo(
    () => ({ element: sidebarElement, setOverridden: setSidebarOverridden }),
    [sidebarElement]
  )

  return (
    <TooltipProvider>
      <FrameSidebarContext.Provider value={sidebarContext}>
        <div className={s.frame} data-testid="app-shell-root" data-bottom-layer={bottomLayer ? "" : undefined}>
          <div className={s.stage}>
            <aside ref={setSidebarElement} className={s.sidebar} aria-label={t("Application navigation")}>
              {sidebarOverridden ? null : (
                <>
                  <Menu
                    label="Expenses"
                    align="start"
                    trigger={
                      <button type="button" className={s.brand}>
                        <WalletIcon aria-hidden="true" />
                        Expenses
                        <CaretDownIcon aria-hidden="true" />
                      </button>
                    }
                  >
                    <MenuLink to="/settings" icon={GearIcon}>{t("Settings")}</MenuLink>
                    {isAdmin ? (
                      <MenuLink to="/admin" icon={ShieldCheckIcon}>{t("Admin")}</MenuLink>
                    ) : null}
                    <MenuSeparator />
                    <MenuItem icon={SignOutIcon} onSelect={onSignOut}>{t("Sign out")}</MenuItem>
                  </Menu>
                  <nav aria-label={t("Primary")}>
                    {modules.expenses ? null : PORTFOLIO_ITEMS.map((item) => navLink(item))}
                    {(modules.expenses ? PRIMARY : []).map((item) =>
                      item.to === "/transactions" ? (
                        <div key={item.to}>
                          {navLink(item)}
                          {uncategorizedCount > 0 ? (
                            <Link
                              to={href(UNCATEGORIZED)}
                              className={clsx(s.nav, s.navSub)}
                              aria-current={pathname.startsWith(UNCATEGORIZED) ? "page" : undefined}
                              {...preload(UNCATEGORIZED)}
                            >{t("Uncategorized")}<span className={s.count}>{uncategorizedCount}</span>
                            </Link>
                          ) : null}
                        </div>
                      ) : (
                        navLink(item)
                      )
                    )}
                    {modules.expenses && modules.portfolio ? (
                      <div>
                        {navLink(portfolio)}
                        {portfolioSubpages.map((item) => navLink(item, true))}
                      </div>
                    ) : null}
                    {groups.map((group) => {
                      const open = !collapsed.has(group.label)
                      return (
                        <div key={group.label}>
                          <button
                            type="button"
                            className={s.navGroup}
                            aria-expanded={open}
                            onClick={() => toggleGroup(group.label)}
                          >
                            {group.label}
                            <CaretDownIcon aria-hidden="true" />
                          </button>
                          {(open ? group.items : group.items.filter((item) => isActive(item.to, pathname))).map((item) => navLink(item))}
                        </div>
                      )
                    })}
                  </nav>
                </>
              )}
            </aside>
            <main className={s.panel}>{children}</main>
          </div>
          {modules.expenses && ADD_PAGES.some((page) => matchPath(page, pathname)) && !new URLSearchParams(search).get("peek") ? (
            <button type="button" className={s.fab} aria-label={t("Add transaction")} onClick={onAdd}>
              <PlusIcon aria-hidden="true" weight="bold" />
            </button>
          ) : null}
          <nav className={s.tabbar} aria-label={t("Tabs")} style={{ "--tabs": tabs.length + 1 } as CSSProperties}>
            {tabs.map((item) => (
              <Link
                key={item.to}
                to={href(item.to)}
                className={s.tabItem}
                aria-current={isActive(item.to, pathname) ? "page" : undefined}
                {...preload(item.to)}
              >
                <item.icon aria-hidden="true" />
                <span className={s.tabLabel}>{item.label}</span>
              </Link>
            ))}
            <Menu
              label={t("More")}
              trigger={
                <button type="button" className={s.tabItem}>
                  <ListIcon aria-hidden="true" />
                  <span className={s.tabLabel}>{t("More")}</span>
                </button>
              }
            >
              <div className={s.moreGrid}>
                {moreColumns.map((column) => (
                  <div key={column[0].items[0].to}>
                    {column.map((block) => (
                      <div key={block.items[0].to} role="group" aria-label={block.label} className={s.moreBlock}>
                        {block.label ? <div className={s.moreLabel}>{block.label}</div> : null}
                        {block.items.map((item) => (
                          <MenuLink key={item.to} to={item.to} icon={item.icon}>{item.label}</MenuLink>
                        ))}
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            </Menu>
          </nav>
          <ToastHost />
          <ConfirmDialogHost />
        </div>
      </FrameSidebarContext.Provider>
    </TooltipProvider>
  )
}
