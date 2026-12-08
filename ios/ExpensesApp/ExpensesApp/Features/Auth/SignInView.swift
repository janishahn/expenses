import SwiftUI
import UIKit

/// The root screen without a session: server address, then sign in, create an
/// account, or create the first admin account on a new server.
struct SignInView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    @State private var server = ""
    @State private var username = ""
    @State private var password = ""
    @State private var setupToken = ""
    @State private var createsAccount = false
    @State private var tracks = Tracks.expenses
    // The last status check failed. Until a check finishes, the screen shows progress.
    @State private var statusCheckFailed = false
    @FocusState private var focusedField: Field?

    private enum Field {
        case server
        case username
        case password
        case setupToken
    }

    // What a new account tracks, as the web's setup and sign-up ask.
    private enum Tracks: CaseIterable {
        case expenses
        case portfolio
        case both

        var title: String {
            switch self {
            case .expenses: "Expenses"
            case .portfolio: AppLanguage.text("Portfolio")
            case .both: AppLanguage.text("Both")
            }
        }

        /// The modules to save; nil keeps the server's default, Expenses alone.
        var modules: AppModules? {
            switch self {
            case .expenses: nil
            case .portfolio: AppModules(expenses: false, portfolio: true)
            case .both: AppModules(expenses: true, portfolio: true)
            }
        }
    }

    private enum Mode {
        case signIn
        case createAccount
        case setup
    }

    private var mode: Mode {
        if model.status?.setupRequired == true {
            return .setup
        }
        return createsAccount && model.status?.signupAllowed == true ? .createAccount : .signIn
    }

    private var title: String {
        switch mode {
        case .signIn:
            AppLanguage.text("Sign in")
        case .createAccount:
            AppLanguage.text("Create account")
        case .setup:
            AppLanguage.text("Create the admin account")
        }
    }

    private var canSubmit: Bool {
        !username.trimmingCharacters(in: .whitespaces).isEmpty
            && !password.isEmpty
            && model.status != nil
            && !(mode == .setup && model.status?.setupTokenRequired == true && trimmedSetupToken.isEmpty)
            && !model.isLoading
    }

    var body: some View {
        AuthScreen {
            Text(title)
                .font(.title.bold())
                .multilineTextAlignment(.center)
                .accessibilityAddTraits(.isHeader)

            VStack(alignment: .leading, spacing: Spacing.l) {
                AuthCard {
                    TextField("Server address", text: $server)
                        .keyboardType(.URL)
                        .textContentType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .submitLabel(.go)
                        .onSubmit { Task { await connect() } }
                        .authFieldRow(.server, focus: $focusedField)
                    if model.status == nil {
                        if statusCheckFailed {
                            HStack {
                                Text("Can't reach this server")
                                    .foregroundStyle(ExpensesTheme.expense(for: scheme))
                                Spacer()
                                Button("Retry") {
                                    Task { await connect() }
                                }
                            }
                            .authRow()
                        } else {
                            ProgressView()
                                .frame(maxWidth: .infinity)
                                .authRow()
                        }
                    }
                }

                VStack(alignment: .leading, spacing: Spacing.s) {
                    AuthCard {
                        TextField("Username", text: $username)
                            .textContentType(.username)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .submitLabel(.next)
                            .onSubmit { focusedField = .password }
                            .authFieldRow(.username, focus: $focusedField)
                        SecureField("Password", text: $password)
                            .textContentType(mode == .signIn ? .password : .newPassword)
                            .submitLabel(.go)
                            .onSubmit {
                                if canSubmit {
                                    Task { await submit() }
                                }
                            }
                            .authFieldRow(.password, focus: $focusedField)
                        if mode == .setup && model.status?.setupTokenRequired == true {
                            SecureField("Setup token", text: $setupToken)
                                .textContentType(.oneTimeCode)
                                .authFieldRow(.setupToken, focus: $focusedField)
                        }
                        if mode != .signIn {
                            VStack(alignment: .leading, spacing: Spacing.s) {
                                Text("Track")
                                    .font(.subheadline)
                                    .foregroundStyle(.secondary)
                                Picker("Track", selection: $tracks) {
                                    ForEach(Tracks.allCases, id: \.self) { choice in
                                        Text(choice.title).tag(choice)
                                    }
                                }
                                .pickerStyle(.segmented)
                            }
                            .authRow()
                        }
                    }

                    if model.status != nil, let error = model.lastError {
                        Text(error.message)
                            .foregroundStyle(ExpensesTheme.expense(for: scheme))
                            .padding(.horizontal, Spacing.l)
                    }
                }
            }
        } actions: {
            AuthPrimaryButton(title) {
                Task { await submit() }
            }
            .disabled(!canSubmit)

            if mode != .setup && model.status?.signupAllowed == true {
                AuthTextButton {
                    createsAccount.toggle()
                } label: {
                    Text(createsAccount ? AppLanguage.text("Sign in instead") : AppLanguage.text("Create account"))
                }
            }
        }
        .onAppear {
            server = model.baseURLString
        }
        // A rejected sign-in stays readable until the user edits what it rejected.
        .onChange(of: username) { model.lastError = nil }
        .onChange(of: password) { model.lastError = nil }
        // The server may have finished setup since its status was last read.
        .task {
            if model.status == nil {
                await checkStatus()
            } else {
                await model.refreshStatus()
            }
        }
    }

    private var trimmedSetupToken: String {
        setupToken.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    // A new address replaces the old server's session state, so it applies on submit only.
    private func connect() async {
        let address = server.trimmingCharacters(in: .whitespacesAndNewlines)
        if address != model.baseURLString {
            model.baseURLString = address
        }
        await checkStatus()
    }

    private func checkStatus() async {
        statusCheckFailed = false
        await model.testConnection()
        statusCheckFailed = model.status == nil
    }

    private func submit() async {
        if server.trimmingCharacters(in: .whitespacesAndNewlines) != model.baseURLString {
            await connect()
            guard model.status != nil else {
                return
            }
        }
        let name = username.trimmingCharacters(in: .whitespaces)
        let device = UIDevice.current.name
        switch mode {
        case .signIn:
            await model.login(username: name, password: password, deviceName: device)
        case .createAccount:
            await model.signup(username: name, password: password, deviceName: device, modules: tracks.modules)
        case .setup:
            await model.setup(username: name, password: password, deviceName: device, setupToken: trimmedSetupToken, modules: tracks.modules)
        }
    }
}
