import Charts
import SwiftUI

struct DashboardView: View {
    @Environment(AppModel.self) private var model
    @Binding var path: NavigationPath
    let openBudgets: () -> Void
    let openTransactions: () -> Void
    let openPortfolio: () -> Void
    @State private var selectedPeriod = PeriodSelection.thisMonth
    @State private var excludedTagIDs: Set<Int> = []
    @State private var presentingFilters = false
    @State private var loadedKey: String?
    @State private var loadedBalanceRevision: Int?
    @State private var loadedAt = Date.distantPast
    @State private var netWorth: Result<PortfolioNetWorth, APIErrorInfo>?

    private var reloadKey: String {
        let excluded = excludedTagIDs.sorted().map(String.init).joined(separator: ",")
        let range = selectedPeriod.range.map { "\($0.start)-\($0.end)" } ?? ""
        return "\(selectedPeriod.slug)\(range)-\(excluded)-\(model.ledgerRevision)"
    }

    var body: some View {
        Group {
            List {
                if !excludedTagIDs.isEmpty {
                    Section {
                        HStack(spacing: Spacing.m) {
                            Button {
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

                    if excludedTagIDs.isEmpty {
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
                            SectionLink(title: AppLanguage.text("Budgets"), destination: AppLanguage.text("Budgets"), action: openBudgets)
                        }
                        .expensesRowBackground()
                    }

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
                        SectionLink(title: AppLanguage.text("Recent"), destination: AppLanguage.text("Transactions"), action: openTransactions)
                    }
                    .expensesRowBackground()

                    BalanceSection(history: model.dashboardBalanceHistory, forecast: model.dashboardForecast)
                    if model.modules.portfolio {
                        NetWorthSection(netWorth: netWorth, openPortfolio: openPortfolio)
                    }
                    SpendingBandsSection(bands: model.dashboardSpendingBands)
                    CategoryShareSection(donut: dashboard.donut)

                    Section("Durable purchases") {
                        let durable = dashboard.durablePurchases ?? []
                        if durable.isEmpty {
                            Text(excludedTagIDs.isEmpty ? AppLanguage.text("No durable purchases are being tracked") : AppLanguage.text("No durable purchases match the filter"))
                                .foregroundStyle(.secondary)
                        } else {
                            ForEach(durable) { item in
                                Button {
                                    path.append(item.transactionID)
                                } label: {
                                    TrailingRow {
                                        CategoryGlyph(categoryID: item.category?.id, iconKey: item.category?.icon, name: item.category?.name, color: item.category?.color)
                                    } content: {
                                        Text(item.title ?? AppLanguage.text("Untitled"))
                                    } trailing: {
                                        Text(item.daysOwned > item.expectedLifespanDays
                                            ? "\(item.daysOwned.formatted(.number.locale(AppLanguage.locale))) days"
                                            : AppLanguage.text("\(item.daysOwned.formatted(.number.locale(AppLanguage.locale))) of \(item.expectedLifespanDays.formatted(.number.locale(AppLanguage.locale))) days"))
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
                    UnavailableStateSection(title: AppLanguage.text("Couldn't load the dashboard"), systemImage: "exclamationmark.triangle", message: model.lastError?.message) {
                        await loadPeriodData()
                    }
                } else {
                    LoadingStateSection(title: AppLanguage.text("Loading dashboard"))
                }
            }
            .refreshable {
                async let period: Void = loadPeriodData()
                async let balance: Void = model.loadDashboardBalance()
                if model.modules.portfolio {
                    await loadNetWorth()
                }
                _ = await (period, balance)
            }
            .task(id: model.modules.portfolio ? "\(model.ledgerRevision)-\(model.portfolio.revision)" : nil) {
                if model.modules.portfolio {
                    await loadNetWorth()
                }
            }
            .quickAddButton()
            .navigationTitle("Dashboard")
            .navigationSubtitle(periodSubtitle)
            .expensesScreenStyle()
            .toolbar {
                ToolbarItemGroup(placement: .topBarTrailing) {
                    PeriodMenu(period: $selectedPeriod)

                    Button {
                        presentingFilters = true
                    } label: {
                        Label(
                            AppLanguage.text("Filter"),
                            systemImage: excludedTagIDs.isEmpty
                                ? "line.3.horizontal.decrease"
                                : "line.3.horizontal.decrease.circle.fill"
                        )
                    }

                    Menu {
                        HideAmountsButton()
                    } label: {
                        Label("More", systemImage: "ellipsis")
                    }
                }
            }
            .sheet(isPresented: $presentingFilters) {
                FilterSheet(canClear: !excludedTagIDs.isEmpty) {
                    excludedTagIDs = []
                } content: {
                    TagExclusionSection(tags: currentTags, selectedIDs: $excludedTagIDs, includedTagID: nil)
                }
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
        }
    }

    private var loadedRecently: Bool {
        loadedAt.timeIntervalSinceNow > -60
    }

    private var periodSubtitle: String {
        selectedPeriod.title
    }

    private var currentTags: [TransactionTag] {
        model.dashboard?.tags ?? model.activeTags.map { TransactionTag(id: $0.id, name: $0.name) }
    }

    private var excludedTagNames: [String] {
        excludedTagIDs.sorted().compactMap { id in
            currentTags.first(where: { $0.id == id })?.name
        }
    }

    private func loadNetWorth() async {
        let result = await model.chart { try await $0.portfolioNetWorth(token: $1) }
        if !Task.isCancelled {
            netWorth = result
        }
    }

    private func loadPeriodData() async {
        let excluded = excludedTagIDs.sorted()
        async let summary: Void = model.loadDashboard(period: selectedPeriod, excludedTagIDs: excluded)
        async let bands: Void = model.loadDashboardSpendingBands(period: selectedPeriod, excludedTagIDs: excluded)
        _ = await (summary, bands)
    }

    private func budgetPace(for period: Period) -> Double {
        let parts = { (date: Date) in CalendarMonth.calendar.dateComponents([.year, .month, .day], from: date) }
        let start = parts(period.start)
        let end = parts(period.end)
        let today = Calendar.gregorianDays.dateComponents([.year, .month, .day], from: .now)
        let key = { (day: DateComponents) in [day.year!, day.month!, day.day!] }
        var asOf = today
        if start.year == end.year && start.month == end.month {
            if key(end).lexicographicallyPrecedes(key(today)) {
                asOf = end
            } else if key(today).lexicographicallyPrecedes(key(start)) {
                asOf = start
            }
        }
        return Double(asOf.day!) / Double(CalendarMonth(year: asOf.year!, month: asOf.month!).days)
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
            FittingAmount {
                AmountText(kpis.expenses)
            }
            .font(.title.weight(.semibold))
            if let deltas = dashboard.deltas, let window = dashboard.comparisonPeriod {
                let comparison = Text("vs \(AppFormatters.comparisonWindow(start: window.start, end: window.end))")
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: Spacing.xs) {
                        AmountText(deltas.expenses, signed: true)
                        comparison
                    }
                    VStack(alignment: .leading, spacing: Spacing.xxs) {
                        AmountText(deltas.expenses, signed: true, fitsWidth: true)
                        comparison
                    }
                }
                .font(.footnote)
                .foregroundStyle(.secondary)
            }

            if let budget = dashboard.budgetPace {
                Divider()
                    .padding(.vertical, Spacing.m)
                overallBudget(budget)
            }

            Divider()
                .padding(.vertical, Spacing.m)

            ViewThatFits(in: .horizontal) {
                HStack(alignment: .top, spacing: 0) {
                    metrics(kpis.balance, kpis.income, net)
                }
                VStack(alignment: .leading, spacing: Spacing.s) {
                    metrics(kpis.balance, kpis.income, net)
                }
            }
        }
        .padding(.vertical, Spacing.s)
    }

    @ViewBuilder
    private func metrics(_ balance: Int, _ income: Int, _ net: Int) -> some View {
        metric(AppLanguage.text("Balance"), AmountText(balance), .primary)
        metric(AppLanguage.text("Income"), AmountText(income), .primary)
        metric(AppLanguage.text("Net"), AmountText(net, signed: true), net >= 0 ? ExpensesTheme.income(for: scheme) : .primary)
    }

    private func overallBudget(_ budget: DashboardBudgetPace) -> some View {
        VStack(spacing: 0) {
            AdaptiveRow {
                Text("Overall budget")
            } trailing: {
                SpentAgainst(spentCents: budget.spentCents, budgetCents: budget.budgetCents, decimals: true)
            }
            .font(.subheadline)
            .foregroundStyle(.secondary)

            BudgetBar(spentCents: budget.spentCents, budgetCents: budget.budgetCents, pace: pace)
                .padding(.top, Spacing.s)
        }
    }

    private func metric(_ label: String, _ value: AmountText, _ color: Color) -> some View {
        VStack(alignment: .leading, spacing: Spacing.xxs) {
            Text(label)
                .font(.footnote)
                .foregroundStyle(.secondary)
            FittingAmount { value }
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(color)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
    }
}

private struct BalanceSection: View {
    @Environment(AppModel.self) private var model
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
                message(AppLanguage.text("Loading…"))
            case .failure:
                message(AppLanguage.text("Balance history is unavailable."))
            case .success(let response) where response.months.isEmpty:
                message(AppLanguage.text("No balance history yet."))
            case .success(let response):
                chart(actual: response.months)
            }
        } header: {
            AdaptiveRow(alignment: .firstTextBaseline) {
                Text("Balance")
            } trailing: {
                if case .success(let response) = history, !response.months.isEmpty, let final = projected.last {
                    HStack(spacing: Spacing.xs) {
                        Text("likely")
                        AmountText(final.endBalanceCents, decimals: false)
                        Text("in \(CalendarMonth(final.month).shortTitle)")
                    }
                    .font(.subheadline)
                }
            }
        }
        .expensesRowBackground()
    }

    private let chartHeight: CGFloat = 150

    private func message(_ text: String) -> some View {
        ChartMessage(text: text, minHeight: chartHeight)
            .padding(.vertical, Spacing.s)
    }

    private func chart(actual: [BalanceHistoryPoint]) -> some View {
        let todayIndex = actual.count - 1
        let today = actual[todayIndex].balanceCents
        let labels = actual.enumerated().map { index, point in
            index == todayIndex ? AppLanguage.text("Today") : CalendarMonth(point.month).shortTitle
        } + projected.map { CalendarMonth($0.month).shortTitle }
        let actualPoints = actual.enumerated().map { Point(index: $0.offset, cents: $0.element.balanceCents) }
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
        let values = actualPoints.map(\.cents) + likelyPoints.map(\.cents) + ranges.flatMap { [$0.low, $0.high] }
        let low = values.min() ?? 0
        let high = values.max() ?? 0
        let pad = max((high - low) / 10, 1000)

        return Chart {
            ForEach(ranges) { range in
                AreaMark(
                    x: .value(AppLanguage.text("Month"), range.index),
                    yStart: .value(AppLanguage.text("Low"), range.low),
                    yEnd: .value(AppLanguage.text("High"), range.high)
                )
                .foregroundStyle(Color.primary.opacity(0.07))
                .accessibilityLabel("\(labels[range.index]) \(AppFormatters.percent(0.8)) range")
                .accessibilityValue("\(model.amountString(range.low)) to \(model.amountString(range.high))")
            }
            ForEach(actualPoints) { point in
                LineMark(x: .value(AppLanguage.text("Month"), point.index), y: .value(AppLanguage.text("Balance"), point.cents), series: .value(AppLanguage.text("Series"), AppLanguage.text("Actual")))
                    .foregroundStyle(Color.primary)
                    .accessibilityLabel(labels[point.index])
                    .accessibilityValue(model.amountString(point.cents))
            }
            ForEach(likelyPoints) { point in
                LineMark(x: .value(AppLanguage.text("Month"), point.index), y: .value(AppLanguage.text("Balance"), point.cents), series: .value(AppLanguage.text("Series"), AppLanguage.text("Likely")))
                    .foregroundStyle(Color.secondary)
                    .lineStyle(StrokeStyle(lineWidth: 1.5, dash: [4, 3]))
                    .accessibilityLabel("\(labels[point.index]) likely")
                    .accessibilityValue(model.amountString(point.cents))
            }
            if !projected.isEmpty {
                RuleMark(x: .value(AppLanguage.text("Month"), todayIndex))
                    .foregroundStyle(Color.secondary.opacity(0.6))
                    .lineStyle(StrokeStyle(lineWidth: 1, dash: [2, 3]))
            }
        }
        .chartXScale(domain: 0...max(labels.count - 1, 1), range: .plotDimension(padding: edge))
        .chartYScale(domain: (low - pad)...(high + pad))
        .chartXAxis {
            AxisMarks(values: Array(stride(from: todayIndex % 3, to: labels.count, by: 3))) { value in
                AxisValueLabel(anchor: .top) {
                    if let index = value.as(Int.self) {
                        Text(labels[index])
                    }
                }
            }
        }
        .amountYAxis()
        .dynamicTypeSize(...DynamicTypeSize.xxLarge)
        .frame(height: chartHeight)
        .padding(.vertical, Spacing.s)
    }
}

private struct SpendingBandsSection: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    @ScaledMetric(relativeTo: .footnote) private var legendColumn = 104.0

    let bands: Result<CategoryBandsResponse, APIErrorInfo>?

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
                VStack(alignment: .leading, spacing: Spacing.m) {
                    ForEach(0..<6, id: \.self) { _ in
                        Text("–")
                            .font(.subheadline)
                    }
                    legend((0...chartCategoryLimit).map { LegendEntry(key: .category($0), name: "–", totalCents: 0) }, inProgress: true)
                }
                .padding(.vertical, Spacing.s)
                .hidden()
                .overlay {
                    Text("Loading…")
                        .foregroundStyle(.secondary)
                }
            case .failure:
                ChartMessage(text: AppLanguage.text("Spending is unavailable."))
            case .success(let response) where !response.months.contains(where: { $0.totalCents > 0 }):
                ChartMessage(text: AppLanguage.text("No spending in these months."))
            case .success(let response):
                let entries = legendEntries(response.months)
                VStack(alignment: .leading, spacing: Spacing.m) {
                    rows(response.months, kept: Set(entries.map(\.key)))
                    legend(entries, inProgress: response.months.last.map { CalendarMonth($0.month) == .current } ?? false)
                }
                .padding(.vertical, Spacing.s)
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

    private func rows(_ months: [CategoryBandMonth], kept: Set<Key>) -> some View {
        let largest = CGFloat(max(1, months.map(\.totalCents).max() ?? 0))
        return Grid(horizontalSpacing: Spacing.m, verticalSpacing: Spacing.m) {
            ForEach(months.reversed()) { month in
                let segments = month.segments.filter { $0.amountCents > 0 }
                let tracks = tracks(segments, kept: kept)
                let inProgress = CalendarMonth(month.month) == .current
                GridRow {
                    Text(CalendarMonth(month.month).shortTitle)
                        .foregroundStyle(.secondary)
                        .gridColumnAlignment(.leading)
                        .accessibilityLabel("\(CalendarMonth(month.month).shortTitle), \(model.amountString(month.totalCents))")
                        .accessibilityValue(segments.map { "\($0.name.categoryDisplayName) \(model.amountString($0.amountCents))" }.joined(separator: ", "))
                    GeometryReader { geometry in
                        let segmentHairline: CGFloat = 1
                        let width = geometry.size.width - segmentHairline * CGFloat(max(tracks.count - 1, 0))
                        HStack(spacing: segmentHairline) {
                            ForEach(tracks, id: \.key) { track in
                                Rectangle()
                                    .fill(color(track.key))
                                    .frame(width: width * CGFloat(track.cents) / largest)
                            }
                        }
                        .clipShape(.rect(cornerRadius: 3))
                        .overlay {
                            if inProgress {
                                RoundedRectangle(cornerRadius: 5)
                                    .stroke(.secondary, style: StrokeStyle(lineWidth: 1, dash: [3, 2]))
                                    .padding(-Spacing.xs)
                            }
                        }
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
            entries[key] = LegendEntry(key: key, name: segment.name.categoryDisplayName, totalCents: total)
        }
        let sorted = firstSeen.enumerated()
            .sorted { (entries[$0.element]!.totalCents, $1.offset) > (entries[$1.element]!.totalCents, $0.offset) }
            .map { entries[$0.element]! }
        guard sorted.count > chartCategoryLimit else {
            return sorted
        }
        let otherCents = sorted.dropFirst(chartCategoryLimit).reduce(0) { $0 + $1.totalCents }
        return Array(sorted.prefix(chartCategoryLimit)) + [LegendEntry(key: .other, name: AppLanguage.text("Other"), totalCents: otherCents)]
    }

    private func legend(_ entries: [LegendEntry], inProgress: Bool) -> some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: legendColumn), alignment: .leading)], alignment: .leading, spacing: Spacing.s) {
            ForEach(entries) { entry in
                HStack(spacing: Spacing.s) {
                    Circle()
                        .fill(color(entry.key))
                        .frame(width: 8, height: 8)
                    Text(entry.name)
                        .lineLimit(1)
                }
                .font(.footnote)
                .foregroundStyle(.secondary)
            }
            if inProgress {
                HStack(spacing: Spacing.s) {
                    RoundedRectangle(cornerRadius: 2)
                        .stroke(.secondary, style: StrokeStyle(lineWidth: 1, dash: [2, 1.5]))
                        .frame(width: 8, height: 8)
                    Text("In progress")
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
                ChartMessage(text: showsIncome ? AppLanguage.text("No income in this period.") : AppLanguage.text("No spending in this period."))
            } else {
                CategoryShareDonut(slices: items.map {
                    .init(id: $0.id, categoryID: $0.categoryID, name: $0.name.categoryDisplayName, color: model.categoryColor($0.categoryID), cents: $0.amountCents, share: AppFormatters.percent($0.percent / 100))
                }) {
                    AmountText(total, decimals: false)
                        .font(.footnote.weight(.semibold))
                }
            }
        }
        .expensesRowBackground()
    }
}

private struct NetWorthSection: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    @State private var selected: Date?

    let netWorth: Result<PortfolioNetWorth, APIErrorInfo>?
    let openPortfolio: () -> Void

    private enum Line: CaseIterable {
        case total
        case portfolio
        case balance

        var title: String {
            switch self {
            case .total: AppLanguage.text("Net worth")
            case .portfolio: AppLanguage.text("Portfolio")
            case .balance: AppLanguage.text("Balance")
            }
        }

        func cents(_ point: PortfolioNetWorthPoint) -> Int {
            switch self {
            case .total: point.totalCents
            case .portfolio: point.portfolioCents
            case .balance: point.balanceCents
            }
        }
    }

    var body: some View {
        Group {
            switch netWorth {
            case nil:
                section {
                    VStack(alignment: .leading, spacing: Spacing.m) {
                        Text("–")
                            .font(.title3.weight(.semibold))
                        ChartMessage(text: AppLanguage.text("Loading…"), minHeight: chartHeight)
                        legend
                    }
                    .padding(.vertical, Spacing.s)
                }
            case .failure:
                section {
                    ChartMessage(text: AppLanguage.text("Net worth is unavailable."))
                }
            case .success(let data) where data.unpriced.isEmpty && !data.points.contains(where: { $0.portfolioCents != 0 }):
                EmptyView()
            case .success(let data):
                let points = thinned(data.points)
                section {
                    VStack(alignment: .leading, spacing: Spacing.m) {
                        VStack(alignment: .leading, spacing: 0) {
                            if let today = points.last {
                                ViewThatFits(in: .horizontal) {
                                    HStack(alignment: .firstTextBaseline, spacing: Spacing.xs) {
                                        todayAmount(today)
                                        todayWord
                                    }
                                    VStack(alignment: .leading, spacing: 0) {
                                        todayAmount(today)
                                        todayWord
                                    }
                                }
                            }
                            if !data.unpriced.isEmpty {
                                Text(unpricedText(data.unpriced.count))
                                    .font(.footnote)
                                    .foregroundStyle(.secondary)
                            }
                        }
                        chart(points, unpriced: !data.unpriced.isEmpty)
                        legend
                    }
                    .padding(.vertical, Spacing.s)
                }
            }
        }
    }

    private let chartHeight: CGFloat = 150

    private var legend: some View {
        ChartLegend {
            ForEach(Line.allCases, id: \.self) { line in
                ChartLegendItem(title: line.title, color: color(line), mark: .line)
            }
        }
    }

    private func todayAmount(_ today: PortfolioNetWorthPoint) -> some View {
        FittingAmount {
            AmountText(today.totalCents, decimals: false)
        }
        .font(.title3.weight(.semibold))
    }

    private var todayWord: some View {
        Text("today")
            .font(.subheadline)
            .foregroundStyle(.secondary)
    }

    private func section(@ViewBuilder content: () -> some View) -> some View {
        Section {
            content()
        } header: {
            SectionLink(title: AppLanguage.text("Net worth"), destination: AppLanguage.text("Portfolio"), action: openPortfolio)
        }
        .expensesRowBackground()
    }

    private func color(_ line: Line) -> Color {
        switch line {
        case .total: .primary
        case .portfolio: ExpensesTheme.series(0, for: scheme)
        case .balance: ExpensesTheme.series(4, for: scheme)
        }
    }

    private func unknown(_ line: Line, _ point: PortfolioNetWorthPoint, in points: [PortfolioNetWorthPoint], unpriced: Bool) -> Bool {
        line == .portfolio && unpriced && point == points.last && point.portfolioCents == 0
    }

    private func chart(_ points: [PortfolioNetWorthPoint], unpriced: Bool) -> some View {
        let shown = selected.flatMap { date in points.min { abs($0.date.timeIntervalSince(date)) < abs($1.date.timeIntervalSince(date)) } }
        let dateLabel = AppLanguage.text("Date")
        let amountLabel = AppLanguage.text("Amount")
        let seriesLabel = AppLanguage.text("Series")
        let labeled = points.map { (point: $0, day: AppFormatters.portfolioDate($0.date)) }
        return Chart {
            ForEach(Line.allCases, id: \.self) { line in
                let title = line.title
                ForEach(labeled, id: \.point.date) { point, day in
                    LineMark(x: .value(dateLabel, point.date), y: .value(amountLabel, line.cents(point)), series: .value(seriesLabel, title))
                        .foregroundStyle(color(line))
                        .accessibilityLabel("\(day), \(title)")
                        .accessibilityValue(unknown(line, point, in: points, unpriced: unpriced) ? AppLanguage.text("Unknown") : model.amountString(line.cents(point)))
                }
            }
            if let shown {
                RuleMark(x: .value(dateLabel, shown.date))
                    .foregroundStyle(Color.secondary.opacity(0.5))
                    .lineStyle(StrokeStyle(lineWidth: 1))
                    .accessibilityHidden(true)
            }
        }
        .chartXSelection(value: $selected)
        .chartTooltip(at: shown?.date) {
            if let shown {
                ChartTooltip(title: AppFormatters.portfolioDate(shown.date)) {
                    ForEach(Line.allCases, id: \.self) { line in
                        TooltipRow(label: line.title, color: color(line)) {
                            if unknown(line, shown, in: points, unpriced: unpriced) {
                                Text("–")
                            } else {
                                AmountText(line.cents(shown))
                            }
                        }
                    }
                }
            }
        }
        .chartYScale(domain: .automatic(includesZero: false))
        .chartXAxis {
            portfolioDateAxis(points.map(\.date), daily: true)
        }
        .amountYAxis()
        .dynamicTypeSize(...DynamicTypeSize.xxLarge)
        .frame(height: chartHeight)
    }
}
