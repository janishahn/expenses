import SwiftUI

/// One bank row. An open row lists its candidates and searches every transaction;
/// picking one with another amount offers to set it to the bank amount.
struct BankRowView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss

    let row: BankStatementRow
    let resolved: Bool
    let onChange: () async -> Void

    @State private var selected: BankReconciliationTransaction?
    @State private var search = ""
    @State private var found: [BankReconciliationTransaction]?
    @State private var searching = false
    @State private var setAmount = true
    @State private var selectionError: String?
    @State private var prompt: BankRowPrompt?
    @State private var failure: BankRowFailure?
    @State private var pending = false

    init(row: BankStatementRow, resolved: Bool, onChange: @escaping () async -> Void) {
        self.row = row
        self.resolved = resolved
        self.onChange = onChange
        _selected = State(initialValue: row.status == .suggested ? row.candidates.first : nil)
    }

    var body: some View {
        ScrollViewReader { proxy in
            List {
                Section {
                    VStack(alignment: .leading, spacing: Spacing.xs) {
                        Text(row.title)
                            .font(.title2.weight(.semibold))
                        BankAmount(cents: row.amountCents, currency: row.currency)
                            .font(.largeTitle.weight(.semibold))
                    }
                }
                .detailHeadSection()

                Section {
                    LabeledContent("Booked", value: AppFormatters.day(AppFormatters.localDay(row.bookingDate)))
                    LabeledContent("Account", value: row.accountLabel)
                    // The title is the payee when there is one, so the booking text gets its own row.
                    if let bookingText = row.bookingText, !bookingText.isEmpty, row.payee?.isEmpty == false {
                        LabeledContent("Booking text", value: bookingText)
                    }
                    if resolved, let resolution = row.resolution {
                        LabeledContent("Outcome", value: resolution.title)
                        if resolution == .ignored {
                            LabeledContent("Reason", value: row.ignoreReason ?? AppLanguage.text("None"))
                        }
                        if let resolvedAt = row.resolvedAt {
                            LabeledContent("Resolved", value: AppFormatters.day(resolvedAt))
                        }
                    }
                }
                .expensesRowBackground()

                if resolved, row.resolution != .ignored, let transaction = row.suggestedTransaction {
                    Section("Transaction") {
                        NavigationLink {
                            TransactionDetailView(transactionID: transaction.id)
                        } label: {
                            candidateLabel(transaction)
                        }
                        .navigationLinkIndicatorVisibility(.hidden)
                    }
                    .expensesRowBackground()
                }

                // Payee and booking text show above, so only a real purpose shows here.
                if let purpose = row.purpose {
                    Section("Purpose") {
                        Text(purpose)
                            .textSelection(.enabled)
                    }
                    .expensesRowBackground()
                }

                if !resolved {
                    matchSection
                }
            }
            .scrollDismissesKeyboard(.interactively)
            // Results land at the bottom of the screen; bring them up above the keyboard.
            .onChange(of: found) {
                if found != nil {
                    withAnimation {
                        proxy.scrollTo("match", anchor: .top)
                    }
                }
            }
        }
        .detailTitle(row.title)
        .navigationBarTitleDisplayMode(.inline)
        .expensesScreenStyle()
        .modifier(CandidateSearch(enabled: !resolved, text: $search, isPresented: $searching, prompt: row.candidates.isEmpty ? AppLanguage.text("Find a transaction") : AppLanguage.text("Find another transaction")))
        .toolbar {
            if resolved {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Reopen") {
                        if row.resolution == .created {
                            prompt = .reopen(row)
                        } else {
                            Task { await run(AppLanguage.text("Couldn't reopen the row")) { await model.reopenBankRow(row, trashCreatedTransaction: false) } }
                        }
                    }
                    .disabled(pending)
                }
            } else {
                ToolbarItem(placement: .topBarTrailing) {
                    Menu {
                        if matchIsPrimary {
                            Button("Create Transaction…", systemImage: "plus.circle") {
                                prompt = .create(row)
                            }
                        }
                        BankRowIgnoreMenu { reason in
                            Task { await run(AppLanguage.text("Couldn't ignore the row")) { await model.ignoreBankRow(row, reason: reason) } }
                        } otherReason: {
                            prompt = .ignore(row)
                        }
                    } label: {
                        Label("More Actions", systemImage: "ellipsis")
                    }
                    .disabled(pending)
                }
                ToolbarItem(placement: .confirmationAction) {
                    if matchIsPrimary {
                        Button("Match") {
                            Task { await match() }
                        }
                        .disabled(pending)
                    } else {
                        Button("Create…") {
                            prompt = .create(row)
                        }
                    }
                }
            }
        }
        .task(id: search) {
            await findCandidates()
        }
        .onChange(of: selected) {
            selectionError = nil
            setAmount = true
            // Searching covers the toolbar; close it so Match is reachable. The chosen result stays listed.
            searching = false
        }
        .bankRowPrompt($prompt, failure: $failure) { succeeded in
            if succeeded {
                await onChange()
                dismiss()
            }
        }
        .failureAlert($failure)
    }

    private var matchSection: some View {
        Section {
            if listed.isEmpty, found == nil {
                Text("No transaction with this amount within 5 days")
                    .foregroundStyle(.secondary)
            }
            ForEach(listed) { candidate in
                SelectableRow(isSelected: selected?.id == candidate.id) {
                    selected = candidate
                } label: {
                    candidateLabel(candidate)
                }
            }
            if found?.isEmpty == true {
                Text("No matching transactions")
                    .foregroundStyle(.secondary)
            }
            if let selected, canSetAmount {
                Toggle(isOn: $setAmount) {
                    VStack(alignment: .leading, spacing: Spacing.xxs) {
                        Text("Set to bank amount")
                        HStack(spacing: Spacing.xs) {
                            Text("Was")
                            AmountText(selected.amountCents)
                        }
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                    }
                }
            }
            if let selectionError {
                FieldError(selectionError)
            }
        } header: {
            Text("Match")
        }
        .id("match")
        .expensesRowBackground()
    }

    private func candidateLabel(_ transaction: BankReconciliationTransaction) -> some View {
        LedgerRow(
            title: transaction.displayTitle,
            detail: transaction.dayDistance,
            categoryID: transaction.categoryID,
            iconKey: transaction.categoryIcon,
            categoryName: transaction.category,
            color: model.categoryColor(transaction.categoryID),
            amountCents: transaction.amountCents,
            income: transaction.type == .income
        )
    }

    // The candidates, then search results; a chosen result stays listed while the search changes.
    private var listed: [BankReconciliationTransaction] {
        var listed = row.candidates + (found ?? [])
        if let selected, !listed.contains(where: { $0.id == selected.id }) {
            listed.insert(selected, at: 0)
        }
        return listed
    }

    private var matchIsPrimary: Bool {
        !row.candidates.isEmpty || selected != nil
    }

    // Transactions are kept in euros, so only a euro statement amount can replace theirs.
    private var canSetAmount: Bool {
        guard let selected else {
            return false
        }
        return selected.amountCents != abs(row.amountCents) && selected.type == row.kind && row.currency == "EUR"
    }

    private func findCandidates() async {
        let query = search.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !query.isEmpty else {
            found = nil
            return
        }
        try? await Task.sleep(for: .milliseconds(250))
        let rowID = row.id
        let result = await model.chart { try await $0.bankRowCandidates(rowID: rowID, query: query, token: $1) }
        guard !Task.isCancelled else {
            return
        }
        switch result {
        case let .success(items):
            found = items.filter { item in !row.candidates.contains { $0.id == item.id } }
        case let .failure(error):
            failure = BankRowFailure(title: AppLanguage.text("Couldn't search transactions"), message: error.message)
        }
    }

    private func match() async {
        guard let selected else {
            selectionError = AppLanguage.text("Choose a transaction.")
            return
        }
        await run(AppLanguage.text("Couldn't match the row")) {
            await model.matchBankRow(row, transactionID: selected.id, updateAmountToBank: canSetAmount && setAmount)
        }
    }

    private func run(_ failedTitle: String, _ action: () async -> Bool) async {
        pending = true
        defer { pending = false }
        if await action() {
            await onChange()
            dismiss()
        } else {
            failure = BankRowFailure(title: failedTitle, message: model.lastError?.message ?? AppLanguage.text("The bank row could not be updated."))
        }
    }
}

// Search belongs to an open row only.
private struct CandidateSearch: ViewModifier {
    let enabled: Bool
    @Binding var text: String
    @Binding var isPresented: Bool
    let prompt: String

    func body(content: Content) -> some View {
        if enabled {
            content.searchable(text: $text, isPresented: $isPresented, placement: .navigationBarDrawer(displayMode: .always), prompt: prompt)
        } else {
            content
        }
    }
}
