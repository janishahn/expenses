// Owner: B
import Charts
import SwiftUI

/// The security's price over a range, with its buys and sells on the line and the average
/// cost per share held as a dashed level. 1D and 1W draw delayed intraday prices; 1W falls
/// back to daily closes without them.
struct HoldingPriceSection: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme

    let facts: HoldingFacts
    // Bumped by pull to refresh, which reloads the intraday prices too.
    let refreshes: Int

    @State private var selection = PortfolioRangeSelection(.oneYear)
    // The intraday prices with the range they were asked for.
    @State private var intraday: (range: IntradayRange, result: Result<PortfolioInstrumentIntraday, APIErrorInfo>)?
    @State private var selected: Int?

    private static let chartHeight: CGFloat = 170

    private struct IntradayKey: Hashable {
        let range: IntradayRange?
        let revision: Int
        let refreshes: Int
    }

    var body: some View {
        let intradayPoints = try? shownIntraday?.get().points
        let plot = PricePlot(range: selection.range, history: facts.data.history, intraday: intradayPoints, bookings: facts.bookings)
        let cost = plot.flatMap { averageCost($0) }
        // A security that never had a price has no range to choose.
        let neverPriced = facts.data.history.prices.isEmpty && (intradayPoints ?? []).isEmpty
        Section("Price") {
            VStack(alignment: .leading, spacing: Spacing.m) {
                latest(change: plot.flatMap(rangeChange))
                if !neverPriced {
                    PortfolioRangePicker(selection: $selection, ranges: PortfolioRange.chartRanges)
                }
                if let plot {
                    chart(plot, cost: cost)
                    legend(plot, cost: cost)
                } else if neverPriced {
                    // One line: the warning above already offers Set Symbol and Set Price.
                    Text(emptyText(neverPriced: true))
                        .foregroundStyle(.secondary)
                } else {
                    ChartMessage(text: emptyText(neverPriced: neverPriced), minHeight: Self.chartHeight)
                }
            }
            .padding(.vertical, Spacing.s)
        }
        .expensesRowBackground()
        .onChange(of: selection.range) {
            selected = nil
        }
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

    // The latest quote as quoted, also once no shares are held: the holding's price with its
    // time, else the last close, then the price's change over the range shown. The holding's
    // price counts the shares held, which differ from the quote's after a split booked since;
    // an intraday price is never before one.
    @ViewBuilder
    private func latest(change: Double?) -> some View {
        if let price = facts.holding?.price, let at = price.at {
            FigureLine {
                PriceText(price.priceMicros)
                    .fontWeight(.semibold)
                Text("at \(AppFormatters.clockTime(at))")
                    .foregroundStyle(.secondary)
                rangeChangeText(change)
            }
            .font(.subheadline)
        } else if let quoted = facts.data.history.prices.last {
            FigureLine {
                PriceText(quoted.priceMicros)
                    .fontWeight(.semibold)
                Text("on \(AppFormatters.portfolioShortDate(quoted.on))")
                    .foregroundStyle(.secondary)
                rangeChangeText(change)
            }
            .font(.subheadline)
        }
    }

    @ViewBuilder
    private func rangeChangeText(_ change: Double?) -> some View {
        if let change {
            PercentChangeText(change)
            Text("in \(selection.range.label)")
                .foregroundStyle(.secondary)
        }
    }

    // From the range's first plotted price to its last. 1D leaves it out: its first point is
    // not the close before, so it would contradict the day's change. The stored closes count
    // the shares of their day and the prices carry no splits, so a range with a split booked
    // or pending in it leaves it out too.
    private func rangeChange(_ plot: PricePlot) -> Double? {
        guard selection.range != .oneDay, plot.values.count > 1, let first = plot.values.first, let last = plot.values.last,
              first > 0, let start = plot.days.first, let end = plot.days.last else {
            return nil
        }
        let splitDays = facts.data.bookings.filter { $0.kind == .split }.map(\.occurredOn) + [facts.holding?.pendingSplit?.on].compactMap(\.self)
        guard !splitDays.contains(where: { $0 > start && $0 <= end }) else {
            return nil
        }
        return Double(last - first) / Double(first)
    }

    // The intraday prices of the range shown, once loaded; another range's never stand in.
    private var shownIntraday: Result<PortfolioInstrumentIntraday, APIErrorInfo>? {
        guard let range = selection.range.intraday, let intraday, intraday.range == range else {
            return nil
        }
        return intraday.result
    }

    private func emptyText(neverPriced: Bool) -> String {
        if selection.range.intraday != nil, shownIntraday == nil {
            return "Loading…"
        }
        if selection.range == .oneDay, case .failure = shownIntraday {
            return "Prices are unavailable"
        }
        if neverPriced {
            return "No prices yet"
        }
        return selection.range == .oneDay ? "No prices today yet" : "No prices in this range"
    }

    // The average cost per share held as a level beside the daily prices. It leaves the chart
    // while a split is pending, since the quotes then count other shares. It starts when the
    // oldest share held was bought, and at the latest split booked so far in any depot (shares
    // moved in keep their purchase date), before which the quotes count the old shares. A
    // single point draws no line, so it leaves the chart.
    private func averageCost(_ plot: PricePlot) -> [Int?]? {
        guard selection.range.intraday == nil, let holding = facts.holding, holding.pendingSplit == nil, let micros = facts.averageCostMicros else {
            return nil
        }
        let firstLot = holding.accounts.flatMap { $0.lots.map(\.acquiredOn) }.min() ?? .distantPast
        let today = PortfolioDay.today
        // Splits in the real depots, and in the paper depot shown; another paper depot's never count.
        let paper = Set(facts.data.depots.filter(\.isPaper).map(\.id))
        let lastSplit = facts.data.bookings
            .filter { $0.kind == .split && $0.occurredOn <= today && (!paper.contains($0.accountID) || $0.accountID == facts.data.scope) }
            .map(\.occurredOn)
            .max() ?? .distantPast
        let from = max(firstLot, lastSplit)
        let level = plot.days.map { $0 >= from ? micros : nil }
        return level.count { $0 != nil } > 1 ? level : nil
    }

    private func chart(_ plot: PricePlot, cost: [Int?]?) -> some View {
        let last = plot.values.count - 1
        let shown = selected.map { min(max($0, 0), last) }
        let hidden = model.amountsHidden
        let domain = priceDomain(plot)
        // An average cost outside the prices' scale sits on its edge, labelled with its value.
        let costLevel = cost?.compactMap(\.self).first
        let pinnedCost = costLevel.map { min(max(euros($0), domain.lowerBound), domain.upperBound) }
        let costPinned = costLevel.map { !domain.contains(euros($0)) } ?? false
        // Its label goes at the end of the level where the prices keep further from that edge,
        // so it doesn't cover the line. A label is about a quarter of the plot wide.
        let costIndexes = cost?.indices.filter { cost?[$0] != nil } ?? []
        let labelSpan = max(plot.values.count / 4, 1)
        func clearance(_ indexes: ArraySlice<Int>) -> Double {
            indexes.map { abs(euros(plot.values[$0]) - (pinnedCost ?? 0)) }.min() ?? 0
        }
        let costLabelLeading = clearance(costIndexes.prefix(labelSpan)) > clearance(costIndexes.suffix(labelSpan))
        let costLabelAt = costLabelLeading ? costIndexes.first : costIndexes.last
        return Chart {
            ForEach(plot.values.indices, id: \.self) { index in
                LineMark(x: .value("Point", index), y: .value("Price", euros(plot.values[index])), series: .value("Series", "Price"))
                    .foregroundStyle(Color.primary)
                    .accessibilityLabel(plot.labels[index])
                    .accessibilityValue(accessibleValue(plot, cost: cost, index))
            }
            // A single price draws no line, so it shows as a point.
            if plot.values.count == 1 {
                PointMark(x: .value("Point", 0), y: .value("Price", euros(plot.values[0])))
                    .foregroundStyle(Color.primary)
                    .symbolSize(30)
                    .accessibilityHidden(true)
            }
            if let cost, let pinnedCost, let costLevel {
                ForEach(cost.indices.filter { cost[$0] != nil }, id: \.self) { index in
                    LineMark(x: .value("Point", index), y: .value("Price", pinnedCost), series: .value("Series", "Average cost"))
                        .foregroundStyle(Color.secondary)
                        .lineStyle(StrokeStyle(lineWidth: 1.25, dash: [4, 3]))
                        .accessibilityHidden(true)
                }
                if costPinned, let costLabelAt {
                    PointMark(x: .value("Point", costLabelAt), y: .value("Price", pinnedCost))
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
                PointMark(x: .value("Point", marker.index), y: .value("Price", euros(plot.values[marker.index])))
                    .symbol {
                        BookingMark(sell: marker.sell)
                    }
                    .accessibilityHidden(true)
            }
            if let shown {
                RuleMark(x: .value("Point", shown))
                    .foregroundStyle(Color.secondary.opacity(0.5))
                    .lineStyle(StrokeStyle(lineWidth: 1))
                    .accessibilityHidden(true)
            }
        }
        .chartXSelection(value: $selected)
        .chartTooltip(at: shown) {
            if let shown {
                tooltip(plot, cost: cost, shown)
            }
        }
        .chartXScale(domain: 0...max(last, 1), range: .plotDimension(padding: Spacing.l))
        .chartYScale(domain: domain)
        .chartXAxis {
            AxisMarks(values: plot.ticks) { value in
                AxisGridLine()
                if let index = value.as(Int.self) {
                    // The first and last labels keep inside the plot.
                    AxisValueLabel(anchor: index == 0 ? .topLeading : index == last ? .topTrailing : .top) {
                        Text(plot.axisLabel(index))
                    }
                }
            }
        }
        .chartYAxis {
            AxisMarks(values: .automatic(desiredCount: 3)) { value in
                AxisGridLine()
                // Prices hide with the amounts.
                if !hidden, let euros = value.as(Double.self) {
                    AxisValueLabel {
                        Text(axisPrice(euros, plot: plot))
                    }
                }
            }
        }
        .dynamicTypeSize(...DynamicTypeSize.xxLarge)
        .frame(height: Self.chartHeight)
    }

    private func tooltip(_ plot: PricePlot, cost: [Int?]?, _ index: Int) -> some View {
        ChartTooltip(title: plot.labels[index]) {
            TooltipRow(label: "Price", color: .primary) {
                PriceText(plot.values[index])
            }
            if let level = cost?[index] {
                TooltipRow(label: "Average cost", color: .secondary) {
                    PriceText(level)
                }
            }
            ForEach(plot.bookingsAt[index] ?? []) { booking in
                TooltipRow(label: bookingLabel(booking, plot: plot, index), color: nil) {
                    Text(bookingDetail(booking, hidden: model.amountsHidden) ?? "")
                        .monospacedDigit()
                }
            }
        }
    }

    @ViewBuilder
    private func legend(_ plot: PricePlot, cost: [Int?]?) -> some View {
        // A buy or sell entry only for the marks the range draws.
        let buys = plot.markers.contains { !$0.sell }
        let sells = plot.markers.contains(where: \.sell)
        ChartLegend {
            ChartLegendItem(title: "Price", color: .primary, mark: .line)
            if cost != nil {
                ChartLegendItem(title: "Average cost", color: .secondary, mark: .dash)
            }
            if buys {
                BookingLegendItem(title: "Buy", sell: false)
            }
            if sells {
                BookingLegendItem(title: "Sell", sell: true)
            }
        }
    }

    // A booking on a day without a price of its own, such as a Saturday, sits on the price
    // before it and names its own day.
    private func bookingLabel(_ booking: PortfolioTransaction, plot: PricePlot, _ index: Int) -> String {
        booking.occurredOn == plot.days[index] ? booking.kind.label : "\(booking.kind.label) on \(AppFormatters.portfolioShortDate(booking.occurredOn))"
    }

    private func accessibleValue(_ plot: PricePlot, cost: [Int?]?, _ index: Int) -> String {
        var parts = [model.priceString(plot.values[index])]
        if let level = cost?[index] {
            parts.append("average cost \(model.priceString(level))")
        }
        for booking in plot.bookingsAt[index] ?? [] {
            parts.append([bookingLabel(booking, plot: plot, index), bookingDetail(booking, hidden: model.amountsHidden)].compactMap(\.self).joined(separator: " "))
        }
        return parts.joined(separator: ", ")
    }

    // The prices' own scale in euros, with a little room above and below, so the line fills
    // the plot.
    private func priceDomain(_ plot: PricePlot) -> ClosedRange<Double> {
        let low = euros(plot.values.min() ?? 0)
        let high = euros(plot.values.max() ?? 0)
        let room = high > low ? (high - low) * 0.1 : max(high * 0.01, 0.01)
        return max(low - room, 0)...(high + room)
    }

    private func euros(_ micros: Int) -> Double {
        Double(micros) / 1_000_000
    }

    // At the precision prices use on a narrow scale, such as a bond's or a cheap stock's;
    // whole euros otherwise.
    private func axisPrice(_ euros: Double, plot: PricePlot) -> String {
        let span = Double((plot.values.max() ?? 0) - (plot.values.min() ?? 0)) / 1_000_000
        return span < 10 ? AppFormatters.price(Int((euros * 1_000_000).rounded())) : AppFormatters.euros(Int((euros * 100).rounded()), decimals: false)
    }
}

/// The points one range of the price chart draws, by index, so a week's nights and weekends
/// leave no gaps.
struct PricePlot {
    struct Marker: Hashable {
        let index: Int
        let sell: Bool
    }

    /// Prices in micros.
    let values: [Int]
    /// Each point's day, as an API day.
    let days: [Date]
    /// Each point's name in the tooltip: "6 Nov 2026", or "Fri 6 Sep, 14:20" for intraday.
    let labels: [String]
    let intraday: Bool
    /// The buys and sells drawn at each point.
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

    /// Nil when the range has nothing to draw.
    init?(range: PortfolioRange, history: PortfolioPriceHistory, intraday: [PortfolioPriceIntradayPoint]?, bookings: [PortfolioTransaction]) {
        if let intraday, !intraday.isEmpty {
            let points = thinned(intraday)
            let days = points.map { PortfolioDay.fromLocal($0.at) }
            // A day's bookings sit at its first point.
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
                : Date.FormatStyle().weekday(.abbreviated)
            axisLabels = points.map { $0.at.formatted(style) }
            ticks = Self.ticks(count: points.count)
            return
        }
        if range == .oneDay {
            return nil
        }
        let start = PortfolioRangeSelection(range).window().start
        let all = history.prices.filter { start == nil || $0.on >= start! }
        // Thinning keeps each trade's close, so its marker and tooltip keep the trade's day.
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
        // Labelled as the other portfolio charts' date axes.
        let dateTicks = portfolioDateTicks(days, daily: true)
        var axisLabels = days.map { _ in "" }
        for tick in dateTicks {
            axisLabels[tick.index] = tick.label
        }
        self.axisLabels = axisLabels
        ticks = dateTicks.map(\.index)
    }

    // Buys and sells on the line; a trade dated after today has no price yet and no place.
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

    // The last close on or before the booking's day; none before the first.
    private static func lastOnOrBefore(_ booking: PortfolioTransaction, _ days: [Date]) -> Int? {
        days.lastIndex { $0 <= booking.occurredOn }
    }

    // Three labelled points: the first, the middle and the last.
    private static func ticks(count: Int) -> [Int] {
        count < 3 ? Array(0..<count) : [0, (count - 1) / 2, count - 1]
    }
}

/// A buy as a filled dot, a sell as a ring, on the price line.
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
