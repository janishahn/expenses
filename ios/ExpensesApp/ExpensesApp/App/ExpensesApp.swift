import SwiftUI

@main
struct ExpensesApp: App {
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
            .protectSensitiveSnapshots()
        }
    }
}
