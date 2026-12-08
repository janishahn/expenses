import SwiftUI
import UIKit

/// The signed-in user, the ingest token for external clients, and the devices signed in.
struct AccountSettingsView: View {
    @Environment(AppModel.self) private var model

    @State private var newToken: String?
    @State private var copiedToken = 0
    @State private var tokenError: String?
    @State private var tokenBusy = false
    @State private var revokingToken = false
    @State private var revokingSession: MobileSession?
    @State private var sessionError: String?
    @State private var loadError: String?
    @State private var signOutError: String?
    @State private var confirmingSignOut = false

    var body: some View {
        List {
            if let user = model.identity?.user {
                Section {
                    LabeledContent("Username", value: user.username)
                    Button("Sign Out", role: .destructive) {
                        confirmingSignOut = true
                    }
                    if let signOutError {
                        FieldError(signOutError)
                    }
                }
                .expensesRowBackground()
            }

            if let settings = model.settings, model.mobileSessions != nil {
                tokenSection(settings.ingestToken)
                sessionsSection
            } else if let loadError {
                UnavailableStateSection(title: AppLanguage.text("Couldn't load your account"), systemImage: "exclamationmark.triangle", message: loadError) {
                    await load()
                }
            } else {
                LoadingStateSection(title: AppLanguage.text("Loading account"))
            }
        }
        .navigationTitle("Account")
        .expensesScreenStyle()
        .task {
            await load()
        }
        .refreshable {
            await load()
        }
        .alert("Sign out?", isPresented: $confirmingSignOut) {
            Button("Cancel", role: .cancel) {}
            Button("Sign Out", role: .destructive) {
                Task { await signOut() }
            }
        }
        .alert("Revoke the ingest token?", isPresented: $revokingToken) {
            Button("Cancel", role: .cancel) {}
            Button("Revoke", role: .destructive) {
                Task { await revokeToken() }
            }
        } message: {
            Text("Clients that use it stop working.")
        }
        .alert(
            AppLanguage.text("Revoke “\(revokingSession?.deviceName ?? "")”?"),
            isPresented: Binding(get: { revokingSession != nil }, set: { if !$0 { revokingSession = nil } }),
            presenting: revokingSession
        ) { session in
            Button("Cancel", role: .cancel) {}
            Button("Revoke", role: .destructive) {
                Task { await revoke(session) }
            }
        } message: { _ in
            Text("The device has to sign in again.")
        }
    }

    private func tokenSection(_ token: IngestTokenMetadata?) -> some View {
        Section("Ingest token") {
            if let token {
                LabeledContent(
                    AppLanguage.text("Ending in \(token.tokenHint)"),
                    value: token.lastUsedAt.map { AppLanguage.text("Used \(AppFormatters.shortDay($0))") } ?? AppLanguage.text("Not used yet")
                )
            } else {
                Text("No token")
                    .foregroundStyle(.secondary)
            }

            if let newToken {
                HStack {
                    VStack(alignment: .leading, spacing: Spacing.xs) {
                        Text(newToken)
                            .textSelection(.enabled)
                        Text("Copy the new token now. It is shown once.")
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                    }
                    Spacer(minLength: 8)
                    Button("Copy Token", systemImage: "doc.on.doc") {
                        UIPasteboard.general.string = newToken
                        copiedToken += 1
                    }
                    .labelStyle(.iconOnly)
                    .buttonStyle(.borderless)
                    .sensoryFeedback(.success, trigger: copiedToken)
                }
            }

            Button(token == nil ? AppLanguage.text("Create token") : AppLanguage.text("Rotate token")) {
                Task { await rotateToken() }
            }
            .disabled(tokenBusy)

            if token != nil {
                Button("Revoke Token", role: .destructive) {
                    revokingToken = true
                }
                .disabled(tokenBusy)
            }

            if let tokenError {
                FieldError(tokenError)
            }
        }
        .expensesRowBackground()
    }

    private var sessionsSection: some View {
        Section("Devices") {
            ForEach(activeSessions) { session in
                HStack {
                    VStack(alignment: .leading, spacing: Spacing.xxs) {
                        Text(session.deviceName)
                        Text(sessionDetail(session))
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                    }
                    Spacer()
                    if session.id != model.identity?.session?.id {
                        Button("Revoke", role: .destructive) {
                            revokingSession = session
                        }
                        .buttonStyle(.borderless)
                    }
                }
            }
            if let sessionError {
                FieldError(sessionError)
            }
        }
        .expensesRowBackground()
    }

    private var activeSessions: [MobileSession] {
        model.mobileSessions?.sessions.filter { $0.revokedAt == nil && $0.expiresAt > .now } ?? []
    }

    private func sessionDetail(_ session: MobileSession) -> String {
        if session.id == model.identity?.session?.id {
            return AppLanguage.text("This device")
        }
        return session.lastUsedAt.map { AppLanguage.text("Last used \(AppFormatters.shortDay($0))") } ?? AppLanguage.text("Not used yet")
    }

    private func load() async {
        await model.loadAccountSettings()
        loadError = model.settings == nil || model.mobileSessions == nil ? model.lastError?.message ?? AppLanguage.text("The server didn't respond.") : nil
    }

    // The session stays until the server revokes it, so a failed sign-out shows why.
    private func signOut() async {
        signOutError = nil
        await model.logout()
        if model.hasSession {
            signOutError = model.lastError?.message ?? AppLanguage.text("Couldn't sign out.")
        }
    }

    private func rotateToken() async {
        tokenError = nil
        tokenBusy = true
        defer { tokenBusy = false }
        guard let response = await model.createOrRotateIngestToken() else {
            tokenError = model.lastError?.message ?? AppLanguage.text("Couldn't create the ingest token.")
            return
        }
        newToken = response.token
    }

    private func revokeToken() async {
        tokenError = nil
        tokenBusy = true
        defer { tokenBusy = false }
        if await model.revokeIngestToken() {
            newToken = nil
        } else {
            tokenError = model.lastError?.message ?? AppLanguage.text("Couldn't revoke the ingest token.")
        }
    }

    private func revoke(_ session: MobileSession) async {
        sessionError = nil
        if !(await model.revokeMobileSession(session)) {
            sessionError = model.lastError?.message ?? AppLanguage.text("Couldn't revoke the device.")
        }
    }
}
