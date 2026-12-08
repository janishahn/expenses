import SwiftUI

/// Settings › Modules: what the user tracks. One module always stays on, and a change saves
/// at once; the tabs, More and Settings follow it.
struct ModulesSection: View {
    @Environment(AppModel.self) private var model
    @Environment(\.openAppPage) private var openAppPage
    @State private var pending: AppModules?
    @State private var error: String?
    // Portfolio was just switched on here, so its way in shows, as the web's toast does.
    @State private var portfolioTurnedOn = false

    var body: some View {
        let shown = pending ?? model.modules
        Section {
            Toggle("Expenses", isOn: Binding(get: { shown.expenses }, set: { on in save(PortfolioPreferencesUpdate(expensesEnabled: on), shown: AppModules(expenses: on, portfolio: shown.portfolio)) }))
                .disabled(pending != nil || !shown.portfolio)
            Toggle("Portfolio", isOn: Binding(get: { shown.portfolio }, set: { on in save(PortfolioPreferencesUpdate(portfolioEnabled: on), shown: AppModules(expenses: shown.expenses, portfolio: on)) }))
                .disabled(pending != nil || !shown.expenses)
            if portfolioTurnedOn && model.modules.portfolio {
                Button("Open Portfolio") {
                    _ = openAppPage("portfolio")
                }
            }
            if let error {
                FieldError(error)
            }
        } header: {
            Text("Modules")
        }
        .expensesRowBackground()
    }

    private func save(_ update: PortfolioPreferencesUpdate, shown: AppModules) {
        pending = shown
        error = nil
        Task {
            switch await model.savePreferences(update) {
            case .success:
                if let on = update.portfolioEnabled {
                    portfolioTurnedOn = on
                }
            case .failure(let failure):
                error = failure.message
            }
            pending = nil
        }
    }
}

/// Settings › Tab Bar: the pages in the phone's tab bar before More, in order. The first tab
/// is required, a later one opens once the one before is set, and picking a page another tab
/// holds swaps the two. Stored on the server.
struct TabBarSettingsView: View {
    @Environment(AppModel.self) private var model
    @State private var pending: [AppDestination]?
    @State private var error: String?

    private var tabs: [AppDestination] {
        AppDestination.tabs(stored: model.currentUser?.phoneTabs, modules: model.modules, aiFeatures: model.aiFeatures)
    }

    var body: some View {
        let shown = pending ?? tabs
        let available = AppDestination.available(model.modules, aiFeatures: model.aiFeatures)
        List {
            Section {
                ForEach(0..<4, id: \.self) { slot in
                    Picker("Tab \(slot + 1)", selection: Binding(get: { slot < shown.count ? shown[slot] : nil }, set: { choose(slot, $0, shown: shown) })) {
                        if slot > 0 {
                            Text("None").tag(AppDestination?.none)
                        }
                        ForEach(available) { destination in
                            Text(destination.fullTitle).tag(Optional(destination))
                        }
                    }
                    .pickerStyle(.menu)
                    // Tabs fill from the first, so only the first empty slot can take a page.
                    .disabled(pending != nil || slot > shown.count)
                }
                if let error {
                    FieldError(error)
                }
            }
            .expensesRowBackground()
        }
        .navigationTitle("Tab Bar")
        .expensesScreenStyle()
        .toolbar {
            if model.currentUser?.phoneTabs != nil {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Reset") {
                        save(nil, shown: AppDestination.defaultTabs(model.modules))
                    }
                    .disabled(pending != nil)
                }
            }
        }
    }

    private func choose(_ slot: Int, _ destination: AppDestination?, shown: [AppDestination]) {
        var next: [AppDestination?] = shown
        if let destination {
            if let taken = next.firstIndex(of: destination) {
                next[taken] = slot < next.count ? next[slot] : nil
            }
            if slot < next.count {
                next[slot] = destination
            } else {
                next.append(destination)
            }
        } else if slot < next.count {
            next.remove(at: slot)
        }
        let tabs = next.compactMap { $0 }
        save(tabs, shown: tabs)
    }

    private func save(_ tabs: [AppDestination]?, shown: [AppDestination]) {
        pending = shown
        error = nil
        Task {
            let update = PortfolioPreferencesUpdate(phoneTabs: .set(tabs?.compactMap(\.phoneTab)))
            if case .failure(let failure) = await model.savePreferences(update) {
                error = failure.message
            }
            pending = nil
        }
    }
}
