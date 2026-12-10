export const authenticatedSurfaces = [
  { name: "Dashboard", path: "/" },
  { name: "Transactions", path: "/transactions" },
  { name: "Uncategorized inbox", path: "/transactions/inbox" },
  { name: "Deleted transactions", path: "/transactions/deleted" },
  { name: "Assistant", path: "/assistant" },
  { name: "Insights", path: "/insights" },
  { name: "Forecast", path: "/forecast" },
  { name: "Budgets", path: "/budgets" },
  { name: "Digest", path: "/digest" },
  { name: "Categories", path: "/categories" },
  { name: "Tags", path: "/tags" },
  { name: "Recurring", path: "/recurring" },
  { name: "Templates", path: "/templates" },
  { name: "Rules", path: "/rules" },
  { name: "What If", path: "/scenarios" },
  { name: "Reconcile", path: "/reconciliation" },
  { name: "Report Builder", path: "/reports/builder" },
  { name: "Settings", path: "/settings" },
  { name: "Appearance settings", path: "/settings/appearance" },
  { name: "Module settings", path: "/settings/modules" },
  { name: "Page not found", path: "/no-such-page" },
  {
    name: "Admin elevation",
    path: "/admin/elevate?redirect=%2Fadmin",
  },
] as const

// These need the portfolio module and its data, which the ui-shots demo user has; the portfolio
// specs check them for their own users.
export const portfolioSurfaces = [
  { name: "Portfolio", path: "/portfolio" },
  { name: "Holding", path: "/portfolio/holdings/1" },
  { name: "Holding with a sale", path: "/portfolio/holdings/9" },
  { name: "Closed positions", path: "/portfolio?holdings=closed" },
  { name: "Depot from holdings files", path: "/portfolio?depot=4" },
  { name: "Paper depot with CFDs", path: "/portfolio?depot=3" },
  { name: "Holding from holdings files", path: "/portfolio/holdings/1?depot=4" },
  { name: "Portfolio activity", path: "/portfolio/activity" },
  { name: "Dividends", path: "/portfolio/dividends" },
  { name: "Year summary", path: "/portfolio/year" },
  { name: "Depot settings", path: "/settings/depots" },
] as const
