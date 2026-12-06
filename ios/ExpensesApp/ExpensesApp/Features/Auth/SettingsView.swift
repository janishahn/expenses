import SwiftUI

/// The settings sections, as the web lists them, and Diagnostics for this device.
struct SettingsView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        @Bindable var model = model

        List {
            Section {
                link("Account", systemImage: "person.crop.circle") { AccountSettingsView() }
                Picker(selection: $model.appearancePreference) {
                    Text("System").tag("system")
                    Text("Light").tag("light")
                    Text("Dark").tag("dark")
                } label: {
                    Label("Appearance", systemImage: "circle.lefthalf.filled")
                }
                .pickerStyle(.menu)
                // The web keeps the phone tab bar in Appearance.
                link("Tab Bar", systemImage: "menubar.dock.rectangle") { TabBarSettingsView() }
            }
            .expensesRowBackground()

            ModulesSection()

            // Sections of a module that is off hide.
            Section {
                if model.modules.expenses {
                    link("Categorization", systemImage: "square.on.circle") { CategorizationSettingsView() }
                    if model.aiFeatures.contains("spending_chat") {
                        link("Assistant", systemImage: "bubble.left.and.bubble.right") { AssistantSettingsView() }
                    }
                    link("Balance Snapshots", systemImage: "scalemass") { BalanceSnapshotsView() }
                }
                if model.modules.portfolio {
                    link("Depots", systemImage: "building.columns") { DepotsView() }
                }
                link("Import and Export", systemImage: "arrow.up.arrow.down") { ImportExportView() }
            }
            .expensesRowBackground()

            Section {
                link("Diagnostics", systemImage: "stethoscope") { DiagnosticsView() }
            }
            .expensesRowBackground()
        }
        .navigationTitle("Settings")
        .expensesScreenStyle()
    }

    private func link<Destination: View>(
        _ title: String,
        systemImage: String,
        @ViewBuilder destination: () -> Destination
    ) -> some View {
        NavigationLink(destination: destination) {
            Label(title, systemImage: systemImage)
        }
        .navigationLinkIndicatorVisibility(.hidden)
    }
}
