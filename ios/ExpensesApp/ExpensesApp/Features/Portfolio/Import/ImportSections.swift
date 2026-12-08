// Owner: D
import SwiftUI

private let previewRows = 3
private let previewErrors = 5

func importedBookingCount(_ count: Int) -> String {
    count == 1 ? AppLanguage.text("1 booking") : AppLanguage.text("\(count.formatted(.number.locale(AppLanguage.locale))) bookings")
}

/// "2 ZIP archives and 5 PDFs", or the CSV file's name.
func importFilesLabel(_ files: [PortfolioImportFile]) -> String {
    let csv = files.filter { $0.name.lowercased().hasSuffix(".csv") }
    let zips = files.filter { $0.name.lowercased().hasSuffix(".zip") }.count
    let pdfs = files.count - csv.count - zips
    let parts = csv.map(\.name) + [
        zips > 0 ? (zips == 1 ? AppLanguage.text("1 ZIP archive") : AppLanguage.text("\((zips).formatted(.number.locale(AppLanguage.locale))) ZIP archives")) : nil,
        pdfs > 0 ? (pdfs == 1 ? AppLanguage.text("1 PDF") : AppLanguage.text("\((pdfs).formatted(.number.locale(AppLanguage.locale))) PDFs")) : nil,
    ].compactMap { $0 }
    return importList(parts)
}

/// "a, b and c".
private func importList(_ parts: [String]) -> String {
    AppFormatters.list(parts)
}

/// "Imported 3 bookings, skipped 1 already imported and 2 files".
func importedMessage(_ result: PortfolioImportResult) -> String {
    let skipped = [
        result.duplicateCount > 0 ? AppLanguage.text("\(result.duplicateCount.formatted(.number.locale(AppLanguage.locale))) already imported") : nil,
        result.matchedCount > 0 ? AppLanguage.text("\(result.matchedCount.formatted(.number.locale(AppLanguage.locale))) already booked") : nil,
        result.skipped.isEmpty ? nil : (result.skipped.count == 1 ? AppLanguage.text("1 file") : AppLanguage.text("\((result.skipped.count).formatted(.number.locale(AppLanguage.locale))) files")),
    ].compactMap { $0 }
    let bookings = importedBookingCount(result.importedCount)
    let imported = if !result.holdingsImported {
        bookings
    } else if result.importedCount > 0 {
        AppLanguage.text("holdings and \(bookings)")
    } else {
        AppLanguage.text("holdings")
    }
    // Holdings alone are a complete start; statements can add the history before them later.
    if result.holdingsImported && result.importedCount == 0 && skipped.isEmpty && result.depotCreated {
        return AppLanguage.text("Imported holdings. Add order statements any time for the history before them.")
    }
    if skipped.isEmpty {
        return AppLanguage.text("Imported \(imported)")
    }
    return AppLanguage.text("Imported \(imported), skipped \(importList(skipped))")
}

/// The first and last day the files' bookings fall on.
func importDates(_ preview: PortfolioImportPreview) -> String? {
    let days = preview.rows.map(\.occurredOn)
    guard let first = days.min(), let last = days.max() else {
        return nil
    }
    return AppFormatters.dateRange(first, last)
}

/// A line of the preview or result: a warning, an ok, or a plain or muted note.
struct ImportLine: View {
    enum Tone {
        case bad
        case ok
        case ink
        case muted
    }

    @Environment(\.colorScheme) private var scheme

    let text: String
    var tone = Tone.muted

    var body: some View {
        switch tone {
        case .bad:
            Label {
                Text(text)
            } icon: {
                Image(systemName: "exclamationmark.triangle.fill")
                    .foregroundStyle(ExpensesTheme.expense(for: scheme))
            }
        case .ok:
            Label {
                Text(text)
            } icon: {
                Image(systemName: "checkmark.circle.fill")
                    .foregroundStyle(ExpensesTheme.income(for: scheme))
            }
        case .ink:
            Text(text)
        case .muted:
            Text(text)
                .foregroundStyle(.secondary)
        }
    }
}

/// The files an upload leaves out: another depot's documents as one line per depot, the others
/// with their reasons (the first five, then Show More), and documents without bookings as one
/// count.
struct ImportSkippedLines: View {
    @State private var showsAll = false

    let preview: PortfolioImportPreview

    var body: some View {
        let skipped = showsAll ? preview.skipped : Array(preview.skipped.prefix(previewErrors))
        ForEach(preview.otherDepots, id: \.numberEnding) { other in
            ImportLine(
                text: other.documentCount == 1 ? AppLanguage.text("1 document belongs to another depot (\(other.numberEnding))") : AppLanguage.text("\(other.documentCount.formatted(.number.locale(AppLanguage.locale))) documents belong to another depot (\(other.numberEnding))"),
                tone: .bad
            )
        }
        ForEach(Array(skipped.enumerated()), id: \.offset) { _, document in
            ImportLine(text: "\(document.fileName): \(document.reason)", tone: .bad)
        }
        if preview.skipped.count > skipped.count {
            Button("Show \((preview.skipped.count - skipped.count == 1 ? AppLanguage.text("1 more skipped file") : AppLanguage.text("\((preview.skipped.count - skipped.count).formatted(.number.locale(AppLanguage.locale))) more skipped files")))") {
                showsAll = true
            }
        }
        if preview.notBookingCount > 0 {
            ImportLine(text: AppLanguage.text("Skipped \((preview.notBookingCount == 1 ? AppLanguage.text("1 document") : AppLanguage.text("\((preview.notBookingCount).formatted(.number.locale(AppLanguage.locale))) documents"))) without bookings, such as account statements"))
        }
    }
}

/// The entries the ledger will derive once imported: differences and missing shares as body
/// text, since they will ask for attention on Activity, starting balances muted.
struct ImportDerivedLines: View {
    let derived: PortfolioImportDerived

    var body: some View {
        if derived.differences > 0 {
            ImportLine(
                text: derived.differences == 1 ? AppLanguage.text("1 holding differs from your bookings") : AppLanguage.text("\(derived.differences.formatted(.number.locale(AppLanguage.locale))) holdings differ from your bookings"),
                tone: .ink
            )
        }
        if derived.missingShares > 0 {
            ImportLine(
                text: derived.missingShares == 1 ? AppLanguage.text("1 booking has missing shares") : AppLanguage.text("\(derived.missingShares.formatted(.number.locale(AppLanguage.locale))) bookings have missing shares"),
                tone: .ink
            )
        }
        if derived.startingBalances > 0 {
            ImportLine(
                text: derived.startingBalances == 1
                    ? AppLanguage.text("1 security starts from the holdings file")
                    : AppLanguage.text("\(derived.startingBalances.formatted(.number.locale(AppLanguage.locale))) securities start from the holdings file")
            )
        }
    }
}

extension PortfolioImportDerived {
    var isEmpty: Bool {
        differences == 0 && missingShares == 0 && startingBalances == 0
    }
}

/// A booking the files hold: its security, what happened and when, and its amount.
struct ImportBookingRow: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme

    let row: PortfolioImportRow
    /// Booked securities' names by ISIN.
    let names: [String: String]

    var body: some View {
        TrailingRow {
            EmptyView()
        } content: {
            Text(row.isin.map { names[$0] ?? $0 } ?? AppLanguage.text("No security"))
        } trailing: {
            amount
        } below: {
            Text(event)
                .font(.subheadline)
                .foregroundStyle(.secondary)
        }
        .accessibilityElement(children: .combine)
    }

    // "Buy 2 × 115,40 € on 3 Nov", or "Buy 2 shares on 3 Nov" while amounts are hidden.
    private var event: String {
        var text = row.kind.label
        if let quantity = row.quantityE8, let price = row.priceMicros {
            let shares = AppFormatters.shares(quantity)
            text += model.amountsHidden ? " \(shares) shares" : " \(shares) × \(AppFormatters.price(price))"
        }
        return "\(text) on \(AppFormatters.portfolioShortDate(row.occurredOn))"
    }

    // Paid out is ink without a sign, received is green with a plus; a split names its
    // ratio and a transfer its shares.
    @ViewBuilder
    private var amount: some View {
        if row.netCents < 0 {
            AmountText(-row.netCents)
        } else if row.netCents > 0 {
            AmountText(row.netCents, signed: true)
                .foregroundStyle(ExpensesTheme.income(for: scheme))
        } else if let quantity = row.quantityE8 {
            Text("\(row.kind == .transferOut ? "\u{2212}" : "+")\(AppFormatters.shares(quantity)) shares")
                .monospacedDigit()
        }
    }
}

/// A position of the bank's holdings file: the name found for its ISIN, else the file's
/// (wrapped, never cut), its cost, and its shares below. Without an ISIN, its WKN and an
/// ISIN field follow in the same row, so each holding reads as one.
struct ImportHoldingRow: View {
    let holding: PortfolioImportHolding
    @Binding var typed: String
    let disabled: Bool

    var body: some View {
        TrailingRow {
            EmptyView()
        } content: {
            Text(holding.resolvedName ?? holding.fileName)
                .lineLimit(nil)
        } trailing: {
            AmountText(holding.costCents)
        } below: {
            VStack(alignment: .leading, spacing: Spacing.s) {
                Text("\(AppFormatters.shares(holding.quantityE8)) shares at cost")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                if holding.isin == nil {
                    LabeledContent("WKN", value: holding.wkn)
                    LabeledContent {
                        TextField("Required", text: Binding(
                            get: { typed },
                            // Not cut to 12 characters: a field whose value stays the same keeps
                            // showing what was typed. Import waits for a valid ISIN instead.
                            set: { typed = $0.trimmingCharacters(in: .whitespaces).uppercased() }
                        ))
                        .multilineTextAlignment(.trailing)
                        .textInputAutocapitalization(.characters)
                        .autocorrectionDisabled()
                        .disabled(disabled)
                        .accessibilityLabel("ISIN of \(holding.fileName)")
                    } label: {
                        Text("ISIN")
                    }
                }
            }
        }
        // The ISIN field stays its own element.
        .accessibilityElement(children: holding.isin == nil ? .contain : .combine)
    }
}

/// Why holdings lack an ISIN: Consorsbank failed to answer, which may pass on another try, or
/// it doesn't know the WKN, so only the user can enter it.
struct ImportISINLookupLines: View {
    let positions: [PortfolioImportHolding]
    let disabled: Bool
    let retry: () -> Void

    var body: some View {
        let unreachable = positions.filter { $0.isinLookup == .unreachable }.count
        let unknown = positions.filter { $0.isinLookup == .unknown }.count
        if unreachable > 0 {
            ImportLine(text: AppLanguage.text("Consorsbank didn't answer for \((unreachable == 1 ? AppLanguage.text("1 security") : AppLanguage.text("\((unreachable).formatted(.number.locale(AppLanguage.locale))) securities")))"), tone: .bad)
            Button("Try Again", action: retry)
                .buttonStyle(.bordered)
                .controlSize(.small)
                .disabled(disabled)
        }
        if unknown > 0 {
            ImportLine(
                text: unknown == 1
                    ? AppLanguage.text("Consorsbank doesn't know 1 WKN. Enter its ISIN from a statement.")
                    : AppLanguage.text("Consorsbank doesn't know \(unknown.formatted(.number.locale(AppLanguage.locale))) WKNs. Enter their ISINs from a statement."),
                tone: .ink
            )
        }
    }
}

/// What an upload holds: the depot number its documents name, the files and their dates, new
/// and already imported counts, errors that block the import, the files skipped and why, the
/// holdings with ISIN fields where none was found, the first new bookings, then every row that
/// repeats a booking the depot holds from another source, which the import skips.
struct ImportPreviewSections: View {
    let preview: PortfolioImportPreview
    let files: [PortfolioImportFile]
    let names: [String: String]
    @Binding var typed: [String: String]
    /// While a request runs.
    let disabled: Bool
    let retry: () -> Void
    /// Nil when there is nothing new to import, as Choose Other Files is then the main action.
    let chooseOther: (() -> Void)?

    var body: some View {
        let blocked = !preview.errors.isEmpty
        let fresh = preview.rows.filter { !$0.duplicate && $0.matchesTransactionID == nil }
        let booked = preview.rows.filter { $0.matchesTransactionID != nil }
        // Said once, by the line below the files.
        let allImported = !blocked && fresh.isEmpty && preview.duplicateCount > 0 && booked.isEmpty

        Section {
            if let ending = preview.depot.numberEnding {
                LabeledContent("Depot number", value: ending)
            }
            LabeledContent("Files", value: importFilesLabel(files))
            if let dates = importDates(preview) {
                LabeledContent("Dates", value: dates)
            }
            if !blocked {
                if preview.duplicateCount > 0 && !allImported {
                    LabeledContent("Already imported", value: preview.duplicateCount.formatted(.number.locale(AppLanguage.locale)))
                }
                if preview.matchedCount > 0 {
                    LabeledContent("Already booked", value: preview.matchedCount.formatted(.number.locale(AppLanguage.locale)))
                }
            }
            if let chooseOther {
                Button("Choose Other Files", systemImage: "folder", action: chooseOther)
                    .disabled(disabled)
            }
        }
        .expensesRowBackground()

        let derived = blocked ? nil : preview.derived.flatMap { $0.isEmpty ? nil : $0 }
        let alreadyHeld = preview.holdings?.alreadyImported == true
        if blocked || !preview.skipped.isEmpty || !preview.otherDepots.isEmpty || preview.notBookingCount > 0 || derived != nil || alreadyHeld {
            Section {
                ForEach(Array(preview.errors.prefix(previewErrors).enumerated()), id: \.offset) { _, message in
                    ImportLine(text: message, tone: .bad)
                }
                if preview.errors.count > previewErrors {
                    ImportLine(text: (preview.errors.count - previewErrors == 1 ? AppLanguage.text("1 more problem") : AppLanguage.text("\((preview.errors.count - previewErrors).formatted(.number.locale(AppLanguage.locale))) more problems")))
                }
                ImportSkippedLines(preview: preview)
                if let derived {
                    ImportDerivedLines(derived: derived)
                }
                if alreadyHeld {
                    ImportLine(text: AppLanguage.text("These holdings were imported before."))
                }
            }
            .expensesRowBackground()
        }

        if let holdings = preview.holdings, !holdings.alreadyImported, !blocked {
            if holdings.positions.contains(where: { $0.isinLookup != .found }) {
                Section {
                    ImportISINLookupLines(positions: holdings.positions, disabled: disabled, retry: retry)
                }
                .expensesRowBackground()
            }
            Section {
                ForEach(holdings.positions, id: \.wkn) { holding in
                    ImportHoldingRow(
                        holding: holding,
                        typed: Binding(get: { typed[holding.wkn] ?? "" }, set: { typed[holding.wkn] = $0 }),
                        disabled: disabled
                    )
                }
            } header: {
                ImportBandHeader(title: AppLanguage.text("Holdings on \(AppFormatters.portfolioDate(holdings.takenOn))"), count: holdings.positions.count)
            }
            .expensesRowBackground()
        }

        if !blocked {
            if !fresh.isEmpty {
                Section {
                    ForEach(Array(fresh.prefix(previewRows).enumerated()), id: \.offset) { _, row in
                        ImportBookingRow(row: row, names: names)
                    }
                    if fresh.count > previewRows {
                        ImportLine(text: (fresh.count - previewRows == 1 ? AppLanguage.text("1 more booking") : AppLanguage.text("\((fresh.count - previewRows).formatted(.number.locale(AppLanguage.locale))) more bookings")))
                    }
                } header: {
                    ImportBandHeader(title: AppLanguage.text("New"), count: fresh.count)
                }
                .expensesRowBackground()
            } else if allImported {
                Section {
                    ImportLine(text: AppLanguage.text("Every booking in these files was imported before."))
                }
                .expensesRowBackground()
            }
        }

        if !booked.isEmpty {
            Section {
                ForEach(Array(booked.enumerated()), id: \.offset) { _, row in
                    ImportBookingRow(row: row, names: names)
                }
            } header: {
                ImportBandHeader(title: AppLanguage.text("Already booked"), count: booked.count)
            }
            .expensesRowBackground()
        }
    }
}

/// A band's title with its count.
struct ImportBandHeader: View {
    let title: String
    let count: Int

    var body: some View {
        HStack {
            Text(title)
            Spacer()
            Text(count.formatted(.number.locale(AppLanguage.locale)))
        }
    }
}

/// "Remove the imported holdings and 5 bookings and the new depot Consorsbank?"
func undoQuestion(_ result: PortfolioImportResult, depotName: String) -> String {
    let bookings = importedBookingCount(result.importedCount)
    let stored = if result.holdingsImported && result.importedCount > 0 {
        AppLanguage.text("the imported holdings and \(bookings)")
    } else if result.holdingsImported {
        AppLanguage.text("the imported holdings")
    } else {
        result.importedCount == 1 ? AppLanguage.text("the 1 imported booking") : AppLanguage.text("the \(result.importedCount.formatted(.number.locale(AppLanguage.locale))) imported bookings")
    }
    if result.depotCreated {
        return AppLanguage.text("Remove \(stored) and the new depot \(depotName)?")
    }
    return AppLanguage.text("Remove \(stored)?")
}

/// What an import stored: what it imported and skipped, the depot (marked new when the import
/// created it), the files and their dates, the files left out and why, the gaps the ledger
/// now fills, which Activity lists, and Undo Import, which asks first.
struct ImportDoneSections: View {
    @State private var confirming = false

    let preview: PortfolioImportPreview
    let files: [PortfolioImportFile]
    let result: PortfolioImportResult
    let depotName: String
    let undoing: Bool
    let undo: () -> Void

    var body: some View {
        Section {
            ImportLine(text: importedMessage(result), tone: .ok)
        }
        .expensesRowBackground()
        Section {
            LabeledContent("Depot", value: result.depotCreated ? "\(depotName) (new)" : depotName)
            LabeledContent("Files", value: importFilesLabel(files))
            if let dates = importDates(preview) {
                LabeledContent("Dates", value: dates)
            }
        }
        .expensesRowBackground()
        let derived = preview.derived.flatMap { $0.isEmpty ? nil : $0 }
        if !preview.skipped.isEmpty || !preview.otherDepots.isEmpty || preview.notBookingCount > 0 || derived != nil {
            Section {
                ImportSkippedLines(preview: preview)
                if let derived {
                    ImportDerivedLines(derived: derived)
                }
            }
            .expensesRowBackground()
        }
        Section {
            Button(undoing ? AppLanguage.text("Undoing…") : AppLanguage.text("Undo Import"), role: .destructive) {
                confirming = true
            }
            .disabled(undoing)
        }
        .expensesRowBackground()
        .alert(undoQuestion(result, depotName: depotName), isPresented: $confirming) {
            Button("Cancel", role: .cancel) {}
            Button("Remove", role: .destructive, action: undo)
        }
    }
}

/// Files the depot holds already: said once, with the depot, the files, and what was left out.
struct ImportNothingNewSections: View {
    let preview: PortfolioImportPreview
    let files: [PortfolioImportFile]

    var body: some View {
        Section {
            ImportLine(text: AppLanguage.text("Everything in these files was imported before."), tone: .ok)
        }
        .expensesRowBackground()
        Section {
            LabeledContent("Depot", value: preview.depot.name)
            LabeledContent("Files", value: importFilesLabel(files))
        }
        .expensesRowBackground()
        if !preview.skipped.isEmpty || !preview.otherDepots.isEmpty || preview.notBookingCount > 0 {
            Section {
                ImportSkippedLines(preview: preview)
            }
            .expensesRowBackground()
        }
    }
}
