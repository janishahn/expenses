import Charts
import SwiftUI

enum BudgetKind: Hashable {
    case month
    case year
}

struct BudgetKey: Hashable {
    let kind: BudgetKind
    let scopeCategoryID: Int?
}

extension BudgetsResponse {
    var budgetMonth: CalendarMonth {
        CalendarMonth(year: year, month: month)
    }

    var overall: BudgetScope? {
        budgets.first { $0.scopeCategoryID == nil }
    }

    var categoryBudgets: [BudgetScope] {
        budgets.filter { $0.scopeCategoryID != nil }
    }

    func budget(_ key: BudgetKey) -> BudgetScope? {
        (key.kind == .month ? budgets : yearlyBudgets).first { $0.scopeCategoryID == key.scopeCategoryID }
    }

    func progress(_ scope: Int?) -> BudgetProgress? {
        progress.first { $0.scopeCategoryID == scope }
    }

    func spent(_ kind: BudgetKind, _ budget: BudgetScope) -> Int {
        switch kind {
        case .month:
            progress(budget.scopeCategoryID)?.spentCents ?? 0
        case .year:
            yearlySpent.first { $0.scopeCategoryID == budget.scopeCategoryID }?.spentCents ?? 0
        }
    }

    func category(_ id: Int?) -> BudgetCategory? {
        categories.first { $0.id == id }
    }

    func activeTemplate(_ kind: BudgetKind, scope: Int?) -> BudgetTemplateRow? {
        activeTemplates(kind).first { $0.category?.id == scope }
    }

    var inactiveTemplates: [BudgetTemplateRow] {
        let active = Set((activeTemplates(.month) + activeTemplates(.year)).map(\.id))
        return templates.filter { !active.contains($0.id) }
    }

    private func activeTemplates(_ kind: BudgetKind) -> [BudgetTemplateRow] {
        let day = kind == .month ? budgetMonth.start : CalendarMonth(year: yearValue, month: 1).start
        let frequency = kind == .month ? "monthly" : "yearly"
        var scopes = Set<Int?>()
        return templates
            .filter { $0.frequency == frequency && $0.startsOn <= day && ($0.endsOn.map { $0 >= day } ?? true) }
            .sorted { $0.startsOn > $1.startsOn }
            .filter { scopes.insert($0.category?.id).inserted }
    }
}

struct BudgetsView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dynamicTypeSize) private var typeSize
    @Environment(\.colorScheme) private var scheme
    @Binding var month: CalendarMonth
    @State private var comparing = false
    @State private var showsInactive = false
    @State private var adding = false
    @State private var overallPace: (request: PaceRequest, result: Result<BudgetBurndownResponse, APIErrorInfo>)?
    @State private var removing: BudgetTemplateRow?
    @State private var failure: String?

    private struct PaceRequest: Equatable {
        let month: CalendarMonth
        let comparing: Bool
        let budgetCents: Int
        let spentCents: Int
    }

    var body: some View {
        List {
            if let budgets = listedBudgets {
                content(budgets)
                    .disabled(budgets.budgetMonth != month)
            } else if model.showsBudgetsLoadFailed {
                UnavailableStateSection(
                    title: AppLanguage.text("Couldn't load budgets"),
                    systemImage: "exclamationmark.triangle",
                    message: model.lastError?.message
                ) {
                    await model.loadBudgets(month: month.value)
                }
            } else {
                LoadingStateSection(title: AppLanguage.text("Loading budgets"))
            }
        }
        .refreshable {
            await model.loadBudgets(month: month.value)
        }
        .navigationTitle("Budgets")
        .navigationSubtitle((listedBudgets?.budgetMonth ?? month).title)
        .expensesScreenStyle()
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                Menu {
                    MonthSteps(title: month.abbreviatedTitle) { months in
                        month = month.adding(months)
                    }
                    Button("This Month", systemImage: "calendar") {
                        month = .current
                    }
                    .disabled(month == .current)
                } label: {
                    Label("Month", systemImage: "calendar")
                }
                Button {
                    adding = true
                } label: {
                    Label("Add Budget", systemImage: "plus")
                }
                .disabled(shownBudgets == nil)
                Menu {
                    Toggle("Compare Previous Month", systemImage: "clock.arrow.circlepath", isOn: $comparing)
                        .disabled(shownBudgets?.overall == nil)
                    Toggle("Show Ended and Future Budgets", systemImage: "calendar.badge.clock", isOn: $showsInactive)
                    Divider()
                    HideAmountsButton()
                } label: {
                    Label("More", systemImage: "ellipsis")
                }
            }
        }
        .navigationDestination(for: BudgetKey.self) { key in
            BudgetDetailView(key: key)
        }
        .sheet(isPresented: $adding) {
            if let budgets = shownBudgets {
                AddBudgetSheet(budgets: budgets)
            }
        }
        .alert(
            AppLanguage.text("Remove the \(removing.map(Self.label) ?? "") budget?"),
            isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } }),
            presenting: removing
        ) { template in
            Button("Cancel", role: .cancel) {}
            Button("Remove", role: .destructive) {
                Task {
                    if !(await model.deleteBudgetTemplate(id: template.id)) {
                        failure = model.lastError?.message ?? AppLanguage.text("Unable to remove the budget.")
                    }
                }
            }
        }
        .failureAlert(AppLanguage.text("Couldn't remove the budget"), message: $failure)
        .task(id: month) {
            await model.loadBudgets(month: month.value)
        }
        .task(id: paceRequest) {
            guard let paceRequest else {
                return
            }
            let result = await model.chart {
                try await $0.budgetBurndown(
                    month: paceRequest.month.value,
                    scope: "overall",
                    compareMonth: paceRequest.comparing ? paceRequest.month.adding(-1).value : nil,
                    token: $1
                )
            }
            if !Task.isCancelled {
                overallPace = (paceRequest, result)
            }
        }
    }

    private var shownBudgets: BudgetsResponse? {
        model.budgets.flatMap { $0.budgetMonth == month ? $0 : nil }
    }

    private var listedBudgets: BudgetsResponse? {
        shownBudgets ?? (model.showsBudgetsLoadFailed ? nil : model.budgets)
    }

    private var paceRequest: PaceRequest? {
        guard let budgets = shownBudgets, let overall = budgets.overall else {
            return nil
        }
        return PaceRequest(month: month, comparing: comparing, budgetCents: overall.amountCents, spentCents: budgets.spent(.month, overall))
    }

    @ViewBuilder
    private func content(_ budgets: BudgetsResponse) -> some View {
        let inactive = showsInactive ? budgets.inactiveTemplates : []
        if budgets.budgets.isEmpty && budgets.yearlyBudgets.isEmpty && inactive.isEmpty {
            Section {
                ContentUnavailableView {
                    Label("No budgets for \(budgets.budgetMonth.title)", systemImage: "target")
                } actions: {
                    Button("Add Budget") {
                        adding = true
                    }
                }
            }
            .listRowBackground(Color.clear)
        } else {
            if !budgets.budgets.isEmpty {
                summary(budgets)
            }
            if budgets.overall != nil {
                Section("Overall pace") {
                    if let overallPace, overallPace.request.month == budgets.budgetMonth {
                        switch overallPace.result {
                        case .success(let data):
                            PaceChart(data: data, month: budgets.budgetMonth, height: 150)
                                .padding(.vertical, Spacing.s)
                        case .failure:
                            ChartMessage(text: AppLanguage.text("The pace chart is unavailable."), minHeight: PaceChart.slotHeight)
                        }
                    } else {
                        ChartMessage(text: AppLanguage.text("Loading…"), minHeight: PaceChart.slotHeight)
                    }
                }
                .expensesRowBackground()
            }
            budgetSection(budgets, kind: .month)
            budgetSection(budgets, kind: .year)
            if !inactive.isEmpty {
                Section("Ended and future") {
                    ForEach(inactive) { template in
                        inactiveRow(template)
                    }
                }
                .expensesRowBackground()
            }
        }
    }

    private func summary(_ budgets: BudgetsResponse) -> some View {
        let overall = budgets.overall
        let categoryBudgets = budgets.categoryBudgets
        let allocation = overall?.amountCents ?? categoryBudgets.reduce(0) { $0 + $1.amountCents }
        let spent = budgets.progress(nil)?.spentCents ?? categoryBudgets.reduce(0) { $0 + budgets.spent(.month, $1) }
        let head = VStack(alignment: .leading, spacing: 0) {
            Text(overall == nil ? AppLanguage.text("Category budgets") : AppLanguage.text("Overall budget"))
                .font(.subheadline)
                .foregroundStyle(.secondary)
            let allocated = HStack(spacing: Spacing.xs) {
                Text("of")
                AmountText(allocation, decimals: false)
            }
            .font(.subheadline)
            .foregroundStyle(.secondary)
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .firstTextBaseline, spacing: Spacing.s) {
                    AmountText(spent, decimals: false)
                        .font(.title.weight(.semibold))
                    allocated
                }
                VStack(alignment: .leading, spacing: Spacing.xxs) {
                    AmountText(spent, decimals: false)
                        .font(.title.weight(.semibold))
                    allocated
                }
            }
            BudgetBar(spentCents: spent, budgetCents: allocation, pace: budgets.budgetMonth.pace)
                .padding(.top, Spacing.m)
        }
        .padding(.vertical, Spacing.s)
        return Section {
            if overall != nil {
                NavigationLink(value: BudgetKey(kind: .month, scopeCategoryID: nil)) {
                    head
                }
                .navigationLinkIndicatorVisibility(.hidden)
            } else {
                head
            }
        }
        .expensesRowBackground()
    }

    private func budgetSection(_ budgets: BudgetsResponse, kind: BudgetKind) -> some View {
        let rows = kind == .month ? budgets.categoryBudgets : budgets.yearlyBudgets
        let totals = rows.first { $0.scopeCategoryID == nil }.map { [$0] } ?? rows
        let period = kind == .month ? budgets.budgetMonth.title : String(budgets.yearValue)
        return Section {
            if rows.isEmpty {
                Text(kind == .month ? AppLanguage.text("No category budgets for \(period)") : AppLanguage.text("No annual budgets for \(period)"))
                    .foregroundStyle(.secondary)
            } else {
                ForEach(rows) { budget in
                    let category = budgets.category(budget.scopeCategoryID)
                    NavigationLink(value: BudgetKey(kind: kind, scopeCategoryID: budget.scopeCategoryID)) {
                        TrailingRow {
                            ScopeGlyph(categoryID: budget.scopeCategoryID, iconKey: category?.icon, color: category?.color, name: budget.scopeLabel)
                        } content: {
                            Text(budget.scopeLabel.categoryDisplayName)
                        } trailing: {
                            SpentAgainst(spentCents: budgets.spent(kind, budget), budgetCents: budget.amountCents)
                                .font(.subheadline)
                                .foregroundStyle(.secondary)
                        } below: {
                            BudgetBar(
                                spentCents: budgets.spent(kind, budget),
                                budgetCents: budget.amountCents,
                                pace: kind == .month ? budgets.budgetMonth.pace : nil
                            )
                        }
                        .padding(.vertical, Spacing.xs)
                    }
                    .navigationLinkIndicatorVisibility(.hidden)
                }
            }
        } header: {
            AdaptiveRow {
                Text(kind == .month ? AppLanguage.text("Monthly") : AppLanguage.text("Annual"))
            } trailing: {
                if !rows.isEmpty {
                    SpentAgainst(
                        spentCents: totals.reduce(0) { $0 + budgets.spent(kind, $1) },
                        budgetCents: totals.reduce(0) { $0 + $1.amountCents }
                    )
                    .fontWeight(.regular)
                }
            }
        }
        .expensesRowBackground()
    }

    private func inactiveRow(_ template: BudgetTemplateRow) -> some View {
        let yearly = template.frequency == "yearly"
        let period = { (date: Date) in
            date.formatted(yearly ? Date.FormatStyle(locale: AppFormatters.displayLocale, timeZone: .gmt).year() : Date.FormatStyle(locale: AppFormatters.displayLocale, timeZone: .gmt).month(.abbreviated).year())
        }
        return TrailingRow {
            ScopeGlyph(categoryID: template.category?.id, iconKey: template.category?.icon, color: template.category?.color, name: Self.label(template))
        } content: {
            VStack(alignment: .leading, spacing: Spacing.xxs) {
                Text(Self.label(template))
                Text("\(model.amountString(template.amountCents, decimals: false)) per \(yearly ? "year" : "month") from \(period(template.startsOn))\(template.endsOn.map { " to \(period($0))" } ?? "")")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .lineLimit(typeSize.isAccessibilitySize ? nil : 2)
            }
        } trailing: {
            Button {
                removing = template
            } label: {
                Image(systemName: "trash")
                    .foregroundStyle(.secondary)
                    .expandedTouchArea()
            }
            .buttonStyle(.borderless)
            .accessibilityLabel("Remove the \(Self.label(template)) budget")
        }
        .opacity(0.75)
        .swipeActions(edge: .trailing) {
            Button("Remove", systemImage: "trash") {
                removing = template
            }
            .tint(ExpensesTheme.expense(for: scheme))
        }
    }

    private static func label(_ template: BudgetTemplateRow) -> String {
        template.category?.name.categoryDisplayName ?? AppLanguage.text("All expense categories")
    }
}

struct SpentAgainst: View {
    let spentCents: Int
    let budgetCents: Int
    var decimals = false

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: Spacing.xs) {
                AmountText(spentCents, decimals: decimals)
                Text("of")
                AmountText(budgetCents, decimals: decimals)
            }
            FittingAmount {
                VStack(alignment: .leading, spacing: Spacing.xxs) {
                    AmountText(spentCents, decimals: decimals)
                    HStack(spacing: Spacing.xs) {
                        Text("of")
                        AmountText(budgetCents, decimals: decimals)
                    }
                }
            }
        }
    }
}

struct ScopeGlyph: View {
    @Environment(\.colorScheme) private var scheme

    let categoryID: Int?
    let iconKey: String?
    let color: Int?
    let name: String

    var body: some View {
        if let categoryID {
            CategoryGlyph(categoryID: categoryID, iconKey: iconKey, name: name, color: color)
        } else {
            Image(systemName: "square.grid.2x2")
                .font(.callout)
                .foregroundStyle(ExpensesTheme.category(nil, for: scheme))
                .glyphColumn()
                .accessibilityHidden(true)
        }
    }
}

struct PaceChart: View {
    @Environment(AppModel.self) private var model
    @ScaledMetric(relativeTo: .caption2) private var edge = 8.0

    let data: BudgetBurndownResponse
    let month: CalendarMonth
    let height: CGFloat

    static let slotHeight: CGFloat = 194

    private struct Point: Identifiable {
        let series: String
        let day: Int
        let cents: Int
        var id: String { "\(series)-\(day)" }
    }

    var body: some View {
        let elapsed = month.daysElapsed
        let even = (1...data.daysInMonth).map { day in
            Point(series: AppLanguage.text("Even pace"), day: day, cents: Int((Double(data.budgetAmountCents) * Double(day) / Double(data.daysInMonth)).rounded()))
        }
        let actual = data.dailySeries.filter { $0.day <= elapsed }.map { Point(series: AppLanguage.text("Actual"), day: $0.day, cents: $0.cumulativeCents) }
        let previous = data.compareDailySeries.filter { $0.day <= data.daysInMonth }.map {
            Point(series: AppLanguage.text("Previous month"), day: $0.day, cents: $0.cumulativeCents)
        }
        VStack(alignment: .leading, spacing: Spacing.m) {
            Chart {
                ForEach(even) { point in
                    line(point)
                        .foregroundStyle(Color.secondary)
                        .lineStyle(StrokeStyle(lineWidth: 1.25, dash: [4, 3]))
                }
                ForEach(previous) { point in
                    line(point)
                        .foregroundStyle(Color.secondary)
                        .lineStyle(StrokeStyle(lineWidth: 1.25))
                }
                ForEach(actual) { point in
                    line(point)
                        .foregroundStyle(Color.primary)
                        .lineStyle(StrokeStyle(lineWidth: 2))
                }
                if elapsed > 0 && elapsed < data.daysInMonth {
                    RuleMark(x: .value(AppLanguage.text("Day"), elapsed))
                        .foregroundStyle(Color.secondary.opacity(0.6))
                        .lineStyle(StrokeStyle(lineWidth: 1, dash: [2, 3]))
                }
            }
            .chartXScale(domain: 1...data.daysInMonth, range: .plotDimension(padding: edge))
            .chartXAxis {
                AxisMarks(values: [1, 10, 20, 30].filter { $0 <= data.daysInMonth }) { value in
                    AxisValueLabel {
                        if let day = value.as(Int.self) {
                            Text("\(day)")
                                .fixedSize()
                        }
                    }
                }
            }
            .amountYAxis()
            .frame(height: height)

            ChartLegend {
                ChartLegendItem(title: AppLanguage.text("Actual"), color: .primary, mark: .line)
                ChartLegendItem(title: AppLanguage.text("Even pace"), color: .secondary, mark: .dash)
                if !previous.isEmpty {
                    ChartLegendItem(title: AppLanguage.text("Previous month"), color: .secondary, mark: .line)
                }
            }
        }
    }

    private func line(_ point: Point) -> some ChartContent {
        LineMark(x: .value(AppLanguage.text("Day"), point.day), y: .value(AppLanguage.text("Amount"), point.cents), series: .value(AppLanguage.text("Series"), point.series))
            .accessibilityLabel("\(point.series), \(month.day(point.day).formatted(Date.FormatStyle(locale: AppFormatters.displayLocale, timeZone: .gmt).month(.abbreviated).day()))")
            .accessibilityValue(model.amountString(point.cents))
    }
}
