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
            Text(count == 1 ? AppLanguage.text("1 missing booking") : AppLanguage.text("\(count.formatted(.number.locale(AppLanguage.locale))) missing bookings"))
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
        return Metric(AppLanguage.text("Today")) {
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
        Metric(AppLanguage.text("Unrealized gain")) {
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
        Metric(AppLanguage.text("Gain")) {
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

/// What the holdings sort by. Unrealized sorts by its percent, the figure a row shows; Range
/// by the gain over the chosen range, named by it ("1Y").
private enum HoldingSort: CaseIterable, Hashable {
    case value
    case day
    case range
    case unrealized
    case name

    func label(_ range: PortfolioRange) -> String {
        switch self {
        case .value: AppLanguage.text("Value")
        case .day: AppLanguage.text("Day")
        case .range: range.label
        case .unrealized: AppLanguage.text("Unrealized")
        case .name: AppLanguage.text("Name")
        }
    }

    /// The order's names, descending first.
    var orders: (descending: String, ascending: String) {
        self == .name ? (AppLanguage.text("Z to A"), AppLanguage.text("A to Z")) : (AppLanguage.text("Highest First"), AppLanguage.text("Lowest First"))
    }
}

/// Open positions with a sort, or the securities sold off in every depot. A row opens the
/// holding in the current scope.
struct OverviewHoldingsSection: View {
    @Environment(\.portfolioNavigator) private var navigator

    let holdings: PortfolioHoldings
    let scope: Int?
    let range: PortfolioRange
    /// Each security's gain over the range, by id; nil while it loads.
    let rangeGains: [Int: Int]?
    @Binding var view: OverviewHoldingsView
    let closed: Result<[OverviewClosedPosition], APIErrorInfo>?
    @State private var chosen = HoldingSort.value
    @State private var ascending = false

    // 1D has no range gain apart from the day's change.
    private var options: [HoldingSort] {
        range == .oneDay ? HoldingSort.allCases.filter { $0 != .range } : HoldingSort.allCases
    }

    private var sort: HoldingSort {
        options.contains(chosen) ? chosen : .value
    }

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
                    Text(count.formatted(.number.locale(AppLanguage.locale)))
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
                chosen = next
                ascending = next == .name
            })) {
                ForEach(options, id: \.self) { key in
                    Text(key.label(range)).tag(key)
                }
            }
            Picker("Order", selection: $ascending) {
                Text(sort.orders.descending).tag(false)
                Text(sort.orders.ascending).tag(true)
            }
        } label: {
            Label(sort.label(range), systemImage: "arrow.up.arrow.down")
                .labelStyle(.titleAndIcon)
                .font(.subheadline)
        }
        .accessibilityLabel("Sort")
        .accessibilityValue("\(sort.label(range)), \(ascending ? sort.orders.ascending : sort.orders.descending)")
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
                HoldingRow(holding: holding, shows: rowChange, range: range, rangeGain: rangeGains?[holding.instrument.id])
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
            case .range: rangeGains?[holding.instrument.id].map(Double.init)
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

    private var rowChange: HoldingRow.Change {
        switch sort {
        case .day: .day
        case .range: .range
        case .value, .unrealized, .name: .unrealized
        }
    }
}

/// An open position: name, value, and one change under the name, each saying which: the day's
/// while sorted by Day, the gain over the range while sorted by it ("+120,40 € in 1Y"), and the
/// unrealized gain's percent otherwise.
private struct HoldingRow: View {
    @Environment(AppModel.self) private var model

    enum Change {
        case day
        case range
        case unrealized
    }

    let holding: PortfolioHolding
    let shows: Change
    let range: PortfolioRange
    let rangeGain: Int?

    var body: some View {
        SecurityRow(instrument: holding.instrument) {
            AmountText(holding.valueCents)
        } below: {
            Group {
                if hasChange {
                    // The word goes under the change when they don't fit side by side.
                    ViewThatFits(in: .horizontal) {
                        HStack(spacing: Spacing.xs) {
                            changeLine
                        }
                        VStack(alignment: .leading, spacing: 0) {
                            changeLine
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
        .accessibilityValue(accessibilityValue)
    }

    private var fraction: Double? {
        shows == .day ? holding.dayChangeFraction : holding.unrealizedReturn
    }

    private var hasChange: Bool {
        shows == .range ? rangeGain != nil : fraction != nil
    }

    private var word: String {
        switch shows {
        case .day: changeDay([holding.price.on])
        case .range: "in \(range.label)"
        case .unrealized: "unrealized"
        }
    }

    @ViewBuilder
    private var changeLine: some View {
        if shows == .range, let rangeGain {
            GainText(rangeGain)
        } else if let fraction {
            PercentChangeText(fraction)
        }
        Text(word)
            .foregroundStyle(.secondary)
    }

    private var accessibilityValue: String {
        let changeText = shows == .range
            ? rangeGain.map { model.signedAmountString($0) }
            : fraction.map(AppFormatters.percentChange)
        return "\(model.amountString(holding.valueCents)), \(changeText ?? "no change") \(word)"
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
                Text(unpriced.count.formatted(.number.locale(AppLanguage.locale)))
                    .monospacedDigit()
            }
        }
        .expensesRowBackground()
    }

    // Why it has no price: its symbol is still being looked up, none was found, or one was
    // found without prices yet.
    private func symbolState(_ status: SymbolStatus) -> String {
        switch status {
        case .pending: AppLanguage.text("Looking up")
        case .unresolved: AppLanguage.text("No symbol")
        case .resolved: "–"
        }
    }
}

// MARK: - Tags

/// Every real depot's value by tag against its target, and where an amount to invest would go:
/// to the largest shortfalls first. A tag opens to list its holdings, each opening the holding.
struct OverviewTagsSection: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    @Environment(\.portfolioNavigator) private var navigator
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var expanded: Set<String> = []

    let allocation: Result<PortfolioTagAllocation, APIErrorInfo>
    /// Each priced holding's value by security id, every real depot's.
    let values: [Int: Int]
    let investing: Bool
    @Binding var investInput: String
    var investFocus: FocusState<Bool>.Binding
    let canEditTargets: Bool
    let editTargets: () -> Void

    var body: some View {
        Section {
            if model.amountsHidden {
                // The draft stays, masked like any amount, until amounts show again; under
                // the label when the two don't fit side by side.
                let masked = AmountText(AppFormatters.parseScaled(investInput, places: 2) ?? 0)
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: Spacing.s) {
                        Text("Invest")
                        Spacer(minLength: 0)
                        masked
                    }
                    VStack(alignment: .leading, spacing: Spacing.xs) {
                        Text("Invest")
                        masked
                    }
                }
            } else {
                HStack(spacing: Spacing.s) {
                    Text("Invest")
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
        /// Its holdings; none for the line without a target.
        let members: [PortfolioInstrument]
    }

    private func lines(_ data: PortfolioTagAllocation) -> [Line] {
        var lines = data.rows.map { row -> Line in
            // The share of all depots' value, and the share less the target in points.
            let share = data.valueCents > 0 ? Double(row.valueCents) / Double(data.valueCents) : nil
            return Line(
                id: row.tag ?? "\u{0}untagged",
                name: row.tag ?? AppLanguage.text("No tag"),
                muted: row.tag == nil,
                valueCents: row.valueCents,
                share: share.map(AppFormatters.share) ?? "–",
                target: row.targetBP.map { AppFormatters.percent(Double($0) / 10_000) } ?? "–",
                deviation: row.targetBP.flatMap { target in share.map { AppFormatters.points($0 * 100 - Double(target) / 100) } } ?? "–",
                nextCents: row.suggestedCents,
                members: row.instruments
            )
        }
        if investing && data.unassignedCents > 0 {
            lines.append(Line(id: "\u{0}unassigned", name: AppLanguage.text("Without a target"), muted: true, valueCents: nil, share: "", target: "", deviation: "", nextCents: data.unassignedCents, members: []))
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
                    // The name reads the line's figures; a grid row's own modifiers would
                    // reach each cell instead.
                    toggle(line) {
                        Text(line.name)
                            .lineLimit(1)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .lineAccessibility(line.name, value: accessibilityValue(line), opens: !line.members.isEmpty, expanded: expanded.contains(line.id))
                    Group {
                        Text(line.share)
                            .foregroundStyle(.secondary)
                        Text(line.deviation)
                        if investing {
                            next(line)
                        }
                    }
                    .accessibilityHidden(true)
                }
                .monospacedDigit()
                if expanded.contains(line.id) {
                    ForEach(line.members) { member in
                        GridRow {
                            // No ideal width of its own, so a long name wraps here rather than
                            // sending the whole card to the stacked layout.
                            memberRow(member)
                                .frame(minWidth: 0, idealWidth: 0, maxWidth: .infinity, alignment: .leading)
                                .gridCellColumns(investing ? 4 : 3)
                        }
                    }
                }
            }
        }
        .font(.subheadline)
    }

    // The name with its disclosure chevron at the start; the line without a target keeps the
    // chevron's room.
    @ViewBuilder
    private func toggle(_ line: Line, @ViewBuilder name: () -> some View) -> some View {
        let label = HStack(alignment: .firstTextBaseline, spacing: Spacing.s) {
            Image(systemName: "chevron.forward")
                .font(.footnote.weight(.semibold))
                .foregroundStyle(.secondary)
                .rotationEffect(.degrees(expanded.contains(line.id) ? 90 : 0))
                .opacity(line.members.isEmpty ? 0 : 1)
            name()
                .fontWeight(line.muted ? .regular : .medium)
                .foregroundStyle(line.muted ? .secondary : .primary)
        }
        if line.members.isEmpty {
            label
        } else {
            Button {
                toggle(line)
            } label: {
                label
                    .contentShape(.rect)
            }
            .buttonStyle(.plain)
        }
    }

    private func toggle(_ line: Line) {
        guard !line.members.isEmpty else {
            return
        }
        withAnimation {
            if expanded.contains(line.id) {
                expanded.remove(line.id)
            } else {
                expanded.insert(line.id)
            }
        }
    }

    // A holding of an open tag, under the tag's name; one without a price has no value.
    private func memberRow(_ member: PortfolioInstrument) -> some View {
        Button {
            navigator.open(.holding(instrumentID: member.id, depotID: nil))
        } label: {
            AdaptiveRow(alignment: .firstTextBaseline) {
                // A long name takes another line before it truncates, as in the Allocation legend.
                Text(member.displayName)
                    .lineLimit(typeSize.isAccessibilitySize ? 3 : 2)
            } trailing: {
                if let value = values[member.id] {
                    AmountText(value)
                } else {
                    Text("–")
                }
            }
            .padding(.leading, Spacing.l)
            .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(member.displayName)
        .accessibilityValue(values[member.id].map { model.amountString($0) } ?? AppLanguage.text("No price"))
        .accessibilityAddTraits(.isButton)
        .accessibilityHint("Opens the holding")
    }

    // At large text sizes each tag lists its figures under its name.
    private func stacked(_ data: PortfolioTagAllocation) -> some View {
        VStack(alignment: .leading, spacing: Spacing.m) {
            ForEach(lines(data)) { line in
                VStack(alignment: .leading, spacing: Spacing.xxs) {
                    toggle(line) {
                        Text(line.name)
                    }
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
                .lineAccessibility(line.name, value: accessibilityValue(line), opens: !line.members.isEmpty, expanded: expanded.contains(line.id))
                .accessibilityAction { toggle(line) }
                if expanded.contains(line.id) {
                    ForEach(line.members) { member in
                        memberRow(member)
                            .font(.subheadline)
                    }
                }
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

private extension View {
    /// A tag's line as VoiceOver reads it: its name and figures, and whether it opens its holdings.
    func lineAccessibility(_ name: String, value: String, opens: Bool, expanded: Bool) -> some View {
        accessibilityLabel(name)
            .accessibilityValue(value)
            .accessibilityAddTraits(opens ? .isButton : [])
            .accessibilityHint(opens ? expanded ? AppLanguage.text("Hides its holdings") : AppLanguage.text("Shows its holdings") : "")
    }
}

// MARK: - Period

/// The figures only the range has: what the depots held at its start, the money paid in or out
/// during it, its gain in parts (price, gross dividends, and taxes and fees as paid), the
/// money-weighted return, and the deepest fall beside the comparison's.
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
                row(AppLanguage.text("Opening value")) {
                    AmountText(data.startValueCents)
                }
                row(AppLanguage.text("Net invested")) {
                    AmountText(data.flowCents, signed: true)
                }
                row(AppLanguage.text("Price gain")) {
                    AmountText(data.priceGainCents, signed: true)
                }
                row(AppLanguage.text("Dividends")) {
                    AmountText(data.dividendsCents, signed: true)
                }
                // Paid, so negative; a net refund reads positive.
                row(AppLanguage.text("Taxes")) {
                    AmountText(-data.taxesCents, signed: true)
                }
                row(AppLanguage.text("Fees")) {
                    AmountText(-data.feesCents, signed: true)
                }
                row(AppLanguage.text("Money-weighted return")) {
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
                VStack(alignment: .leading, spacing: Spacing.xxs) {
                    row(AppLanguage.text("Max drawdown")) {
                        Text(data.maxDrawdown.map(AppFormatters.percentChange) ?? "–")
                    }
                    Group {
                        if data.maxDrawdown != nil, let from = data.maxDrawdownFrom, let to = data.maxDrawdownTo {
                            Text(AppFormatters.fromTo(from, to))
                        }
                        if let benchmark = data.benchmark, let drawdown = benchmark.maxDrawdown {
                            Text("\(BenchmarkPreset.name(benchmark.instrument)) \(AppFormatters.percentChange(drawdown))")
                        }
                    }
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                }
                .accessibilityElement(children: .combine)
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

// MARK: - CFDs

enum OverviewCfdsView: Hashable {
    case open
    case closed
}

/// A paper depot's CFDs: each position with its result and value, and the depot's CFD fees,
/// which lower its value. A position opens to change, close, or delete it.
struct OverviewCfdsSection: View {
    let depotID: Int
    let cfds: Result<PortfolioCfds, APIErrorInfo>?
    @State private var view = OverviewCfdsView.open
    @State private var editing: CfdSheetMode?
    @State private var addingFee = false
    @State private var openFee: PortfolioCfdFee?

    private var all: [PortfolioCfd] {
        (try? cfds?.get().cfds) ?? []
    }

    private var shown: [PortfolioCfd] {
        all.filter { ($0.closedOn == nil) == (view == .open) }
    }

    private var fees: [PortfolioCfdFee] {
        (try? cfds?.get().fees) ?? []
    }

    var body: some View {
        Section {
            AdaptiveRow {
                Picker("Positions", selection: $view) {
                    Text("Open").tag(OverviewCfdsView.open)
                    Text("Closed").tag(OverviewCfdsView.closed)
                }
                .pickerStyle(.segmented)
                .fixedSize()
            } trailing: {
                Menu {
                    Button("Add CFD", systemImage: "plus") {
                        editing = .add
                    }
                    // A fee belongs to the CFDs of one underlying.
                    Button("Add Fee", systemImage: "eurosign") {
                        addingFee = true
                    }
                    .disabled(all.isEmpty)
                } label: {
                    Label("Add", systemImage: "plus")
                        .labelStyle(.titleAndIcon)
                        .font(.subheadline)
                }
            }
            .alignmentGuide(.listRowSeparatorLeading) { _ in 0 }

            rows
        } header: {
            HStack(spacing: Spacing.s) {
                Text("CFDs")
                if case .success = cfds, !shown.isEmpty {
                    Text(shown.count.formatted(.number.locale(AppLanguage.locale)))
                        .monospacedDigit()
                }
            }
        }
        .expensesRowBackground()
        .sheet(item: $editing) { mode in
            CfdSheet(depotID: depotID, mode: mode)
        }
        .sheet(isPresented: $addingFee) {
            CfdFeeSheet(depotID: depotID, cfds: all, fee: nil)
        }
        .sheet(item: $openFee) { fee in
            CfdFeeSheet(depotID: depotID, cfds: all, fee: fee)
        }

        if view == .open, !fees.isEmpty {
            Section {
                ForEach(fees) { fee in
                    Button {
                        openFee = fee
                    } label: {
                        TrailingRow {
                            EmptyView()
                        } content: {
                            Text(fee.series.displayName)
                        } trailing: {
                            AmountText(-fee.amountCents)
                        } below: {
                            Text(AppFormatters.portfolioShortDate(fee.chargedOn))
                                .font(.subheadline)
                                .foregroundStyle(.secondary)
                        }
                        .contentShape(.rect)
                    }
                    .tint(.primary)
                }
            } header: {
                HStack(spacing: Spacing.s) {
                    Text("CFD fees")
                    Text(fees.count.formatted(.number.locale(AppLanguage.locale)))
                        .monospacedDigit()
                }
            }
            .expensesRowBackground()
        }
    }

    @ViewBuilder
    private var rows: some View {
        switch cfds {
        case nil:
            Text("Loading…")
                .foregroundStyle(.secondary)
        case .failure:
            Text("CFDs are unavailable")
                .foregroundStyle(.secondary)
        case .success where shown.isEmpty:
            Group {
                if view == .open {
                    Text("No open CFDs")
                } else {
                    Text("No closed CFDs")
                }
            }
            .foregroundStyle(.secondary)
        case .success:
            ForEach(shown) { cfd in
                Button {
                    editing = .edit(cfd)
                } label: {
                    CfdRow(cfd: cfd)
                }
                .tint(.primary)
            }
        }
    }
}

/// An open CFD: its value, and its result over the margin as its position ("+19,4 % as Long
/// 2×"); a closed one: its result in euros and the day it closed.
private struct CfdRow: View {
    @Environment(AppModel.self) private var model

    let cfd: PortfolioCfd

    var body: some View {
        TrailingRow {
            EmptyView()
        } content: {
            Text(cfd.series.displayName)
        } trailing: {
            if let cents = cfd.closedOn == nil ? cfd.valueCents : cfd.gainCents {
                if cfd.closedOn == nil {
                    AmountText(cents)
                } else {
                    GainText(cents)
                }
            } else {
                Text("–")
            }
        } below: {
            Group {
                if let closedOn = cfd.closedOn {
                    Text("Closed on \(AppFormatters.portfolioShortDate(closedOn))")
                        .foregroundStyle(.secondary)
                } else {
                    // The position goes under the result when they don't fit side by side.
                    ViewThatFits(in: .horizontal) {
                        HStack(spacing: Spacing.xs) {
                            resultLine
                        }
                        VStack(alignment: .leading, spacing: 0) {
                            resultLine
                        }
                    }
                }
            }
            .font(.subheadline)
        }
        .contentShape(.rect)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(cfd.series.displayName)
        .accessibilityValue(accessibilityValue)
    }

    @ViewBuilder
    private var resultLine: some View {
        if let fraction = cfd.resultFraction {
            PercentChangeText(fraction)
        } else {
            Text("–")
        }
        Text("as \(cfd.positionLabel)")
            .foregroundStyle(.secondary)
    }

    private var accessibilityValue: String {
        if let closedOn = cfd.closedOn {
            let gain = cfd.gainCents.map { model.signedAmountString($0) } ?? "–"
            return "\(gain), \(AppLanguage.text("Closed on \(AppFormatters.portfolioShortDate(closedOn))"))"
        }
        let value = cfd.valueCents.map { model.amountString($0) } ?? "–"
        let result = cfd.resultFraction.map(AppFormatters.percentChange) ?? "–"
        return "\(value), \(result) \(AppLanguage.text("as \(cfd.positionLabel)"))"
    }
}
