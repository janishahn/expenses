// Owner: A
import SwiftUI

/// The entries a missing booking would explain, with the way to them on Activity. The figures
/// already follow the bank, so it stays quiet; Dismiss hides it until a new gap appears.
struct OverviewMissingSection: View {
    let count: Int
    let dismiss: () -> Void
    let review: () -> Void

    var body: some View {
        Section {
            ViewThatFits(in: .horizontal) {
                HStack(spacing: Spacing.s) {
                    label
                        .fixedSize()
                        .frame(maxWidth: .infinity, alignment: .leading)
                    actions
                }
                // At large text sizes the actions take their own row, and the count still
                // takes one line.
                VStack(alignment: .leading, spacing: Spacing.s) {
                    label
                        .lineLimit(1)
                        .minimumScaleFactor(0.5)
                    actions
                }
            }
            .font(.subheadline)
        }
        .expensesRowBackground()
    }

    private var label: some View {
        HStack(alignment: .firstTextBaseline, spacing: Spacing.m) {
            Image(systemName: "exclamationmark.triangle")
                .glyphColumn()
                .accessibilityHidden(true)
            Text(count == 1 ? "1 missing booking" : "\(count.formatted()) missing bookings")
        }
    }

    private var actions: some View {
        HStack(spacing: Spacing.s) {
            Button("Dismiss", action: dismiss)
            Button("Review", action: review)
                .fontWeight(.semibold)
        }
        .buttonStyle(.bordered)
        .controlSize(.small)
        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
    }
}

/// The value now, today's change, the unrealized gain on the cost, and the range's gain with
/// its time-weighted return. 1D leaves the gain out: a day of daily closes would contradict
/// today's change.
struct OverviewSummarySection: View {
    let holdings: PortfolioHoldings
    let range: PortfolioRangeSelection
    let performance: Result<PortfolioPerformance, APIErrorInfo>?
    let showUnpriced: () -> Void

    var body: some View {
        Section {
            VStack(alignment: .leading, spacing: 0) {
                Text("Value")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                Group {
                    // A value of only unpriced holdings is unknown, not zero.
                    if holdings.holdings.isEmpty && !holdings.unpriced.isEmpty {
                        Text("–")
                    } else {
                        FittingAmount {
                            AmountText(holdings.valueCents)
                        }
                    }
                }
                .font(.title.weight(.semibold))
                if !holdings.unpriced.isEmpty {
                    Button(action: showUnpriced) {
                        Text(unpricedText(holdings.unpriced.count))
                            .underline()
                            .multilineTextAlignment(.leading)
                    }
                    .buttonStyle(.borderless)
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .accessibilityHint("Shows the unpriced holdings")
                }

                Divider()
                    .padding(.vertical, Spacing.m)

                // Amounts too wide for two columns go one under another.
                ViewThatFits(in: .horizontal) {
                    MetricGrid {
                        GridRow {
                            today
                            unrealized
                        }
                        if range.range != .oneDay {
                            // Across both columns, so a custom range's dates keep the two above side by side.
                            GridRow {
                                gain
                                    .gridCellColumns(2)
                            }
                        }
                    }
                    VStack(alignment: .leading, spacing: Spacing.l) {
                        today
                        unrealized
                        if range.range != .oneDay {
                            gain
                        }
                    }
                }
            }
            .padding(.vertical, Spacing.s)
        }
        .expensesRowBackground()
    }

    private var today: some View {
        // The percent's base is what the counted holdings were worth at the previous close:
        // those priced on the change's day with a change to show.
        let before = holdings.holdings
            .filter { $0.price.on == holdings.dayChangeOn && $0.dayChangeCents != nil }
            .reduce(0) { $0 + $1.valueCents - ($1.dayChangeCents ?? 0) }
        return Metric("Today") {
            // No earlier price to compare with.
            if holdings.dayChangeOn == nil {
                Text("–")
            } else {
                FittingAmount {
                    GainText(holdings.dayChangeCents)
                }
            }
        } detail: {
            if let day = holdings.dayChangeOn {
                Text(before > 0
                    ? "\(AppFormatters.percentChange(Double(holdings.dayChangeCents) / Double(before))) \(changeDay([day]))"
                    : changeDay([day]))
            }
        }
    }

    private var unrealized: some View {
        Metric("Unrealized gain") {
            if holdings.holdings.isEmpty {
                Text("–")
            } else {
                FittingAmount {
                    GainText(holdings.unrealizedGainCents)
                }
            }
        } detail: {
            if holdings.costCents > 0 {
                let percent = Text("\(AppFormatters.percentChange(Double(holdings.unrealizedGainCents) / Double(holdings.costCents))) on")
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: Spacing.xs) {
                        percent
                        AmountText(holdings.costCents)
                    }
                    VStack(alignment: .leading, spacing: 0) {
                        percent
                        FittingAmount {
                            AmountText(holdings.costCents)
                        }
                    }
                }
            }
        }
    }

    private var gain: some View {
        Metric("Gain") {
            if case .success(let data) = performance {
                FittingAmount {
                    GainText(data.gainCents)
                }
            } else {
                Text("–")
            }
        } detail: {
            switch performance {
            case nil:
                Text("Loading…")
            case .failure:
                Text("Unavailable")
            case .success(let data):
                // No return while no money was invested in the range.
                let window = overviewWindowText(range, data)
                Text(data.ttwror.map { "\(AppFormatters.percentChange($0)) \(window)" } ?? window)
            }
        }
    }
}

/// The range's window as Gain and Period name it: "since 8 Dec 2025", or a custom window's
/// days, "from 1 Mar 2026 to 3 Apr 2026".
func overviewWindowText(_ range: PortfolioRangeSelection, _ performance: PortfolioPerformance) -> String {
    range.sinceDay(first: performance.start).map { "since \(AppFormatters.portfolioDate($0))" }
        ?? AppFormatters.fromTo(performance.start, performance.end)
}

// MARK: - Holdings

/// What the holdings sort by. Unrealized sorts by its percent, the figure a row shows.
private enum HoldingSort: CaseIterable, Hashable {
    case value
    case day
    case unrealized
    case name

    var label: String {
        switch self {
        case .value: "Value"
        case .day: "Day"
        case .unrealized: "Unrealized"
        case .name: "Name"
        }
    }

    /// The order's names, descending first.
    var orders: (descending: String, ascending: String) {
        self == .name ? ("Z to A", "A to Z") : ("Highest First", "Lowest First")
    }
}

/// Open positions with a sort, or the securities sold off in every depot. A row opens the
/// holding in the current scope.
struct OverviewHoldingsSection: View {
    @Environment(\.portfolioNavigator) private var navigator

    let holdings: PortfolioHoldings
    let scope: Int?
    @Binding var view: OverviewHoldingsView
    let closed: Result<[OverviewClosedPosition], APIErrorInfo>?
    @State private var sort = HoldingSort.value
    @State private var ascending = false

    var body: some View {
        Section {
            AdaptiveRow {
                Picker("Positions", selection: $view) {
                    Text("Open").tag(OverviewHoldingsView.open)
                    Text("Closed").tag(OverviewHoldingsView.closed)
                }
                .pickerStyle(.segmented)
                .fixedSize()
            } trailing: {
                // After the control, so leaving Open never moves it.
                if view == .open {
                    sortMenu
                }
            }
            .alignmentGuide(.listRowSeparatorLeading) { _ in 0 }

            switch view {
            case .open:
                openRows
            case .closed:
                closedRows
            }
        } header: {
            HStack(spacing: Spacing.s) {
                Text("Holdings")
                if let count {
                    Text(count.formatted())
                        .monospacedDigit()
                }
            }
        }
        .expensesRowBackground()
    }

    // The rows under this header; unpriced ones count under their own.
    private var count: Int? {
        let count = switch view {
        case .open:
            holdings.holdings.count
        case .closed:
            (try? closed?.get().count) ?? 0
        }
        return count > 0 ? count : nil
    }

    private var sortMenu: some View {
        Menu {
            Picker("Sort By", selection: Binding(get: { sort }, set: { next in
                sort = next
                ascending = next == .name
            })) {
                ForEach(HoldingSort.allCases, id: \.self) { key in
                    Text(key.label).tag(key)
                }
            }
            Picker("Order", selection: $ascending) {
                Text(sort.orders.descending).tag(false)
                Text(sort.orders.ascending).tag(true)
            }
        } label: {
            Label(sort.label, systemImage: "arrow.up.arrow.down")
                .labelStyle(.titleAndIcon)
                .font(.subheadline)
        }
        .accessibilityLabel("Sort")
        .accessibilityValue("\(sort.label), \(ascending ? sort.orders.ascending : sort.orders.descending)")
    }

    @ViewBuilder
    private var openRows: some View {
        if holdings.holdings.isEmpty && holdings.unpriced.isEmpty {
            Text("No open positions")
                .foregroundStyle(.secondary)
        }
        ForEach(sorted) { holding in
            Button {
                navigator.open(.holding(instrumentID: holding.instrument.id, depotID: scope))
            } label: {
                HoldingRow(holding: holding, showsDay: sort == .day)
            }
            .tint(.primary)
        }
    }

    @ViewBuilder
    private var closedRows: some View {
        switch closed {
        case nil:
            Text("Loading…")
                .foregroundStyle(.secondary)
        case .failure:
            Text("Closed positions are unavailable")
                .foregroundStyle(.secondary)
        case .success(let positions) where positions.isEmpty:
            Text("No closed positions")
                .foregroundStyle(.secondary)
        case .success(let positions):
            ForEach(positions) { position in
                Button {
                    navigator.open(.holding(instrumentID: position.instrument.id, depotID: scope))
                } label: {
                    SecurityRow(instrument: position.instrument) {
                        if let gain = position.gainCents {
                            GainText(gain)
                        } else {
                            Text("–")
                        }
                    } below: {
                        Text("Sold on \(AppFormatters.portfolioShortDate(position.lastSold))")
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                    }
                    .contentShape(.rect)
                }
                .tint(.primary)
            }
        }
    }

    // A change that shows as "–" stays last in either direction.
    private var sorted: [PortfolioHolding] {
        func key(_ holding: PortfolioHolding) -> Double? {
            switch sort {
            case .value: Double(holding.valueCents)
            case .day: holding.dayChangeFraction
            case .unrealized: holding.unrealizedReturn
            case .name: nil
            }
        }
        return holdings.holdings.sorted { left, right in
            if sort == .name {
                let order = left.instrument.displayName.localizedStandardCompare(right.instrument.displayName)
                return ascending ? order == .orderedAscending : order == .orderedDescending
            }
            switch (key(left), key(right)) {
            case let (left?, right?):
                return ascending ? left < right : left > right
            case (_?, nil):
                return true
            default:
                return false
            }
        }
    }
}

/// An open position: name, value, and one change under the name, the day's while sorted by
/// Day and the unrealized gain's percent otherwise, each saying which.
private struct HoldingRow: View {
    @Environment(AppModel.self) private var model

    let holding: PortfolioHolding
    let showsDay: Bool

    var body: some View {
        let change = showsDay ? holding.dayChangeFraction : holding.unrealizedReturn
        SecurityRow(instrument: holding.instrument) {
            AmountText(holding.valueCents)
        } below: {
            Group {
                if let change {
                    // The word goes under the change when they don't fit side by side.
                    ViewThatFits(in: .horizontal) {
                        HStack(spacing: Spacing.xs) {
                            changeLine(change)
                        }
                        VStack(alignment: .leading, spacing: 0) {
                            changeLine(change)
                        }
                    }
                } else {
                    Text("–")
                        .foregroundStyle(.secondary)
                }
            }
            .font(.subheadline)
        }
        .contentShape(.rect)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(holding.instrument.displayName)
        .accessibilityValue(accessibilityValue(change))
    }

    @ViewBuilder
    private func changeLine(_ change: Double) -> some View {
        PercentChangeText(change)
        Text(showsDay ? changeDay([holding.price.on]) : "unrealized")
            .foregroundStyle(.secondary)
    }

    private func accessibilityValue(_ change: Double?) -> String {
        let changeText = change.map(AppFormatters.percentChange) ?? "no change"
        return "\(model.amountString(holding.valueCents)), \(changeText) \(showsDay ? changeDay([holding.price.on]) : "unrealized")"
    }
}

/// Securities without any price, after the priced ones, saying what holds their price up.
struct OverviewUnpricedSection: View {
    @Environment(\.portfolioNavigator) private var navigator

    /// The first row, which the Value's unpriced note scrolls to.
    static let anchor = "overview-unpriced"

    let unpriced: [PortfolioUnpriced]
    let scope: Int?

    var body: some View {
        Section {
            ForEach(unpriced) { entry in
                Button {
                    navigator.open(.holding(instrumentID: entry.instrument.id, depotID: scope))
                } label: {
                    SecurityRow(instrument: entry.instrument) {
                        Text(symbolState(entry.instrument.symbolStatus))
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                    }
                    .contentShape(.rect)
                }
                .tint(.primary)
                .id(entry.id == unpriced.first?.id ? Self.anchor : "\(Self.anchor)-\(entry.id)")
            }
        } header: {
            HStack(spacing: Spacing.s) {
                Text("Unpriced")
                Text(unpriced.count.formatted())
                    .monospacedDigit()
            }
        }
        .expensesRowBackground()
    }

    // Why it has no price: its symbol is still being looked up, none was found, or one was
    // found without prices yet.
    private func symbolState(_ status: SymbolStatus) -> String {
        switch status {
        case .pending: "Looking up"
        case .unresolved: "No symbol"
        case .resolved: "–"
        }
    }
}

// MARK: - Tags

/// Every real depot's value by tag against its target, and where an amount to invest would go:
/// to the largest shortfalls first.
struct OverviewTagsSection: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme

    let allocation: Result<PortfolioTagAllocation, APIErrorInfo>
    let investing: Bool
    @Binding var investInput: String
    var investFocus: FocusState<Bool>.Binding
    let canEditTargets: Bool
    let editTargets: () -> Void

    var body: some View {
        Section {
            HStack(spacing: Spacing.s) {
                Text("Invest")
                if model.amountsHidden {
                    // The draft stays, masked like any amount, until amounts show again.
                    Spacer(minLength: 0)
                    AmountText(AppFormatters.parseScaled(investInput, places: 2) ?? 0)
                } else {
                    TextField("0", text: $investInput)
                        .keyboardType(.decimalPad)
                        .focused(investFocus)
                        .multilineTextAlignment(.trailing)
                        .monospacedDigit()
                        .foregroundStyle(invalid ? ExpensesTheme.expense(for: scheme) : Color.primary)
                        .accessibilityLabel("Amount to invest")
                    Text("€")
                        .foregroundStyle(.secondary)
                        .accessibilityHidden(true)
                }
            }

            switch allocation {
            case .failure:
                Text("Tags are unavailable")
                    .foregroundStyle(.secondary)
            case .success(let data):
                ViewThatFits(in: .horizontal) {
                    table(data)
                    stacked(data)
                }
                .padding(.vertical, Spacing.xs)
            }
        } header: {
            HStack {
                Text("Tags")
                Spacer()
                Button("Targets…", action: editTargets)
                    .font(.subheadline)
                    .disabled(!canEditTargets)
            }
        }
        .expensesRowBackground()
    }

    private var invalid: Bool {
        !investInput.trimmingCharacters(in: .whitespaces).isEmpty && AppFormatters.parseScaled(investInput, places: 2) == nil
    }

    private struct Line: Identifiable {
        let id: String
        let name: String
        let muted: Bool
        let valueCents: Int?
        let share: String
        let target: String
        let deviation: String
        let nextCents: Int?
    }

    private func lines(_ data: PortfolioTagAllocation) -> [Line] {
        var lines = data.rows.map { row -> Line in
            // The share of all depots' value, and the share less the target in points.
            let share = data.valueCents > 0 ? Double(row.valueCents) / Double(data.valueCents) : nil
            return Line(
                id: row.tag ?? "\u{0}untagged",
                name: row.tag ?? "No tag",
                muted: row.tag == nil,
                valueCents: row.valueCents,
                share: share.map(AppFormatters.share) ?? "–",
                target: row.targetBP.map { AppFormatters.percent(Double($0) / 10_000) } ?? "–",
                deviation: row.targetBP.flatMap { target in share.map { AppFormatters.points($0 * 100 - Double(target) / 100) } } ?? "–",
                nextCents: row.suggestedCents
            )
        }
        if investing && data.unassignedCents > 0 {
            lines.append(Line(id: "\u{0}unassigned", name: "Without a target", muted: true, valueCents: nil, share: "", target: "", deviation: "", nextCents: data.unassignedCents))
        }
        return lines
    }

    private func table(_ data: PortfolioTagAllocation) -> some View {
        Grid(alignment: .trailing, horizontalSpacing: Spacing.l, verticalSpacing: Spacing.m) {
            GridRow {
                Text("Tag")
                    .gridColumnAlignment(.leading)
                Text("Share")
                Text("Deviation")
                if investing {
                    Text("Next")
                }
            }
            .font(.footnote)
            .foregroundStyle(.secondary)
            .accessibilityHidden(true)

            ForEach(lines(data)) { line in
                GridRow {
                    Text(line.name)
                        .fontWeight(line.muted ? .regular : .medium)
                        .foregroundStyle(line.muted ? .secondary : .primary)
                        .lineLimit(1)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    Text(line.share)
                        .foregroundStyle(.secondary)
                    Text(line.deviation)
                    if investing {
                        next(line)
                    }
                }
                .monospacedDigit()
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(line.name)
                .accessibilityValue(accessibilityValue(line))
            }
        }
        .font(.subheadline)
    }

    // At large text sizes each tag lists its figures under its name.
    private func stacked(_ data: PortfolioTagAllocation) -> some View {
        VStack(alignment: .leading, spacing: Spacing.m) {
            ForEach(lines(data)) { line in
                VStack(alignment: .leading, spacing: Spacing.xxs) {
                    Text(line.name)
                        .fontWeight(line.muted ? .regular : .medium)
                        .foregroundStyle(line.muted ? .secondary : .primary)
                    if line.valueCents != nil {
                        Text("Share \(line.share)")
                        Text("Deviation \(line.deviation)")
                    }
                    if investing {
                        HStack(spacing: Spacing.xs) {
                            Text("Next")
                            next(line)
                        }
                    }
                }
                .font(.subheadline)
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(line.name)
                .accessibilityValue(accessibilityValue(line))
            }
        }
    }

    @ViewBuilder
    private func next(_ line: Line) -> some View {
        if let next = line.nextCents, next > 0 {
            AmountText(next)
        } else {
            Text("–")
        }
    }

    private func accessibilityValue(_ line: Line) -> String {
        var parts: [String] = []
        if let value = line.valueCents {
            parts += [model.amountString(value), "share \(line.share)", "target \(line.target)", "deviation \(line.deviation)"]
        }
        if investing {
            parts.append("next \(line.nextCents.flatMap { $0 > 0 ? model.amountString($0) : nil } ?? "none")")
        }
        return parts.joined(separator: ", ")
    }
}

// MARK: - Period

/// The figures only the range has: what the depots held at its start, the money paid in or out
/// during it, the money-weighted return, and the deepest fall.
struct OverviewPeriodSection: View {
    let performance: Result<PortfolioPerformance, APIErrorInfo>?
    let range: PortfolioRangeSelection

    var body: some View {
        Section {
            switch performance {
            case nil:
                Text("Loading…")
                    .foregroundStyle(.secondary)
            case .failure:
                Text("Figures are unavailable")
                    .foregroundStyle(.secondary)
            case .success(let data):
                row("Opening value") {
                    AmountText(data.startValueCents)
                }
                row("Net invested") {
                    AmountText(data.flowCents, signed: true)
                }
                row("Money-weighted return") {
                    if let irr = data.irr {
                        // "a year" goes below the figure when both don't fit on one line.
                        ViewThatFits(in: .horizontal) {
                            HStack(spacing: Spacing.xs) {
                                irrText(irr, annualized: data.irrAnnualized)
                            }
                            VStack(alignment: .leading, spacing: Spacing.xxs) {
                                irrText(irr, annualized: data.irrAnnualized)
                            }
                        }
                    } else {
                        Text("–")
                    }
                }
                if let drawdown = data.maxDrawdown, let from = data.maxDrawdownFrom, let to = data.maxDrawdownTo {
                    VStack(alignment: .leading, spacing: Spacing.xxs) {
                        row("Max drawdown") {
                            Text(AppFormatters.percentChange(drawdown))
                        }
                        Text(AppFormatters.fromTo(from, to))
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                    }
                    .accessibilityElement(children: .combine)
                } else {
                    row("Max drawdown") {
                        Text("–")
                    }
                }
                // A past window may have left out other holdings than today's.
                if range.window().end != nil && !data.unpriced.isEmpty {
                    Text(unpricedText(data.unpriced.count))
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }
            }
        } header: {
            AdaptiveRow(alignment: .firstTextBaseline) {
                Text("Period")
            } trailing: {
                if case .success(let data) = performance {
                    Text(range.sinceDay(first: data.start).map { "since \(AppFormatters.portfolioDate($0))" }
                        ?? AppFormatters.dateRange(data.start, data.end))
                }
            }
        }
        .expensesRowBackground()
    }

    private func row(_ label: String, @ViewBuilder value: () -> some View) -> some View {
        AdaptiveRow(alignment: .firstTextBaseline) {
            Text(label)
        } trailing: {
            value()
                .monospacedDigit()
        }
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private func irrText(_ irr: Double, annualized: Bool) -> some View {
        PercentChangeText(irr)
        if annualized {
            Text("a year")
                .foregroundStyle(.secondary)
        }
    }
}
