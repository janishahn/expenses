import SwiftUI

/// Adds a monthly or annual budget, for all expense categories or one category, from a
/// start period with an optional end.
struct AddBudgetSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @Environment(\.colorScheme) private var scheme

    let budgets: BudgetsResponse
    @State private var yearly = false
    @State private var amount = ""
    @State private var categoryID: Int?
    @State private var start: CalendarMonth
    @State private var end: CalendarMonth?
    @State private var choosingStart = false
    @State private var choosingEnd = false
    @State private var amountError: String?
    @State private var formError: String?
    @State private var saving = false
    @FocusState private var amountFocused: Bool

    init(budgets: BudgetsResponse) {
        self.budgets = budgets
        _start = State(initialValue: budgets.budgetMonth)
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: Spacing.xl) {
                    EntryAmountField(text: $amount, income: false)
                        .focused($amountFocused)
                        .fieldError(amountError)

                    ChipFlow {
                        Menu {
                            Picker("Category", selection: $categoryID) {
                                Label("All Expense Categories", systemImage: "square.grid.2x2")
                                    .tag(Int?.none)
                                ForEach(categories) { category in
                                    Label(category.name.categoryDisplayName, systemImage: categorySymbolName(for: resolvedCategoryIconKey(category.icon, name: category.name)))
                                        .tag(Optional(category.id))
                                }
                            }
                        } label: {
                            EntryChip(category?.name.categoryDisplayName ?? AppLanguage.text("All expense categories"), isSet: category != nil) {
                                ScopeGlyph(categoryID: category?.id, iconKey: category?.icon, color: category?.color, name: category?.name ?? AppLanguage.text("All expense categories"))
                                    .glyphColumn(18)
                            }
                        }
                        .accessibilityLabel("Category")
                        .accessibilityValue(category?.name.categoryDisplayName ?? AppLanguage.text("All expense categories"))

                        Button {
                            choosingStart = true
                        } label: {
                            EntryChip(AppLanguage.text("From \(label(start))"), systemImage: "calendar", isSet: true)
                        }
                        .popover(isPresented: $choosingStart) {
                            PeriodPopover(yearly: yearly, value: start) { start = $0 }
                        }
                        .accessibilityLabel("Start")
                        .accessibilityValue(label(start))

                        Button {
                            choosingEnd = true
                        } label: {
                            EntryChip(end.map { AppLanguage.text("Until \(label($0))") } ?? AppLanguage.text("No end"), systemImage: "calendar.badge.minus", isSet: end != nil)
                        }
                        .popover(isPresented: $choosingEnd) {
                            PeriodPopover(yearly: yearly, value: end ?? start, onClear: end == nil ? nil : { end = nil }) { end = $0 }
                        }
                        .accessibilityLabel("End")
                        .accessibilityValue(end.map(label) ?? AppLanguage.text("No end"))
                    }
                    .buttonStyle(.plain)

                    if let formError {
                        FieldError(formError)
                    }
                }
                .padding(Spacing.xl)
            }
            .scrollDismissesKeyboard(.interactively)
            .background(ExpensesTheme.surface(for: scheme))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    DiscardButton(hasChanges: hasInput)
                }
                ToolbarItem(placement: .principal) {
                    Picker("Budget period", selection: yearlySelection) {
                        Text("Monthly").tag(false)
                        Text("Annual").tag(true)
                    }
                    .pickerStyle(.segmented)
                    .fixedSize()
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Add", role: .confirm) {
                        Task { await submit() }
                    }
                    .disabled(saving)
                }
            }
        }
        .interactiveDismissDisabled(hasInput || saving)
        .task {
            amountFocused = true
        }
        .onChange(of: amount) { amountError = nil }
        .onChange(of: categoryID) { formError = nil }
        .onChange(of: yearly) { formError = nil }
        .onChange(of: start) { formError = nil }
        .onChange(of: end) { formError = nil }
    }

    // The period kind and start are defaults, so they alone are no input to lose.
    private var hasInput: Bool {
        !amount.isEmpty || categoryID != nil || end != nil
    }

    // A new period kind starts at the shown month or year, with no end.
    private var yearlySelection: Binding<Bool> {
        Binding(
            get: { yearly },
            set: { next in
                yearly = next
                start = next ? CalendarMonth(year: budgets.yearValue, month: 1) : budgets.budgetMonth
                end = nil
            }
        )
    }

    private var categories: [BudgetCategory] {
        budgets.categories.filter { $0.type == "expense" && $0.archivedAt == nil }
    }

    private var category: BudgetCategory? {
        categories.first { $0.id == categoryID }
    }

    private func label(_ period: CalendarMonth) -> String {
        yearly ? String(period.year) : period.abbreviatedTitle
    }

    private func submit() async {
        guard let cents = AppFormatters.parseAmountCents(amount) else {
            amountError = AppLanguage.text("Enter a valid amount.")
            return
        }
        amountError = nil
        formError = nil
        let frequency = yearly ? "yearly" : "monthly"
        let first = yearly ? CalendarMonth(year: start.year, month: 1) : start
        if let existing = budgets.templates.first(where: {
            $0.frequency == frequency && $0.category?.id == categoryID
                && $0.startsOn <= first.start && ($0.endsOn.map { $0 >= first.start } ?? true)
        }) {
            let name = existing.category?.name.categoryDisplayName ?? AppLanguage.text("All expense categories")
            formError = yearly
                ? AppLanguage.text("A yearly budget for \(name) already exists for this period. Edit that budget instead.")
                : AppLanguage.text("A monthly budget for \(name) already exists for this period. Edit that budget instead.")
            return
        }
        let last = end.map { yearly ? CalendarMonth(year: $0.year, month: 12) : $0 }
        if let last, last < first {
            formError = AppLanguage.text("The end must not be before the start.")
            return
        }

        saving = true
        defer { saving = false }
        let body = BudgetTemplateRequest(
            frequency: frequency,
            categoryID: categoryID,
            amountCents: cents,
            startsOn: "\(first.value)-01",
            endsOn: last.map { "\($0.value)-\($0.days)" }
        )
        let saved = if body.endsOn == nil {
            await model.applyBudgetTemplateFrom(body)
        } else {
            await model.saveBudgetTemplate(body)
        }
        if saved {
            dismiss()
        } else {
            formError = model.lastError?.message ?? AppLanguage.text("Could not save the budget.")
        }
    }
}

/// A month, or a year for an annual budget, picked on wheels.
private struct PeriodPopover: View {
    @Environment(\.dismiss) private var dismiss

    let yearly: Bool
    @State var value: CalendarMonth
    var onClear: (() -> Void)?
    let onDone: (CalendarMonth) -> Void

    private let years = Array((CalendarMonth.current.year - 10)...(CalendarMonth.current.year + 10))

    var body: some View {
        PopoverForm(title: nil, confirm: AppLanguage.text("Done"), action: { onDone(value); dismiss() }) {
            HStack(spacing: 0) {
                if !yearly {
                    Picker("Month", selection: Binding(get: { value.month }, set: { value = CalendarMonth(year: value.year, month: $0) })) {
                        ForEach(1...12, id: \.self) { month in
                            Text(Calendar.gregorianDays.standaloneMonthSymbols[month - 1]).tag(month)
                        }
                    }
                    .pickerStyle(.wheel)
                }
                Picker("Year", selection: Binding(get: { value.year }, set: { value = CalendarMonth(year: $0, month: value.month) })) {
                    ForEach(years, id: \.self) { year in
                        Text(String(year)).tag(year)
                    }
                }
                .pickerStyle(.wheel)
            }
            .frame(height: 180)
        } secondary: {
            if let onClear {
                Button("No End") {
                    onClear()
                    dismiss()
                }
            }
        }
    }
}
