import Charts
import SwiftUI

struct HoldingPriceSection: View {
    @Environment(AppModel.self) private var model

    let facts: HoldingFacts
    let refreshes: Int

    @State private var selection = PortfolioRangeSelection(.oneYear)
    @State private var intraday: (range: IntradayRange, result: Result<PortfolioInstrumentIntraday, APIErrorInfo>)?

    private struct IntradayKey: Hashable {
        let range: IntradayRange?
        let revision: Int
        let refreshes: Int
    }

    var body: some View {
        let intradayPoints = try? shownIntraday?.get().points
        let plot = PricePlot(range: selection.range, history: facts.data.history, intraday: intradayPoints, bookings: facts.bookings)
        let cost = plot.flatMap { averageCost($0) }
        let neverPriced = facts.data.history.prices.isEmpty && (intradayPoints ?? []).isEmpty
        Section("Price") {
            VStack(alignment: .leading, spacing: Spacing.m) {
                latest
                if !neverPriced {
                    PortfolioRangePicker(selection: $selection, ranges: PortfolioRange.chartRanges)
                }
                if let plot {
                    HoldingPriceChart(plot: plot, cost: cost, range: selection.range)
                    legend(plot, cost: cost)
                } else if neverPriced {
                    Text(emptyText(neverPriced: true))
                        .foregroundStyle(.secondary)
                } else {
                    ChartMessage(text: emptyText(neverPriced: neverPriced), minHeight: HoldingPriceChart.height)
                    ChartLegendItem(title: AppLanguage.text("Price"), color: .primary, mark: .line)
                        .hidden()
                }
            }
            .padding(.vertical, Spacing.s)
        }
        .expensesRowBackground()
        .task(id: IntradayKey(range: selection.range.intraday, revision: model.portfolio.revision, refreshes: refreshes)) {
            guard let range = selection.range.intraday else {
                return
            }
            let instrumentID = facts.instrument.id
            let result = await model.chart { try await $0.portfolioInstrumentIntraday(instrumentID: instrumentID, range: range, token: $1) }
            if !Task.isCancelled {
                intraday = (range, result)
            }
        }
    }

    @ViewBuilder
    private var latest: some View {
        if let price = facts.holding?.price, let at = price.at {
            FigureLine {
                PriceText(price.priceMicros)
                    .fontWeight(.semibold)
                Text("at \(AppFormatters.clockTime(at))")
                    .foregroundStyle(.secondary)
            }
            .font(.subheadline)
        } else if let quoted = facts.data.history.prices.last {
            FigureLine {
                PriceText(quoted.priceMicros)
                    .fontWeight(.semibold)
                Text("on \(AppFormatters.portfolioShortDate(quoted.on))")
                    .foregroundStyle(.secondary)
            }
            .font(.subheadline)
        }
    }

    private var shownIntraday: Result<PortfolioInstrumentIntraday, APIErrorInfo>? {
        guard let range = selection.range.intraday, let intraday, intraday.range == range else {
            return nil
        }
        return intraday.result
    }

    private func emptyText(neverPriced: Bool) -> String {
        if selection.range.intraday != nil, shownIntraday == nil {
            return AppLanguage.text("Loading…")
        }
        if selection.range == .oneDay, case .failure = shownIntraday {
            return AppLanguage.text("Prices are unavailable")
        }
        if neverPriced {
            return AppLanguage.text("No prices yet")
        }
        return selection.range == .oneDay ? AppLanguage.text("No prices today yet") : AppLanguage.text("No prices in this range")
    }

    private func averageCost(_ plot: PricePlot) -> [Int?]? {
        guard selection.range.intraday == nil, let holding = facts.holding, holding.pendingSplit == nil, let micros = facts.averageCostMicros else {
            return nil
        }
        let firstLot = holding.accounts.flatMap { $0.lots.map(\.acquiredOn) }.min() ?? .distantPast
        let today = PortfolioDay.today
        let paper = Set(facts.data.depots.filter(\.isPaper).map(\.id))
        let lastSplit = facts.data.bookings
            .filter { $0.kind == .split && $0.occurredOn <= today && (!paper.contains($0.accountID) || $0.accountID == facts.data.scope) }
            .map(\.occurredOn)
            .max() ?? .distantPast
        let from = max(firstLot, lastSplit)
        let level = plot.days.map { $0 >= from ? micros : nil }
        return level.count { $0 != nil } > 1 ? level : nil
    }

    @ViewBuilder
    private func legend(_ plot: PricePlot, cost: [Int?]?) -> some View {
        let buys = plot.markers.contains { !$0.sell }
        let sells = plot.markers.contains(where: \.sell)
        ChartLegend {
            ChartLegendItem(title: AppLanguage.text("Price"), color: .primary, mark: .line)
            if cost != nil {
                ChartLegendItem(title: AppLanguage.text("Average cost"), color: .secondary, mark: .dash)
            }
            if buys {
                BookingLegendItem(title: AppLanguage.text("Buy"), sell: false)
            }
            if sells {
                BookingLegendItem(title: AppLanguage.text("Sell"), sell: true)
            }
        }
    }
}

private struct HoldingPriceChart: View {
    @Environment(AppModel.self) private var model
    @State private var selected: Int?

    static let height: CGFloat = 170
    let plot: PricePlot
    let cost: [Int?]?
    let range: PortfolioRange

    var body: some View {
        let last = plot.values.count - 1
        let shown = selected.map { min(max($0, 0), last) }
        let hidden = model.amountsHidden
        let domain = priceDomain
        let costLevel = cost?.compactMap(\.self).first
        let pinnedCost = costLevel.map { min(max(euros($0), domain.lowerBound), domain.upperBound) }
        let costPinned = costLevel.map { !domain.contains(euros($0)) } ?? false
        let costIndexes = cost?.indices.filter { cost?[$0] != nil } ?? []
        let labelSpan = max(plot.values.count / 4, 1)
        func clearance(_ indexes: ArraySlice<Int>) -> Double {
            indexes.map { abs(euros(plot.values[$0]) - (pinnedCost ?? 0)) }.min() ?? 0
        }
        let costLabelLeading = clearance(costIndexes.prefix(labelSpan)) > clearance(costIndexes.suffix(labelSpan))
        let costLabelAt = costLabelLeading ? costIndexes.first : costIndexes.last
        let pointLabel = AppLanguage.text("Point")
        let priceLabel = AppLanguage.text("Price")
        let seriesLabel = AppLanguage.text("Series")
        let averageCostLabel = AppLanguage.text("Average cost")
        return Chart {
            ForEach(plot.values.indices, id: \.self) { index in
                LineMark(x: .value(pointLabel, index), y: .value(priceLabel, euros(plot.values[index])), series: .value(seriesLabel, priceLabel))
                    .foregroundStyle(Color.primary)
                    .accessibilityLabel(plot.labels[index])
                    .accessibilityValue(accessibleValue(index))
                    .accessibilityHidden(hidden)
            }
            if plot.values.count == 1 {
                PointMark(x: .value(pointLabel, 0), y: .value(priceLabel, euros(plot.values[0])))
                    .foregroundStyle(Color.primary)
                    .symbolSize(30)
                    .accessibilityHidden(true)
            }
            if let pinnedCost, let costLevel {
                ForEach(costIndexes, id: \.self) { index in
                    LineMark(x: .value(pointLabel, index), y: .value(priceLabel, pinnedCost), series: .value(seriesLabel, averageCostLabel))
                        .foregroundStyle(Color.secondary)
                        .lineStyle(StrokeStyle(lineWidth: 1.25, dash: [4, 3]))
                        .accessibilityHidden(true)
                }
                if costPinned, let costLabelAt {
                    PointMark(x: .value(pointLabel, costLabelAt), y: .value(priceLabel, pinnedCost))
                        .symbolSize(0)
                        .accessibilityHidden(true)
                        .annotation(position: pinnedCost >= domain.upperBound ? .bottom : .top, alignment: costLabelLeading ? .leading : .trailing,
                                    overflowResolution: .init(x: .fit(to: .chart), y: .fit(to: .chart))) {
                            Text(privatePrice(costLevel, hidden: hidden))
                                .font(.caption2)
                                .monospacedDigit()
                                .foregroundStyle(.secondary)
                        }
                }
            }
            ForEach(plot.markers, id: \.self) { marker in
                PointMark(x: .value(pointLabel, marker.index), y: .value(priceLabel, euros(plot.values[marker.index])))
                    .symbol {
                        BookingMark(sell: marker.sell)
                    }
                    .accessibilityHidden(true)
            }
            if let shown {
                RuleMark(x: .value(pointLabel, shown))
                    .foregroundStyle(Color.secondary.opacity(0.5))
                    .lineStyle(StrokeStyle(lineWidth: 1))
                    .accessibilityHidden(true)
            }
        }
        .chartXSelection(value: $selected)
        .chartTooltip(at: shown) {
            if let shown {
                tooltip(shown)
            }
        }
        .chartXScale(domain: 0...max(last, 1), range: .plotDimension(padding: Spacing.l))
        .chartYScale(domain: domain)
        .chartXAxis {
            AxisMarks(values: plot.ticks) { value in
                AxisGridLine()
                if let index = value.as(Int.self) {
                    AxisValueLabel(anchor: index == 0 ? .topLeading : index == last ? .topTrailing : .top) {
                        Text(plot.axisLabel(index))
                    }
                }
            }
        }
        .chartYAxis {
            AxisMarks(values: .automatic(desiredCount: 3)) { value in
                AxisGridLine()
                if let euros = value.as(Double.self) {
                    AxisValueLabel {
                        Text(axisPrice(euros))
                            .opacity(hidden ? 0 : 1)
                            .accessibilityHidden(hidden)
                    }
                }
            }
        }
        .dynamicTypeSize(...DynamicTypeSize.xxLarge)
        .frame(height: Self.height)
        .onChange(of: range) {
            selected = nil
        }
    }

    private func tooltip(_ index: Int) -> some View {
        ChartTooltip(title: plot.labels[index]) {
            TooltipRow(label: AppLanguage.text("Price"), color: .primary) {
                PriceText(plot.values[index])
            }
            if let level = cost?[index] {
                TooltipRow(label: AppLanguage.text("Average cost"), color: .secondary) {
                    PriceText(level)
                }
            }
            ForEach(plot.bookingsAt[index] ?? []) { booking in
                TooltipRow(label: bookingLabel(booking, index), color: nil) {
                    Text(bookingDetail(booking, hidden: model.amountsHidden) ?? "")
                        .monospacedDigit()
                }
            }
        }
    }

    private func bookingLabel(_ booking: PortfolioTransaction, _ index: Int) -> String {
        booking.occurredOn == plot.days[index] ? booking.kind.label : "\(booking.kind.label) on \(AppFormatters.portfolioShortDate(booking.occurredOn))"
    }

    private func accessibleValue(_ index: Int) -> String {
        var parts = [model.priceString(plot.values[index])]
        if let level = cost?[index] {
            parts.append(AppLanguage.text("average cost \(model.priceString(level))"))
        }
        for booking in plot.bookingsAt[index] ?? [] {
            parts.append([bookingLabel(booking, index), bookingDetail(booking, hidden: model.amountsHidden)].compactMap(\.self).joined(separator: " "))
        }
        return parts.joined(separator: ", ")
    }

    private var priceDomain: ClosedRange<Double> {
        let low = euros(plot.values.min() ?? 0)
        let high = euros(plot.values.max() ?? 0)
        let room = high > low ? (high - low) * 0.1 : max(high * 0.01, 0.01)
        return max(low - room, 0)...(high + room)
    }

    private func euros(_ micros: Int) -> Double {
        Double(micros) / 1_000_000
    }

    private func axisPrice(_ euros: Double) -> String {
        let span = Double((plot.values.max() ?? 0) - (plot.values.min() ?? 0)) / 1_000_000
        return span < 10 ? AppFormatters.price(Int((euros * 1_000_000).rounded())) : AppFormatters.euros(Int((euros * 100).rounded()), decimals: false)
    }
}

struct PricePlot {
    struct Marker: Hashable {
        let index: Int
        let sell: Bool
    }

    let values: [Int]
    let days: [Date]
    let labels: [String]
    let intraday: Bool
    let bookingsAt: [Int: [PortfolioTransaction]]
    let ticks: [Int]
    private let axisLabels: [String]

    var markers: [Marker] {
        bookingsAt.keys.sorted().flatMap { index in
            [false, true]
                .filter { sell in bookingsAt[index]!.contains { $0.kind == (sell ? .sell : .buy) } }
                .map { Marker(index: index, sell: $0) }
        }
    }

    func axisLabel(_ index: Int) -> String {
        axisLabels[index]
    }

    init?(range: PortfolioRange, history: PortfolioPriceHistory, intraday: [PortfolioPriceIntradayPoint]?, bookings: [PortfolioTransaction]) {
        if let intraday, !intraday.isEmpty {
            let points = thinned(intraday)
            let days = points.map { PortfolioDay.fromLocal($0.at) }
            let firstOfDay = days.indices.map { $0 == 0 || days[$0 - 1] != days[$0] ? days[$0] : nil }
            values = points.map(\.priceMicros)
            self.days = days
            labels = points.map { AppFormatters.pointTime($0.at) }
            self.intraday = true
            bookingsAt = Self.bookingIndexes(firstOfDay, bookings: bookings) { booking, days in
                days.firstIndex(of: booking.occurredOn)
            }
            let style = range == .oneDay
                ? Date.FormatStyle(locale: Locale(identifier: "de_DE")).hour(.twoDigits(amPM: .omitted)).minute(.twoDigits)
                : Date.FormatStyle(locale: AppFormatters.displayLocale).weekday(.abbreviated)
            axisLabels = points.map { $0.at.formatted(style) }
            ticks = Self.ticks(count: points.count)
            return
        }
        if range == .oneDay {
            return nil
        }
        let start = PortfolioRangeSelection(range).window().start
        let all = history.prices.filter { start == nil || $0.on >= start! }
        let tradeCloses = Self.bookingIndexes(all.map(\.on), bookings: bookings, at: Self.lastOnOrBefore)
        let points = thinned(all, keep: { tradeCloses[$0] != nil })
        guard !points.isEmpty else {
            return nil
        }
        let days = points.map(\.on)
        values = points.map(\.priceMicros)
        self.days = days
        labels = days.map(AppFormatters.portfolioDate)
        self.intraday = false
        bookingsAt = Self.bookingIndexes(days, bookings: bookings, at: Self.lastOnOrBefore)
        let dateTicks = portfolioDateTicks(days, daily: true)
        var axisLabels = days.map { _ in "" }
        for tick in dateTicks {
            axisLabels[tick.index] = tick.label
        }
        self.axisLabels = axisLabels
        ticks = dateTicks.map(\.index)
    }

    private static func bookingIndexes<Day>(
        _ days: [Day],
        bookings: [PortfolioTransaction],
        at index: (PortfolioTransaction, [Day]) -> Int?
    ) -> [Int: [PortfolioTransaction]] {
        let today = PortfolioDay.today
        var at: [Int: [PortfolioTransaction]] = [:]
        for booking in bookings where (booking.kind == .buy || booking.kind == .sell) && booking.occurredOn <= today {
            if let found = index(booking, days) {
                at[found, default: []].append(booking)
            }
        }
        return at
    }

    private static func lastOnOrBefore(_ booking: PortfolioTransaction, _ days: [Date]) -> Int? {
        days.lastIndex { $0 <= booking.occurredOn }
    }

    private static func ticks(count: Int) -> [Int] {
        count < 3 ? Array(0..<count) : [0, (count - 1) / 2, count - 1]
    }
}

private struct BookingMark: View {
    @Environment(\.colorScheme) private var scheme

    let sell: Bool

    var body: some View {
        if sell {
            Circle()
                .strokeBorder(Color.primary, lineWidth: 1.5)
                .background(Circle().fill(ExpensesTheme.surface(for: scheme)))
                .frame(width: 8, height: 8)
        } else {
            Circle()
                .fill(Color.primary)
                .frame(width: 7, height: 7)
        }
    }
}

private struct BookingLegendItem: View {
    let title: String
    let sell: Bool

    var body: some View {
        HStack(spacing: Spacing.s) {
            BookingMark(sell: sell)
            Text(title)
        }
        .font(.footnote)
        .foregroundStyle(.secondary)
        .accessibilityHidden(true)
    }
}
