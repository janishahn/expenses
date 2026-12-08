import SwiftUI

@main
struct ExpensesApp: App {
    @AppStorage(AppLanguage.preferenceKey) private var language = AppLanguage.system
    @State private var model = AppModel()

    init() {
        // The web switch's knob is the sheet color; a white one vanishes on the light dark-mode ink.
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
