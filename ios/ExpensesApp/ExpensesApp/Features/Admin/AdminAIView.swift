import SwiftUI

struct AdminAIView: View {
    @Environment(AppModel.self) private var model

    @State private var stored: Result<AISettingsResponse, APIErrorInfo>?
    @State private var edits: [String: AIFeatureSettings] = [:]
    @State private var errors: [String: String] = [:]
    @State private var catalogs: [String: Result<[AIModelOption], APIErrorInfo>] = [:]
    @State private var saving = false

    private static let thinkingLevels = [
        ("auto", AppLanguage.text("Auto")), ("off", AppLanguage.text("Off")), ("low", AppLanguage.text("Low")), ("medium", AppLanguage.text("Medium")), ("high", AppLanguage.text("High")),
    ]

    var body: some View {
        List {
            switch stored {
            case nil:
                LoadingStateSection(title: AppLanguage.text("Loading AI settings"))
            case .failure(let error) where error.statusCode == 403:
                AdminUnlockSection(title: AppLanguage.text("Admin access expired")) {
                    await load()
                }
            case .failure(let error):
                UnavailableStateSection(title: AppLanguage.text("Couldn't load AI settings"), systemImage: "exclamationmark.triangle", message: error.message) {
                    await load()
                }
            case .success(let settings):
                if settings.backends.isEmpty {
                    Section {
                        Text("No AI backends are configured. Set EXPENSES_AI_BACKENDS on the server to turn on AI features.")
                            .foregroundStyle(.secondary)
                    }
                    .expensesRowBackground()
                }
                ForEach(settings.features) { feature in
                    featureSection(edits[feature.id] ?? feature, backends: settings.backends)
                }
            }
        }
        .navigationTitle("AI")
        .expensesScreenStyle()
        .task {
            await load()
        }
        .refreshable {
            await load()
        }
    }

    private func featureSection(_ feature: AIFeatureSettings, backends: [AIBackend]) -> some View {
        Section(feature.name) {
            Toggle("On", isOn: binding(feature, \.enabled))
                .disabled(!feature.enabled && (feature.backend.isEmpty || feature.model.isEmpty))

            Picker("Backend", selection: Binding(
                get: { feature.backend },
                set: { backend in
                    var next = feature
                    next.backend = backend
                    next.model = ""
                    if backend.isEmpty {
                        next.enabled = false
                    }
                    change(next)
                    Task { await loadModels() }
                }
            )) {
                Text("None").tag("")
                if !feature.backend.isEmpty && !backends.contains(where: { $0.name == feature.backend }) {
                    Text("\(feature.backend) (not configured)").tag(feature.backend)
                }
                ForEach(backends) { backend in
                    Text(backend.name).tag(backend.name)
                }
            }

            if !feature.backend.isEmpty {
                modelField(feature)
            }

            Picker("Thinking", selection: binding(feature, \.thinking)) {
                ForEach(Self.thinkingLevels, id: \.0) { level in
                    Text(level.1).tag(level.0)
                }
            }

            if let error = errors[feature.id] {
                FieldError(error)
                Button("Try Again") {
                    errors[feature.id] = nil
                    Task { await save() }
                }
            }
        }
        .pickerStyle(.menu)
        .expensesRowBackground()
    }

    @ViewBuilder
    private func modelField(_ feature: AIFeatureSettings) -> some View {
        switch catalogs[feature.backend] {
        case .success(let models) where !models.isEmpty:
            Picker("Model", selection: binding(feature, \.model)) {
                if feature.model.isEmpty {
                    Text("Choose a model").tag("")
                } else if !models.contains(where: { $0.id == feature.model }) {
                    Text("\(feature.model) (not in current list)").tag(feature.model)
                }
                ForEach(models) { option in
                    Text(option.name).tag(option.id)
                }
            }
        case .failure(let error):
            modelIDField(feature)
                .fieldError(AppLanguage.text("Couldn't list models: \(error.message) Enter a model ID instead."))
        case .success:
            modelIDField(feature)
        case nil:
            LabeledContent("Model") {
                ProgressView()
            }
        }
    }

    private func modelIDField(_ feature: AIFeatureSettings) -> some View {
        ModelIDField(model: feature.model) { entered in
            guard var next = shown(feature.id), next.backend == feature.backend else {
                return
            }
            next.model = entered
            change(next)
        }
        .id(feature.backend)
    }

    private func binding<Value>(_ feature: AIFeatureSettings, _ field: WritableKeyPath<AIFeatureSettings, Value>) -> Binding<Value> {
        Binding(
            get: { feature[keyPath: field] },
            set: { value in
                var next = shown(feature.id) ?? feature
                next[keyPath: field] = value
                change(next)
            }
        )
    }

    private func shown(_ id: String) -> AIFeatureSettings? {
        edits[id] ?? (try? stored?.get())?.features.first { $0.id == id }
    }

    private func change(_ feature: AIFeatureSettings) {
        edits[feature.id] = feature
        errors[feature.id] = nil
        Task { await save() }
    }

    private func load() async {
        let result = await model.chart { try await $0.adminAISettings(token: $1) }
        guard !Task.isCancelled else {
            return
        }
        stored = result
        if case .success = result {
            errors = [:]
            Task { await save() }
            catalogs = [:]
            await loadModels()
        }
    }

    private func loadModels() async {
        guard case .success(let settings) = stored else {
            return
        }
        for backend in Set(settings.features.map { (edits[$0.id] ?? $0).backend }) where !backend.isEmpty && catalogs[backend] == nil {
            let result = await model.chart { try await $0.adminAIModels(backend: backend, token: $1) }
            guard !Task.isCancelled else {
                return
            }
            catalogs[backend] = result.map(\.models)
        }
    }

    private func save() async {
        guard !saving else {
            return
        }
        saving = true
        defer { saving = false }
        while let feature = edits.values.first(where: { errors[$0.id] == nil && !$0.needsModel }) {
            switch await model.chart({ try await $0.saveAdminAISettings([feature], token: $1) }) {
            case .success(let settings):
                stored = .success(settings)
                if edits[feature.id] == feature {
                    edits[feature.id] = nil
                }
                await model.refreshStatus()
            case .failure(let error) where error.statusCode == 403:
                stored = .failure(error)
                return
            case .failure(let error):
                if edits[feature.id] == feature {
                    errors[feature.id] = error.message
                }
            }
        }
    }
}

private struct ModelIDField: View {
    @State private var draft = ""
    @FocusState private var focused: Bool

    let model: String
    let commit: (String) -> Void

    var body: some View {
        TextField("Model ID", text: $draft)
            .textInputAutocapitalization(.never)
            .autocorrectionDisabled()
            .submitLabel(.done)
            .focused($focused)
            .onChange(of: model, initial: true) {
                if !focused {
                    draft = model
                }
            }
            .onChange(of: focused) {
                if !focused {
                    save()
                }
            }
            .onDisappear(perform: save)
    }

    private func save() {
        draft = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        if draft != model {
            commit(draft)
        }
    }
}
