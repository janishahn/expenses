import { t } from "./i18n/messages"
import { Suspense, lazy, useEffect, useState } from "react"
import {
  Navigate,
  Outlet,
  Route,
  Routes,
  useLocation,
  useOutletContext,
  useParams,
  useSearchParams,
} from "react-router-dom"
import AppShell, { type AppShellOutletContext } from "./app/AppShell"
import { BareLoading } from "./components/ui/Bare"
import { LoadingBody } from "./components/ui/Panel"
import { SettingsShell } from "./components/ui/SettingsShell"
import { AuthProvider, getSafeRedirectTarget, useAuth, useModules } from "./app/auth"
import { pages, preloadRoute } from "./app/route-preload"
import { PortfolioImportLayout } from "./pages/PortfolioImportLayout"
import { adminSectionOf, useSettingsGroups } from "./pages/settings-nav"

const AdminElevationPage = lazy(pages.AdminElevationPage)
const AdminImportPage = lazy(pages.AdminImportPage)
const AdminPage = lazy(pages.AdminPage)
const BudgetsPage = lazy(pages.BudgetsPage)
const CategoriesPage = lazy(pages.CategoriesPage)
const DashboardPage = lazy(pages.DashboardPage)
const DigestPage = lazy(pages.DigestPage)
const LoginPage = lazy(pages.LoginPage)
const DeletedTransactionsPage = lazy(pages.DeletedTransactionsPage)
const DividendsPage = lazy(pages.DividendsPage)
const HoldingPage = lazy(pages.HoldingPage)
const InsightsPage = lazy(pages.InsightsPage)
const NotFoundPage = lazy(pages.NotFoundPage)
const PortfolioActivityPage = lazy(pages.PortfolioActivityPage)
const PortfolioPage = lazy(pages.PortfolioPage)
const ForecastPage = lazy(pages.ForecastPage)
const RecurringOccurrencesPage = lazy(pages.RecurringOccurrencesPage)
const RecurringRulesPage = lazy(pages.RecurringRulesPage)
const ReconciliationPage = lazy(pages.ReconciliationPage)
const ReportBuilderPage = lazy(pages.ReportBuilderPage)
const RulesPage = lazy(pages.RulesPage)
const ScenariosPage = lazy(pages.ScenariosPage)
const SettingsPage = lazy(pages.SettingsPage)
const SetupPage = lazy(pages.SetupPage)
const SignupPage = lazy(pages.SignupPage)
const AssistantPage = lazy(pages.AssistantPage)
const TagDetailPage = lazy(pages.TagDetailPage)
const TagsPage = lazy(pages.TagsPage)
const TemplatesPage = lazy(pages.TemplatesPage)
const TransactionDetailPage = lazy(pages.TransactionDetailPage)
const TransactionsPage = lazy(pages.TransactionsPage)
const UncategorizedInboxPage = lazy(pages.UncategorizedInboxPage)
const YearSummaryPage = lazy(pages.YearSummaryPage)

preloadRoute(window.location.pathname)

function currentDestination({
  pathname,
  search,
  hash,
}: {
  pathname: string
  search: string
  hash: string
}): string {
  const target = `${pathname}${search}${hash}`
  return target || "/"
}

function toRedirectRoute(path: string, redirectTarget: string): string {
  return `${path}?redirect=${encodeURIComponent(redirectTarget)}`
}

function SetupRoute() {
  const { ready, setupRequired, authenticated } = useAuth()
  const [searchParams] = useSearchParams()

  if (!ready) {
    return <BareLoading />
  }
  if (setupRequired) {
    return <SetupPage />
  }
  if (authenticated) {
    return <Navigate to={getSafeRedirectTarget(searchParams.get("redirect"), "/")} replace />
  }

  const redirectTarget = searchParams.get("redirect")
  if (redirectTarget) {
    return <Navigate to={toRedirectRoute("/login", redirectTarget)} replace />
  }
  return <Navigate to="/login" replace />
}

function PublicAuthRoute({ mode }: { mode: "login" | "signup" }) {
  const { ready, setupRequired, signupAllowed, authenticated } = useAuth()
  const [searchParams] = useSearchParams()

  if (!ready) {
    return <BareLoading />
  }

  const redirectTarget = searchParams.get("redirect")

  if (setupRequired) {
    if (redirectTarget) {
      return <Navigate to={toRedirectRoute("/setup", redirectTarget)} replace />
    }
    return <Navigate to="/setup" replace />
  }

  if (authenticated) {
    return <Navigate to={getSafeRedirectTarget(redirectTarget, "/")} replace />
  }

  if (mode === "signup" && !signupAllowed) {
    return (
      <Navigate
        to={redirectTarget ? toRedirectRoute("/login", redirectTarget) : "/login"}
        replace
      />
    )
  }

  return mode === "login" ? <LoginPage /> : <SignupPage />
}

function ProtectedRoute() {
  const { ready, setupRequired, authenticated } = useAuth()
  const location = useLocation()
  const redirectTarget = currentDestination(location)

  if (!ready) {
    return <BareLoading />
  }

  if (setupRequired) {
    return <Navigate to={toRedirectRoute("/setup", redirectTarget)} replace />
  }

  if (!authenticated) {
    return <Navigate to={toRedirectRoute("/login", redirectTarget)} replace />
  }

  return <Outlet />
}

// The admin shell of the section being opened while access is checked or the page's code
// loads, so the sidebar shows the section list throughout.
function AdminLoading({ label }: { label: string }) {
  const groups = useSettingsGroups()
  const { pathname } = useLocation()
  const [searchParams] = useSearchParams()
  const elevating = pathname === "/admin/elevate"
  const current = adminSectionOf(elevating ? (searchParams.get("redirect") ?? "/admin") : pathname)
  return (
    <SettingsShell
      title={t("Admin")}
      groups={groups}
      current={current}
      page={pathname === "/admin/import" ? t("Legacy SQLite import") : undefined}
      peek={!elevating && (current === "logs" || current === "usage") ? null : undefined}
    >
      <LoadingBody label={label} />
    </SettingsShell>
  )
}

function AdminPages() {
  const outletContext = useOutletContext<AppShellOutletContext>()
  return (
    <Suspense fallback={<AdminLoading label={t("Loading page…")} />}>
      <Outlet context={outletContext} />
    </Suspense>
  )
}

function AdminRoute() {
  const { user, ensureAdminElevation } = useAuth()
  const location = useLocation()
  const outletContext = useOutletContext<AppShellOutletContext>()
  const [checking, setChecking] = useState(true)
  const [requiresElevation, setRequiresElevation] = useState(false)

  useEffect(() => {
    let active = true

    if (!user?.is_admin) {
      return () => {
        active = false
      }
    }

    void ensureAdminElevation(true)
      .then((status) => {
        if (!active) {
          return
        }
        setRequiresElevation(status !== "elevated")
        setChecking(false)
      })
      .catch(() => {
        if (!active) {
          return
        }
        setRequiresElevation(true)
        setChecking(false)
      })

    return () => {
      active = false
    }
  }, [ensureAdminElevation, location.hash, location.pathname, location.search, user?.id, user?.is_admin])

  if (!user?.is_admin) {
    return <Navigate to="/" replace />
  }

  if (checking) {
    return <AdminLoading label={t("Checking admin access…")} />
  }

  // The shell stays while the password page loads; navigations wait for it in a transition.
  if (requiresElevation) {
    return (
      <>
        <Navigate
          to={toRedirectRoute("/admin/elevate", currentDestination(location))}
          replace
        />
        <AdminLoading label={t("Checking admin access…")} />
      </>
    )
  }

  return <Outlet context={outletContext} />
}

// A module that is off hides its pages: they lead to the other module's start page.
function ModuleRoute({ module }: { module: "expenses" | "portfolio" }) {
  const modules = useModules()
  const outletContext = useOutletContext<AppShellOutletContext>()
  if (!modules[module]) return <Navigate to={module === "expenses" ? "/portfolio" : "/"} replace />
  return <Outlet context={outletContext} />
}

// Without expenses, the portfolio is the start page.
function HomeRoute() {
  const modules = useModules()
  return modules.expenses ? <DashboardPage /> : <Navigate to="/portfolio" replace />
}

// The edit page became inline editing in the full view; old links land there.
function TransactionEditRedirect() {
  const { transactionId } = useParams()
  return <Navigate to={`/transactions/${transactionId}`} replace />
}

function AppRoutes() {
  const { aiFeatures } = useAuth()
  return (
    <Routes>
      <Route path="/setup" element={<SetupRoute />} />
      <Route path="/login" element={<PublicAuthRoute mode="login" />} />
      <Route path="/signup" element={<PublicAuthRoute mode="signup" />} />

      <Route element={<ProtectedRoute />}>
        <Route element={<AppShell />}>
          <Route path="/" element={<HomeRoute />} />
          <Route element={<ModuleRoute module="portfolio" />}>
            <Route element={<PortfolioImportLayout />}>
              <Route path="/portfolio" element={<PortfolioPage />} />
              <Route path="/portfolio/holdings/:instrumentId" element={<HoldingPage />} />
              <Route path="/portfolio/activity" element={<PortfolioActivityPage />} />
              <Route path="/portfolio/dividends" element={<DividendsPage />} />
              <Route path="/portfolio/year" element={<YearSummaryPage />} />
            </Route>
          </Route>
          <Route element={<ModuleRoute module="expenses" />}>
            <Route path="/transactions" element={<TransactionsPage />} />
            <Route path="/budgets" element={<BudgetsPage />} />
            <Route path="/insights" element={<InsightsPage />} />
            <Route path="/forecast" element={<ForecastPage />} />
            <Route path="/scenarios" element={<ScenariosPage />} />
            <Route path="/recurring" element={<RecurringRulesPage />} />
            <Route path="/recurring/:ruleId/occurrences" element={<RecurringOccurrencesPage />} />
            <Route path="/templates" element={<TemplatesPage />} />
            <Route path="/rules" element={<RulesPage />} />
            <Route path="/categories" element={<CategoriesPage />} />
            <Route path="/tags" element={<TagsPage />} />
            <Route path="/tags/:tagId" element={<TagDetailPage />} />
            <Route path="/digest" element={<DigestPage />} />
            <Route path="/reports/builder" element={<ReportBuilderPage />} />
            <Route path="/transactions/inbox" element={<UncategorizedInboxPage />} />
            <Route path="/transactions/deleted" element={<DeletedTransactionsPage />} />
            <Route path="/transactions/:transactionId" element={<TransactionDetailPage />} />
            <Route path="/transactions/:transactionId/edit" element={<TransactionEditRedirect />} />
            <Route path="/assistant" element={aiFeatures.includes("spending_chat") ? <AssistantPage /> : <Navigate to="/" replace />} />
            <Route path="/reconciliation" element={<ReconciliationPage />} />
          </Route>
          <Route path="/settings/:section?" element={<SettingsPage />} />
          <Route element={<AdminPages />}>
            <Route path="/admin/elevate" element={<AdminElevationPage />} />
            <Route element={<AdminRoute />}>
              <Route path="/admin/import" element={<AdminImportPage />} />
              <Route path="/admin/:section?" element={<AdminPage />} />
            </Route>
          </Route>
        </Route>
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  )
}

function App() {
  return (
    <AuthProvider>
      <Suspense fallback={<BareLoading />}>
        <AppRoutes />
      </Suspense>
    </AuthProvider>
  )
}

export default App
