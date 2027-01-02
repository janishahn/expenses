import { useState, type MouseEvent, type ReactNode } from "react"
import type { Icon } from "@phosphor-icons/react"
import { BankIcon } from "@phosphor-icons/react/Bank"
import { CaretDownIcon } from "@phosphor-icons/react/CaretDown"
import { CheckIcon } from "@phosphor-icons/react/Check"
import { FlaskIcon } from "@phosphor-icons/react/Flask"
import { GearIcon } from "@phosphor-icons/react/Gear"
import { ShieldCheckIcon } from "@phosphor-icons/react/ShieldCheck"
import { SignOutIcon } from "@phosphor-icons/react/SignOut"
import { StackIcon } from "@phosphor-icons/react/Stack"
import { WalletIcon } from "@phosphor-icons/react/Wallet"
import { Link, useLocation, type Location } from "react-router-dom"
import clsx from "clsx"
import type { AIFeature } from "../../app/auth-context"
import { canChooseDepot, depotName, sortedDepots, useDepots } from "../../app/portfolio"
import { preloadRoute } from "../../app/route-preload"
import { t } from "../../i18n/messages"
import { PERIOD_PARAMS, keepSearchParams } from "../../lib/searchParams"
import { settingsSectionAt, useSettingsGroups } from "../../pages/settings-nav"
import { Menu, MenuItem, MenuLink, MenuSeparator } from "./Menu"
import { GROUPS, PORTFOLIO, PORTFOLIO_ITEMS, PORTFOLIO_YEAR, PRIMARY, UNCATEGORIZED, isActive, navHref, portfolioPage, type Modules, type NavItem } from "./nav"
import { Tooltip } from "./Tooltip"
import s from "./kit.module.css"

type Section = "portfolio" | "settings" | "admin"

function sectionAt(pathname: string, modules: Modules): Section | null {
  const first = pathname.split("/")[1]
  if (first === "settings" || first === "admin") return first
  return first === "portfolio" && modules.expenses ? first : null
}

function preload(to: string) {
  const start = () => preloadRoute(to)
  return { onPointerEnter: start, onFocus: start, onTouchStart: start }
}

function SectionLink({
  to,
  icon: IconComponent,
  label,
  current,
  checked = false,
  replace = false,
}: {
  to: string
  icon: Icon
  label: string
  current?: "page" | "true"
  checked?: boolean
  replace?: boolean
}) {
  return (
    <Link to={to} replace={replace} className={s.nav} title={label} aria-current={current} {...preload(to.split("?")[0])}>
      <IconComponent aria-hidden="true" />
      <span className={s.navText}>{label}</span>
      {checked ? <CheckIcon aria-hidden="true" className={s.navCheck} /> : null}
    </Link>
  )
}

function DepotLinks({ location }: { location: Pick<Location, "pathname" | "search"> }) {
  const depots = useDepots().data
  if (!depots) return null
  const params = new URLSearchParams(location.search)
  const requested = Number(params.get("depot"))
  const scoped = depots.find((depot) => depot.id === requested)?.id ?? null
  if (!canChooseDepot(depots, scoped)) return null
  const onYear = location.pathname === PORTFOLIO_YEAR
  const href = (id: number | null) => {
    const next = new URLSearchParams(onYear ? keepSearchParams(location.search, PERIOD_PARAMS) : location.search)
    next.delete("page")
    next.delete("depot")
    if (id !== null) next.set("depot", String(id))
    const query = next.toString()
    return `${onYear ? PORTFOLIO : location.pathname}${query ? `?${query}` : ""}`
  }
  const scopeProps = (id: number | null) => {
    const checked = !onYear && id === scoped
    return { to: href(id), replace: !onYear, checked, current: checked ? ("true" as const) : undefined }
  }
  return (
    <div role="group" aria-label={t("Depots")}>
      <div className={s.snavGroup}>{t("Depots")}</div>
      <SectionLink {...scopeProps(null)} icon={StackIcon} label={t("All depots")} />
      {sortedDepots(depots).map((depot) => (
        <SectionLink
          key={depot.id}
          {...scopeProps(depot.id)}
          icon={depot.kind === "paper" ? FlaskIcon : BankIcon}
          label={depotName(depots, depot.id)}
        />
      ))}
      <SectionLink to="/settings/depots" icon={GearIcon} label={t("Manage depots…")} />
    </div>
  )
}

function SectionColumn({ title, children }: { title: string; children: ReactNode }) {
  return (
    <>
      <div className={s.sideTitle}>{title}</div>
      <nav aria-label={t("{title} sections", { title })}>{children}</nav>
    </>
  )
}

function PortfolioSection({ location }: { location: Location }) {
  const current = portfolioPage(location.pathname)
  return (
    <SectionColumn title={t("Portfolio")}>
      {PORTFOLIO_ITEMS.map((item) => (
        <SectionLink
          key={item.to}
          to={navHref(item, location.search)}
          icon={item.icon}
          label={item.to === PORTFOLIO ? t("Overview") : item.label}
          current={item === current ? "page" : undefined}
        />
      ))}
      <DepotLinks location={location} />
    </SectionColumn>
  )
}

function SettingsSection({ location, title }: { location: Location; title: string }) {
  const groups = useSettingsGroups()
  const current = settingsSectionAt(location)
  return (
    <SectionColumn title={title}>
      {groups.map((group) => (
        <div key={group.label ?? ""} role="group" aria-label={group.label}>
          {group.label ? <div className={s.snavGroup}>{group.label}</div> : null}
          {group.sections.map((section) => (
            <SectionLink key={section.key} to={section.to} icon={section.icon} label={section.label} current={section.key === current ? "page" : undefined} />
          ))}
        </div>
      ))}
    </SectionColumn>
  )
}

function swallowDoubleClick(event: MouseEvent) {
  if (event.detail > 1) event.preventDefault()
}

export function Sidebar({
  isAdmin,
  aiFeatures,
  modules,
  uncategorizedCount,
  onSignOut,
}: {
  isAdmin: boolean
  aiFeatures: AIFeature[]
  modules: Modules
  uncategorizedCount: number
  onSignOut: () => void
}) {
  const location = useLocation()
  const { pathname, search } = location
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set())
  const section = sectionAt(pathname, modules)
  const [lastInSection, setLastInSection] = useState(location)
  if (section && lastInSection !== location) setLastInSection(location)
  const shownSection = sectionAt(lastInSection.pathname, modules)
  const rail = section !== null

  const toggleGroup = (label: string) =>
    setCollapsed((current) => {
      const next = new Set(current)
      if (next.has(label)) next.delete(label)
      else next.add(label)
      return next
    })

  const active = (item: NavItem) => (item.to === PORTFOLIO && section === "portfolio") || isActive(item.to, pathname)
  const navLink = (item: NavItem) => (
    <Tooltip key={item.to} label={item.label} side="right" disabled={!rail}>
      <Link to={navHref(item, search)} className={s.nav} aria-current={active(item) ? "page" : undefined} {...preload(item.to)}>
        <span className={s.navTone} aria-hidden="true" />
        <item.icon aria-hidden="true" />
        <span className={s.navLabel}>{item.label}</span>
      </Link>
    </Tooltip>
  )
  const uncategorized =
    uncategorizedCount > 0 ? (
      <Tooltip label={t("Uncategorized")} side="right" disabled={!rail}>
        <Link
          to={navHref({ to: UNCATEGORIZED }, search)}
          className={clsx(s.nav, s.navSub)}
          aria-current={pathname.startsWith(UNCATEGORIZED) ? "page" : undefined}
          {...preload(UNCATEGORIZED)}
        >
          <span className={s.navTone} aria-hidden="true" />
          <span className={s.navLabel}>{t("Uncategorized")}</span>
          <span className={s.count}>{uncategorizedCount}</span>
        </Link>
      </Tooltip>
    ) : null
  const groups = GROUPS.map((group) => ({
    ...group,
    items: group.items.filter((item) => !item.feature || aiFeatures.includes(item.feature)),
  }))

  return (
    <aside className={s.sidebar} aria-label={t("Application navigation")} data-rail={rail ? "" : undefined}>
      <div className={s.sideApp}>
        <Menu
          label="Expenses"
          align="start"
          trigger={
            <button type="button" className={s.brand} data-current={section === "settings" || section === "admin" ? "" : undefined}>
              <WalletIcon aria-hidden="true" />
              <span className={s.navLabel}>Expenses</span>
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
          {modules.expenses ? (
            <>
              {PRIMARY.map((item) =>
                item.to === "/transactions" ? (
                  <div key={item.to}>
                    {navLink(item)}
                    {uncategorized}
                  </div>
                ) : (
                  navLink(item)
                )
              )}
              {modules.portfolio ? navLink(PORTFOLIO_ITEMS[0]) : null}
              {groups.map((group) => {
                const open = !collapsed.has(group.label)
                return (
                  <div key={group.label}>
                    <Tooltip label={group.label} side="right" disabled={!rail}>
                      <button
                        type="button"
                        className={s.navGroup}
                        aria-expanded={open}
                        tabIndex={rail && open ? -1 : undefined}
                        onClick={() => toggleGroup(group.label)}
                      >
                        <span className={s.navLabel}>{group.label}</span>
                        <CaretDownIcon aria-hidden="true" />
                      </button>
                    </Tooltip>
                    {(open ? group.items : group.items.filter((item) => isActive(item.to, pathname))).map((item) => navLink(item))}
                  </div>
                )
              })}
            </>
          ) : (
            <>
              {PORTFOLIO_ITEMS.map((item) => navLink(item))}
              {rail ? null : <DepotLinks location={location} />}
            </>
          )}
        </nav>
      </div>
      <div className={s.sideSection} onClickCapture={swallowDoubleClick} aria-hidden={!rail} {...(rail ? {} : { inert: "" })}>
        {shownSection === "portfolio" ? <PortfolioSection location={lastInSection} /> : null}
        {shownSection === "settings" || shownSection === "admin" ? (
          <SettingsSection location={lastInSection} title={shownSection === "settings" ? t("Settings") : t("Admin")} />
        ) : null}
      </div>
    </aside>
  )
}
