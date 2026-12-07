// Owner: A
import SwiftUI

/// Picks the ETF the return compares with, or none. The server fetches its prices back to the
/// first booking after it answers.
struct OverviewCompareSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss

    @State private var current: Result<PortfolioPreferences, APIErrorInfo>?
    @State private var choice = Choice.none
    @State private var isin = ""
    @State private var isinError: String?
    @State private var formError: String?
    @State private var working = false
    @State private var committed = 0

    private enum Choice: Hashable {
        case none
        case preset(String)
        case other
    }

    var body: some View {
        NavigationStack {
            Form {
                switch current {
                case nil:
                    LoadingStateSection(title: "Loading the comparison")
                case .failure(let error):
                    UnavailableStateSection(title: "Couldn't load the comparison", systemImage: "exclamationmark.triangle", message: error.message) {
                        await load()
                    }
                case .success:
                    Section {
                        Picker("ETF", selection: $choice) {
                            Text("None").tag(Choice.none)
                            ForEach(BenchmarkPreset.all) { preset in
                                Text(preset.label).tag(Choice.preset(preset.isin))
                            }
                            Text("Other ISIN…").tag(Choice.other)
                        }
                        .pickerStyle(.inline)
                        .labelsHidden()
                    }
                    .expensesRowBackground()

                    if choice == .other {
                        Section {
                            TextField("IE00B4L5Y983", text: $isin)
                                .textInputAutocapitalization(.characters)
                                .autocorrectionDisabled()
                                .accessibilityLabel("ISIN")
                                .onChange(of: isin) {
                                    isinError = nil
                                }
                                .fieldError(isinError)
                        } header: {
                            Text("ISIN")
                        }
                        .expensesRowBackground()
                    }

                    if let formError {
                        FieldError(formError)
                            .listRowBackground(Color.clear)
                    }
                }
            }
            .expensesScreenStyle()
            .navigationTitle("Compare With")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel", role: .cancel) {
                        dismiss()
                    }
                    .disabled(working)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save", role: .confirm) {
                        Task { await save() }
                    }
                    .disabled(working || (try? current?.get()) == nil)
                }
            }
        }
        .interactiveDismissDisabled(working)
        .sensoryFeedback(.success, trigger: committed)
        .task {
            await load()
        }
    }

    private func load() async {
        let result = await model.chart { try await $0.portfolioPreferences(token: $1) }
        guard !Task.isCancelled else {
            return
        }
        current = result
        if case .success(let preferences) = result, let benchmark = preferences.benchmark {
            if BenchmarkPreset.all.contains(where: { $0.isin == benchmark.isin }) {
                choice = .preset(benchmark.isin)
            } else {
                choice = .other
                isin = benchmark.isin
            }
        }
    }

    private func save() async {
        let benchmark: String?
        switch choice {
        case .none:
            benchmark = nil
        case .preset(let isin):
            benchmark = isin
        case .other:
            let trimmed = isin.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
            guard !trimmed.isEmpty else {
                isinError = "Enter an ISIN."
                return
            }
            benchmark = trimmed
        }
        formError = nil
        working = true
        defer { working = false }
        switch await model.savePreferences(PortfolioPreferencesUpdate(benchmarkISIN: .set(benchmark))) {
        case .success:
            committed += 1
            dismiss()
        case .failure(let error):
            formError = error.message
        }
    }
}

/// One target share per tag, together at most 100 %.
struct OverviewTargetsSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss

    let tags: [String]
    let targets: [PortfolioTagTarget]

    // Edited fields; the others show the saved target.
    @State private var drafts: [String: String] = [:]
    @State private var formError: String?
    @State private var working = false
    @State private var committed = 0

    var body: some View {
        let parsed = tags.map { tag in (tag: tag, bp: parse(draft(tag))) }
        let total = parsed.reduce(0) { $0 + ($1.bp ?? 0) }
        let invalid = parsed.contains { $0.bp == nil || $0.bp! > 10_000 }
        NavigationStack {
            Form {
                Section {
                    ForEach(tags, id: \.self) { tag in
                        let bp = parse(draft(tag))
                        HStack(spacing: Spacing.s) {
                            Text(tag)
                                .lineLimit(2)
                            Spacer(minLength: Spacing.m)
                            TextField("0", text: Binding(get: { draft(tag) }, set: { drafts[tag] = $0 }))
                                .keyboardType(.decimalPad)
                                .multilineTextAlignment(.trailing)
                                .monospacedDigit()
                                .fixedSize()
                                .accessibilityLabel("\(tag) target")
                            Text("%")
                                .foregroundStyle(.secondary)
                                .accessibilityHidden(true)
                        }
                        .fieldError(bp == nil || bp! > 10_000 ? "Enter a share from 0 to 100" : nil)
                    }
                    LabeledContent("Total") {
                        Text(AppFormatters.percent(Double(total) / 10_000))
                            .monospacedDigit()
                    }
                } footer: {
                    if total > 10_000 {
                        FieldError("Targets add up to more than 100 %")
                    }
                }
                .expensesRowBackground()

                if let formError {
                    FieldError(formError)
                        .listRowBackground(Color.clear)
                }
            }
            .expensesScreenStyle()
            .scrollDismissesKeyboard(.interactively)
            .navigationTitle("Targets")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    DiscardButton(hasChanges: !drafts.isEmpty)
                        .disabled(working)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save", role: .confirm) {
                        Task { await save(parsed) }
                    }
                    .disabled(working || drafts.isEmpty || invalid || total > 10_000)
                }
            }
        }
        .interactiveDismissDisabled(!drafts.isEmpty || working)
        .sensoryFeedback(.success, trigger: committed)
    }

    private func draft(_ tag: String) -> String {
        drafts[tag] ?? AppFormatters.scaledInput(targets.first { $0.tag == tag }?.targetBP ?? 0, places: 2)
    }

    // A percent with up to two decimals as basis points; an empty field is no target.
    private func parse(_ text: String) -> Int? {
        text.trimmingCharacters(in: .whitespaces).isEmpty ? 0 : AppFormatters.parseScaled(text, places: 2)
    }

    private func save(_ parsed: [(tag: String, bp: Int?)]) async {
        formError = nil
        working = true
        defer { working = false }
        let targets = parsed.compactMap { entry in entry.bp.flatMap { $0 > 0 ? PortfolioTagTarget(tag: entry.tag, targetBP: $0) : nil } }
        switch await model.portfolioWrite({ try await $0.replacePortfolioTagTargets(targets, token: $1) }) {
        case .success:
            committed += 1
            dismiss()
        case .failure(let error):
            formError = error.message
        }
    }
}

/// Every month's or year's gain and time-weighted return, newest first.
struct OverviewReturnsList: View {
    let route: OverviewReturnsRoute

    var body: some View {
        List {
            Section {
                ForEach(Array(route.periods.enumerated().reversed()), id: \.offset) { index, period in
                    // The latest period is in progress.
                    let title = index == route.periods.count - 1 ? "\(overviewPeriodTitle(period)) so far" : overviewPeriodTitle(period)
                    TrailingRow {
                        EmptyView()
                    } content: {
                        Text(title)
                    } trailing: {
                        GainText(period.gainCents)
                    } below: {
                        Group {
                            if let ttwror = period.ttwror {
                                PercentChangeText(ttwror)
                            } else {
                                Text("–")
                            }
                        }
                        .font(.subheadline)
                    }
                    .accessibilityElement(children: .combine)
                }
            }
            .expensesRowBackground()
        }
        .navigationTitle(route.by == .month ? "Returns by Month" : "Returns by Year")
        .navigationBarTitleDisplayMode(.inline)
        .expensesScreenStyle()
    }
}
