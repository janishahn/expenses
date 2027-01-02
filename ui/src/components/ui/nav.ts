import { t } from "../../i18n/messages"
import { PERIOD_PARAMS, keepSearchParams } from "../../lib/searchParams"
import type { Icon } from "@phosphor-icons/react"
import type { PhoneTab } from "../../app/api-types"
import type { AIFeature, Modules } from "../../app/auth-context"
import { ArrowsLeftRightIcon } from "@phosphor-icons/react/ArrowsLeftRight"
import { CalendarDotsIcon } from "@phosphor-icons/react/CalendarDots"
import { ChartLineIcon } from "@phosphor-icons/react/ChartLine"
import { ChartPieSliceIcon } from "@phosphor-icons/react/ChartPieSlice"
import { ChatsIcon } from "@phosphor-icons/react/Chats"
import { CalendarCheckIcon } from "@phosphor-icons/react/CalendarCheck"
import { ChecksIcon } from "@phosphor-icons/react/Checks"
import { CoinsIcon } from "@phosphor-icons/react/Coins"
import { FileTextIcon } from "@phosphor-icons/react/FileText"
import { FlaskIcon } from "@phosphor-icons/react/Flask"
import { LayoutIcon } from "@phosphor-icons/react/Layout"
import { ListBulletsIcon } from "@phosphor-icons/react/ListBullets"
import { MagicWandIcon } from "@phosphor-icons/react/MagicWand"
import { RepeatIcon } from "@phosphor-icons/react/Repeat"
import { ShapesIcon } from "@phosphor-icons/react/Shapes"
import { SquaresFourIcon } from "@phosphor-icons/react/SquaresFour"
import { TagIcon } from "@phosphor-icons/react/Tag"
import { TargetIcon } from "@phosphor-icons/react/Target"
import { TrendUpIcon } from "@phosphor-icons/react/TrendUp"

export type NavItem = { to: string; label: string; fullLabel?: string; icon: Icon; tab: PhoneTab; feature?: AIFeature }

export type { Modules }

export const PRIMARY: NavItem[] = [
  { to: "/", label: t("Dashboard"), icon: SquaresFourIcon, tab: "dashboard" },
  { to: "/transactions", label: t("Transactions"), icon: ListBulletsIcon, tab: "transactions" },
  { to: "/budgets", label: t("Budgets"), icon: TargetIcon, tab: "budgets" },
  { to: "/insights", label: t("Insights"), icon: ChartLineIcon, tab: "insights" },
  { to: "/forecast", label: t("Forecast"), icon: TrendUpIcon, tab: "forecast" },
]
export const UNCATEGORIZED = "/transactions/inbox"
export const PORTFOLIO = "/portfolio"
export const PORTFOLIO_YEAR = "/portfolio/year"
export const PORTFOLIO_ITEMS: NavItem[] = [
  { to: PORTFOLIO, label: t("Portfolio"), icon: ChartPieSliceIcon, tab: "portfolio" },
  { to: "/portfolio/activity", label: t("Activity"), fullLabel: t("Portfolio activity"), icon: ArrowsLeftRightIcon, tab: "portfolio-activity" },
  { to: "/portfolio/dividends", label: t("Dividends"), fullLabel: t("Portfolio dividends"), icon: CoinsIcon, tab: "portfolio-dividends" },
  { to: PORTFOLIO_YEAR, label: t("Year summary"), fullLabel: t("Portfolio year"), icon: CalendarCheckIcon, tab: "portfolio-year" },
]
export const GROUPS: Array<{ label: string; items: NavItem[] }> = [
  {
    label: t("Manage"),
    items: [
      { to: "/recurring", label: t("Recurring"), icon: RepeatIcon, tab: "recurring" },
      { to: "/templates", label: t("Templates"), icon: LayoutIcon, tab: "templates" },
      { to: "/rules", label: t("Rules"), icon: MagicWandIcon, tab: "rules" },
      { to: "/categories", label: t("Categories"), icon: ShapesIcon, tab: "categories" },
      { to: "/tags", label: t("Tags"), icon: TagIcon, tab: "tags" },
    ],
  },
  {
    label: t("Tools"),
    items: [
      { to: "/scenarios", label: t("What If"), icon: FlaskIcon, tab: "what-if" },
      { to: "/reconciliation", label: t("Reconcile"), icon: ChecksIcon, tab: "reconcile" },
      { to: "/reports/builder", label: t("Reports"), icon: FileTextIcon, tab: "reports" },
      { to: "/digest", label: t("Digest"), icon: CalendarDotsIcon, tab: "digest" },
      { to: "/assistant", label: t("Assistant"), icon: ChatsIcon, tab: "assistant", feature: "spending_chat" },
    ],
  },
]

export function destinations(modules: Modules, aiFeatures: AIFeature[]): NavItem[] {
  const items = [
    ...(modules.expenses ? PRIMARY : []),
    ...(modules.portfolio ? PORTFOLIO_ITEMS : []),
    ...(modules.expenses ? GROUPS.flatMap((group) => group.items) : []),
  ]
  return items.filter((item) => !item.feature || aiFeatures.includes(item.feature))
}

export function defaultTabs(modules: Modules): PhoneTab[] {
  return modules.expenses ? ["dashboard", "transactions", "budgets", "insights"] : ["portfolio", "portfolio-activity", "portfolio-dividends"]
}

export function phoneTabs(stored: PhoneTab[] | null | undefined, modules: Modules, aiFeatures: AIFeature[]): NavItem[] {
  const available = destinations(modules, aiFeatures)
  const pick = (ids: PhoneTab[]) =>
    ids.map((id) => available.find((item) => item.tab === id)).filter((item): item is NavItem => item !== undefined)
  const chosen = stored ? pick(stored) : []
  if (!chosen.length) return pick(defaultTabs(modules))
  if (modules.expenses || chosen.length === stored?.length || chosen.some((item) => item.tab === "portfolio")) return chosen
  return [...pick(["portfolio"]), ...chosen].slice(0, 4)
}

export type NavBlock = { label?: string; items: Array<Pick<NavItem, "to" | "label" | "icon">> }

export function balanceBlocks(blocks: NavBlock[]): NavBlock[][] {
  const columns: NavBlock[][] = [[], []]
  const heights = [0, 0]
  for (const block of blocks) {
    if (!block.items.length) continue
    const shorter = heights[1] < heights[0] ? 1 : 0
    columns[shorter].push(block)
    heights[shorter] += block.items.length + (block.label ? 1 : 0)
  }
  return columns.filter((column) => column.length > 0)
}

const PORTFOLIO_SUBPAGES = PORTFOLIO_ITEMS.slice(1).map((item) => item.to)

export function isActive(to: string, pathname: string): boolean {
  if (to === "/") return pathname === "/"
  if (to === "/transactions" && pathname.startsWith(UNCATEGORIZED)) return false
  if (to === PORTFOLIO && PORTFOLIO_SUBPAGES.some((sub) => pathname === sub || pathname.startsWith(`${sub}/`))) return false
  const base = to === "/reports/builder" ? "/reports" : to
  return pathname === base || pathname.startsWith(`${base}/`)
}

export function navHref({ to }: Pick<NavItem, "to">, search: string): string {
  return `${to}${keepSearchParams(search, to.startsWith(PORTFOLIO) ? [...PERIOD_PARAMS, "depot"] : PERIOD_PARAMS)}`
}

export function portfolioPage(pathname: string): NavItem {
  return PORTFOLIO_ITEMS.find((item) => isActive(item.to, pathname)) ?? PORTFOLIO_ITEMS[0]
}

export function currentTab(tabs: NavItem[], pathname: string): NavItem | undefined {
  return tabs.find((item) => isActive(item.to, pathname)) ?? (pathname.startsWith(`${PORTFOLIO}/`) ? tabs.find((item) => item.to === PORTFOLIO) : undefined)
}

export function navLabel(pathname: string): string | undefined {
  if (pathname.startsWith(UNCATEGORIZED)) return t("Uncategorized")
  if (pathname.startsWith("/transactions/deleted")) return t("Trash")
  if (pathname.startsWith("/settings")) return t("Settings")
  if (pathname.startsWith("/admin")) return t("Admin")
  return [...PRIMARY, ...PORTFOLIO_ITEMS, ...GROUPS.flatMap((group) => group.items)].find((item) => isActive(item.to, pathname))?.label
}
