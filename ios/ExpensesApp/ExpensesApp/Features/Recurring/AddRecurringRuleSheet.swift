import SwiftUI

/// Adds a recurring rule, entered like a transaction: the amount in large figures, a
/// name, chips for the category and schedule, and the next days it would post.
struct AddRecurringRuleSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @Environment(\.colorScheme) private var scheme

    let categories: [CategorySummary]

    @State private var type = TransactionKind.expense
    @State private var amount = ""
    @State private var name = ""
    @State private var currencyCode = "EUR"
    @State private var categoryID: Int?
    @State private var schedule = RuleSchedule(unit: .month, count: 1, policy: .snapToEnd)
    // Local days, as the pickers show them.
    @State private var start = Date.now
    @State private var end: Date?
    @State private var autoPost = true
    @State private var skipWeekends = false
    @State private var choosingRepeats = false
    @State private var choosingStart = false
    @State private var choosingEnd = false
    @State private var upcoming: Result<RecurringPreviewResponse, APIErrorInfo>?
    @State private var amountError: String?
    @State private var nameError: String?
    @State private var formError: String?
    @State private var saving = false
    @FocusState private var amountFocused: Bool

    init(categories: [CategorySummary]) {
        self.categories = categories
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: Spacing.xl) {
                    EntryAmountField(text: $amount, income: type == .income, prompt: AppFormatters.amount(0, currencyCode: currencyCode))
                        .focused($amountFocused)
                        .fieldError(amountError)

                    TextField("Name", text: $name)
                        .font(.title3)
                        .fieldError(nameError)

                    ChipFlow {
                        categoryChip

                        Button {
                            choosingRepeats = true
                        } label: {
                            EntryChip(schedule.unit.repeats(schedule.count), systemImage: "repeat", isSet: true)
                        }
                        .popover(isPresented: $choosingRepeats) {
                            RepeatsPopover(schedule: schedule, anchor: ruleDay(AppFormatters.isoDay(start)), confirm: "Done") { schedule = $0 }
                        }
                        .accessibilityLabel("Repeats")
                        .accessibilityValue(schedule.unit.repeats(schedule.count))

                        Button {
                            choosingStart = true
                        } label: {
                            EntryChip("From \(AppFormatters.shortDay(start))", systemImage: "calendar", isSet: true)
                        }
                        .popover(isPresented: $choosingStart) {
                            DayPopover(day: start, confirm: "Done") { start = $0 }
                        }
                        .accessibilityLabel("Start")
                        .accessibilityValue(AppFormatters.shortDay(start))

                        Button {
                            choosingEnd = true
                        } label: {
                            EntryChip(end.map { "Until \(AppFormatters.shortDay($0))" } ?? "No end", systemImage: "calendar.badge.minus", isSet: end != nil)
                        }
                        .popover(isPresented: $choosingEnd) {
                            DayPopover(day: end ?? start, confirm: "Done", onClear: end == nil ? nil : { end = nil }) { end = $0 }
                        }
                        .accessibilityLabel("End")
                        .accessibilityValue(end.map(AppFormatters.shortDay) ?? "No end")

                        Button {
                            autoPost.toggle()
                        } label: {
                            EntryChip("Post automatically", systemImage: "bolt", isSet: autoPost)
                        }
                        .accessibilityAddTraits(autoPost ? .isSelected : [])

                        Button {
                            skipWeekends.toggle()
                        } label: {
                            EntryChip("Skip weekends", systemImage: "forward.end", isSet: skipWeekends)
                        }
                        .accessibilityAddTraits(skipWeekends ? .isSelected : [])

                        Menu {
                            Picker("Currency", selection: $currencyCode) {
                                Text("Euro (€)").tag("EUR")
                                Text("US dollar ($)").tag("USD")
                            }
                        } label: {
                            EntryChip(currencyCode, systemImage: currencyCode == "USD" ? "dollarsign" : "eurosign", isSet: currencyCode == "USD")
                        }
                        .accessibilityLabel("Currency")
                        .accessibilityValue(currencyCode)
                    }
                    .buttonStyle(.plain)

                    if let upcomingText {
                        Text(upcomingText)
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                    }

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
                    Picker("Type", selection: typeSelection) {
                        Text("Expense").tag(TransactionKind.expense)
                        Text("Income").tag(TransactionKind.income)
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
        .task(id: preview) {
            let request = preview
            let result = await model.chart { try await $0.previewRecurring(request, token: $1) }
            if !Task.isCancelled {
                upcoming = result
            }
        }
    }

    // The schedule and its options are defaults, so they alone are no input to lose.
    private var hasInput: Bool {
        !amount.isEmpty || !name.isEmpty || categoryID != nil || end != nil
    }

    // A category of the other type could never apply, so a new type clears it.
    private var typeSelection: Binding<TransactionKind> {
        Binding(
            get: { type },
            set: { next in
                type = next
                categoryID = nil
            }
        )
    }

    private var typed: [CategorySummary] {
        categories.filter { $0.type == type.rawValue }
    }

    private var categoryChip: some View {
        let category = typed.first { $0.id == categoryID }
        return Menu {
            Picker("Category", selection: $categoryID) {
                ForEach(typed) { category in
                    Label(category.name, systemImage: categorySymbolName(for: resolvedCategoryIconKey(category.icon, name: category.name)))
                        .tag(Optional(category.id))
                }
            }
        } label: {
            if let category {
                EntryChip(category.name, isSet: true) {
                    CategoryGlyph(categoryID: category.id, iconKey: category.icon, name: category.name, color: category.color)
                        .glyphColumn(18)
                }
            } else {
                EntryChip("Category", systemImage: "square.on.circle", isSet: false)
            }
        }
        .accessibilityLabel("Category")
        .accessibilityValue(category?.name ?? "")
    }

    private var preview: RecurringPreviewRequest {
        RecurringPreviewRequest(
            startDate: AppFormatters.isoDay(start),
            intervalUnit: schedule.unit,
            intervalCount: schedule.count,
            monthDayPolicy: schedule.policy,
            skipWeekends: skipWeekends
        )
    }

    // "Next on 4 Dec, then 4 Jan, 4 Feb and 4 Mar 2027", up to the end.
    private var upcomingText: String? {
        switch upcoming {
        case nil:
            return nil
        case .failure:
            return "Preview unavailable"
        case .success(let preview):
            if let error = preview.error {
                return error
            }
            let last = end.map { ruleDay(AppFormatters.isoDay($0)) }
            let days = preview.occurrences.filter { day in last.map { day <= $0 } ?? true }
            // A year shows once, on the last date in it, and not for the current year.
            // No-break spaces keep each date on one line.
            let style = Date.FormatStyle(timeZone: .gmt).day().month(.abbreviated)
            let year = { (day: Date) in Calendar.gregorianDays.component(.year, from: day) }
            let shown = days.enumerated().map { index, day in
                let closesYear = index == days.count - 1 || year(days[index + 1]) != year(day)
                let text = day.formatted(closesYear && year(day) != year(.now) ? style.year() : style)
                return text.replacingOccurrences(of: " ", with: "\u{00A0}")
            }
            guard let first = shown.first else {
                return nil
            }
            let rest = shown.dropFirst()
            guard let last = rest.last else {
                return "Next on \(first)"
            }
            let then = rest.count == 1 ? last : "\(rest.dropLast().joined(separator: ", ")) and \(last)"
            return "Next on \(first), then \(then)"
        }
    }

    private func submit() async {
        let cents = AppFormatters.parseAmountCents(amount)
        amountError = cents == nil ? "Enter a valid amount." : nil
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        nameError = trimmed.isEmpty ? "Enter a name." : nil
        formError = categoryID == nil ? "Choose a category." : nil
        guard let cents, nameError == nil, let categoryID else {
            return
        }
        if let end, AppFormatters.isoDay(end) < AppFormatters.isoDay(start) {
            formError = "The end must not be before the start."
            return
        }

        saving = true
        defer { saving = false }
        let body = RecurringRuleRequest(
            name: trimmed,
            type: type,
            currencyCode: currencyCode,
            amountCents: cents,
            categoryID: categoryID,
            anchorDate: AppFormatters.isoDay(start),
            intervalUnit: schedule.unit,
            intervalCount: schedule.count,
            nextOccurrence: AppFormatters.isoDay(start),
            endDate: end.map(AppFormatters.isoDay),
            autoPost: autoPost,
            skipWeekends: skipWeekends,
            monthDayPolicy: schedule.policy
        )
        if await model.saveRecurringRule(id: nil, body: body) {
            dismiss()
        } else {
            formError = model.lastError?.message ?? "Could not add the rule."
        }
    }
}
