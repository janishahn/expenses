import type { ComponentType } from "react"

type PageModule = { default: ComponentType }

// One shared download per page: React.lazy and preloadRoute call the same loader. A failed
// download is forgotten, so the next render can retry it.
function page(load: () => Promise<PageModule>): () => Promise<PageModule> {
  let promise: Promise<PageModule> | undefined
  return () =>
    (promise ??= load().catch((error: unknown) => {
      promise = undefined
      throw error
    }))
}

export const pages = {
  AdminElevationPage: page(() => import("../pages/AdminElevationPage")),
  AdminImportPage: page(() => import("../pages/AdminImportPage")),
  AdminPage: page(() => import("../pages/AdminPage")),
  AssistantPage: page(() => import("../pages/AssistantPage")),
  BudgetsPage: page(() => import("../pages/BudgetsPage")),
  CategoriesPage: page(() => import("../pages/CategoriesPage")),
  DashboardPage: page(() => import("../pages/DashboardPage")),
  DeletedTransactionsPage: page(() => import("../pages/DeletedTransactionsPage")),
  DigestPage: page(() => import("../pages/DigestPage")),
  DividendsPage: page(() => import("../pages/DividendsPage")),
  ForecastPage: page(() => import("../pages/ForecastPage")),
  HoldingPage: page(() => import("../pages/HoldingPage")),
  InsightsPage: page(() => import("../pages/InsightsPage")),
  LoginPage: page(() => import("../pages/LoginPage")),
  NotFoundPage: page(() => import("../pages/NotFoundPage")),
  PortfolioActivityPage: page(() => import("../pages/PortfolioActivityPage")),
  PortfolioPage: page(() => import("../pages/PortfolioPage")),
  ReconciliationPage: page(() => import("../pages/ReconciliationPage")),
  RecurringOccurrencesPage: page(() => import("../pages/RecurringOccurrencesPage")),
  RecurringRulesPage: page(() => import("../pages/RecurringRulesPage")),
  ReportBuilderPage: page(() => import("../pages/ReportBuilderPage")),
  RulesPage: page(() => import("../pages/RulesPage")),
  ScenariosPage: page(() => import("../pages/ScenariosPage")),
  SettingsPage: page(() => import("../pages/SettingsPage")),
  SetupPage: page(() => import("../pages/SetupPage")),
  SignupPage: page(() => import("../pages/SignupPage")),
  TagDetailPage: page(() => import("../pages/TagDetailPage")),
  TagsPage: page(() => import("../pages/TagsPage")),
  TemplatesPage: page(() => import("../pages/TemplatesPage")),
  TransactionDetailPage: page(() => import("../pages/TransactionDetailPage")),
  TransactionsPage: page(() => import("../pages/TransactionsPage")),
  YearSummaryPage: page(() => import("../pages/YearSummaryPage")),
  UncategorizedInboxPage: page(() => import("../pages/UncategorizedInboxPage")),
}

// Path prefixes, most specific first. A prefix ending in "/" matches any deeper path;
// others match the path itself or paths below it.
const ROUTE_PAGES: Array<[string, keyof typeof pages]> = [
  ["/portfolio/holdings/", "HoldingPage"],
  ["/portfolio/activity", "PortfolioActivityPage"],
  ["/portfolio/dividends", "DividendsPage"],
  ["/portfolio/year", "YearSummaryPage"],
  ["/portfolio", "PortfolioPage"],
  ["/transactions/inbox", "UncategorizedInboxPage"],
  ["/transactions/deleted", "DeletedTransactionsPage"],
  ["/transactions/", "TransactionDetailPage"],
  ["/transactions", "TransactionsPage"],
  ["/budgets", "BudgetsPage"],
  ["/insights", "InsightsPage"],
  ["/forecast", "ForecastPage"],
  ["/recurring/", "RecurringOccurrencesPage"],
  ["/recurring", "RecurringRulesPage"],
  ["/templates", "TemplatesPage"],
  ["/rules", "RulesPage"],
  ["/categories", "CategoriesPage"],
  ["/tags/", "TagDetailPage"],
  ["/tags", "TagsPage"],
  ["/scenarios", "ScenariosPage"],
  ["/reconciliation", "ReconciliationPage"],
  ["/reports/builder", "ReportBuilderPage"],
  ["/digest", "DigestPage"],
  ["/assistant", "AssistantPage"],
  ["/settings", "SettingsPage"],
  ["/admin/elevate", "AdminElevationPage"],
  ["/admin/import", "AdminImportPage"],
  ["/admin", "AdminPage"],
  ["/login", "LoginPage"],
  ["/signup", "SignupPage"],
  ["/setup", "SetupPage"],
]

function routePage(pathname: string): keyof typeof pages | null {
  if (pathname === "/") return "DashboardPage"
  for (const [prefix, name] of ROUTE_PAGES) {
    if (prefix.endsWith("/") ? pathname.startsWith(prefix) : pathname === prefix || pathname.startsWith(`${prefix}/`)) {
      return name
    }
  }
  return null
}

// Starts downloading the page for `pathname`, so it arrives alongside the auth check.
export function preloadRoute(pathname: string): void {
  const name = routePage(pathname)
  // A failed preload is retried, and reported, when the route renders.
  if (name) void pages[name]().catch(() => null)
}
