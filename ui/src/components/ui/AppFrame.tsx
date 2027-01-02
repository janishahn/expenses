import { t } from "../../i18n/messages"
import { useEffect, useState, type CSSProperties, type ReactNode } from "react"
import { GearIcon } from "@phosphor-icons/react/Gear"
import { ListIcon } from "@phosphor-icons/react/List"
import { PlusIcon } from "@phosphor-icons/react/Plus"
import { ShieldCheckIcon } from "@phosphor-icons/react/ShieldCheck"
import { TrayIcon } from "@phosphor-icons/react/Tray"
import { matchPath, Link, useLocation } from "react-router-dom"
import { ConfirmDialogHost } from "./Dialog"
import { useBottomLayerActive } from "./layout-state"
import type { PhoneTab } from "../../app/api-types"
import type { AIFeature } from "../../app/auth-context"
import { preloadRoute } from "../../app/route-preload"
import { GROUPS, PORTFOLIO_ITEMS, PRIMARY, UNCATEGORIZED, balanceBlocks, currentTab, destinations, navHref, phoneTabs, type Modules, type NavItem } from "./nav"
import { Menu, MenuLink } from "./Menu"
import { Sidebar } from "./Sidebar"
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

  const preload = (to: string) => {
    const start = () => preloadRoute(to)
    return { onPointerEnter: start, onFocus: start, onTouchStart: start }
  }

  const tabs = phoneTabs(tabChoice, modules, aiFeatures)
  const current = currentTab(tabs, pathname)
  const more = destinations(modules, aiFeatures).filter((item) => !tabs.includes(item))
  const inMore = (items: NavItem[]) => items.filter((item) => more.includes(item)).map((item) => ({ ...item, to: navHref(item, search) }))
  const moreColumns = balanceBlocks([
    {
      items: [
        ...inMore(modules.expenses ? [...PRIMARY, PORTFOLIO_ITEMS[0]] : []),
        ...(modules.expenses && uncategorizedCount > 0 ? [{ to: navHref({ to: UNCATEGORIZED }, search), label: t("Uncategorized"), icon: TrayIcon }] : []),
      ],
    },
    {
      label: t("Portfolio"),
      items: modules.expenses ? [] : inMore(PORTFOLIO_ITEMS).map((item) => (item.tab === "portfolio" ? { ...item, label: t("Overview") } : item)),
    },
    ...GROUPS.map((group) => ({ label: group.label, items: inMore(group.items) })),
    {
      items: [
        { to: "/settings", label: t("Settings"), icon: GearIcon },
        ...(isAdmin ? [{ to: "/admin", label: t("Admin"), icon: ShieldCheckIcon }] : []),
      ],
    },
  ])
  return (
    <TooltipProvider>
      <div className={s.frame} data-testid="app-shell-root" data-bottom-layer={bottomLayer ? "" : undefined}>
        <div className={s.stage}>
          <Sidebar isAdmin={isAdmin} aiFeatures={aiFeatures} modules={modules} uncategorizedCount={uncategorizedCount} onSignOut={onSignOut} />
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
              to={navHref(item, search)}
              className={s.tabItem}
              aria-current={item === current ? "page" : undefined}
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
    </TooltipProvider>
  )
}
