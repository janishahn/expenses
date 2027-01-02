import Charts
import SwiftUI

enum DividendGrouping: Hashable {
    case month
    case year
}

struct DividendIncomeRoute: Hashable {}

struct DividendsPage {
    let months: [PortfolioDividendMonth]
    let depots: [PortfolioAccount]
    let dividends: [PortfolioTransaction]
    let years: ClosedRange<Int>

    init(dividends: PortfolioDividends, feesTaxes: PortfolioFeesTaxes, bookings: [PortfolioTransaction], depots: [PortfolioAccount], depotID: Int?) {
        let counted = Set(depots.filter { depotID == nil ? !$0.isPaper : $0.id == depotID }.map(\.id))
        months = dividends.months
        self.depots = depots
        self.dividends = bookings.filter { $0.kind == .dividend && counted.contains($0.accountID) }
        let all = [PortfolioDay.year(PortfolioDay.today)] + dividends.months.map(\.year) + feesTaxes.years.map(\.year)
        years = all.min()!...all.max()!
    }

    func payments(in year: Int) -> [PortfolioTransaction] {
        dividends.filter { PortfolioDay.year($0.occurredOn) == year }
    }

    func net(from start: Date, through end: Date) -> Int {
        dividends.filter { $0.occurredOn >= start && $0.occurredOn <= end }.reduce(0) { $0 + $1.netCents }
    }
}

private let calendar = CalendarMonth.calendar

private func day(_ year: Int, _ month: Int, _ day: Int) -> Date {
    calendar.date(from: DateComponents(year: year, month: month, day: day))!
}

private func month(of date: Date) -> Int {
    calendar.component(.month, from: date)
}

struct DividendsSummaryCard: View {
    let page: DividendsPage
    let year: Int
    let income: Result<PortfolioDividendIncome, APIErrorInfo>?

    var body: some View {
        let yearMonths = page.months.filter { $0.year == year }
        Section {
            VStack(alignment: .leading, spacing: 0) {
                Text("Dividends")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                FittingAmount {
                    AmountText(yearMonths.reduce(0) { $0 + $1.netCents })
                }
                .font(.title.weight(.semibold))
                comparison
                    .font(.footnote)
                    .foregroundStyle(.secondary)

                Divider()
                    .padding(.vertical, Spacing.m)

                MetricGrid {
                    GridRow {
                        Metric(AppLanguage.text("Gross dividends")) {
                            FittingAmount {
                                AmountText(yearMonths.reduce(0) { $0 + $1.grossCents })
                            }
                        } detail: {
                            let tax = yearMonths.reduce(0) { $0 + $1.taxCents }
                            if tax != 0 {
                                PortfolioFigureLine(label: AppLanguage.text("Tax"), cents: tax)
                            }
                        }
                        Metric(AppLanguage.text("Next 12 months, estimate")) {
                            if case .success(let data) = income {
                                FittingAmount {
                                    AmountText(data.projectedGrossCents)
                                }
                            } else {
                                Text("–")
                            }
                        } detail: {
                            switch income {
                            case .success: Text("Before tax")
                            case .failure: Text("Unavailable")
                            case nil: EmptyView()
                            }
                        }
                    }
                }
            }
            .padding(.vertical, Spacing.s)
        }
        .expensesRowBackground()
    }

    @ViewBuilder
    private var comparison: some View {
        let today = PortfolioDay.today
        let running = year == PortfolioDay.year(today)
        let current = page.net(from: day(year, 1, 1), through: running ? today : day(year, 12, 31))
        let start = day(year - 1, 1, 1)
        let end = running ? sameDayAYearEarlier(today) : day(year - 1, 12, 31)
        let previous = page.net(from: start, through: end)
        if current != 0 || previous != 0 {
            HStack(spacing: Spacing.xs) {
                AmountText(current - previous, signed: true)
                Text("vs \(running ? AppFormatters.comparisonWindow(start: start, end: end) : String(year - 1))")
            }
        }
    }

    private func sameDayAYearEarlier(_ today: Date) -> Date {
        let parts = calendar.dateComponents([.year, .month, .day], from: today)
        let monthDays = calendar.range(of: .day, in: .month, for: day(parts.year! - 1, parts.month!, 1))!.count
        return day(parts.year! - 1, parts.month!, min(parts.day!, monthDays))
    }
}

private struct DividendBreakdown {
    struct Row: Identifiable {
        let instrument: PortfolioInstrument
        var values: [Int]
        var total: Int
        var id: Int { instrument.id }
    }

    let keys: [Int]
    let labels: [String]
    let totals: [Int]
    let partial: Int?
    let rows: [Row]

    init(grouping: DividendGrouping, year: Int, page: DividendsPage) {
        let thisYear = PortfolioDay.year(PortfolioDay.today)
        let months = page.months
        let firstYear = min(months.map(\.year).min() ?? thisYear, thisYear)
        let lastYear = max(months.map(\.year).max() ?? thisYear, thisYear)
        keys = grouping == .month ? Array(1...12) : Array(firstYear...lastYear)
        labels = grouping == .month ? DateFormatter.localizedSymbols.shortMonthSymbols : keys.map(String.init)
        let keys = keys
        totals = keys.map { key in
            months
                .filter { grouping == .month ? $0.year == year && $0.month == key : $0.year == key }
                .reduce(0) { $0 + $1.netCents }
        }
        var bySecurity: [Int: Row] = [:]
        for booking in page.dividends {
            guard let instrument = booking.instrument, grouping == .year || PortfolioDay.year(booking.occurredOn) == year else {
                continue
            }
            let key = grouping == .month ? month(of: booking.occurredOn) : PortfolioDay.year(booking.occurredOn)
            guard let index = keys.firstIndex(of: key) else {
                continue
            }
            var row = bySecurity[instrument.id] ?? Row(instrument: instrument, values: keys.map { _ in 0 }, total: 0)
            row.values[index] += booking.netCents
            row.total += booking.netCents
            bySecurity[instrument.id] = row
        }
        rows = bySecurity.values.sorted { $0.total > $1.total }
        let current = grouping == .month ? (year == thisYear ? month(of: PortfolioDay.today) : nil) : thisYear
        partial = current.flatMap { keys.firstIndex(of: $0) }
    }
}

struct DividendChartSection: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    @State private var selected: String?

    @Binding var grouping: DividendGrouping
    let year: Int
    let page: DividendsPage

    private struct Bar: Identifiable {
        let id: String
        let index: Int
        let name: String
        let color: Color
        let cents: Int
    }

    var body: some View {
        let data = DividendBreakdown(grouping: grouping, year: year, page: page)
        Section {
            VStack(alignment: .leading, spacing: Spacing.m) {
                Picker("Group by", selection: $grouping) {
                    Text("Month").tag(DividendGrouping.month)
                    Text("Year").tag(DividendGrouping.year)
                }
                .pickerStyle(.segmented)

                if data.rows.isEmpty {
                    ChartMessage(text: grouping == .month ? AppLanguage.text("No dividends in \(String(year))") : AppLanguage.text("No dividends yet"), minHeight: 170)
                } else {
                    let named = Array(data.rows.prefix(chartCategoryLimit))
                    chart(data, named: named)
                    ChartLegend {
                        ForEach(Array(named.enumerated()), id: \.element.id) { rank, row in
                            ChartLegendItem(title: row.instrument.displayName, color: ExpensesTheme.category(rank + 1, for: scheme), mark: .area)
                        }
                        if data.rows.count > named.count {
                            ChartLegendItem(title: AppLanguage.text("Other"), color: ExpensesTheme.category(nil, for: scheme), mark: .area)
                        }
                    }
                }
            }
            .padding(.vertical, Spacing.s)
        }
        .expensesRowBackground()
        .onChange(of: grouping) {
            selected = nil
        }
    }

    private func bars(_ data: DividendBreakdown, named: [DividendBreakdown.Row]) -> [Bar] {
        let rest = data.rows.dropFirst(named.count)
        var bars: [Bar] = []
        for index in data.keys.indices {
            for (rank, row) in named.enumerated() where row.values[index] != 0 {
                bars.append(Bar(
                    id: "\(index)-\(row.id)",
                    index: index,
                    name: row.instrument.displayName,
                    color: ExpensesTheme.category(rank + 1, for: scheme),
                    cents: row.values[index]
                ))
            }
            let other = rest.reduce(0) { $0 + $1.values[index] }
            if other != 0 {
                bars.append(Bar(id: "\(index)-other", index: index, name: AppLanguage.text("Other"), color: ExpensesTheme.category(nil, for: scheme), cents: other))
            }
        }
        return bars
    }

    private func periodTitle(_ data: DividendBreakdown, _ index: Int) -> String {
        let title = grouping == .month ? CalendarMonth(year: year, month: index + 1).title : data.labels[index]
        return index == data.partial ? AppLanguage.text("\(title) so far") : title
    }

    private func chart(_ data: DividendBreakdown, named: [DividendBreakdown.Row]) -> some View {
        let bars = bars(data, named: named)
        let shownIndex = selected.flatMap { data.labels.firstIndex(of: $0) }
        let tops = data.keys.indices.map { index in bars.filter { $0.index == index && $0.cents > 0 }.reduce(0) { $0 + $1.cents } }
        let bottoms = data.keys.indices.map { index in bars.filter { $0.index == index && $0.cents < 0 }.reduce(0) { $0 + $1.cents } }
        let axisTop = max(Int((Double(tops.max() ?? 0) * 1.08).rounded(.up)), 1)
        let axisBottom = Int((Double(bottoms.min() ?? 0) * 1.08).rounded(.down))
        return Chart {
            ForEach(bars) { bar in
                BarMark(x: .value(AppLanguage.text("Period"), data.labels[bar.index]), y: .value(AppLanguage.text("Amount"), bar.cents), width: .ratio(0.62))
                    .foregroundStyle(bar.color.opacity(shownIndex == nil || shownIndex == bar.index ? 1 : 0.4))
                    .accessibilityLabel("\(periodTitle(data, bar.index)), \(bar.name)")
                    .accessibilityValue(model.amountString(bar.cents))
            }
        }
        .chartXSelection(value: $selected)
        .chartTooltip(at: shownIndex.map { data.labels[$0] }) {
            if let shownIndex, data.totals[shownIndex] != 0 || bars.contains(where: { $0.index == shownIndex }) {
                ChartTooltip(title: periodTitle(data, shownIndex)) {
                    ForEach(bars.filter { $0.index == shownIndex }) { bar in
                        TooltipRow(label: bar.name, color: bar.color) {
                            AmountText(bar.cents)
                        }
                    }
                    TooltipRow(label: AppLanguage.text("Total"), color: nil) {
                        AmountText(data.totals[shownIndex])
                    }
                    .fontWeight(.semibold)
                }
            }
        }
        .chartXScale(domain: data.labels)
        .chartYScale(domain: axisBottom...axisTop)
        .chartXAxis {
            AxisMarks(values: data.labels) { value in
                AxisValueLabel {
                    if let label = value.as(String.self) {
                        Text(grouping == .month ? String(label.prefix(1)) : label)
                    }
                }
            }
        }
        .amountYAxis()
        .dynamicTypeSize(...DynamicTypeSize.xxLarge)
        .frame(height: 170)
        .accessibilityChildren {
            ForEach(data.keys.indices.filter { data.totals[$0] != 0 }, id: \.self) { index in
                Rectangle()
                    .accessibilityLabel(periodTitle(data, index))
                    .accessibilityValue(accessibleValue(data, index))
            }
        }
    }

    private func accessibleValue(_ data: DividendBreakdown, _ index: Int) -> String {
        let parts = data.rows.filter { $0.values[index] != 0 }.map { "\($0.instrument.displayName) \(model.amountString($0.values[index]))" }
        return ([AppLanguage.text("Total \(model.amountString(data.totals[index]))")] + parts).joined(separator: ", ")
    }
}

struct DividendIncomeSection: View {
    let data: PortfolioDividendIncome
    let depotID: Int?

    var body: some View {
        if data.grossCents != 0 || !data.holdings.isEmpty {
            Section {
                ForEach(data.holdings, id: \.instrument.id) { holding in
                    NavigationLink(value: PortfolioRoute.holding(instrumentID: holding.instrument.id, depotID: depotID)) {
                        SecurityRow(instrument: holding.instrument) {
                            AmountText(holding.projectedGrossCents)
                        } below: {
                            let parts = [
                                holding.dividendYield.map { "\(AppFormatters.percent($0, decimals: 1)) yield" },
                                holding.yieldOnCost.map { "\(AppFormatters.percent($0, decimals: 1)) \(holding.dividendYield == nil ? "yield on cost" : "on cost")" },
                            ].compactMap(\.self)
                            if !parts.isEmpty {
                                Text(AppFormatters.list(parts))
                                    .font(.subheadline)
                                    .foregroundStyle(.secondary)
                            }
                        }
                    }
                }
                PortfolioAmountLine(label: AppLanguage.text("Next 12 months, estimate"), cents: data.projectedGrossCents, strong: true)
            } header: {
                PortfolioLinkHeader(title: AppLanguage.text("Dividend income"), route: DividendIncomeRoute())
            }
            .expensesRowBackground()
        }
    }
}

private func window(_ data: PortfolioDividendIncome) -> String {
    AppFormatters.dateRange(PortfolioDay.adding(days: 1, to: data.start), data.end)
}

struct DividendIncomeList: View {
    let data: PortfolioDividendIncome
    let depotID: Int?
    let depots: [PortfolioAccount]

    var body: some View {
        let sold = data.grossCents - data.holdings.reduce(0) { $0 + $1.receivedGrossCents }
        List {
            ForEach(data.holdings, id: \.instrument.id) { holding in
                Section {
                    NavigationLink(value: PortfolioRoute.holding(instrumentID: holding.instrument.id, depotID: depotID)) {
                        SecurityRow(instrument: holding.instrument) {}
                            .fontWeight(.semibold)
                    }
                    PortfolioAmountLine(label: AppLanguage.text("Last 12 months, gross"), cents: holding.receivedGrossCents)
                    PortfolioAmountLine(label: AppLanguage.text("Next 12 months, estimate"), cents: holding.projectedGrossCents)
                    LabeledContent("Yield", value: holding.dividendYield.map { AppFormatters.percent($0, decimals: 1) } ?? "–")
                    LabeledContent("Yield on cost", value: holding.yieldOnCost.map { AppFormatters.percent($0, decimals: 1) } ?? "–")
                }
                .expensesRowBackground()
            }
            if sold != 0 {
                Section("Securities no longer held") {
                    PortfolioAmountLine(label: AppLanguage.text("Last 12 months, gross"), cents: sold)
                }
                .expensesRowBackground()
            }
            Section("Total before tax") {
                PortfolioAmountLine(label: AppLanguage.text("Last 12 months, gross"), cents: data.grossCents, strong: true)
                PortfolioAmountLine(label: AppLanguage.text("Next 12 months, estimate"), cents: data.projectedGrossCents, strong: true)
            }
            .expensesRowBackground()
        }
        .navigationTitle("Dividend Income")
        .navigationBarTitleDisplayMode(.inline)
        .navigationSubtitle(([window(data)] + [depotID.map { depots.depotName($0) }].compactMap(\.self)).joined(separator: ", "))
        .expensesScreenStyle()
    }
}

struct DividendPaymentsSection: View {
    @Environment(AppModel.self) private var model
    @Environment(\.portfolioNavigator) private var navigator
    @Environment(\.colorScheme) private var scheme
    @State private var deleting: PortfolioTransaction?
    @State private var failure: String?

    let year: Int
    let payments: [PortfolioTransaction]
    let depots: [PortfolioAccount]
    let depotID: Int?
    let chartSaysNone: Bool

    var body: some View {
        Group {
            if payments.isEmpty {
                Section("Payments") {
                    if !chartSaysNone {
                        Text("No dividends in \(String(year))")
                            .foregroundStyle(.secondary)
                    }
                    Button("Add Dividend", systemImage: "plus") {
                        let today = PortfolioDay.today
                        let occurredOn = year == PortfolioDay.year(today) ? today : day(year, 12, 31)
                        navigator.addBooking(BookingDraft(kind: .dividend, occurredOn: occurredOn), preferredDepotID: depotID)
                    }
                }
            } else {
                ForEach(groups, id: \.month) { group in
                    Section {
                        ForEach(group.rows) { booking in
                            row(booking)
                        }
                    } header: {
                        VStack(alignment: .leading, spacing: Spacing.s) {
                            if group.month == groups.first?.month {
                                HStack {
                                    Text("Payments")
                                    Spacer()
                                    Text(payments.count.formatted(.number.locale(AppLanguage.locale)))
                                }
                                .accessibilityElement(children: .combine)
                            }
                            AdaptiveRow {
                                Text(DateFormatter.localizedSymbols.monthSymbols[group.month - 1])
                            } trailing: {
                                AmountText(group.rows.reduce(0) { $0 + $1.netCents }, signed: true)
                            }
                            .accessibilityElement(children: .combine)
                        }
                    }
                }
            }
        }
        .expensesRowBackground()
        .alert("Delete this booking?", isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }), presenting: deleting) { booking in
            Button("Cancel", role: .cancel) {}
            Button("Delete", role: .destructive) {
                Task { await delete(booking) }
            }
        } message: { _ in
            Text("This cannot be undone.")
        }
        .failureAlert(AppLanguage.text("Couldn't delete the booking"), message: $failure)
    }

    private var groups: [(month: Int, rows: [PortfolioTransaction])] {
        var groups: [(month: Int, rows: [PortfolioTransaction])] = []
        for booking in payments {
            let paidIn = month(of: booking.occurredOn)
            if groups.last?.month == paidIn {
                groups[groups.count - 1].rows.append(booking)
            } else {
                groups.append((paidIn, [booking]))
            }
        }
        return groups
    }

    private func row(_ booking: PortfolioTransaction) -> some View {
        Button {
            navigator.editBooking(booking)
        } label: {
            TrailingRow {
                if let instrument = booking.instrument {
                    SecurityGlyph(instrument: instrument)
                } else {
                    Color.clear.glyphColumn()
                }
            } content: {
                Text(booking.title(depots: depots))
            } trailing: {
                AmountText(booking.netCents, signed: true)
                    .foregroundStyle(ExpensesTheme.income(for: scheme))
            } below: {
                Text(AppFormatters.portfolioShortDate(booking.occurredOn))
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            }
            .contentShape(.rect)
        }
        .tint(.primary)
        .contextMenu {
            Button("Edit", systemImage: "pencil") {
                navigator.editBooking(booking)
            }
            Divider()
            Button("Delete", systemImage: "trash", role: .destructive) {
                deleting = booking
            }
        }
    }

    private func delete(_ booking: PortfolioTransaction) async {
        if case .failure(let error) = await model.portfolioWrite({ try await $0.deletePortfolioTransaction(id: booking.id, token: $1) }) {
            failure = error.message
        }
    }
}
