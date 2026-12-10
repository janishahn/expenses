// Owner: A
import Charts
import SwiftUI

// MARK: - Value

/// The range's value beside the money invested, or its time-weighted return beside the
/// comparison's price change. 1D and 1W draw delayed intraday values, the others daily ones.
struct OverviewValueSection: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    @State private var selected: Date?
    // Room for the first and last label at every text size the chart takes; its labels
    // stop growing at xxLarge.
    @ScaledMetric(relativeTo: .caption2) private var scaledEdge = 14.0
    private var edge: CGFloat { min(scaledEdge, 19) }

    let holdings: PortfolioHoldings
    @Binding var range: PortfolioRangeSelection
    @Binding var chartView: OverviewChartView
    let performance: Result<PortfolioPerformance, APIErrorInfo>?
    let intraday: Result<PortfolioIntraday, APIErrorInfo>?
    let loadingIntraday: Bool
    /// Saves a comparison ETF by ISIN, or none.
    let compareWith: (String?) -> Void
    let compareOther: () -> Void

    private let chartHeight: CGFloat = 180

    private struct Point: Identifiable {
        let date: Date
        let valueCents: Int
        /// Daily values only; intraday points have none.
        let investedCents: Int?
        var id: Date { date }
    }

    /// The choice stays over 1D, which has no closes to draw a return from, so a longer
    /// range shows the return again.
    private var asReturn: Bool {
        chartView == .return && range.range != .oneDay
    }

    private var daily: PortfolioPerformance? {
        range.range == .oneDay ? nil : try? performance?.get()
    }

    // 1W falls back to daily values without intraday points, such as after a restart.
    private var intradayPoints: [PortfolioIntradayPoint] {
        guard !asReturn, range.range.intraday != nil, case .success(let data) = intraday else {
            return []
        }
        return data.points
    }

    private var points: [Point]? {
        if !intradayPoints.isEmpty {
            return thinned(intradayPoints).map { Point(date: $0.at, valueCents: $0.valueCents, investedCents: nil) }
        }
        if let daily, !asReturn, !daily.points.isEmpty {
            return thinned(daily.points).map { Point(date: $0.date, valueCents: $0.valueCents, investedCents: $0.investedCents) }
        }
        return nil
    }

    var body: some View {
        Section("Value") {
            VStack(alignment: .leading, spacing: Spacing.m) {
                // Shows what is drawn; the Return choice itself stays for longer ranges.
                Picker("Chart", selection: Binding(get: { asReturn ? OverviewChartView.return : .value }, set: { chartView = $0 })) {
                    Text("Value").tag(OverviewChartView.value)
                    Text("Return").tag(OverviewChartView.return)
                }
                .pickerStyle(.segmented)
                // A day has no closes to draw a return from.
                .disabled(range.range == .oneDay)

                PortfolioRangePicker(selection: rangeSelection)

                if asReturn, let daily, hasReturn(daily) {
                    returnLead(daily)
                    returnChart(daily)
                    returnLegend(daily)
                } else if asReturn {
                    ChartMessage(text: emptyText, minHeight: chartHeight)
                    // A comparison is chosen here even before there is a return to draw.
                    returnLegend(daily)
                } else if let points {
                    valueChart(points, daily: points.first?.investedCents != nil)
                    valueLegend(points)
                } else {
                    ChartMessage(text: emptyText, minHeight: chartHeight)
                }
            }
            .padding(.vertical, Spacing.s)
        }
        .expensesRowBackground()
        .onChange(of: range) {
            selected = nil
        }
        .onChange(of: chartView) {
            selected = nil
        }
    }

    /// A custom window starts as the range shown before it.
    private var rangeSelection: Binding<PortfolioRangeSelection> {
        Binding {
            range
        } set: { next in
            var next = next
            if next.range == .custom && range.range != .custom && next.customStart == nil {
                next.customStart = range.window().start ?? daily?.start
            }
            range = next
        }
    }

    // A range that never held priced shares has no return; a comparison alone still draws.
    private func hasReturn(_ data: PortfolioPerformance) -> Bool {
        !data.points.isEmpty && (data.ttwror != nil || !(data.benchmark?.points.isEmpty ?? true))
    }

    private var emptyText: String {
        if asReturn && daily != nil {
            return AppLanguage.text("No return in this range")
        }
        if loadingIntraday || performance == nil {
            return AppLanguage.text("Loading…")
        }
        let failed: Bool = if range.range == .oneDay || !intradayPoints.isEmpty {
            (try? intraday?.get()) == nil
        } else {
            (try? performance?.get()) == nil
        }
        if failed {
            return AppLanguage.text("Values are unavailable")
        }
        return range.range == .oneDay ? AppLanguage.text("No prices today yet") : AppLanguage.text("No values in this range")
    }

    // MARK: Value chart

    private var aboveColor: Color {
        ExpensesTheme.income(for: scheme).opacity(scheme == .dark ? 0.16 : 0.12)
    }

    private var belowColor: Color {
        ExpensesTheme.expense(for: scheme).opacity(scheme == .dark ? 0.16 : 0.12)
    }

    // On the holdings' day, a portfolio held only unpriced is unknown, like the total.
    private func unknown(_ point: Point) -> Bool {
        let day = point.investedCents == nil ? PortfolioDay.fromLocal(point.date) : point.date
        return day == holdings.asOf && holdings.holdings.isEmpty && !holdings.unpriced.isEmpty
    }

    /// The daily points along Invested's steps: it holds until the next point, where it steps
    /// with the value already there. A point where the value crosses it lets the shading above
    /// and below meet.
    private func bandPoints(_ points: [Point]) -> [(date: Date, value: Double, invested: Double)] {
        var bands: [(date: Date, value: Double, invested: Double)] = []
        for point in points {
            guard let invested = point.investedCents.map(Double.init) else {
                continue
            }
            let value = Double(point.valueCents)
            if let previous = bands.last {
                let before = previous.value - previous.invested
                let after = value - previous.invested
                if before * after < 0 {
                    let share = before / (before - after)
                    let date = previous.date.addingTimeInterval(share * point.date.timeIntervalSince(previous.date))
                    bands.append((date, previous.invested, previous.invested))
                }
                if invested != previous.invested {
                    bands.append((point.date, value, previous.invested))
                }
            }
            bands.append((point.date, value, invested))
        }
        return bands
    }

    private func valueChart(_ points: [Point], daily: Bool) -> some View {
        let shown = selected.flatMap { date in points.min { abs($0.date.timeIntervalSince(date)) < abs($1.date.timeIntervalSince(date)) } }
        return Chart {
            ForEach(Array(bandPoints(points).enumerated()), id: \.offset) { _, point in
                AreaMark(
                    x: .value(AppLanguage.text("Date"), point.date),
                    yStart: .value(AppLanguage.text("Invested"), point.invested),
                    yEnd: .value(AppLanguage.text("Value"), max(point.value, point.invested)),
                    series: .value(AppLanguage.text("Band"), AppLanguage.text("Above"))
                )
                .foregroundStyle(aboveColor)
                .accessibilityHidden(true)
                AreaMark(
                    x: .value(AppLanguage.text("Date"), point.date),
                    yStart: .value(AppLanguage.text("Value"), point.value),
                    yEnd: .value(AppLanguage.text("Invested"), max(point.value, point.invested)),
                    series: .value(AppLanguage.text("Band"), AppLanguage.text("Below"))
                )
                .foregroundStyle(belowColor)
                .accessibilityHidden(true)
            }
            ForEach(points) { point in
                if let invested = point.investedCents {
                    LineMark(x: .value(AppLanguage.text("Date"), point.date), y: .value(AppLanguage.text("Amount"), invested), series: .value(AppLanguage.text("Series"), AppLanguage.text("Invested")))
                        .interpolationMethod(.stepEnd)
                        .foregroundStyle(Color.secondary)
                        .lineStyle(StrokeStyle(lineWidth: 1.25))
                        .accessibilityHidden(true)
                }
            }
            ForEach(points) { point in
                LineMark(x: .value(AppLanguage.text("Date"), point.date), y: .value(AppLanguage.text("Amount"), point.valueCents), series: .value(AppLanguage.text("Series"), AppLanguage.text("Value")))
                    .foregroundStyle(Color.primary)
                    .lineStyle(StrokeStyle(lineWidth: 2))
                    .accessibilityLabel(pointTitle(point.date, daily: daily))
                    .accessibilityValue(accessibilityValue(point))
            }
            // A single point draws no line, so it shows as a dot.
            if points.count == 1, let point = points.first {
                PointMark(x: .value(AppLanguage.text("Date"), point.date), y: .value(AppLanguage.text("Amount"), point.valueCents))
                    .foregroundStyle(Color.primary)
                    .accessibilityHidden(true)
            }
            if let shown {
                RuleMark(x: .value(AppLanguage.text("Date"), shown.date))
                    .foregroundStyle(Color.secondary.opacity(0.5))
                    .lineStyle(StrokeStyle(lineWidth: 1))
                    .accessibilityHidden(true)
                PointMark(x: .value(AppLanguage.text("Date"), shown.date), y: .value(AppLanguage.text("Amount"), shown.valueCents))
                    .foregroundStyle(Color.primary)
                    .symbolSize(30)
                    .accessibilityHidden(true)
            }
        }
        .chartXSelection(value: $selected)
        .chartTooltip(at: shown?.date) {
            if let shown {
                ChartTooltip(title: pointTitle(shown.date, daily: daily)) {
                    TooltipRow(label: AppLanguage.text("Value"), color: .primary) {
                        if unknown(shown) {
                            Text("–")
                        } else {
                            AmountText(shown.valueCents)
                        }
                    }
                    if let invested = shown.investedCents {
                        TooltipRow(label: AppLanguage.text("Invested"), color: .secondary) {
                            AmountText(invested)
                        }
                    }
                }
            }
        }
        .chartYScale(domain: .automatic(includesZero: false))
        .chartXScale(range: .plotDimension(padding: edge))
        .chartXAxis {
            portfolioDateAxis(points.map(\.date), daily: daily)
        }
        .amountYAxis()
        // The axis labels share the card's width with the plot, so they stop growing
        // before they crowd it out.
        .dynamicTypeSize(...DynamicTypeSize.xxLarge)
        .frame(height: chartHeight)
    }

    private func valueLegend(_ points: [Point]) -> some View {
        ChartLegend {
            ChartLegendItem(title: AppLanguage.text("Value"), color: .primary, mark: .line)
            if points.first?.investedCents != nil {
                ChartLegendItem(title: AppLanguage.text("Invested"), color: .secondary, mark: .line)
                // A side only once the range reaches it.
                if points.contains(where: { $0.valueCents > $0.investedCents ?? 0 }) {
                    ChartLegendItem(title: AppLanguage.text("Above invested"), color: aboveColor, mark: .area)
                }
                if points.contains(where: { $0.valueCents < $0.investedCents ?? 0 }) {
                    ChartLegendItem(title: AppLanguage.text("Below invested"), color: belowColor, mark: .area)
                }
            }
        }
    }

    private func pointTitle(_ date: Date, daily: Bool) -> String {
        daily ? AppFormatters.portfolioDate(date) : AppFormatters.pointTime(date)
    }

    private func accessibilityValue(_ point: Point) -> String {
        let value = unknown(point) ? AppLanguage.text("Unknown") : model.amountString(point.valueCents)
        return point.investedCents.map { AppLanguage.text("\(value), invested \(model.amountString($0))") } ?? value
    }

    // MARK: Return chart

    private struct ReturnPoint: Identifiable {
        let date: Date
        /// In percent; nil while the range never held priced shares.
        let portfolio: Double?
        let benchmark: Double?
        var id: Date { date }
    }

    private var benchmarkColor: Color {
        ExpensesTheme.series(0, for: scheme)
    }

    /// The portfolio's time-weighted return per day beside the comparison's price change since
    /// the same start; the comparison holds its last price over days it has none.
    private func returnPoints(_ data: PortfolioPerformance) -> [ReturnPoint] {
        let byDate = Dictionary(data.benchmark?.points.map { ($0.date, $0.ttwror) } ?? [], uniquingKeysWith: { $1 })
        var last: Double?
        return thinned(data.points).map { point in
            last = byDate[point.date] ?? last
            return ReturnPoint(date: point.date, portfolio: data.ttwror == nil ? nil : point.ttwror * 100, benchmark: last.map { $0 * 100 })
        }
    }

    private func benchmarkName(_ data: PortfolioPerformance) -> String? {
        data.benchmark.map { AppLanguage.text("\(BenchmarkPreset.name($0.instrument)), price") }
    }

    // The returns at the range's end, which the chart's axis alone would round.
    private func returnLead(_ data: PortfolioPerformance) -> some View {
        let benchmarkEnd = returnPoints(data).last?.benchmark
        return VStack(alignment: .leading, spacing: Spacing.xxs) {
            Group {
                if let ttwror = data.ttwror {
                    PercentChangeText(ttwror)
                } else {
                    Text("–")
                }
            }
            .font(.title3.weight(.semibold))
            if let benchmarkEnd, let name = benchmarkName(data) {
                Text("against \(AppFormatters.percentChange(benchmarkEnd / 100)) for \(name)")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
        }
        .accessibilityElement(children: .combine)
    }

    private func percentText(_ percent: Double?) -> String {
        percent.map { AppFormatters.percentChange($0 / 100) } ?? "–"
    }

    private func returnChart(_ data: PortfolioPerformance) -> some View {
        let points = returnPoints(data)
        let name = benchmarkName(data)
        let shown = selected.flatMap { date in points.min { abs($0.date.timeIntervalSince(date)) < abs($1.date.timeIntervalSince(date)) } }
        return Chart {
            RuleMark(y: .value(AppLanguage.text("Return"), 0))
                .foregroundStyle(Color.secondary.opacity(0.5))
                .lineStyle(StrokeStyle(lineWidth: 1, dash: [2, 3]))
                .accessibilityHidden(true)
            ForEach(points) { point in
                if let portfolio = point.portfolio {
                    LineMark(x: .value(AppLanguage.text("Date"), point.date), y: .value(AppLanguage.text("Return"), portfolio), series: .value(AppLanguage.text("Series"), AppLanguage.text("Portfolio")))
                        .foregroundStyle(Color.primary)
                        .lineStyle(StrokeStyle(lineWidth: 2))
                        .accessibilityLabel("\(AppFormatters.portfolioDate(point.date)), time-weighted return")
                        .accessibilityValue(percentText(portfolio))
                }
            }
            if let name {
                ForEach(points) { point in
                    if let benchmark = point.benchmark {
                        LineMark(x: .value(AppLanguage.text("Date"), point.date), y: .value(AppLanguage.text("Return"), benchmark), series: .value(AppLanguage.text("Series"), AppLanguage.text("Comparison")))
                            .foregroundStyle(benchmarkColor)
                            .lineStyle(StrokeStyle(lineWidth: 1.5))
                            .accessibilityLabel("\(AppFormatters.portfolioDate(point.date)), \(name)")
                            .accessibilityValue(percentText(benchmark))
                    }
                }
            }
            // A single point draws no line, so it shows as a dot.
            if points.count == 1, let point = points.first {
                if let portfolio = point.portfolio {
                    PointMark(x: .value(AppLanguage.text("Date"), point.date), y: .value(AppLanguage.text("Return"), portfolio))
                        .foregroundStyle(Color.primary)
                        .accessibilityHidden(true)
                }
                if name != nil, let benchmark = point.benchmark {
                    PointMark(x: .value(AppLanguage.text("Date"), point.date), y: .value(AppLanguage.text("Return"), benchmark))
                        .foregroundStyle(benchmarkColor)
                        .accessibilityHidden(true)
                }
            }
            if let shown {
                RuleMark(x: .value(AppLanguage.text("Date"), shown.date))
                    .foregroundStyle(Color.secondary.opacity(0.5))
                    .lineStyle(StrokeStyle(lineWidth: 1))
                    .accessibilityHidden(true)
            }
        }
        .chartXSelection(value: $selected)
        .chartTooltip(at: shown?.date) {
            if let shown {
                ChartTooltip(title: AppFormatters.portfolioDate(shown.date)) {
                    TooltipRow(label: AppLanguage.text("Time-weighted return"), color: .primary) {
                        Text(percentText(shown.portfolio))
                            .monospacedDigit()
                    }
                    if let name {
                        TooltipRow(label: name, color: benchmarkColor) {
                            Text(percentText(shown.benchmark))
                                .monospacedDigit()
                        }
                    }
                }
            }
        }
        .chartXScale(range: .plotDimension(padding: edge))
        .chartXAxis {
            portfolioDateAxis(points.map(\.date), daily: true)
        }
        .chartYAxis {
            AxisMarks(values: .automatic(desiredCount: 3)) { value in
                AxisGridLine()
                if let percent = value.as(Double.self) {
                    AxisValueLabel {
                        Text(AppFormatters.percentChange(percent / 100))
                    }
                }
            }
        }
        .dynamicTypeSize(...DynamicTypeSize.xxLarge)
        .frame(height: chartHeight)
    }

    private func returnLegend(_ data: PortfolioPerformance?) -> some View {
        // The comparison is set where it shows.
        AdaptiveRow(alignment: .firstTextBaseline) {
            ChartLegend {
                ChartLegendItem(title: AppLanguage.text("Time-weighted return"), color: .primary, mark: .line)
                if let data, let name = benchmarkName(data) {
                    ChartLegendItem(title: name, color: benchmarkColor, mark: .line)
                }
            }
        } trailing: {
            compareMenu(data?.benchmark?.instrument)
                .font(.footnote)
                .buttonStyle(.bordered)
                .controlSize(.small)
        }
    }

    // The presets and None save at once; only another ISIN opens a sheet.
    private func compareMenu(_ current: PortfolioInstrument?) -> some View {
        Menu(AppLanguage.text("Compare With…")) {
            Picker("Compare With", selection: Binding(get: { current?.isin }, set: compareWith)) {
                ForEach(BenchmarkPreset.all) { preset in
                    Text(preset.label).tag(Optional(preset.isin))
                }
                // A comparison chosen by its ISIN shows as chosen.
                if let current, !BenchmarkPreset.all.contains(where: { $0.isin == current.isin }) {
                    Text(current.displayName).tag(Optional(current.isin))
                }
                Text("None").tag(String?.none)
            }
            .pickerStyle(.inline)
            Button("Other ISIN…", action: compareOther)
        }
    }
}

// MARK: - Allocation

private enum AllocationBy: Hashable {
    case holding
    case kind
    case depot

    var label: String {
        switch self {
        case .holding: AppLanguage.text("Holding")
        case .kind: AppLanguage.text("Kind")
        case .depot: AppLanguage.text("Depot")
        }
    }
}

/// The value by holding, kind or depot as a donut, the seven largest and Other, each named
/// with its share and amount. A holding opens from its row.
struct OverviewAllocationSection: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    @Environment(\.portfolioNavigator) private var navigator
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var chosen = AllocationBy.holding
    // The total in the middle grows with the text, so the ring does too, both up to what
    // fits the card.
    @ScaledMetric(relativeTo: .footnote) private var scaledDiameter = 150.0
    private var diameter: CGFloat { min(scaledDiameter, 240) }

    let holdings: PortfolioHoldings
    let depots: [PortfolioAccount]
    let scope: Int?

    private struct Slice: Identifiable {
        let id: String
        let label: String
        let cents: Int
        /// The palette slot; nil is gray.
        let slot: Int?
        /// The holding a row opens.
        let instrumentID: Int?
    }

    // One chosen depot would draw a single full ring by depot.
    private var options: [AllocationBy] {
        scope == nil ? [.holding, .kind, .depot] : [.holding, .kind]
    }

    private var by: AllocationBy {
        options.contains(chosen) ? chosen : .holding
    }

    var body: some View {
        let total = holdings.valueCents
        Section("Allocation") {
            Picker("Allocation By", selection: Binding(get: { by }, set: { chosen = $0 })) {
                ForEach(options, id: \.self) { option in
                    Text(option.label).tag(option)
                }
            }
            .pickerStyle(.segmented)
            .alignmentGuide(.listRowSeparatorLeading) { _ in 0 }

            if total <= 0 {
                ChartMessage(text: AppLanguage.text("No priced holdings"), minHeight: diameter)
            } else {
                let shown = shown
                Chart(shown) { slice in
                    SectorMark(angle: .value(AppLanguage.text("Value"), slice.cents), innerRadius: .ratio(0.66), angularInset: 1)
                        .foregroundStyle(ExpensesTheme.category(slice.slot, for: scheme))
                        .accessibilityLabel(slice.label)
                        .accessibilityValue("\(share(slice.cents, of: total)), \(accessibilityAmount(slice))")
                }
                .chartLegend(.hidden)
                .frame(width: diameter, height: diameter)
                .overlay {
                    // A total wider than the hole is left to the Value above.
                    ViewThatFits(in: .horizontal) {
                        AmountText(total, decimals: false)
                            .accessibilityLabel("Value \(model.amountString(total))")
                        Color.clear
                    }
                    .font(.footnote.weight(.semibold))
                    .dynamicTypeSize(...DynamicTypeSize.xxxLarge)
                    .frame(width: diameter * 0.6)
                }
                .frame(maxWidth: .infinity)
                .padding(.vertical, Spacing.s)
                .alignmentGuide(.listRowSeparatorLeading) { _ in 0 }

                // One block, as the Dashboard's legend; each holding still opens from its entry.
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(shown) { slice in
                        if let id = slice.instrumentID {
                            Button {
                                navigator.open(.holding(instrumentID: id, depotID: scope))
                            } label: {
                                row(slice, total: total)
                            }
                            .buttonStyle(.plain)
                        } else {
                            row(slice, total: total)
                        }
                    }
                }
                .font(.subheadline)
            }
        }
        .expensesRowBackground()
    }

    private func row(_ slice: Slice, total: Int) -> some View {
        TrailingRow {
            Circle()
                .fill(ExpensesTheme.category(slice.slot, for: scheme))
                .frame(width: 8, height: 8)
                .centeredOnFirstLine(.subheadline)
        } content: {
            // A long name takes a second line before it truncates.
            Text(slice.label)
                .lineLimit(typeSize.isAccessibilitySize ? 3 : 2)
        } trailing: {
            let shareText = Text(share(slice.cents, of: total))
                .monospacedDigit()
                .foregroundStyle(.secondary)
            if typeSize.isAccessibilitySize {
                // The share keeps its line; the amount goes below it when both don't fit.
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: Spacing.m) {
                        shareText
                        AmountText(slice.cents)
                    }
                    VStack(alignment: .leading, spacing: Spacing.xxs) {
                        shareText
                        AmountText(slice.cents)
                    }
                }
            } else {
                HStack(spacing: Spacing.m) {
                    shareText
                    // Every amount takes the width of the total, so shares and amounts line up
                    // in columns.
                    ZStack(alignment: .trailing) {
                        AmountText(total).hidden()
                        AmountText(slice.cents)
                    }
                }
            }
        }
        // The gap between entries opens the one it belongs to.
        .padding(.vertical, Spacing.s)
        .contentShape(.rect)
        .accessibilityElement(children: .combine)
        .accessibilityValue(slice.id == otherID ? accessibilityAmount(slice) : "")
    }

    private func share(_ cents: Int, of total: Int) -> String {
        AppFormatters.share(total > 0 ? Double(cents) / Double(total) : 0)
    }

    private let otherID = "\u{0}other"

    // Kinds take fixed palette slots, so the allocation by kind keeps its colors; unknown is gray.
    private func kindSlot(_ kind: InstrumentKind?) -> Int? {
        switch kind {
        case .etf: 1
        case .stock: 3
        case .fund: 6
        case .etc: 5
        case .other, nil: nil
        }
    }

    // Holdings and depots take slots by size, as on the web, so named slices never share a color.
    private var slices: [Slice] {
        switch by {
        case .holding:
            (holdings.holdings.map { holding in
                Slice(id: "h\(holding.instrument.id)", label: holding.instrument.displayName, cents: holding.valueCents, slot: nil, instrumentID: holding.instrument.id)
            } + [cfdSlice].compactMap { $0 })
            .sorted { $0.cents > $1.cents }
            .enumerated()
            .map { index, slice in
                Slice(id: slice.id, label: slice.label, cents: slice.cents, slot: index + 1, instrumentID: slice.instrumentID)
            }
        case .kind:
            (holdings.kinds.map { entry in
                Slice(id: "k\(entry.kind?.rawValue ?? "unknown")", label: entry.kind?.label ?? AppLanguage.text("Unknown"), cents: entry.valueCents, slot: kindSlot(entry.kind), instrumentID: nil)
            } + [cfdSlice].compactMap { $0 })
            .sorted { $0.cents > $1.cents }
        case .depot:
            holdings.accounts.sorted { $0.valueCents > $1.valueCents }.enumerated().map { index, entry in
                Slice(id: "d\(entry.accountID)", label: depots.depotName(entry.accountID), cents: entry.valueCents, slot: index % 8 + 1, instrumentID: nil)
            }
        }
    }

    // A paper depot's CFDs, after their fees, as one slice in the kind's slot; a loss beyond
    // their margins draws none.
    private var cfdSlice: Slice? {
        let cents = holdings.cfds.reduce(0) { $0 + ($1.valueCents ?? 0) } - holdings.cfdFeesCents
        return cents > 0 ? Slice(id: "cfds", label: AppLanguage.text("CFDs"), cents: cents, slot: 4, instrumentID: nil) : nil
    }

    // The seven largest holdings keep their own slice; the rest fold into Other.
    private var shown: [Slice] {
        let slices = slices
        guard by == .holding, slices.count > chartCategoryLimit else {
            return slices
        }
        let other = slices.dropFirst(chartCategoryLimit).reduce(0) { $0 + $1.cents }
        return Array(slices.prefix(chartCategoryLimit)) + [Slice(id: otherID, label: AppLanguage.text("Other"), cents: other, slot: nil, instrumentID: nil)]
    }

    // Other names what it holds, with each amount.
    private func accessibilityAmount(_ slice: Slice) -> String {
        guard slice.id == otherID else {
            return model.amountString(slice.cents)
        }
        let folded = slices.dropFirst(chartCategoryLimit).map { "\($0.label) \(model.amountString($0.cents))" }
        return ([model.amountString(slice.cents)] + folded).joined(separator: ", ")
    }
}

// MARK: - Returns

enum OverviewReturnsBy: Hashable {
    case month
    case year
}

/// Every month's or year's return, as the Returns header opens it.
struct OverviewReturnsRoute: Hashable {
    let periods: [PortfolioPeriodReturn]
    let by: OverviewReturnsBy
}

/// "Dec 2026", or "2026" for a year.
func overviewPeriodTitle(_ period: PortfolioPeriodReturn) -> String {
    guard let month = period.month else {
        return String(period.year)
    }
    return "\(DateFormatter.localizedSymbols.shortMonthSymbols[month - 1]) \(period.year)"
}

/// The time-weighted return per month (the latest twelve) or year as signed columns, the
/// latest in progress.
struct OverviewReturnsSection: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    @State private var by = OverviewReturnsBy.month
    @State private var selected: String?

    let returns: Result<PortfolioReturns, APIErrorInfo>?

    private let chartHeight: CGFloat = 150

    // Oldest first; the last period is the one in progress.
    private var periods: [PortfolioPeriodReturn] {
        guard case .success(let data) = returns else {
            return []
        }
        return by == .month ? data.months : data.years
    }

    var body: some View {
        Section {
            Picker("Returns By", selection: $by) {
                Text("Month").tag(OverviewReturnsBy.month)
                Text("Year").tag(OverviewReturnsBy.year)
            }
            .pickerStyle(.segmented)
            .alignmentGuide(.listRowSeparatorLeading) { _ in 0 }

            switch returns {
            case nil:
                ChartMessage(text: AppLanguage.text("Loading…"), minHeight: chartHeight)
            case .failure:
                ChartMessage(text: AppLanguage.text("Returns are unavailable"), minHeight: chartHeight)
            case .success where periods.isEmpty:
                ChartMessage(text: AppLanguage.text("No returns yet"), minHeight: chartHeight)
            case .success:
                VStack(alignment: .leading, spacing: Spacing.m) {
                    chart(by == .month ? Array(periods.suffix(12)) : periods)
                    ChartLegend {
                        ChartLegendItem(title: AppLanguage.text("Time-weighted return"), color: ExpensesTheme.income(for: scheme), mark: .area)
                        ChartLegendItem(title: AppLanguage.text("In progress"), color: .secondary, mark: .outline)
                    }
                }
                .padding(.vertical, Spacing.s)
            }
        } header: {
            if periods.isEmpty {
                Text("Returns")
            } else {
                NavigationLink(value: OverviewReturnsRoute(periods: periods, by: by)) {
                    HStack {
                        Text("Returns")
                        Spacer()
                        Image(systemName: "chevron.forward")
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(.secondary)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityHint(by == .month ? AppLanguage.text("Opens every month's return") : AppLanguage.text("Opens every year's return"))
            }
        }
        .expensesRowBackground()
        .onChange(of: by) {
            selected = nil
        }
    }

    private func key(_ period: PortfolioPeriodReturn) -> String {
        period.month.map { "\(period.year)-\($0)" } ?? String(period.year)
    }

    private var negativeColor: Color {
        Color.primary.opacity(0.55)
    }

    private func chart(_ shown: [PortfolioPeriodReturn]) -> some View {
        let values = shown.compactMap(\.ttwror).map { $0 * 100 }
        // At least 2 percentage points, so ticks in tenths of a percent never repeat.
        var low = min(values.min() ?? 0, 0)
        var high = max(values.max() ?? 0, 0)
        if high - low < 2 {
            let pad = (2 - (high - low)) / 2
            low -= pad
            high += pad
        }
        let last = shown.last.map(key)
        return Chart {
            ForEach(shown, id: \.self) { period in
                let percent = (period.ttwror ?? 0) * 100
                let opacity = selected == nil || selected == key(period) ? 1.0 : 0.4
                BarMark(x: .value(AppLanguage.text("Period"), key(period)), y: .value(AppLanguage.text("Return"), percent), width: .ratio(0.62))
                    .foregroundStyle((percent >= 0 ? ExpensesTheme.income(for: scheme) : negativeColor).opacity(opacity))
                    .accessibilityLabel(title(period, inProgress: key(period) == last))
                    .accessibilityValue("\(period.ttwror.map(AppFormatters.percentChange) ?? "No return"), gain \(model.signedAmountString(period.gainCents))")
            }
            RuleMark(y: .value(AppLanguage.text("Return"), 0))
                .foregroundStyle(Color.secondary.opacity(0.5))
                .lineStyle(StrokeStyle(lineWidth: 1))
                .accessibilityHidden(true)
        }
        // The period in progress keeps its column inside one dashed outline, as on the web.
        .chartOverlay { proxy in
            GeometryReader { geometry in
                if let period = shown.last, let plot = proxy.plotFrame, let band = proxy.positionRange(forX: key(period)),
                   let top = proxy.position(forY: max((period.ttwror ?? 0) * 100, 0)), let bottom = proxy.position(forY: min((period.ttwror ?? 0) * 100, 0)) {
                    let frame = geometry[plot]
                    RoundedRectangle(cornerRadius: 5)
                        .stroke(.secondary, style: StrokeStyle(lineWidth: 1, dash: [3, 2]))
                        .frame(width: (band.upperBound - band.lowerBound) * 0.62 + 2 * Spacing.xs, height: bottom - top + 2 * Spacing.xs)
                        .position(x: frame.minX + (band.lowerBound + band.upperBound) / 2, y: frame.minY + (top + bottom) / 2)
                }
            }
            .allowsHitTesting(false)
            .accessibilityHidden(true)
        }
        .chartXSelection(value: $selected)
        .chartTooltip(at: selected) {
            if let selected, let period = shown.first(where: { key($0) == selected }) {
                ChartTooltip(title: title(period, inProgress: selected == last)) {
                    TooltipRow(label: AppLanguage.text("Gain"), color: nil) {
                        GainText(period.gainCents)
                    }
                    TooltipRow(label: AppLanguage.text("Return"), color: nil) {
                        if let ttwror = period.ttwror {
                            PercentChangeText(ttwror)
                        } else {
                            Text("–")
                        }
                    }
                }
            }
        }
        .chartYScale(domain: low...high)
        .chartXAxis {
            // A category axis marks every column, so the ones between labels stay blank.
            AxisMarks(values: shown.map(key)) { value in
                AxisValueLabel {
                    if let key = value.as(String.self), let period = labeled(shown).first(where: { self.key($0) == key }) {
                        Text(axisLabel(period, crossesYear: shown.first?.year != shown.last?.year))
                    }
                }
            }
        }
        .chartYAxis {
            AxisMarks(values: .automatic(desiredCount: 3)) { value in
                AxisGridLine()
                if let percent = value.as(Double.self) {
                    AxisValueLabel {
                        Text(AppFormatters.percentChange(percent / 100))
                    }
                }
            }
        }
        .dynamicTypeSize(...DynamicTypeSize.xxLarge)
        .frame(height: chartHeight)
    }

    // More than six months label the quarters' starts, so January is always one.
    private func labeled(_ shown: [PortfolioPeriodReturn]) -> [PortfolioPeriodReturn] {
        guard shown.count > 6 else {
            return shown
        }
        return shown.filter { ($0.month.map { $0 - 1 } ?? 0) % 3 == 0 }
    }

    // January names its year when the months cross one.
    private func axisLabel(_ period: PortfolioPeriodReturn, crossesYear: Bool) -> String {
        guard let month = period.month else {
            return String(period.year)
        }
        return crossesYear && month == 1 ? String(period.year) : DateFormatter.localizedSymbols.shortMonthSymbols[month - 1]
    }

    // The period in progress counts so far.
    private func title(_ period: PortfolioPeriodReturn, inProgress: Bool) -> String {
        inProgress ? AppLanguage.text("\(overviewPeriodTitle(period)) so far") : overviewPeriodTitle(period)
    }
}
