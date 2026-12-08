import SwiftUI

/// The server sections, as the web lists them, behind the admin password.
struct AdminView: View {
    @Environment(AppModel.self) private var model

    @State private var now = Date.now

    var body: some View {
        List {
            if isElevated {
                Section {
                    link(AppLanguage.text("Health"), systemImage: "waveform.path.ecg") { AdminHealthView() }
                    link(AppLanguage.text("Maintenance"), systemImage: "wrench.and.screwdriver") { AdminMaintenanceView() }
                    link("AI", systemImage: "cpu") { AdminAIView() }
                    link(AppLanguage.text("AI Usage"), systemImage: "chart.bar") { AIUsageView() }
                    link(AppLanguage.text("Logs"), systemImage: "doc.text.magnifyingglass") { AdminLogsView() }
                    link(AppLanguage.text("System"), systemImage: "info.circle") { AdminSystemView() }
                }
                .expensesRowBackground()
            } else {
                AdminUnlockSection(title: AppLanguage.text("Enter your password"))
            }
        }
        .navigationTitle("Admin")
        .expensesScreenStyle()
        // Admin access expires, so this checks again on each appearance and when it ends.
        .task(id: elevatedUntil) {
            now = .now
            if let elevatedUntil, elevatedUntil > now {
                try? await Task.sleep(for: .seconds(elevatedUntil.timeIntervalSince(now)))
                now = .now
            }
        }
    }

    private var elevatedUntil: Date? {
        model.identity?.session?.elevatedUntil
    }

    private var isElevated: Bool {
        elevatedUntil.map { $0 > now } ?? false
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

/// The admin password, which grants admin access for a while. `onUnlock` runs once it
/// is accepted.
struct AdminUnlockSection: View {
    @Environment(AppModel.self) private var model

    @State private var password = ""
    @State private var unlocking = false
    @State private var unlockError: String?
    @FocusState private var focused: Bool

    let title: String
    var onUnlock: () async -> Void = {}

    var body: some View {
        Section(title) {
            SecureField("Password", text: $password)
                .textContentType(.password)
                .focused($focused)
                .submitLabel(.go)
                .onSubmit {
                    Task { await unlock() }
                }
                .onChange(of: password) {
                    if !password.isEmpty {
                        unlockError = nil
                    }
                }
                .fieldError(unlockError)
                .task { focused = true }
            Button(unlocking ? AppLanguage.text("Checking…") : AppLanguage.text("Unlock")) {
                Task { await unlock() }
            }
            .fontWeight(.semibold)
            .disabled(unlocking)
        }
        .expensesRowBackground()
    }

    private func unlock() async {
        guard !password.isEmpty else {
            unlockError = AppLanguage.text("Enter your password.")
            focused = true
            return
        }
        unlockError = nil
        unlocking = true
        defer {
            unlocking = false
            password = ""
        }
        if await model.elevateAdmin(password: password) {
            await onUnlock()
        } else {
            unlockError = model.lastError?.message ?? AppLanguage.text("Couldn't unlock admin access.")
            focused = true
        }
    }
}
