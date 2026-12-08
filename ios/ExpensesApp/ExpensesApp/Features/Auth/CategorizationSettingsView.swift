import SwiftUI

/// Automatic categorization. Both settings save as soon as they change; a failed save
/// keeps the entered value next to the error.
struct CategorizationSettingsView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme

    @State private var enteredEnabled: Bool?
    @State private var enteredThreshold: Double?
    @State private var saving = false
    @State private var error: String?
    @State private var choosingThreshold = false
    @State private var loadError: String?

    var body: some View {
        List {
            if let settings = model.settings?.autoCategorization {
                let threshold = enteredThreshold ?? settings.threshold
                Section {
                    Toggle("Categorize new expenses", isOn: Binding(
                        get: { enteredEnabled ?? settings.enabled },
                        set: { enabled in
                            enteredEnabled = enabled
                            Task { await save(settings) }
                        }
                    ))

                    if settings.enabled {
                        status(settings)
                    }

                    Button {
                        choosingThreshold = true
                    } label: {
                        LabeledContent("Minimum confidence") {
                            Text(AppFormatters.percent(threshold, decimals: 2))
                                .monospacedDigit()
                                .foregroundStyle(.primary)
                        }
                    }
                    .tint(.primary)
                    .popover(isPresented: $choosingThreshold) {
                        let shown = (threshold * 100).formatted(.number.locale(AppLanguage.locale).precision(.fractionLength(0...2)).grouping(.never))
                        ValuePopover(
                            title: AppLanguage.text("Minimum confidence"),
                            text: shown,
                            keyboard: .numberPad,
                            confirm: AppLanguage.text("Save")
                        ) { raw in
                            // The server may hold a fractional value; leaving it unchanged keeps it.
                            if raw.trimmingCharacters(in: .whitespaces) == shown {
                                if error != nil {
                                    enteredThreshold = threshold
                                    Task { await save(settings) }
                                }
                                return nil
                            }
                            guard let percent = Int(raw.trimmingCharacters(in: .whitespaces)), (0...100).contains(percent) else {
                                return AppLanguage.text("Enter a whole number from 0 to 100.")
                            }
                            if Double(percent) / 100 != threshold || error != nil {
                                enteredThreshold = Double(percent) / 100
                                Task { await save(settings) }
                            }
                            return nil
                        }
                    }

                    if let error {
                        FieldError(error)
                    }
                }
                .disabled(saving)
                .expensesRowBackground()
            } else if let loadError {
                UnavailableStateSection(title: AppLanguage.text("Couldn't load categorization"), systemImage: "exclamationmark.triangle", message: loadError) {
                    await load()
                }
            } else {
                LoadingStateSection(title: AppLanguage.text("Loading categorization"))
            }
        }
        .navigationTitle("Categorization")
        .expensesScreenStyle()
        .task {
            await load()
        }
        .refreshable {
            await load()
        }
        // Training takes seconds; the status follows it until it settles.
        .task(id: training) {
            while training {
                try? await Task.sleep(for: .seconds(2))
                if Task.isCancelled {
                    return
                }
                await model.loadAccountSettings()
            }
        }
    }

    private var training: Bool {
        guard let settings = model.settings?.autoCategorization else {
            return false
        }
        return settings.enabled && settings.trainingStatus == .training
    }

    private func status(_ settings: AutoCategorizationSettings) -> some View {
        let trainedDay = settings.trainedAt.map { AppFormatters.day($0) }
        let requirement = AppLanguage.text("Needs \(settings.minHistory) categorized expenses with titles in 2 categories")
        return Group {
            switch settings.trainingStatus {
            case .ready:
                Label {
                    facts(AppLanguage.text("Active"), settings.trainedAt.map { AppLanguage.text("Trained \(AppFormatters.dateTime($0))") })
                } icon: {
                    Image(systemName: "checkmark.circle")
                        .foregroundStyle(ExpensesTheme.income(for: scheme))
                }
            case .training:
                Label {
                    facts(trainedDay == nil ? AppLanguage.text("Training") : AppLanguage.text("Retraining"))
                } icon: {
                    // A spinner has no text baseline; centre it on the first line's letters.
                    ProgressView()
                        .alignmentGuide(.firstTextBaseline) { $0[VerticalAlignment.center] + 5 }
                }
            case .insufficientData:
                Label {
                    facts(AppLanguage.text("Not enough history"), requirement, trainedDay.map { AppLanguage.text("Using the model from \($0)") })
                } icon: {
                    Image(systemName: "exclamationmark.circle")
                }
            case .failed:
                Label {
                    facts(AppLanguage.text("Training failed"), trainedDay.map { AppLanguage.text("Using the model from \($0)") } ?? AppLanguage.text("Retries at the next weekly check"))
                } icon: {
                    Image(systemName: "exclamationmark.triangle")
                        .foregroundStyle(ExpensesTheme.expense(for: scheme))
                }
            case .untrained:
                // A status line, so it reads as a sentence.
                // ast-grep-ignore: ios-title-case
                Label("Waiting for the first training", systemImage: "hourglass")
                    .foregroundStyle(.secondary)
            }
        }
        .labelStyle(FirstLineLabelStyle())
        .font(.subheadline)
    }

    /// The state, then one muted line for each fact about it.
    private func facts(_ state: String, _ lines: String?...) -> some View {
        VStack(alignment: .leading, spacing: Spacing.xxs) {
            Text(state)
            ForEach(lines.compactMap { $0 }, id: \.self) { line in
                Text(line)
                    .foregroundStyle(.secondary)
            }
        }
    }

    private func load() async {
        await model.loadAccountSettings()
        loadError = model.settings == nil ? model.lastError?.message ?? AppLanguage.text("The server didn't respond.") : nil
    }

    private func save(_ settings: AutoCategorizationSettings) async {
        error = nil
        saving = true
        defer { saving = false }
        if await model.saveAutoCategorization(
            enabled: enteredEnabled ?? settings.enabled,
            threshold: enteredThreshold ?? settings.threshold
        ) {
            enteredEnabled = nil
            enteredThreshold = nil
        } else {
            error = model.lastError?.message ?? AppLanguage.text("Couldn't save automatic categorization.")
        }
    }
}

/// A label whose icon stays beside the first line when the title runs to several lines.
private struct FirstLineLabelStyle: LabelStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: Spacing.m) {
            configuration.icon
                .glyphColumn()
            configuration.title
        }
    }
}
