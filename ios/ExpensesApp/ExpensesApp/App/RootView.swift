import SwiftUI

struct RootView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.scenePhase) private var scenePhase

    @AppStorage(AppLanguage.preferenceKey) private var language = AppLanguage.system

    @State private var selectedTab: AppDestination?
    // Each tab's stack, and More's under `.more`.
    @State private var paths: [AppDestination: NavigationPath] = [:]
    @State private var transactionsSelecting = false
    @State private var budgetsMonth = CalendarMonth.current

    private var tabs: [AppDestination] {
        AppDestination.tabs(stored: model.currentUser?.phoneTabs, modules: model.modules, aiFeatures: model.aiFeatures)
    }

    private var available: [AppDestination] {
        AppDestination.available(model.modules, aiFeatures: model.aiFeatures)
    }

    var body: some View {
        Group {
            if model.hasSession {
                primaryTabs
            } else {
                SignInView()
            }
        }
        .id(language)
        .preferredColorScheme(colorScheme(for: model.appearancePreference))
        .onChange(of: model.hasSession) { _, hasSession in
            // The next session starts on its first tab, not where the last one ended.
            if !hasSession {
                selectedTab = nil
                paths = [:]
                transactionsSelecting = false
                budgetsMonth = .current
            }
        }
        .onChange(of: scenePhase) { _, phase in
            model.assistantSceneChanged(active: phase == .active, background: phase == .background)
        }
        .task {
            await model.testConnection()
            await model.loadCurrentSession()
        }
    }

    private var primaryTabs: some View {
        TabView(selection: Binding(get: { shownTab }, set: { selectedTab = $0 })) {
            ForEach(tabs) { destination in
                Tab(destination.title, systemImage: destination.systemImage, value: destination) {
                    stack(destination) { destinationView(destination, path: path(destination)) }
                }
            }

            Tab(AppDestination.more.title, systemImage: AppDestination.more.systemImage, value: AppDestination.more) {
                moreTab
            }
        }
        .environment(\.openAppPage, OpenAppPage(open: openPage))
    }

    // The chosen tab while it is still one, else the first: a module switched off or a new
    // tab choice may take the chosen one away.
    private var shownTab: AppDestination {
        if let selectedTab, selectedTab == .more || tabs.contains(selectedTab) {
            return selectedTab
        }
        return tabs.first ?? .more
    }

    private func path(_ destination: AppDestination) -> Binding<NavigationPath> {
        Binding(get: { paths[destination] ?? NavigationPath() }, set: { paths[destination] = $0 })
    }

    // A tab's stack, which also pushes and presents the portfolio's screens.
    private func stack<Root: View>(_ destination: AppDestination, @ViewBuilder root: () -> Root) -> some View {
        NavigationStack(path: path(destination)) {
            root()
                .portfolioDestinations()
        }
        .portfolioNavigator(path: path(destination))
    }

    // Opens a page the Assistant links to. A page outside the tabs opens in More.
    private func openPage(_ name: String) -> Bool {
        if name == "trash" {
            guard model.modules.expenses else {
                return false
            }
            open(.transactions, then: [TransactionsRoute.trash])
            return true
        }
        // Pages of a module that is off don't open.
        guard let destination = AppDestination(pageName: name),
              available.contains(destination) || destination == .settings || destination == .uncategorized && model.modules.expenses else {
            return false
        }
        switch destination {
        case .transactions:
            openTransactions(TransactionQuery())
        case .budgets:
            openBudgets(.current)
        default:
            open(destination)
        }
        return true
    }

    // Opens a page at its root: its tab, else in More. Opened from a page in More, such as
    // the Assistant, it goes on top, so Back returns there.
    private func open(_ destination: AppDestination, then routes: [any Hashable] = []) {
        transactionsSelecting = false
        if tabs.contains(destination) {
            var path = NavigationPath()
            routes.forEach { path.append($0) }
            paths[destination] = path
            selectedTab = destination
        } else {
            var path = shownTab == .more ? paths[.more] ?? NavigationPath() : NavigationPath()
            path.append(destination)
            routes.forEach { path.append($0) }
            paths[.more] = path
            selectedTab = .more
        }
    }

    // Opens Transactions at its root on this query.
    private func openTransactions(_ query: TransactionQuery) {
        model.transactionQuery = query
        open(.transactions)
    }

    // Opens Budgets at its root on this month.
    private func openBudgets(_ month: CalendarMonth) {
        budgetsMonth = month
        open(.budgets)
    }

    @ViewBuilder
    private func destinationView(_ destination: AppDestination, path: Binding<NavigationPath>) -> some View {
        switch destination {
        case .dashboard:
            DashboardView(
                path: path,
                openBudgets: { openBudgets(.current) },
                openTransactions: { openTransactions(TransactionQuery()) },
                openPortfolio: { open(.portfolio) }
            )
        case .transactions:
            TransactionsView(path: path, selecting: $transactionsSelecting)
        case .budgets:
            BudgetsView(month: $budgetsMonth)
        case .insights:
            InsightsView(openTransactions: openTransactions, openBudgets: openBudgets)
        case .forecast:
            ForecastView()
        case .portfolio:
            PortfolioOverviewView()
        case .portfolioActivity:
            PortfolioActivityView()
        case .portfolioDividends:
            DividendsView()
        case .portfolioYear:
            YearSummaryView()
        case .uncategorized:
            UncategorizedView()
        case .whatIf:
            WhatIfView(options: ForecastOptions())
        case .digest:
            DigestView(openTransactions: openTransactions, openBudgets: { openBudgets(.current) })
        case .reports:
            ReportsView()
        case .reconcile:
            ReconciliationView()
        case .admin:
            AdminView()
        case .recurring:
            RecurringView()
        case .templates:
            TemplatesView()
        case .rules:
            RulesView()
        case .categories:
            CategoriesView(openTransactions: openTransactions)
        case .tags:
            TagsView(openTransactions: openTransactions)
        case .settings:
            SettingsView()
        case .assistant:
            // Pushed in More, the chat takes the whole screen; as a tab it keeps the tab bar.
            AssistantView()
                .toolbar(tabs.contains(.assistant) ? .automatic : .hidden, for: .tabBar)
        case .more:
            EmptyView()
        }
    }

    private var moreTab: some View {
        let others = available.filter { !tabs.contains($0) }
        return NavigationStack(path: path(.more)) {
            List {
                // Transactions to file come first while there are any.
                if model.modules.expenses && model.uncategorizedCount > 0 {
                    moreDestinationSection(nil, destinations: [.uncategorized])
                }
                moreDestinationSection(nil, destinations: [.dashboard, .transactions, .budgets, .insights].filter(others.contains))
                moreDestinationSection(AppLanguage.text("Portfolio"), destinations: AppDestination.portfolioPages.filter(others.contains))
                moreDestinationSection(AppLanguage.text("Manage"), destinations: AppDestination.manage.filter(others.contains))
                moreDestinationSection(AppLanguage.text("Tools"), destinations: ([.forecast] + AppDestination.tools).filter(others.contains))
                moreDestinationSection(nil, destinations: model.identity?.user?.isAdmin == true ? [.settings, .admin] : [.settings])
            }
            .navigationTitle("More")
            .expensesScreenStyle()
            .task {
                if model.modules.expenses {
                    await model.loadUncategorizedCount()
                }
            }
            .navigationDestination(for: AppDestination.self) { destination in
                destinationView(destination, path: path(.more))
            }
            .portfolioDestinations()
        }
        .portfolioNavigator(path: path(.more))
    }

    @ViewBuilder
    private func moreDestinationSection(_ title: String?, destinations: [AppDestination]) -> some View {
        if !destinations.isEmpty {
            Section {
                ForEach(destinations) { destination in
                    NavigationLink(value: destination) {
                        Label(destination.title, systemImage: destination.systemImage)
                            .badge(destination == .uncategorized ? model.uncategorizedCount : 0)
                    }
                }
            } header: {
                if let title {
                    Text(title)
                }
            }
            .expensesRowBackground()
        }
    }

    private func colorScheme(for preference: String) -> ColorScheme? {
        switch preference {
        case "light":
            .light
        case "dark":
            .dark
        default:
            nil
        }
    }
}

#Preview {
    RootView()
        .environment(AppModel())
}
