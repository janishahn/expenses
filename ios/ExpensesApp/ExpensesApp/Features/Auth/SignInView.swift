import SwiftUI
import UIKit

struct SignInView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    @State private var server = ""
    @State private var username = ""
    @State private var password = ""
    @State private var setupToken = ""
    @State private var createsAccount = false
    @State private var tracks = Tracks.expenses
    @State private var statusCheckFailed = false
    @FocusState private var focusedField: Field?

    private enum Field {
        case server
        case username
        case password
        case setupToken
    }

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
            AppLanguage.text("Sign In")
        case .createAccount:
            AppLanguage.text("Create Account")
        case .setup:
            AppLanguage.text("Create the Admin Account")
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
                    HStack(spacing: 0) {
                        TextField("Server address", text: $server)
                            .keyboardType(.URL)
                            .textContentType(.URL)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .submitLabel(.go)
                            .onSubmit { Task { await connect() } }
                            .authFieldRow(.server, focus: $focusedField)
                        if model.status == nil {
                            Group {
                                if statusCheckFailed {
                                    Button {
                                        Task { await connect() }
                                    } label: {
                                        Label("Retry", systemImage: "arrow.clockwise")
                                            .expandedTouchArea()
                                    }
                                    .labelStyle(.iconOnly)
                                } else {
                                    ProgressView()
                                }
                            }
                            .padding(.trailing, Spacing.l)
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

                    Text(errorMessage ?? " ")
                        .foregroundStyle(ExpensesTheme.expense(for: scheme))
                        .padding(.horizontal, Spacing.l)
                        .accessibilityHidden(errorMessage == nil)
                }
            }
        } actions: {
            AuthPrimaryButton(title) {
                Task { await submit() }
            }
            .disabled(!canSubmit)

            if mode != .setup {
                let available = model.status?.signupAllowed == true
                AuthTextButton {
                    createsAccount.toggle()
                } label: {
                    Text(createsAccount ? AppLanguage.text("Sign In Instead") : AppLanguage.text("Create Account"))
                }
                .opacity(available ? 1 : 0)
                .disabled(!available)
                .accessibilityHidden(!available)
            }
        }
        .onAppear {
            server = model.baseURLString
        }
        .onChange(of: username) { model.lastError = nil }
        .onChange(of: password) { model.lastError = nil }
        .task {
            if model.status == nil {
                await checkStatus()
            } else {
                await model.refreshStatus()
            }
        }
    }

    private var errorMessage: String? {
        if model.status == nil {
            return statusCheckFailed ? AppLanguage.text("Can't reach this server") : nil
        }
        return model.lastError?.message
    }

    private var trimmedSetupToken: String {
        setupToken.trimmingCharacters(in: .whitespacesAndNewlines)
    }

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
