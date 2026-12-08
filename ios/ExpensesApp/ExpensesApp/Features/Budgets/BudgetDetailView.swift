import SwiftUI

/// One budget: spent against it, its amount and timing, and for a month its pace and
/// top spending days.
struct BudgetDetailView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @Environment(\.colorScheme) private var scheme

    let key: BudgetKey
    @State private var comparing = false
    @State private var burndown: Result<BudgetBurndownResponse, APIErrorInfo>?
    @State private var editingAmount = false
    @State private var removingTemplate = false
    @State private var failure: String?

    private var budget: BudgetScope? {
        model.budgets?.budget(key)
    }

    var body: some View {
        List {
            if let budgets = model.budgets, let budget {
                content(budgets, budget)
            } else {
                UnavailableStateSection(title: AppLanguage.text("This budget was removed"), systemImage: "target")
            }
        }
        .refreshable {
            if let month = model.budgets?.monthValue {
                await model.loadBudgets(month: month)
            }
        }
        .detailTitle(budget?.scopeLabel ?? "")
        .navigationBarTitleDisplayMode(.inline)
        .expensesScreenStyle()
        .toolbar {
            if let budgets = model.budgets, let budget {
                ToolbarItem(placement: .topBarTrailing) {
                    menu(budgets, budget)
                }
            }
        }
        .sheet(isPresented: $editingAmount) {
            if let budgets = model.budgets, let budget {
                BudgetAmountSheet(key: key, budgets: budgets, budget: budget)
            }
        }
        .alert("Remove the \(budget?.scopeLabel ?? "") budget?", isPresented: $removingTemplate) {
            Button("Cancel", role: .cancel) {}
            Button("Remove", role: .destructive) {
                if let budget {
                    Task { await remove { await model.deleteBudgetTemplate(id: budget.sourceID) } }
                }
            }
        } message: {
            Text("It is removed from every period it applies to.")
        }
        .failureAlert(AppLanguage.text("Couldn't change the budget"), message: $failure)
        .task(id: burndownRequest) {
            guard let burndownRequest else {
                return
            }
            let result = await model.chart {
                try await $0.budgetBurndown(
                    month: burndownRequest.month.value,
                    scope: key.scopeCategoryID.map(String.init) ?? "overall",
                    compareMonth: burndownRequest.comparing ? burndownRequest.month.adding(-1).value : nil,
                    token: $1
                )
            }
            if !Task.isCancelled {
                burndown = result
            }
        }
    }

    private struct BurndownRequest: Equatable {
        let month: CalendarMonth
        let comparing: Bool
        let budgetCents: Int
        let spentCents: Int
    }

    // A month's pace reloads when its amount or spending changes.
    private var burndownRequest: BurndownRequest? {
        guard key.kind == .month, let budgets = model.budgets, let budget else {
            return nil
        }
        return BurndownRequest(month: budgets.budgetMonth, comparing: comparing, budgetCents: budget.amountCents, spentCents: budgets.spent(.month, budget))
    }

    @ViewBuilder
    private func content(_ budgets: BudgetsResponse, _ budget: BudgetScope) -> some View {
        let spent = budgets.spent(key.kind, budget)
        let template = budgets.activeTemplate(key.kind, scope: key.scopeCategoryID)
        let progress = key.kind == .month ? budgets.progress(key.scopeCategoryID) : nil
        let month = budgets.budgetMonth

        Section {
            VStack(alignment: .leading, spacing: Spacing.xs) {
                HStack(spacing: Spacing.s) {
                    if key.scopeCategoryID != nil {
                        ScopeGlyph(categoryID: key.scopeCategoryID, iconKey: budgets.category(key.scopeCategoryID)?.icon, color: budgets.category(key.scopeCategoryID)?.color, name: budget.scopeLabel)
                    }
                    Text(budget.scopeLabel)
                        .font(.title2.weight(.semibold))
                }
                let budgetAmount = HStack(spacing: Spacing.xs) {
                    Text("of")
                    AmountText(budget.amountCents)
                }
                .font(.title3)
                .foregroundStyle(.secondary)
                .fixedSize()
                ViewThatFits(in: .horizontal) {
                    HStack(alignment: .firstTextBaseline, spacing: Spacing.s) {
                        AmountText(spent)
                            .font(.largeTitle.weight(.semibold))
                        budgetAmount
                    }
                    VStack(alignment: .leading, spacing: Spacing.xxs) {
                        AmountText(spent)
                            .font(.largeTitle.weight(.semibold))
                        budgetAmount
                    }
                }
            }
        }
        .detailHeadSection()

        Section {
            Button {
                editingAmount = true
            } label: {
                LabeledContent("Amount") {
                    AmountText(budget.amountCents)
                        .foregroundStyle(.primary)
                }
            }
            .tint(.primary)
            if budget.source == "override", let template {
                LabeledContent("Usually") {
                    AmountText(template.amountCents)
                }
            }

            LabeledContent("Repeats") {
                Text(key.kind == .year ? AppLanguage.text("Every year") : budget.source == "override" && template == nil ? AppLanguage.text("Only \(month.title)") : AppLanguage.text("Every month"))
                    .foregroundStyle(.primary)
            }
            if let template {
                LabeledContent("Started") {
                    Text(period(template.startsOn))
                        .foregroundStyle(.primary)
                }
                if let endsOn = template.endsOn {
                    LabeledContent("Ends") {
                        Text(period(endsOn))
                            .foregroundStyle(.primary)
                    }
                }
            }
            if let progress, progress.daysElapsed > 0 {
                LabeledContent("Likely") {
                    AmountText(progress.projectedTotalCents)
                        .foregroundStyle(Double(progress.projectedTotalCents) > Double(budget.amountCents) * 1.1 ? ExpensesTheme.expense(for: scheme) : .primary)
                }
            }
            // Over budget there is nothing left to spread over the days, as on the web.
            if let progress, progress.daysRemaining > 0, progress.remainingCents > 0 {
                LabeledContent("Allowance") {
                    HStack(spacing: Spacing.xs) {
                        AmountText(progress.dailyRemainingCents)
                        Text("per day")
                    }
                    .foregroundStyle(.primary)
                }
            }
            if key.kind == .year {
                let remaining = budget.amountCents - spent
                LabeledContent(remaining < 0 ? AppLanguage.text("Over") : AppLanguage.text("Left")) {
                    AmountText(abs(remaining))
                        .foregroundStyle(remaining < 0 ? ExpensesTheme.expense(for: scheme) : .primary)
                }
            }
        }
        .expensesRowBackground()

        if key.kind == .month {
            Section("Pace") {
                switch burndown {
                case nil:
                    ChartMessage(text: AppLanguage.text("Loading…"), minHeight: PaceChart.slotHeight)
                case .failure:
                    ChartMessage(text: AppLanguage.text("The pace chart is unavailable."), minHeight: PaceChart.slotHeight)
                case .success(let data):
                    PaceChart(data: data, month: month, height: 150)
                        .padding(.vertical, Spacing.s)
                }
            }
            .expensesRowBackground()

            if case .success(let data) = burndown {
                Section("Top spending days") {
                    if data.topSpendingDays.isEmpty {
                        Text("No spending yet")
                            .foregroundStyle(.secondary)
                    } else {
                        ForEach(data.topSpendingDays) { day in
                            TrailingRow {
                                VStack(alignment: .leading, spacing: Spacing.xxs) {
                                    Text(day.transactions.map { $0.title.isEmpty ? AppLanguage.text("Untitled") : $0.title }.joined(separator: ", "))
                                    Text(AppFormatters.bookingDay(month.day(day.day)))
                                        .font(.subheadline)
                                        .foregroundStyle(.secondary)
                                }
                            } trailing: {
                                AmountText(day.totalCents)
                            }
                        }
                    }
                }
                .expensesRowBackground()
            }
        }
    }

    private func menu(_ budgets: BudgetsResponse, _ budget: BudgetScope) -> some View {
        let template = budgets.activeTemplate(key.kind, scope: key.scopeCategoryID)
        return Menu {
            if key.kind == .month {
                Toggle("Compare Previous Month", systemImage: "clock.arrow.circlepath", isOn: $comparing)
                Divider()
            }
            if budget.source == "override" {
                if let template {
                    Button("Reset to Usual \(model.amountString(template.amountCents))", systemImage: "arrow.counterclockwise") {
                        Task { await change { await model.deleteBudgetOverride(id: budget.sourceID) } }
                    }
                } else {
                    Button("Remove \(budgets.budgetMonth.title) Budget", systemImage: "trash", role: .destructive) {
                        Task { await remove { await model.deleteBudgetOverride(id: budget.sourceID) } }
                    }
                }
            } else {
                Button("Remove Budget", systemImage: "trash", role: .destructive) {
                    removingTemplate = true
                }
            }
        } label: {
            Label("More Actions", systemImage: "ellipsis")
        }
    }

    private func period(_ day: Date) -> String {
        let style = Date.FormatStyle(locale: AppFormatters.displayLocale, timeZone: .gmt)
        return day.formatted(key.kind == .year ? style.year() : style.month(.abbreviated).year())
    }

    private func change(_ action: () async -> Bool) async {
        if !(await action()) {
            failure = model.lastError?.message ?? AppLanguage.text("Unable to change the budget.")
        }
    }

    private func remove(_ action: () async -> Bool) async {
        if await action() {
            dismiss()
        } else {
            failure = model.lastError?.message ?? AppLanguage.text("Unable to remove the budget.")
        }
    }
}

/// The budget's amount. A month's amount applies to that month only or becomes the
/// usual amount from that month on; a year's amount applies from that year on.
private struct BudgetAmountSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss

    let key: BudgetKey
    let budgets: BudgetsResponse
    let budget: BudgetScope
    @State private var amount: String
    @State private var laterMonths = false
    @State private var error: String?
    @State private var saving = false
    @FocusState private var focused: Bool

    init(key: BudgetKey, budgets: BudgetsResponse, budget: BudgetScope) {
        self.key = key
        self.budgets = budgets
        self.budget = budget
        _amount = State(initialValue: AppFormatters.amountInput(budget.amountCents))
    }

    var body: some View {
        let month = budgets.budgetMonth.title
        NavigationStack {
            Form {
                Section {
                    EntryAmountField(text: $amount, income: false)
                        .focused($focused)
                        .fieldError(error)
                }
                .expensesRowBackground()
                if key.kind == .month {
                    Section("Apply to") {
                        Picker("Apply to", selection: $laterMonths) {
                            Text("Only \(month)").tag(false)
                            Text("\(month) and later").tag(true)
                        }
                        .pickerStyle(.inline)
                        .labelsHidden()
                    }
                    .expensesRowBackground()
                }
            }
            .expensesScreenStyle()
            .navigationTitle(budget.scopeLabel)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    DiscardButton(hasChanges: hasChanges)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save", role: .confirm) {
                        Task { await save() }
                    }
                    .disabled(saving)
                }
            }
        }
        .presentationDetents([.medium])
        .interactiveDismissDisabled(hasChanges || saving)
        .onAppear {
            focused = true
        }
    }

    private var hasChanges: Bool {
        amount != AppFormatters.amountInput(budget.amountCents)
    }

    private func save() async {
        guard let cents = AppFormatters.parseAmountCents(amount) else {
            error = AppLanguage.text("Enter a valid amount.")
            return
        }
        saving = true
        defer { saving = false }
        let saved = if key.kind == .month && !laterMonths {
            await model.saveBudgetOverride(
                BudgetOverrideRequest(year: budgets.year, month: budgets.month, categoryID: key.scopeCategoryID, amountCents: cents)
            )
        } else {
            await model.applyBudgetTemplateFrom(
                BudgetTemplateRequest(
                    frequency: key.kind == .month ? "monthly" : "yearly",
                    categoryID: key.scopeCategoryID,
                    amountCents: cents,
                    startsOn: key.kind == .month ? "\(budgets.budgetMonth.value)-01" : "\(budgets.yearValue)-01-01",
                    endsOn: nil
                )
            )
        }
        if saved {
            dismiss()
        } else {
            error = model.lastError?.message ?? AppLanguage.text("Could not save the budget.")
        }
    }
}
