import Foundation

/// A page of the app: a tab, or a row in More. The tab bar follows the user's modules and
/// stored choice as the web's `nav.ts` does.
enum AppDestination: String, CaseIterable, Identifiable {
    case dashboard
    case transactions
    case budgets
    case insights
    case forecast
    case portfolio
    case portfolioActivity
    case portfolioDividends
    case portfolioYear
    case more
    case uncategorized
    case whatIf
    case digest
    case reports
    case reconcile
    case admin
    case recurring
    case templates
    case rules
    case categories
    case tags
    case settings
    case assistant

    var id: String { rawValue }

    static let expensesPrimary: [AppDestination] = [.dashboard, .transactions, .budgets, .insights, .forecast]
    static let portfolioPages: [AppDestination] = [.portfolio, .portfolioActivity, .portfolioDividends, .portfolioYear]
    static let manage: [AppDestination] = [.recurring, .templates, .rules, .categories, .tags]
    static let tools: [AppDestination] = [.whatIf, .reconcile, .reports, .digest, .assistant]

    /// Every page the tab bar and More can hold, in the web's order, for the modules and AI
    /// features that are on.
    static func available(_ modules: AppModules, aiFeatures: [String]) -> [AppDestination] {
        let pages = (modules.expenses ? expensesPrimary : [])
            + (modules.portfolio ? portfolioPages : [])
            + (modules.expenses ? manage + tools : [])
        return pages.filter { $0 != .assistant || aiFeatures.contains("spending_chat") }
    }

    static func defaultTabs(_ modules: AppModules) -> [AppDestination] {
        modules.expenses ? [.dashboard, .transactions, .budgets, .insights] : [.portfolio, .portfolioActivity, .portfolioDividends]
    }

    /// The tabs before More: the stored choice without pages that are off, or the default when
    /// none of it is left. When the modules that are off took some of the choice, with the
    /// portfolio alone, Portfolio leads what is left.
    static func tabs(stored: [PhoneTab]?, modules: AppModules, aiFeatures: [String]) -> [AppDestination] {
        let available = available(modules, aiFeatures: aiFeatures)
        let chosen = (stored ?? []).compactMap(AppDestination.init(phoneTab:)).filter(available.contains)
        if chosen.isEmpty {
            return defaultTabs(modules).filter(available.contains)
        }
        if modules.expenses || chosen.count == stored?.count || chosen.contains(.portfolio) {
            return chosen
        }
        return Array(([.portfolio] + chosen).prefix(4))
    }

    init?(phoneTab: PhoneTab) {
        switch phoneTab {
        case .dashboard: self = .dashboard
        case .transactions: self = .transactions
        case .budgets: self = .budgets
        case .insights: self = .insights
        case .forecast: self = .forecast
        case .recurring: self = .recurring
        case .templates: self = .templates
        case .rules: self = .rules
        case .categories: self = .categories
        case .tags: self = .tags
        case .whatIf: self = .whatIf
        case .reconcile: self = .reconcile
        case .reports: self = .reports
        case .digest: self = .digest
        case .assistant: self = .assistant
        case .portfolio: self = .portfolio
        case .portfolioActivity: self = .portfolioActivity
        case .portfolioDividends: self = .portfolioDividends
        case .portfolioYear: self = .portfolioYear
        }
    }

    /// The stored name of a page the tab bar can hold.
    var phoneTab: PhoneTab? {
        PhoneTab.allCases.first { AppDestination(phoneTab: $0) == self }
    }

    var title: String {
        switch self {
        case .dashboard: AppLanguage.text("Dashboard")
        case .transactions: AppLanguage.text("Transactions")
        case .budgets: AppLanguage.text("Budgets")
        case .insights: AppLanguage.text("Insights")
        case .more: AppLanguage.text("More")
        case .forecast: AppLanguage.text("Forecast")
        case .portfolio: AppLanguage.text("Portfolio")
        case .portfolioActivity: AppLanguage.text("Activity")
        case .portfolioDividends: AppLanguage.text("Dividends")
        case .portfolioYear: AppLanguage.text("Year Summary")
        case .uncategorized: AppLanguage.text("Uncategorized")
        case .whatIf: AppLanguage.text("What If")
        case .digest: AppLanguage.text("Digest")
        case .reports: AppLanguage.text("Reports")
        case .reconcile: AppLanguage.text("Reconcile")
        case .admin: AppLanguage.text("Admin")
        case .recurring: AppLanguage.text("Recurring")
        case .templates: AppLanguage.text("Templates")
        case .rules: AppLanguage.text("Rules")
        case .categories: AppLanguage.text("Categories")
        case .tags: AppLanguage.text("Tags")
        case .settings: AppLanguage.text("Settings")
        case .assistant: AppLanguage.text("Assistant")
        }
    }

    /// The name where a portfolio sub-page stands without Portfolio, as in the tab picker.
    var fullTitle: String {
        switch self {
        case .portfolioActivity: AppLanguage.text("Portfolio Activity")
        case .portfolioDividends: AppLanguage.text("Portfolio Dividends")
        case .portfolioYear: AppLanguage.text("Portfolio Year")
        default: title
        }
    }

    var systemImage: String {
        switch self {
        case .dashboard: "square.grid.2x2"
        case .transactions: "list.bullet"
        case .budgets: "target"
        case .insights: "chart.xyaxis.line"
        case .more: "ellipsis"
        case .forecast: "chart.line.uptrend.xyaxis"
        case .portfolio: "chart.pie"
        case .portfolioActivity: "arrow.left.arrow.right"
        case .portfolioDividends: "eurosign.circle"
        case .portfolioYear: "calendar.badge.checkmark"
        case .uncategorized: "tray"
        case .whatIf: "flask"
        case .digest: "newspaper"
        case .reports: "doc.text"
        case .reconcile: "checklist"
        case .admin: "person.badge.key"
        case .recurring: "repeat"
        case .templates: "bolt"
        case .rules: "arrow.triangle.branch"
        case .categories: "square.on.circle"
        case .tags: "tag"
        case .settings: "gearshape"
        case .assistant: "bubble.left.and.bubble.right"
        }
    }

    /// The page an Assistant link names, as in [Budgets](page:budgets).
    init?(pageName: String) {
        switch pageName {
        case "dashboard": self = .dashboard
        case "transactions": self = .transactions
        case "uncategorized": self = .uncategorized
        case "budgets": self = .budgets
        case "insights": self = .insights
        case "forecast": self = .forecast
        case "recurring": self = .recurring
        case "templates": self = .templates
        case "rules": self = .rules
        case "categories": self = .categories
        case "tags": self = .tags
        case "what-if": self = .whatIf
        case "reconcile": self = .reconcile
        case "reports": self = .reports
        case "digest": self = .digest
        case "settings": self = .settings
        case "portfolio": self = .portfolio
        case "portfolio-activity": self = .portfolioActivity
        case "portfolio-dividends": self = .portfolioDividends
        case "portfolio-year": self = .portfolioYear
        default: return nil
        }
    }
}
