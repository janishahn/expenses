import SwiftUI

@main
struct ExpensesApp: App {
    @AppStorage(AppLanguage.preferenceKey) private var language = AppLanguage.system
    @State private var model = AppModel()

    init() {
        UISwitch.appearance().thumbTintColor = ExpensesTheme.surfaceUIColor
    }

    var body: some Scene {
        WindowGroup {
            LocalUnlockGate(model: model) {
                RootView()
                    .environment(model)
            }
            .environment(\.locale, language == .system ? .current : AppLanguage.locale)
            .protectSensitiveSnapshots()
        }
    }
}
