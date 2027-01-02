import SwiftUI

struct RootView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.scenePhase) private var scenePhase

    @AppStorage(AppLanguage.preferenceKey) private var language = AppLanguage.system

    @State private var selectedTab: AppDestination?
    @State private var paths: [AppDestination: NavigationPath] = [:]
    @State private var transactionsSelecting = false
    @State private var budgetsMonth = CalendarMonth.current
    @State private var portfolioPage = AppDestination.portfolio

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
            sessionChanged(hasSession)
        }
        .onChange(of: scenePhase) { _, phase in
            sceneChanged(phase)
        }
        .task {
            await start()
        }
    }

    private func sessionChanged(_ hasSession: Bool) {
        if !hasSession {
            selectedTab = nil
            paths = [:]
            transactionsSelecting = false
            budgetsMonth = .current
            portfolioPage = .portfolio
        }
    }

    private func sceneChanged(_ phase: ScenePhase) {
        model.assistantSceneChanged(active: phase == .active, background: phase == .background)
    }

    private func start() async {
        guard model.hasSession else {
            await model.testConnection()
            await model.loadCurrentSession()
            return
        }
        async let status: Void = model.refreshStatus()
        await model.loadCurrentSession()
        await status
    }

    private var primaryTabs: some View {
        TabView(selection: Binding(get: { shownTab }, set: { selectedTab = $0 })) {
            ForEach(Array(tabs.enumerated()), id: \.offset) { _, destination in
                Tab(destination.title, systemImage: destination.systemImage, value: destination) {
                    stack(destination) { destinationView(tabRoot(destination), path: path(destination)) }
                        .id(destination)
                }
            }

            Tab(AppDestination.more.title, systemImage: AppDestination.more.systemImage, value: AppDestination.more) {
                moreTab
            }
        }
        .environment(\.openAppPage, OpenAppPage(open: openPage))
        .onChange(of: tabRoot(.portfolio)) {
            paths[.portfolio] = nil
        }
    }

    private var shownTab: AppDestination {
        if let selectedTab, selectedTab == .more || tabs.contains(selectedTab) {
            return selectedTab
        }
        return tabs.first ?? .more
    }

    private func tabRoot(_ tab: AppDestination) -> AppDestination {
        tab == .portfolio && portfolioPage.tab(in: tabs, modules: model.modules) == .portfolio ? portfolioPage : tab
    }

    private func path(_ destination: AppDestination) -> Binding<NavigationPath> {
        Binding(get: { paths[destination] ?? NavigationPath() }, set: { paths[destination] = $0 })
    }

    private func stack<Root: View>(_ destination: AppDestination, @ViewBuilder root: () -> Root) -> some View {
        NavigationStack(path: path(destination)) {
            root()
                .portfolioDestinations()
        }
        .portfolioNavigator(path: path(destination))
    }

    private func openPage(_ name: String) -> Bool {
        if name == "trash" {
            guard model.modules.expenses else {
                return false
            }
            open(.transactions, then: [TransactionsRoute.trash])
            return true
        }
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

    private func open(_ destination: AppDestination, then routes: [any Hashable] = []) {
        transactionsSelecting = false
        let tab = destination.tab(in: tabs, modules: model.modules)
        if tab != .more {
            var path = NavigationPath()
            routes.forEach { path.append($0) }
            if tab == .portfolio {
                portfolioPage = destination
            }
            paths[tab] = path
            selectedTab = tab
        } else {
            var path = shownTab == .more ? paths[.more] ?? NavigationPath() : NavigationPath()
            path.append(destination)
            routes.forEach { path.append($0) }
            paths[.more] = path
            selectedTab = .more
        }
    }

    private func switchPortfolioPage(to page: AppDestination) {
        guard shownTab == .more, page.tab(in: tabs, modules: model.modules) == .more else {
            open(page)
            return
        }
        var transaction = Transaction()
        transaction.disablesAnimations = true
        withTransaction(transaction) {
            var path = paths[.more] ?? NavigationPath()
            path.removeLast()
            path.append(page)
            paths[.more] = path
        }
    }

    private func openTransactions(_ query: TransactionQuery) {
        model.transactionQuery = query
        open(.transactions)
    }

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
                .portfolioTitleMenu(offered: model.modules.expenses, page: .portfolio, open: switchPortfolioPage)
        case .portfolioActivity:
            PortfolioActivityView()
                .portfolioTitleMenu(offered: model.modules.expenses, page: .portfolioActivity, open: switchPortfolioPage)
        case .portfolioDividends:
            DividendsView()
                .portfolioTitleMenu(offered: model.modules.expenses, page: .portfolioDividends, open: switchPortfolioPage)
        case .portfolioYear:
            YearSummaryView()
                .portfolioTitleMenu(offered: model.modules.expenses, page: .portfolioYear, open: switchPortfolioPage)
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
                if model.modules.expenses && model.uncategorizedCount > 0 {
                    moreDestinationSection(nil, destinations: [.uncategorized])
                }
                moreDestinationSection(nil, destinations: [.dashboard, .transactions, .budgets, .insights].filter(others.contains))
                moreDestinationSection(
                    model.modules.expenses ? nil : AppLanguage.text("Portfolio"),
                    destinations: model.modules.portfolio ? AppDestination.portfolioRows(tabs: tabs, modules: model.modules) : []
                )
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

private extension View {
    @ViewBuilder
    func portfolioTitleMenu(offered: Bool, page: AppDestination, open: @escaping (AppDestination) -> Void) -> some View {
        if offered {
            toolbarTitleMenu {
                Picker("Page", selection: Binding(get: { page }, set: open)) {
                    ForEach(AppDestination.portfolioPages) { page in
                        Label(page == .portfolio ? AppLanguage.text("Overview") : page.title, systemImage: page.systemImage)
                            .tag(page)
                    }
                }
                .pickerStyle(.inline)
            }
            .navigationBarTitleDisplayMode(.inline)
            .toolbarRole(.editor)
        } else {
            self
        }
    }
}

#Preview {
    RootView()
        .environment(AppModel())
}
