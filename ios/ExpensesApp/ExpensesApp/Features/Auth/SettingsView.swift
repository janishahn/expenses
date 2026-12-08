import SwiftUI

/// The settings sections, as the web lists them, and Diagnostics for this device.
struct SettingsView: View {
    @Environment(AppModel.self) private var model

    @AppStorage(AppLanguage.preferenceKey) private var language = AppLanguage.system

    var body: some View {
        @Bindable var model = model

        List {
            Section {
                link(AppLanguage.text("Account"), systemImage: "person.crop.circle") { AccountSettingsView() }
                Picker(selection: $model.appearancePreference) {
                    Text("System").tag("system")
                    Text("Light").tag("light")
                    Text("Dark").tag("dark")
                } label: {
                    Label("Appearance", systemImage: "circle.lefthalf.filled")
                }
                .pickerStyle(.menu)
                Picker(selection: $language) {
                    Text("System").tag(AppLanguage.system)
                    Text(verbatim: "English").tag(AppLanguage.english)
                    Text(verbatim: "Deutsch").tag(AppLanguage.german)
                } label: {
                    Label("Language", systemImage: "globe")
                }
                .pickerStyle(.menu)
                // The web keeps the phone tab bar in Appearance.
                link(AppLanguage.text("Tab Bar"), systemImage: "menubar.dock.rectangle") { TabBarSettingsView() }
            }
            .expensesRowBackground()

            ModulesSection()

            // Sections of a module that is off hide.
            Section {
                if model.modules.expenses {
                    link(AppLanguage.text("Categorization"), systemImage: "square.on.circle") { CategorizationSettingsView() }
                    if model.aiFeatures.contains("spending_chat") {
                        link(AppLanguage.text("Assistant"), systemImage: "bubble.left.and.bubble.right") { AssistantSettingsView() }
                    }
                    link(AppLanguage.text("Balance Snapshots"), systemImage: "scalemass") { BalanceSnapshotsView() }
                }
                if model.modules.portfolio {
                    link(AppLanguage.text("Depots"), systemImage: "building.columns") { DepotsView() }
                }
                link(AppLanguage.text("Import and Export"), systemImage: "arrow.up.arrow.down") { ImportExportView() }
            }
            .expensesRowBackground()

            Section {
                link(AppLanguage.text("Diagnostics"), systemImage: "stethoscope") { DiagnosticsView() }
            }
            .expensesRowBackground()
        }
        .navigationTitle(AppLanguage.text("Settings"))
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
