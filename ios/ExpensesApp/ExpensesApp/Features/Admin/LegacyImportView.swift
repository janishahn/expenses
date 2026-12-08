import SwiftUI

/// A database from the earlier app: read, mapped to categories, then imported.
struct LegacyImportView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme

    @State private var choosingFile = false
    @State private var fileName: String?
    @State private var preview: LegacySQLitePreviewResponse?
    @State private var reading = false
    @State private var importing = false
    @State private var confirmingImport = false
    @State private var error: String?
    @State private var imported: [String: Int]?
    @State private var importRecurringRules = true
    @State private var recurringAutoPost = false
    @State private var linkRecurringTransactions = true
    @State private var preserveTimeInTitle = false
    // "discard", "create", or "existing:<category id>" for each mapping row.
    @State private var mapping: [Int: String] = [:]

    var body: some View {
        List {
            Section("Database") {
                Button {
                    choosingFile = true
                } label: {
                    HStack {
                        Label(fileName ?? AppLanguage.text("Choose database file"), systemImage: "doc.badge.plus")
                        Spacer()
                        if reading {
                            ProgressView()
                        }
                    }
                }
                .disabled(reading || importing)
                if let error {
                    FieldError(error)
                }
                if let imported {
                    Label {
                        Text(Self.resultText(imported))
                    } icon: {
                        Image(systemName: "checkmark.circle")
                            .foregroundStyle(ExpensesTheme.income(for: scheme))
                    }
                }
            }
            .expensesRowBackground()

            if let preview {
                previewSections(preview)
            }
        }
        .navigationTitle("Legacy SQLite Import")
        .expensesScreenStyle()
        .toolbar {
            if preview != nil {
                ToolbarItem(placement: .confirmationAction) {
                    Button(importing ? AppLanguage.text("Importing…") : AppLanguage.text("Import")) {
                        confirmingImport = true
                    }
                    .disabled(importing)
                }
            }
        }
        .fileImporter(isPresented: $choosingFile, allowedContentTypes: [.data]) { result in
            switch result {
            case let .success(url):
                Task { await read(url) }
            case let .failure(failure):
                error = failure.localizedDescription
            }
        }
        .alert(importTitle, isPresented: $confirmingImport) {
            Button("Cancel", role: .cancel) {}
            Button("Import") {
                Task { await commit() }
            }
        } message: {
            Text("Running the import again can duplicate one-time transactions.")
        }
    }

    @ViewBuilder
    private func previewSections(_ preview: LegacySQLitePreviewResponse) -> some View {
        let data = preview.preview
        Section {
            MetricGrid {
                GridRow {
                    Metric(AppLanguage.text("Transactions")) {
                        Text(data.transactionsCount.formatted(.number.locale(AppLanguage.locale)))
                    } detail: {
                        if data.nonMidnightTransactionTimes > 0 {
                            Text("\(data.nonMidnightTransactionTimes.formatted(.number.locale(AppLanguage.locale))) with a time of day")
                        }
                    }
                    Metric(AppLanguage.text("Recurring rules")) {
                        Text(data.recurringCount.formatted(.number.locale(AppLanguage.locale)))
                    } detail: {}
                }
                GridRow {
                    Metric(AppLanguage.text("Dates")) {
                        Text(data.minTransactionDate.map(day) ?? AppLanguage.text("None"))
                    } detail: {
                        if let last = data.maxTransactionDate, last != data.minTransactionDate {
                            Text("to \(day(last))")
                        }
                    }
                    Metric(AppLanguage.text("Categories")) {
                        Text(data.mappingRows.count.formatted(.number.locale(AppLanguage.locale)))
                    } detail: {}
                }
            }
            .monospacedDigit()
            .padding(.vertical, Spacing.s)
        }
        .expensesRowBackground()

        if !data.warnings.isEmpty {
            Section("Warnings") {
                ForEach(data.warnings, id: \.self) { warning in
                    Label(warning, systemImage: "exclamationmark.triangle")
                        .foregroundStyle(ExpensesTheme.expense(for: scheme))
                }
            }
            .expensesRowBackground()
        }

        Section("Options") {
            Toggle("Import recurring rules", isOn: $importRecurringRules)
            Toggle("Post imported rules automatically", isOn: $recurringAutoPost)
                .disabled(!importRecurringRules)
            Toggle("Link “(Recurring)” transactions to rules", isOn: $linkRecurringTransactions)
                .disabled(!importRecurringRules)
            Toggle("Add the time of day to titles", isOn: $preserveTimeInTitle)
        }
        .expensesRowBackground()

        Section("Category mapping") {
            ForEach(data.mappingRows) { row in
                Picker(selection: binding(row)) {
                    Text("Discard all").tag("discard")
                    Text("Create “\(row.legacyCategory)”").tag("create")
                    ForEach(preview.categories.filter { $0.type == row.legacyType }) { category in
                        Text(category.id == row.suggestedCategoryID ? AppLanguage.text("\(category.name.categoryDisplayName) (suggested)") : category.name.categoryDisplayName)
                            .tag("existing:\(category.id)")
                    }
                } label: {
                    Text(row.legacyCategory)
                    Text("\(row.transactionCount.formatted(.number.locale(AppLanguage.locale))) \(row.legacyType == "income" ? "income" : "expense") \(row.transactionCount == 1 ? "transaction" : "transactions")")
                } currentValueLabel: {
                    Text(target(row, in: preview.categories))
                }
                .pickerStyle(.menu)
            }
        }
        .expensesRowBackground()

        if !data.recurringRows.isEmpty {
            Section("Recurring rules") {
                ForEach(data.recurringRows) { row in
                    HStack(alignment: .firstTextBaseline) {
                        VStack(alignment: .leading, spacing: Spacing.xxs) {
                            Text(row.description)
                            Text(recurringDetail(row))
                                .font(.subheadline)
                                .foregroundStyle(.secondary)
                        }
                        Spacer(minLength: 8)
                        AmountText(row.amountCents, signed: row.legacyType == "income")
                            .foregroundStyle(row.legacyType == "income" ? ExpensesTheme.income(for: scheme) : .primary)
                            .fixedSize()
                    }
                }
            }
            .expensesRowBackground()
        }
    }

    // The row's target, short enough to sit beside the category name.
    private func target(_ row: LegacySQLiteMappingRow, in categories: [LegacySQLiteCategory]) -> String {
        switch mapping[row.idx] ?? "create" {
        case "discard":
            AppLanguage.text("Discard")
        case "create":
            AppLanguage.text("New category")
        case let value:
            categories.first { "existing:\($0.id)" == value }?.name.categoryDisplayName ?? AppLanguage.text("New category")
        }
    }

    private var importTitle: String {
        let count = preview?.preview.transactionsCount ?? 0
        return count == 1 ? AppLanguage.text("Import 1 transaction?") : AppLanguage.text("Import \(count.formatted(.number.locale(AppLanguage.locale))) transactions?")
    }

    /// "Imported 4 transactions and 2 recurring rules.", plus a sentence for what was left out, only when something was.
    private static func resultText(_ counts: [String: Int]) -> String {
        func phrase(_ key: String, _ one: String, _ many: String) -> String? {
            let count = counts[key] ?? 0
            return count == 0 ? nil : "\(count.formatted(.number.locale(AppLanguage.locale))) \(count == 1 ? one : many)"
        }
        let transactions = counts["inserted_transactions"] ?? 0
        let imported = ["\(transactions.formatted(.number.locale(AppLanguage.locale))) \(transactions == 1 ? "transaction" : "transactions")",
                        phrase("imported_recurring_rules", AppLanguage.text("recurring rule"), AppLanguage.text("recurring rules"))].compactMap { $0 }
        let discarded = [phrase("discarded_transactions", "transaction", "transactions"),
                         phrase("discarded_recurring_rules", AppLanguage.text("recurring rule"), AppLanguage.text("recurring rules"))].compactMap { $0 }
        let leftOut = [discarded.isEmpty ? nil : "discarded \(discarded.joined(separator: " and "))",
                       phrase("skipped_recurring_duplicates", AppLanguage.text("duplicate transaction"), AppLanguage.text("duplicate transactions")).map { "skipped \($0)" }].compactMap { $0 }
        let first = AppLanguage.text("Imported \(imported.joined(separator: " and ")).")
        guard !leftOut.isEmpty else { return first }
        let second = leftOut.joined(separator: " and ")
        return "\(first) \(second.prefix(1).uppercased())\(second.dropFirst())."
    }

    private func binding(_ row: LegacySQLiteMappingRow) -> Binding<String> {
        Binding(get: { mapping[row.idx] ?? "create" }, set: { mapping[row.idx] = $0 })
    }

    // Days decode as UTC midnight.
    private func day(_ date: Date) -> String {
        AppFormatters.shortDay(AppFormatters.localDay(date))
    }

    /// "Next 1 Jan, then every month". This preview checks schedules, so the category stays out.
    private func recurringDetail(_ row: LegacySQLiteRecurringRow) -> String {
        let type = row.recurrenceType.lowercased()
        let unit: IntervalUnit? = switch type {
        case "daily": .day
        case "weekly": .week
        case "monthly": .month
        case "yearly": .year
        default: IntervalUnit(rawValue: type)
        }
        let repeats = unit?.repeats(row.interval) ?? row.recurrenceType
        guard let next = row.computedNextOccurrence else {
            return repeats.prefix(1).uppercased() + repeats.dropFirst()
        }
        return AppLanguage.text("Next \(day(next)), then \(repeats.prefix(1).lowercased() + repeats.dropFirst())")
    }

    private func read(_ url: URL) async {
        error = nil
        imported = nil
        preview = nil
        fileName = url.lastPathComponent
        reading = true
        defer { reading = false }
        guard let loaded = await model.previewLegacySQLite(fileURL: url) else {
            error = model.lastError?.message ?? AppLanguage.text("Couldn't read the database.")
            return
        }
        importRecurringRules = loaded.preview.recurringCount > 0
        recurringAutoPost = false
        linkRecurringTransactions = true
        preserveTimeInTitle = loaded.preview.nonMidnightTransactionTimes > 0
        mapping = Dictionary(uniqueKeysWithValues: loaded.preview.mappingRows.map { row in
            (row.idx, row.suggestedCategoryID.map { "existing:\($0)" } ?? "create")
        })
        preview = loaded
    }

    private func commit() async {
        guard let preview else {
            return
        }
        error = nil
        importing = true
        defer { importing = false }
        let request = LegacySQLiteCommitRequest(
            token: preview.token,
            options: LegacySQLiteImportOptions(
                importRecurringRules: importRecurringRules,
                recurringAutoPost: recurringAutoPost,
                linkRecurringTransactions: linkRecurringTransactions,
                preserveTimeInTitle: preserveTimeInTitle
            ),
            mappingTargets: preview.preview.mappingRows.map { row in
                let value = mapping[row.idx] ?? "create"
                let existingID = value.hasPrefix("existing:") ? Int(value.dropFirst("existing:".count)) : nil
                return LegacySQLiteMappingTarget(
                    legacyType: row.legacyType,
                    legacyCategory: row.legacyCategory,
                    target: existingID != nil ? "existing" : value,
                    existingCategoryID: existingID
                )
            }
        )
        guard let response = await model.commitLegacySQLite(request) else {
            error = model.lastError?.message ?? AppLanguage.text("Couldn't import the database.")
            return
        }
        imported = response.result
        fileName = nil
        self.preview = nil
    }
}
