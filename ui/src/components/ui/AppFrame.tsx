import { Fragment, useEffect, useMemo, useState, type CSSProperties, type ReactNode } from "react"
import { CaretDownIcon } from "@phosphor-icons/react/CaretDown"
import { GearIcon } from "@phosphor-icons/react/Gear"
import { ListIcon } from "@phosphor-icons/react/List"
import { ShieldCheckIcon } from "@phosphor-icons/react/ShieldCheck"
import { SignOutIcon } from "@phosphor-icons/react/SignOut"
import { TrayIcon } from "@phosphor-icons/react/Tray"
import { WalletIcon } from "@phosphor-icons/react/Wallet"
import { Link, useLocation } from "react-router-dom"
import clsx from "clsx"
import { ConfirmDialogHost } from "./Dialog"
import { FrameSidebarContext } from "./frame-context"
import { useBottomLayerActive } from "./layout-state"
import type { PhoneTab } from "../../app/api-types"
import type { AIFeature } from "../../app/auth-context"
import { preloadRoute } from "../../app/route-preload"
import { GROUPS, PORTFOLIO_ITEMS, PRIMARY, UNCATEGORIZED, destinations, isActive, phoneTabs, type Modules, type NavItem } from "./nav"
import { Menu, MenuItem, MenuLink, MenuSeparator } from "./Menu"
import { ToastHost } from "./Toast"
import { TooltipProvider } from "./Tooltip"
import s from "./kit.module.css"

// Text entry hides the mobile tab bar so the keyboard has the bottom edge to itself.
const TEXT_ENTRY =
  "input:not([type=checkbox]):not([type=radio]):not([type=range]):not([type=button]):not([type=submit]), textarea, select, [contenteditable='true']"

function isTextEntry(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && target.matches(TEXT_ENTRY)
}

// The window: sidebar and inset page panel on desktop; panel and tab bar on mobile.
export function AppFrame({
  isAdmin,
  aiFeatures,
  modules,
  tabChoice,
  uncategorizedCount,
  onSignOut,
  children,
}: {
  isAdmin: boolean
  aiFeatures: AIFeature[]
  modules: Modules
  // The user's phone tab bar; null for the default.
  tabChoice: PhoneTab[] | null
  uncategorizedCount: number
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
    // A press that moves focus waits until it ends, so the tab bar never
    // appears or disappears under the pointer before the click lands.
    let pressing = false
    const onFocusIn = (event: FocusEvent) => {
      if (!pressing) setTyping(isTextEntry(event.target))
    }
    const onFocusOut = (event: FocusEvent) => {
      if (!pressing) setTyping(isTextEntry(event.relatedTarget))
    }
    const onPointerDown = () => {
      pressing = true
    }
    const onPointerUp = () => {
      pressing = false
      window.setTimeout(() => setTyping(isTextEntry(document.activeElement)), 0)
    }
    document.addEventListener("focusin", onFocusIn)
    document.addEventListener("focusout", onFocusOut)
    document.addEventListener("pointerdown", onPointerDown, true)
    document.addEventListener("pointerup", onPointerUp, true)
    document.addEventListener("pointercancel", onPointerUp, true)
    return () => {
      document.removeEventListener("focusin", onFocusIn)
      document.removeEventListener("focusout", onFocusOut)
      document.removeEventListener("pointerdown", onPointerDown, true)
      document.removeEventListener("pointerup", onPointerUp, true)
      document.removeEventListener("pointercancel", onPointerUp, true)
    }
  }, [])

  // The period travels with navigation so every page opens on the same range.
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
  // Hover, focus, or touch starts the page download, so it is often ready by the time the click lands.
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
  // More lists every page the tab bar leaves out, in the sidebar's groups, Uncategorized after the primary pages.
  const more = destinations(modules, aiFeatures).filter((item) => !tabs.includes(item))
  const moreGroups = [PRIMARY, PORTFOLIO_ITEMS, ...GROUPS.map((group) => group.items)]
    .map((section, index) => [
      ...more
        .filter((item) => section.includes(item))
        .map((item) => (
          <MenuLink key={item.to} to={href(item.to)} icon={item.icon}>
            {item.fullLabel ?? item.label}
          </MenuLink>
        )),
      ...(index === 0 && modules.expenses && uncategorizedCount > 0
        ? [
            <MenuLink key={UNCATEGORIZED} to={href(UNCATEGORIZED)} icon={TrayIcon}>
              Uncategorized
            </MenuLink>,
          ]
        : []),
    ])
    .filter((links) => links.length > 0)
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
            <aside ref={setSidebarElement} className={s.sidebar} aria-label="Application navigation">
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
                    <MenuLink to="/settings" icon={GearIcon}>
                      Settings
                    </MenuLink>
                    {isAdmin ? (
                      <MenuLink to="/admin" icon={ShieldCheckIcon}>
                        Admin
                      </MenuLink>
                    ) : null}
                    <MenuSeparator />
                    <MenuItem icon={SignOutIcon} onSelect={onSignOut}>
                      Sign out
                    </MenuItem>
                  </Menu>
                  <nav aria-label="Primary">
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
                            >
                              Uncategorized
                              <span className={s.count}>{uncategorizedCount}</span>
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
                          {/* A collapsed group keeps the current page in view. */}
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
          <nav className={s.tabbar} aria-label="Tabs" style={{ "--tabs": tabs.length + 1 } as CSSProperties}>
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
              label="More"
              trigger={
                <button type="button" className={s.tabItem}>
                  <ListIcon aria-hidden="true" />
                  <span className={s.tabLabel}>More</span>
                </button>
              }
            >
              {moreGroups.map((links, index) => (
                <Fragment key={index}>
                  {index ? <MenuSeparator /> : null}
                  {links}
                </Fragment>
              ))}
              {moreGroups.length ? <MenuSeparator /> : null}
              <MenuLink to="/settings" icon={GearIcon}>
                Settings
              </MenuLink>
              {isAdmin ? (
                <MenuLink to="/admin" icon={ShieldCheckIcon}>
                  Admin
                </MenuLink>
              ) : null}
              <MenuItem icon={SignOutIcon} onSelect={onSignOut}>
                Sign out
              </MenuItem>
            </Menu>
          </nav>
          <ToastHost />
          <ConfirmDialogHost />
        </div>
      </FrameSidebarContext.Provider>
    </TooltipProvider>
  )
}
