import Charts
import SwiftUI

struct DashboardView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Binding var path: [Int]
    let openBudgets: () -> Void
    let openTransactions: () -> Void
    @State private var selectedPeriod: DashboardPeriod = .thisMonth
    @State private var excludedTagIDs: Set<Int> = []
    @State private var draftExcludedTagIDs: Set<Int> = []
    @State private var presentingFilters = false
    // What last loaded in full and when, so coming back to the tab within a minute does
    // not load it again. Edits on another device show after that minute.
    @State private var loadedKey: String?
    @State private var loadedBalanceRevision: Int?
    @State private var loadedAt = Date.distantPast

    // An edit to a transaction reloads the charts with the summary.
    private var reloadKey: String {
        let excluded = excludedTagIDs.sorted().map(String.init).joined(separator: ",")
        return "\(selectedPeriod.rawValue)-\(excluded)-\(model.ledgerRevision)"
    }

    var body: some View {
        NavigationStack(path: $path) {
            List {
                if !excludedTagIDs.isEmpty {
                    Section {
                        HStack(spacing: 10) {
                            Button {
                                draftExcludedTagIDs = excludedTagIDs
                                presentingFilters = true
                            } label: {
                                Label("Excluding \(excludedTagNames.formatted(.list(type: .and)))", systemImage: "line.3.horizontal.decrease.circle.fill")
                                    .lineLimit(1)
                            }
                            .buttonStyle(.plain)

                            Spacer(minLength: 8)

                            Button {
                                excludedTagIDs = []
                            } label: {
                                Image(systemName: "xmark.circle.fill")
                                    .foregroundStyle(.secondary)
                                    .expandedTouchArea()
                            }
                            .buttonStyle(.plain)
                            .accessibilityLabel("Clear tag exclusions")
                        }
                        .font(.callout.weight(.medium))
                    }
                    .expensesRowBackground()
                }

                if let dashboard = model.dashboard {
                    let pace = budgetPace(for: dashboard.period)
                    let categoriesByID = Dictionary(uniqueKeysWithValues: dashboard.categories.map { ($0.id, $0) })

                    Section {
                        DashboardSummary(dashboard: dashboard, pace: pace)
                    }
                    .expensesRowBackground()

                    Section {
                        let budgets = dashboard.categoryBudgetPulse ?? []
                        if budgets.isEmpty {
                            Text("No category budgets this month")
                                .foregroundStyle(.secondary)
                        } else {
                            ForEach(budgets) { budget in
                                Button(action: openBudgets) {
                                    BudgetPulseRow(
                                        categoryID: budget.scopeCategoryID,
                                        iconKey: categoriesByID[budget.scopeCategoryID]?.icon,
                                        color: model.categoryColor(budget.scopeCategoryID),
                                        label: budget.scopeLabel,
                                        spentCents: budget.spentCents,
                                        budgetCents: budget.amountCents,
                                        pace: pace
                                    )
                                }
                                .tint(.primary)
                            }
                        }
                    } header: {
                        SectionLink(title: "Budgets", destination: "Budgets", action: openBudgets)
                    }
                    .expensesRowBackground()

                    Section {
                        if dashboard.recent.isEmpty {
                            Text("No transactions in this period")
                                .foregroundStyle(.secondary)
                        } else {
                            ForEach(dashboard.recent.prefix(7)) { transaction in
                                Button {
                                    path.append(transaction.id)
                                } label: {
                                    LedgerRow(
                                        transaction: transaction,
                                        category: transaction.category.map { categoriesByID[$0.id] ?? $0 }
                                    )
                                }
                                .tint(.primary)
                            }
                        }
                    } header: {
                        SectionLink(title: "Recent", destination: "Transactions", action: openTransactions)
                    }
                    .expensesRowBackground()

                    BalanceSection(history: model.dashboardBalanceHistory, forecast: model.dashboardForecast)
                    SpendingBandsSection(bands: model.dashboardSpendingBands)
                    CategoryShareSection(donut: dashboard.donut)

                    Section("Durable purchases") {
                        let durable = dashboard.durablePurchases ?? []
                        if durable.isEmpty {
                            Text("No durable purchases are being tracked")
                                .foregroundStyle(.secondary)
                        } else {
                            ForEach(durable) { item in
                                Button {
                                    path.append(item.transactionID)
                                } label: {
                                    HStack(spacing: 12) {
                                        CategoryGlyph(categoryID: item.category?.id, iconKey: item.category?.icon, name: item.category?.name, color: item.category?.color)
                                        Text(item.title ?? "Untitled")
                                            .lineLimit(1)
                                        Spacer(minLength: 8)
                                        // Past its expected lifespan, the count stands alone, as on the web.
                                        Text(item.daysOwned > item.expectedLifespanDays
                                            ? "\(item.daysOwned.formatted()) days"
                                            : "\(item.daysOwned.formatted()) of \(item.expectedLifespanDays.formatted()) days")
                                            .font(.subheadline)
                                            .monospacedDigit()
                                            .foregroundStyle(.secondary)
                                    }
                                    .contentShape(Rectangle())
                                }
                                .tint(.primary)
                            }
                        }
                    }
                    .expensesRowBackground()
                } else if model.showsDashboardLoadFailed {
                    UnavailableStateSection(title: "Couldn't load the dashboard", systemImage: "exclamationmark.triangle", message: model.lastError?.message) {
                        await loadPeriodData()
                    }
                } else {
                    LoadingStateSection(title: "Loading dashboard")
                }
            }
            .refreshable {
                async let period: Void = loadPeriodData()
                async let balance: Void = model.loadDashboardBalance()
                _ = await (period, balance)
            }
            .quickAddButton()
            .navigationTitle("Dashboard")
            .navigationSubtitle(periodSubtitle)
            .expensesScreenStyle()
            .toolbar {
                ToolbarItemGroup(placement: .topBarTrailing) {
                    Menu {
                        Picker("Period", selection: $selectedPeriod) {
                            ForEach(DashboardPeriod.allCases) { period in
                                Text(period.title).tag(period)
                            }
                        }
                    } label: {
                        Label("Period", systemImage: "calendar")
                    }

                    Button {
                        draftExcludedTagIDs = excludedTagIDs
                        presentingFilters = true
                    } label: {
                        Label(
                            "Exclude tags",
                            systemImage: excludedTagIDs.isEmpty
                                ? "line.3.horizontal.decrease"
                                : "line.3.horizontal.decrease.circle.fill"
                        )
                    }

                    Button {
                        withAnimation(reduceMotion ? nil : .easeOut(duration: 0.2)) {
                            model.amountsHidden.toggle()
                        }
                    } label: {
                        Label(model.amountsHidden ? "Show amounts" : "Hide amounts", systemImage: model.amountsHidden ? "eye" : "eye.slash")
                    }
                }
            }
            .sensoryFeedback(.selection, trigger: selectedPeriod)
            .sheet(isPresented: $presentingFilters, onDismiss: resetDraftFilters) {
                DashboardFiltersSheet(
                    excludedTagIDs: $draftExcludedTagIDs,
                    tags: currentTags,
                    onApply: {
                        excludedTagIDs = draftExcludedTagIDs
                    },
                    onClear: {
                        draftExcludedTagIDs = []
                        excludedTagIDs = []
                    }
                )
                .presentationDetents([.medium, .large])
            }
            .task(id: model.ledgerRevision) {
                let revision = model.ledgerRevision
                guard revision != loadedBalanceRevision || !loadedRecently else {
                    return
                }
                await model.loadDashboardBalance()
                if !Task.isCancelled, case .success = model.dashboardBalanceHistory, case .success = model.dashboardForecast {
                    loadedBalanceRevision = revision
                }
            }
            .task(id: reloadKey) {
                let key = reloadKey
                guard key != loadedKey || !loadedRecently else {
                    return
                }
                await loadPeriodData()
                if !Task.isCancelled, model.lastError == nil, case .success = model.dashboardSpendingBands {
                    loadedKey = key
                    loadedAt = .now
                }
            }
            .navigationDestination(for: Int.self) { id in
                TransactionDetailView(transactionID: id)
            }
            .animation(.easeInOut(duration: 0.18), value: model.showsDashboardInitialLoading)
        }
    }

    private var loadedRecently: Bool {
        loadedAt.timeIntervalSinceNow > -60
    }

    private var periodSubtitle: String {
        let month = Date.FormatStyle.dateTime.month(.wide).year()
        switch selectedPeriod {
        case .thisMonth:
            return Date.now.formatted(month)
        case .lastMonth:
            return Calendar.current.date(byAdding: .month, value: -1, to: .now)!.formatted(month)
        case .all:
            return selectedPeriod.title
        }
    }

    private var currentTags: [TransactionTag] {
        model.dashboard?.tags ?? model.activeTags.map { TransactionTag(id: $0.id, name: $0.name) }
    }

    private var excludedTagNames: [String] {
        excludedTagIDs.sorted().compactMap { id in
            currentTags.first(where: { $0.id == id })?.name
        }
    }

    private func loadPeriodData() async {
        let excluded = excludedTagIDs.sorted()
        async let summary: Void = model.loadDashboard(period: selectedPeriod.rawValue, excludedTagIDs: excluded)
        async let bands: Void = model.loadDashboardSpendingBands(period: selectedPeriod.rawValue, excludedTagIDs: excluded)
        _ = await (summary, bands)
    }

    // Even spending pace through the budget month: today, or the final day of last month.
    private func budgetPace(for period: Period) -> Double {
        var calendar = Calendar(identifier: .gregorian)
        var asOf = Date.now
        if period.slug == "last_month" {
            // Date-only API values decode as midnight UTC.
            calendar.timeZone = .gmt
            asOf = period.end
        }
        let day = calendar.component(.day, from: asOf)
        let days = calendar.range(of: .day, in: .month, for: asOf)!.count
        return Double(day) / Double(days)
    }

    private func resetDraftFilters() {
        draftExcludedTagIDs = excludedTagIDs
    }
}

private struct DashboardFiltersSheet: View {
    @Environment(\.dismiss) private var dismiss
    @Binding var excludedTagIDs: Set<Int>
    let tags: [TransactionTag]
    var onApply: () -> Void
    var onClear: () -> Void

    var body: some View {
        NavigationStack {
            Form {
                TagExclusionSection(
                    tags: tags,
                    selectedIDs: $excludedTagIDs,
                    includedTagID: nil
                )
            }
            .navigationTitle("Dashboard Filters")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Reset") {
                        onClear()
                        dismiss()
                    }
                    .disabled(excludedTagIDs.isEmpty)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") {
                        onApply()
                        dismiss()
                    }
                    .fontWeight(.semibold)
                }
            }
        }
    }
}

private enum DashboardPeriod: String, CaseIterable, Identifiable {
    case thisMonth = "this_month"
    case lastMonth = "last_month"
    case all = "all"

    var id: String { rawValue }

    var title: String {
        switch self {
        case .thisMonth:
            "This Month"
        case .lastMonth:
            "Last Month"
        case .all:
            "All Time"
        }
    }
}

private struct DashboardSummary: View {
    @Environment(\.colorScheme) private var scheme

    let dashboard: DashboardResponse
    let pace: Double

    var body: some View {
        let kpis = dashboard.kpis
        let net = kpis.income - kpis.expenses
        VStack(alignment: .leading, spacing: 0) {
            Text("Spent")
                .font(.subheadline)
                .foregroundStyle(.secondary)
            AmountText(kpis.expenses)
                .font(.title.weight(.semibold))
                .padding(.vertical, 1)
            if let deltas = dashboard.deltas, let window = dashboard.comparisonPeriod {
                HStack(spacing: 4) {
                    AmountText(deltas.expenses, decimals: false, signed: true)
                    Text("vs \(AppFormatters.comparisonWindow(start: window.start, end: window.end))")
                }
                .font(.footnote)
                .foregroundStyle(.secondary)
            }

            if let budget = dashboard.budgetPace {
                Divider()
                    .padding(.vertical, 12)
                overallBudget(budget)
            }

            Divider()
                .padding(.vertical, 12)

            // At large text sizes the three figures stack.
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .top, spacing: 0) {
                    metrics(kpis.balance, kpis.income, net)
                }
                VStack(alignment: .leading, spacing: 8) {
                    metrics(kpis.balance, kpis.income, net)
                }
            }
        }
        .padding(.vertical, 6)
    }

    @ViewBuilder
    private func metrics(_ balance: Int, _ income: Int, _ net: Int) -> some View {
        metric("Balance", AmountText(balance), .primary)
        metric("Income", AmountText(income), .primary)
        metric("Net", AmountText(net, signed: true), net >= 0 ? ExpensesTheme.income(for: scheme) : .primary)
    }

    private func overallBudget(_ budget: DashboardBudgetPace) -> some View {
        VStack(spacing: 0) {
            AdaptiveRow {
                Text("Overall budget")
            } trailing: {
                SpentAgainst(spentCents: budget.spentCents, budgetCents: budget.budgetCents)
            }
            .font(.subheadline)
            .foregroundStyle(.secondary)

            BudgetBar(spentCents: budget.spentCents, budgetCents: budget.budgetCents, pace: pace)
                .padding(.top, 9)
        }
    }

    private func metric(_ label: String, _ value: AmountText, _ color: Color) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(label)
                .font(.footnote)
                .foregroundStyle(.secondary)
            value
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(color)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
    }
}

private struct BalanceSection: View {
    @Environment(AppModel.self) private var model
    // Room for the first and last month's label at every text size.
    @ScaledMetric(relativeTo: .caption2) private var edge = 12.0

    let history: Result<BalanceHistoryResponse, APIErrorInfo>?
    let forecast: Result<ForecastResponse, APIErrorInfo>?

    private struct Point: Identifiable {
        let index: Int
        let cents: Int
        var id: Int { index }
    }

    private struct RangePoint: Identifiable {
        let index: Int
        let low: Int
        let high: Int
        var id: Int { index }
    }

    // Without a forecast the chart shows only the actual balances, as on the web.
    private var projected: [ForecastMonth] {
        if case .success(let response) = forecast {
            return response.months
        }
        return []
    }

    var body: some View {
        Section {
            switch history {
            case nil:
                ChartMessage(text: "Loading…")
            case .failure:
                ChartMessage(text: "Balance history is unavailable.")
            case .success(let response) where response.months.isEmpty:
                ChartMessage(text: "No balance history yet.")
            case .success(let response):
                chart(actual: response.months)
            }
        } header: {
            AdaptiveRow(alignment: .firstTextBaseline) {
                Text("Balance")
            } trailing: {
                if case .success(let response) = history, !response.months.isEmpty, let final = projected.last {
                    HStack(spacing: 4) {
                        Text("likely")
                        AmountText(final.endBalanceCents, decimals: false)
                        Text("in \(CalendarMonth(final.month).shortTitle)")
                    }
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                }
            }
        }
        .expensesRowBackground()
    }

    private func chart(actual: [BalanceHistoryPoint]) -> some View {
        let todayIndex = actual.count - 1
        let today = actual[todayIndex].balanceCents
        let labels = actual.enumerated().map { index, point in
            index == todayIndex ? "Today" : CalendarMonth(point.month).shortTitle
        } + projected.map { CalendarMonth($0.month).shortTitle }
        let actualPoints = actual.enumerated().map { Point(index: $0.offset, cents: $0.element.balanceCents) }
        // The likely line and its 80 % range start from today's balance.
        let likelyPoints = projected.isEmpty ? [] : [Point(index: todayIndex, cents: today)]
            + projected.enumerated().map { Point(index: actual.count + $0.offset, cents: $0.element.endBalanceCents) }
        let projectedRanges = projected.enumerated().compactMap { offset, month -> RangePoint? in
            guard let low = month.endBalanceP10Cents, let high = month.endBalanceP90Cents else {
                return nil
            }
            return RangePoint(index: actual.count + offset, low: low, high: high)
        }
        let ranges = !projected.isEmpty && projectedRanges.count == projected.count
            ? [RangePoint(index: todayIndex, low: today, high: today)] + projectedRanges
            : []

        return Chart {
            ForEach(ranges) { range in
                AreaMark(
                    x: .value("Month", range.index),
                    yStart: .value("Low", range.low),
                    yEnd: .value("High", range.high)
                )
                .foregroundStyle(Color.primary.opacity(0.07))
                .accessibilityLabel("\(labels[range.index]) \(AppFormatters.percent(0.8)) range")
                .accessibilityValue("\(model.amountString(range.low)) to \(model.amountString(range.high))")
            }
            ForEach(actualPoints) { point in
                LineMark(x: .value("Month", point.index), y: .value("Balance", point.cents), series: .value("Series", "Actual"))
                    .foregroundStyle(Color.primary)
                    .accessibilityLabel(labels[point.index])
                    .accessibilityValue(model.amountString(point.cents))
            }
            ForEach(likelyPoints) { point in
                LineMark(x: .value("Month", point.index), y: .value("Balance", point.cents), series: .value("Series", "Likely"))
                    .foregroundStyle(Color.secondary)
                    .lineStyle(StrokeStyle(lineWidth: 1.5, dash: [4, 3]))
                    .accessibilityLabel("\(labels[point.index]) likely")
                    .accessibilityValue(model.amountString(point.cents))
            }
            if !projected.isEmpty {
                RuleMark(x: .value("Month", todayIndex))
                    .foregroundStyle(Color.secondary.opacity(0.6))
                    .lineStyle(StrokeStyle(lineWidth: 1, dash: [2, 3]))
            }
        }
        .chartXScale(domain: 0...max(labels.count - 1, 1), range: .plotDimension(padding: edge))
        .chartYScale(domain: .automatic(includesZero: false))
        .chartXAxis {
            AxisMarks(values: Array(stride(from: todayIndex % 3, to: labels.count, by: 3))) { value in
                AxisValueLabel(anchor: .top) {
                    if let index = value.as(Int.self) {
                        Text(labels[index])
                    }
                }
            }
        }
        .chartYAxis {
            AxisMarks(values: .automatic(desiredCount: 3)) { _ in
                AxisGridLine()
            }
        }
        .frame(height: 150)
        .padding(.vertical, 8)
    }
}

private struct SpendingBandsSection: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    @ScaledMetric(relativeTo: .footnote) private var legendColumn = 104.0

    let bands: Result<CategoryBandsResponse, APIErrorInfo>?

    // A category, or Other for the smallest ones past the palette.
    private enum Key: Hashable {
        case category(Int?)
        case other
    }

    private struct LegendEntry: Identifiable {
        let key: Key
        let name: String
        let totalCents: Int
        var id: Key { key }
    }

    var body: some View {
        Section("Spending by category") {
            switch bands {
            case nil:
                ChartMessage(text: "Loading…")
            case .failure:
                ChartMessage(text: "Spending is unavailable.")
            case .success(let response) where !response.months.contains(where: { $0.totalCents > 0 }):
                ChartMessage(text: "No spending in these months.")
            case .success(let response):
                let entries = legendEntries(response.months)
                VStack(alignment: .leading, spacing: 10) {
                    rows(response.months, kept: Set(entries.map(\.key)))
                    legend(entries)
                }
                .padding(.vertical, 8)
            }
        }
        .expensesRowBackground()
    }

    private func color(_ key: Key) -> Color {
        switch key {
        case .category(let id):
            ExpensesTheme.category(model.categoryColor(id), for: scheme)
        case .other:
            ExpensesTheme.category(nil, for: scheme)
        }
    }

    // One stacked track per month, scaled to the largest month, as on the web.
    private func rows(_ months: [CategoryBandMonth], kept: Set<Key>) -> some View {
        let largest = CGFloat(max(1, months.map(\.totalCents).max() ?? 0))
        return Grid(horizontalSpacing: 12, verticalSpacing: 10) {
            ForEach(months.reversed()) { month in
                let segments = month.segments.filter { $0.amountCents > 0 }
                let tracks = tracks(segments, kept: kept)
                GridRow {
                    Text(CalendarMonth(month.month).shortTitle)
                        .foregroundStyle(.secondary)
                        .gridColumnAlignment(.leading)
                        .accessibilityLabel("\(CalendarMonth(month.month).shortTitle), \(model.amountString(month.totalCents))")
                        .accessibilityValue(segments.map { "\($0.name) \(model.amountString($0.amountCents))" }.joined(separator: ", "))
                    GeometryReader { geometry in
                        let width = geometry.size.width - CGFloat(max(tracks.count - 1, 0))
                        HStack(spacing: 1) {
                            ForEach(tracks, id: \.key) { track in
                                Rectangle()
                                    .fill(color(track.key))
                                    .frame(width: width * CGFloat(track.cents) / largest)
                            }
                        }
                        .clipShape(.rect(cornerRadius: 3))
                    }
                    .frame(height: 14)
                    .accessibilityHidden(true)
                    AmountText(month.totalCents)
                        .gridColumnAlignment(.trailing)
                        .accessibilityHidden(true)
                }
            }
        }
        .font(.subheadline)
    }

    // A month's segments in their order, with those past the legend's seven summed as Other at the end.
    private func tracks(_ segments: [CategoryBandSegment], kept: Set<Key>) -> [(key: Key, cents: Int)] {
        let own = segments.filter { kept.contains(.category($0.categoryID)) }.map { (key: Key.category($0.categoryID), cents: $0.amountCents) }
        let other = segments.filter { !kept.contains(.category($0.categoryID)) }.reduce(0) { $0 + $1.amountCents }
        return own + (other > 0 ? [(key: .other, cents: other)] : [])
    }

    private func legendEntries(_ months: [CategoryBandMonth]) -> [LegendEntry] {
        var entries: [Key: LegendEntry] = [:]
        var firstSeen: [Key] = []
        for segment in months.flatMap(\.segments) {
            let key = Key.category(segment.categoryID)
            if entries[key] == nil {
                firstSeen.append(key)
            }
            let total = (entries[key]?.totalCents ?? 0) + segment.amountCents
            entries[key] = LegendEntry(key: key, name: segment.name, totalCents: total)
        }
        // Ties keep their first order, as on the web, so the legend stays put between loads.
        let sorted = firstSeen.enumerated()
            .sorted { (entries[$0.element]!.totalCents, $1.offset) > (entries[$1.element]!.totalCents, $0.offset) }
            .map { entries[$0.element]! }
        guard sorted.count > chartCategoryLimit + 1 else {
            return sorted
        }
        let otherCents = sorted.dropFirst(chartCategoryLimit).reduce(0) { $0 + $1.totalCents }
        return Array(sorted.prefix(chartCategoryLimit)) + [LegendEntry(key: .other, name: "Other", totalCents: otherCents)]
    }

    private func legend(_ entries: [LegendEntry]) -> some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: legendColumn), alignment: .leading)], alignment: .leading, spacing: 6) {
            ForEach(entries) { entry in
                HStack(spacing: 6) {
                    Circle()
                        .fill(color(entry.key))
                        .frame(width: 8, height: 8)
                    Text(entry.name)
                        .lineLimit(1)
                }
                .font(.footnote)
                .foregroundStyle(.secondary)
            }
        }
    }
}

private struct CategoryShareSection: View {
    @Environment(AppModel.self) private var model
    @State private var showsIncome = false

    let donut: DashboardDonut

    var body: some View {
        let items = (showsIncome ? donut.incomeBreakdown : donut.expenseBreakdown) ?? []
        let total = items.reduce(0) { $0 + $1.amountCents }
        Section("Category share") {
            Picker("Type", selection: $showsIncome) {
                Text("Expenses").tag(false)
                Text("Income").tag(true)
            }
            .pickerStyle(.segmented)

            if items.isEmpty {
                ChartMessage(text: showsIncome ? "No income in this period." : "No spending in this period.")
            } else {
                CategoryShareDonut(slices: items.map {
                    .init(id: $0.id, categoryID: $0.categoryID, name: $0.name, color: model.categoryColor($0.categoryID), cents: $0.amountCents, share: AppFormatters.percent($0.percent / 100))
                }) {
                    AmountText(total, decimals: false)
                        .font(.footnote.weight(.semibold))
                }
            }
        }
        .expensesRowBackground()
    }
}
