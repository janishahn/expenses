import Charts
import SwiftUI

/// A temporary change to the forecast, as the API names it.
private enum AdjustmentKind: String, CaseIterable, Identifiable {
    case removeRule = "remove_rule"
    case addRule = "add_rule"
    case modifyRule = "modify_rule"
    case oneTime = "one_time"
    case adjustCategory = "adjust_category"

    var id: String { rawValue }

    var title: String {
        switch self {
        case .removeRule:
            AppLanguage.text("Remove Recurring Rule")
        case .addRule:
            AppLanguage.text("Add Recurring Rule")
        case .modifyRule:
            AppLanguage.text("Change Recurring Rule")
        case .oneTime:
            AppLanguage.text("One-Time Event")
        case .adjustCategory:
            AppLanguage.text("Category Estimate")
        }
    }

    var systemImage: String {
        switch self {
        case .removeRule:
            "minus.circle"
        case .addRule:
            "plus.circle"
        case .modifyRule:
            "pencil"
        case .oneTime:
            "calendar"
        case .adjustCategory:
            "slider.horizontal.3"
        }
    }
}

private enum Repeat: String, CaseIterable, Identifiable {
    case monthly
    case yearly
    case weekly

    var id: String { rawValue }

    var title: String {
        switch self {
        case .monthly:
            AppLanguage.text("Every month")
        case .yearly:
            AppLanguage.text("Every year")
        case .weekly:
            AppLanguage.text("Every week")
        }
    }
}

/// The forecast with temporary changes to rules, one-time events, and category
/// estimates, against the forecast as it is.
struct WhatIfView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    @State private var options: ForecastOptions
    @State private var adjustments: [ForecastScenarioModificationRequest] = []
    @State private var adding: AdjustmentKind?
    @State private var baseline: (options: ForecastOptions, result: Result<ForecastResponse, APIErrorInfo>)?
    // The adjustments travel with their result, so rows keep their figures while a newer one loads.
    // A result for other options never shows under the chosen ones.
    @State private var scenario: (options: ForecastOptions, adjustments: [ForecastScenarioModificationRequest], response: ForecastScenarioResponse)?
    @State private var scenarioFailed = false

    private struct ScenarioRequest: Equatable {
        let options: ForecastOptions
        let adjustments: [ForecastScenarioModificationRequest]
    }

    init(options: ForecastOptions) {
        _options = State(initialValue: options)
    }

    private var rules: [RecurringRule] {
        model.recurring?.rules ?? []
    }

    private var categories: [CategorySummary] {
        model.recurring?.categories.filter { $0.type == "expense" } ?? []
    }

    var body: some View {
        List {
            switch baseline?.result {
            case nil:
                LoadingStateSection(title: AppLanguage.text("Loading forecast"))
            case .failure(let error):
                UnavailableStateSection(title: AppLanguage.text("Couldn't load the forecast"), systemImage: "exclamationmark.triangle", message: error.message) {
                    await loadBaseline()
                }
            case .success(let data):
                let result = adjustments.isEmpty || scenario?.options != options ? nil : scenario
                let base = result?.response.baseline
                let months = base?.months ?? data.months
                let baselineValues = [base?.startBalanceCents ?? data.startBalanceCents] + months.map(\.endBalanceCents)
                let scenarioValues = result.map { [$0.response.startBalanceCents] + $0.response.months.map(\.endBalanceCents) }
                WhatIfMetricsSection(
                    baselineCents: base?.summary.projectedBalanceCents ?? data.summary.projectedBalanceCents,
                    scenarioCents: result?.response.summary.projectedBalanceCents,
                    differenceCents: result?.response.impact.finalDeltaCents,
                    adjustmentCount: result?.adjustments.count ?? 0,
                    lastMonth: months.last.map { CalendarMonth($0.month).abbreviatedTitle },
                    horizon: (result?.options ?? baseline!.options).horizon
                )
                WhatIfBalanceSection(months: months, baseline: baselineValues, scenario: scenarioValues)
                adjustmentsSection(result)
            }
        }
        .refreshable {
            async let base: Void = loadBaseline()
            async let result: Void = calculate()
            _ = await (base, result)
        }
        .navigationTitle("What If")
        .navigationSubtitle(options.title)
        .expensesScreenStyle()
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                ForecastOptionsMenu(options: $options) {
                    Divider()
                    Button("Clear All Adjustments", systemImage: "eraser", role: .destructive) {
                        adjustments = []
                    }
                    .disabled(adjustments.isEmpty)
                }
                Menu {
                    ForEach(AdjustmentKind.allCases) { kind in
                        Button(kind.title, systemImage: kind.systemImage) {
                            adding = kind
                        }
                    }
                } label: {
                    Label("Add Adjustment", systemImage: "plus")
                }
            }
        }
        .sheet(item: $adding) { kind in
            AdjustmentSheet(kind: kind, rules: rules, categories: categories) { adjustment in
                adjustments.append(adjustment)
            }
        }
        .task {
            if model.recurring == nil {
                await model.loadRecurring()
            }
        }
        .task(id: options) {
            if baseline?.options != options {
                await loadBaseline()
            }
        }
        .task(id: ScenarioRequest(options: options, adjustments: adjustments)) {
            await calculate()
        }
    }

    private func adjustmentsSection(
        _ result: (options: ForecastOptions, adjustments: [ForecastScenarioModificationRequest], response: ForecastScenarioResponse)?
    ) -> some View {
        let impacts = result.map { result in
            Dictionary(uniqueKeysWithValues: result.response.impact.byModification.compactMap { row in
                result.adjustments.indices.contains(row.index) ? (result.adjustments[row.index].id, row.finalDeltaCents) : nil
            })
        } ?? [:]
        return Section {
            if scenarioFailed {
                // An error message, so it reads as a sentence.
                // ast-grep-ignore: ios-title-case
                Label("Unable to calculate this scenario.", systemImage: "exclamationmark.triangle")
                    .foregroundStyle(ExpensesTheme.expense(for: scheme))
            }
            if adjustments.isEmpty {
                Text("No adjustments")
                    .foregroundStyle(.secondary)
            }
            ForEach(adjustments) { adjustment in
                AdjustmentRow(adjustment: adjustment, rules: rules, categories: categories, impact: impacts[adjustment.id]) {
                    adjustments.removeAll { $0.id == adjustment.id }
                }
            }
            .onDelete { offsets in
                adjustments.remove(atOffsets: offsets)
            }
            if let result, result.adjustments.count > 1 {
                let total = result.response.impact.finalDeltaCents
                // Lines up with the adjustments' titles and amounts.
                HStack(spacing: Spacing.m) {
                    TrailingRow {
                        Image(systemName: "plus")
                            .glyphColumn()
                            .hidden()
                    } content: {
                        Text("Total")
                    } trailing: {
                        AmountText(total, decimals: false, signed: true)
                            .foregroundStyle(total > 0 ? ExpensesTheme.income(for: scheme) : .primary)
                    }
                    Image(systemName: "xmark.circle.fill")
                        .hidden()
                }
                .fontWeight(.semibold)
            }
        } header: {
            AdaptiveRow(alignment: .firstTextBaseline) {
                Text("Adjustments")
            } trailing: {
                if result != nil {
                    Text("Over \(options.horizon) months")
                        .font(.subheadline)
                }
            }
        }
        .expensesRowBackground()
    }

    private func loadBaseline() async {
        let options = options
        let result = await model.chart { try await $0.forecast(horizon: options.horizon, mode: options.mode.rawValue, token: $1) }
        guard !Task.isCancelled else {
            return
        }
        baseline = (options, result)
    }

    private func calculate() async {
        let request = ScenarioRequest(options: options, adjustments: adjustments)
        guard !request.adjustments.isEmpty else {
            scenario = nil
            scenarioFailed = false
            return
        }
        let result = await model.chart {
            try await $0.forecastScenario(
                horizon: request.options.horizon,
                mode: request.options.mode.rawValue,
                modifications: request.adjustments,
                token: $1
            )
        }
        guard !Task.isCancelled else {
            return
        }
        switch result {
        case .success(let response):
            scenario = (request.options, request.adjustments, response)
            scenarioFailed = false
        case .failure:
            scenario = nil
            scenarioFailed = true
        }
    }
}

private struct WhatIfMetricsSection: View {
    @Environment(\.colorScheme) private var scheme

    let baselineCents: Int
    let scenarioCents: Int?
    let differenceCents: Int?
    let adjustmentCount: Int
    let lastMonth: String?
    let horizon: Int

    var body: some View {
        Section {
            MetricGrid {
                GridRow {
                    Metric(AppLanguage.text("Difference")) {
                        if let differenceCents {
                            AmountText(differenceCents, signed: true)
                                .foregroundStyle(differenceCents > 0 ? ExpensesTheme.income(for: scheme) : .primary)
                        } else {
                            Text("No changes")
                        }
                    } detail: {
                        Text("over \(horizon) months")
                    }
                    .gridCellColumns(2)
                }
                GridRow {
                    Metric(lastMonth.map { AppLanguage.text("Baseline in \($0)") } ?? AppLanguage.text("Baseline")) {
                        AmountText(baselineCents)
                    } detail: {
                        Text("current rules and spending")
                    }
                    Metric(lastMonth.map { AppLanguage.text("Scenario in \($0)") } ?? AppLanguage.text("Scenario")) {
                        AmountText(scenarioCents ?? baselineCents)
                    } detail: {
                        Text(adjustmentCount == 0 ? AppLanguage.text("no adjustments") : adjustmentCount == 1 ? AppLanguage.text("after 1 adjustment") : AppLanguage.text("after \(adjustmentCount) adjustments"))
                    }
                }
            }
            .padding(.vertical, Spacing.s)
        }
        .expensesRowBackground()
    }
}

/// The scenario's balance against the baseline, with the difference between them.
private struct WhatIfBalanceSection: View {
    @Environment(AppModel.self) private var model
    @State private var selected: Int?

    let months: [ForecastMonth]
    let baseline: [Int]
    let scenario: [Int]?

    private var differenceColor: Color {
        Color.primary.opacity(0.08)
    }

    var body: some View {
        Section("Balance") {
            VStack(alignment: .leading, spacing: Spacing.m) {
                chart
                ChartLegend {
                    if scenario != nil {
                        ChartLegendItem(title: AppLanguage.text("Scenario"), color: .primary, mark: .line)
                        ChartLegendItem(title: AppLanguage.text("Baseline"), color: .secondary, mark: .dash)
                        ChartLegendItem(title: AppLanguage.text("Difference"), color: differenceColor, mark: .area)
                    } else {
                        ChartLegendItem(title: AppLanguage.text("Baseline"), color: .primary, mark: .line)
                    }
                }
            }
            .padding(.vertical, Spacing.s)
        }
        .expensesRowBackground()
    }

    private func title(_ index: Int) -> String {
        index == 0 ? AppLanguage.text("Today") : CalendarMonth(months[index - 1].month).abbreviatedTitle
    }

    private var chart: some View {
        let last = baseline.count - 1
        let labels = [AppLanguage.text("Today")] + months.map { CalendarMonth($0.month).shortTitle }
        return Chart {
            if let scenario {
                ForEach(baseline.indices, id: \.self) { index in
                    AreaMark(
                        x: .value(AppLanguage.text("Month"), index),
                        yStart: .value(AppLanguage.text("Low"), min(baseline[index], scenario[index])),
                        yEnd: .value(AppLanguage.text("High"), max(baseline[index], scenario[index]))
                    )
                    .foregroundStyle(differenceColor)
                    .accessibilityHidden(true)
                }
            }
            ForEach(baseline.indices, id: \.self) { index in
                LineMark(x: .value(AppLanguage.text("Month"), index), y: .value(AppLanguage.text("Balance"), baseline[index]), series: .value(AppLanguage.text("Series"), AppLanguage.text("Baseline")))
                    .foregroundStyle(scenario == nil ? Color.primary : Color.secondary)
                    .lineStyle(scenario == nil ? StrokeStyle(lineWidth: 2) : StrokeStyle(lineWidth: 1.25, dash: [4, 3]))
                    .accessibilityLabel("\(title(index)), baseline")
                    .accessibilityValue(model.amountString(baseline[index]))
            }
            if let scenario {
                ForEach(scenario.indices, id: \.self) { index in
                    LineMark(x: .value(AppLanguage.text("Month"), index), y: .value(AppLanguage.text("Balance"), scenario[index]), series: .value(AppLanguage.text("Series"), AppLanguage.text("Scenario")))
                        .foregroundStyle(Color.primary)
                        .accessibilityLabel("\(title(index)), scenario")
                        .accessibilityValue(model.amountString(scenario[index]))
                }
            }
            if let selected {
                RuleMark(x: .value(AppLanguage.text("Month"), selected))
                    .foregroundStyle(Color.secondary.opacity(0.5))
                    .lineStyle(StrokeStyle(lineWidth: 1))
                    .accessibilityHidden(true)
            }
        }
        .chartTooltip(at: selected) {
            if let selected {
                ChartTooltip(title: title(selected)) {
                    if let scenario {
                        TooltipRow(label: AppLanguage.text("Scenario"), color: .primary) {
                            AmountText(scenario[selected])
                        }
                        TooltipRow(label: AppLanguage.text("Baseline"), color: .secondary) {
                            AmountText(baseline[selected])
                        }
                        TooltipRow(label: AppLanguage.text("Difference"), color: nil) {
                            AmountText(scenario[selected] - baseline[selected], signed: true)
                        }
                    } else {
                        TooltipRow(label: AppLanguage.text("Baseline"), color: .primary) {
                            AmountText(baseline[selected])
                        }
                    }
                }
            }
        }
        .chartXSelection(value: Binding(get: { selected }, set: { selected = $0.map { min(max($0, 0), last) } }))
        .forecastAxes(labels: labels)
    }
}

private struct AdjustmentRow: View {
    @Environment(\.colorScheme) private var scheme

    let adjustment: ForecastScenarioModificationRequest
    let rules: [RecurringRule]
    let categories: [CategorySummary]
    let impact: Int?
    let remove: () -> Void

    var body: some View {
        let kind = AdjustmentKind(rawValue: adjustment.type)!
        HStack(spacing: Spacing.m) {
            TrailingRow {
                Image(systemName: kind.systemImage)
                    .foregroundStyle(.secondary)
                    .glyphColumn()
                    .accessibilityHidden(true)
            } content: {
                VStack(alignment: .leading, spacing: Spacing.xxs) {
                    Text(title(kind))
                        .lineLimit(2)
                    HStack(alignment: .firstTextBaseline, spacing: Spacing.xs) {
                        detail(kind)
                    }
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                }
            } trailing: {
                if let impact {
                    AmountText(impact, decimals: false, signed: true)
                        .foregroundStyle(impact > 0 ? ExpensesTheme.income(for: scheme) : .primary)
                }
            }
            Button(action: remove) {
                Image(systemName: "xmark.circle.fill")
                    .expandedTouchArea()
            }
            .buttonStyle(.plain)
            .foregroundStyle(.tertiary)
            .accessibilityLabel("Remove adjustment")
        }
    }

    private func ruleName(_ id: Int?) -> String {
        rules.first { $0.id == id }?.name ?? AppLanguage.text("Recurring rule")
    }

    private func title(_ kind: AdjustmentKind) -> String {
        switch kind {
        case .removeRule:
            AppLanguage.text("Cancel \(ruleName(adjustment.ruleID))")
        case .modifyRule:
            ruleName(adjustment.ruleID)
        case .addRule, .oneTime:
            adjustment.name ?? ""
        case .adjustCategory:
            categories.first { $0.id == adjustment.categoryID }?.name.categoryDisplayName ?? AppLanguage.text("Category")
        }
    }

    /// The amount, then when it applies: "50 € every month", "45,00 € from Jan 2027", "500 € in Jan 2027".
    @ViewBuilder
    private func detail(_ kind: AdjustmentKind) -> some View {
        let income = adjustment.txType == "income"
        switch kind {
        case .removeRule:
            Text("Recurring rule")
        case .addRule:
            AmountText(adjustment.amountCents ?? 0, decimals: false, signed: income)
            Text((Repeat(rawValue: adjustment.interval ?? "")?.title ?? "").lowercased())
        case .modifyRule:
            // A rule's new amount is in the rule's currency.
            AmountText(adjustment.newAmountCents ?? 0, currencyCode: rules.first { $0.id == adjustment.ruleID }?.currencyCode ?? "EUR")
            Text("from \(CalendarMonth(adjustment.effectiveMonth ?? "").abbreviatedTitle)")
        case .oneTime:
            AmountText(adjustment.amountCents ?? 0, decimals: false, signed: income)
            Text("in \(CalendarMonth(adjustment.month ?? "").abbreviatedTitle)")
        case .adjustCategory:
            AmountText(adjustment.newMonthlyCents ?? 0, decimals: false)
            Text("per month")
        }
    }
}

/// One adjustment, entered like a transaction: the amount in large figures, then
/// chips for what it changes and when.
private struct AdjustmentSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @Environment(\.colorScheme) private var scheme

    let kind: AdjustmentKind
    let rules: [RecurringRule]
    let categories: [CategorySummary]
    let onAdd: (ForecastScenarioModificationRequest) -> Void

    @State private var amount = ""
    @State private var name = ""
    @State private var income = false
    @State private var repeats = Repeat.monthly
    @State private var ruleID: Int?
    @State private var categoryID: Int?
    @State private var month = CalendarMonth.current.adding(1)
    @State private var amountError: String?
    @State private var nameError: String?
    @State private var choiceError: String?
    @FocusState private var amountFocused: Bool

    private let months = (1...12).map { CalendarMonth.current.adding($0) }

    private var named: Bool {
        kind == .addRule || kind == .oneTime
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: Spacing.xl) {
                    if kind != .removeRule {
                        EntryAmountField(text: $amount, income: named && income, prompt: AppFormatters.amount(0, currencyCode: currencyCode))
                            .focused($amountFocused)
                            .fieldError(amountError)
                    }
                    if named {
                        TextField("Name", text: $name)
                            .font(.title3)
                            .fieldError(nameError)
                    }
                    ChipFlow {
                        if kind == .removeRule || kind == .modifyRule {
                            ruleChip
                        }
                        if kind == .addRule {
                            Menu {
                                Picker("Repeats", selection: $repeats) {
                                    ForEach(Repeat.allCases) { option in
                                        Text(option.title).tag(option)
                                    }
                                }
                            } label: {
                                EntryChip(repeats.title, systemImage: "repeat", isSet: true)
                            }
                        }
                        if kind == .modifyRule || kind == .oneTime {
                            Menu {
                                Picker("Month", selection: $month) {
                                    ForEach(months, id: \.self) { option in
                                        Text(option.title).tag(option)
                                    }
                                }
                            } label: {
                                EntryChip(kind == .modifyRule ? AppLanguage.text("From \(month.abbreviatedTitle)") : month.abbreviatedTitle, systemImage: "calendar", isSet: true)
                            }
                        }
                        if kind == .adjustCategory {
                            categoryChip
                        }
                    }
                    .buttonStyle(.plain)

                    if let choiceError {
                        FieldError(choiceError)
                    }
                }
                .padding(Spacing.xl)
            }
            .scrollDismissesKeyboard(.interactively)
            .background(ExpensesTheme.surface(for: scheme))
            .navigationTitle(kind.title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    DiscardButton(hasChanges: hasInput)
                }
                if named {
                    ToolbarItem(placement: .principal) {
                        Picker("Type", selection: $income) {
                            Text("Expense").tag(false)
                            Text("Income").tag(true)
                        }
                        .pickerStyle(.segmented)
                        .fixedSize()
                    }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Add", role: .confirm, action: submit)
                }
            }
        }
        .interactiveDismissDisabled(hasInput)
        .task {
            amountFocused = kind != .removeRule
        }
    }

    private var hasInput: Bool {
        !amount.isEmpty || !name.isEmpty || ruleID != nil || categoryID != nil
    }

    // A new amount for a rule is in the rule's currency; other amounts are in euros.
    private var currencyCode: String {
        kind == .modifyRule ? rules.first { $0.id == ruleID }?.currencyCode ?? "EUR" : "EUR"
    }

    private var ruleChip: some View {
        let rule = rules.first { $0.id == ruleID }
        return Menu {
            // A button with two texts shows the amount as the item's subtitle.
            ForEach(rules) { rule in
                Button {
                    ruleID = rule.id
                } label: {
                    if rule.id == ruleID {
                        Image(systemName: "checkmark")
                    }
                    Text(rule.name ?? AppLanguage.text("Recurring rule"))
                    Text(model.amountsHidden ? AppLanguage.text("Hidden amount") : AppFormatters.amount(rule.amountCents, currencyCode: rule.currencyCode))
                }
            }
        } label: {
            if let rule {
                EntryChip(rule.name ?? AppLanguage.text("Recurring rule"), isSet: true) {
                    CategoryGlyph(categoryID: rule.categoryID, iconKey: rule.category?.icon, name: rule.category?.name, color: rule.category?.color)
                        .glyphColumn(18)
                }
            } else {
                EntryChip(AppLanguage.text("Rule"), systemImage: "repeat", isSet: false)
            }
        }
        .accessibilityLabel("Rule")
        .accessibilityValue(rule?.name ?? "")
    }

    private var categoryChip: some View {
        let category = categories.first { $0.id == categoryID }
        return Menu {
            Picker("Category", selection: $categoryID) {
                ForEach(categories) { category in
                    Label(category.name.categoryDisplayName, systemImage: categorySymbolName(for: resolvedCategoryIconKey(category.icon, name: category.name)))
                        .tag(Optional(category.id))
                }
            }
        } label: {
            if let category {
                EntryChip(category.name.categoryDisplayName, isSet: true) {
                    CategoryGlyph(categoryID: category.id, iconKey: category.icon, name: category.name, color: category.color)
                        .glyphColumn(18)
                }
            } else {
                EntryChip(AppLanguage.text("Category"), systemImage: "square.on.circle", isSet: false)
            }
        }
        .accessibilityLabel("Category")
        .accessibilityValue(category?.name.categoryDisplayName ?? "")
    }

    private func submit() {
        let cents = AppFormatters.parseAmountCents(amount)
        let title = name.trimmingCharacters(in: .whitespacesAndNewlines)
        amountError = kind != .removeRule && cents == nil ? AppLanguage.text("Enter a valid amount.") : nil
        nameError = named && title.isEmpty ? AppLanguage.text("Enter a name.") : nil
        choiceError = switch kind {
        case .removeRule, .modifyRule:
            ruleID == nil ? AppLanguage.text("Choose a rule.") : nil
        case .adjustCategory:
            categoryID == nil ? AppLanguage.text("Choose a category.") : nil
        case .addRule, .oneTime:
            nil
        }
        guard amountError == nil, nameError == nil, choiceError == nil else {
            return
        }
        let type = income ? "income" : "expense"
        let adjustment: ForecastScenarioModificationRequest = switch kind {
        case .removeRule:
            .init(type: kind.rawValue, ruleID: ruleID)
        case .addRule:
            .init(type: kind.rawValue, name: title, txType: type, amountCents: cents, interval: repeats.rawValue)
        case .modifyRule:
            .init(type: kind.rawValue, ruleID: ruleID, newAmountCents: cents, effectiveMonth: month.value)
        case .oneTime:
            .init(type: kind.rawValue, name: title, txType: type, amountCents: cents, month: month.value)
        case .adjustCategory:
            .init(type: kind.rawValue, categoryID: categoryID, newMonthlyCents: cents)
        }
        onAdd(adjustment)
        dismiss()
    }
}
