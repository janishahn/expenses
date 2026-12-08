// Owner: B
import SwiftUI

/// What the holding's sections read from its loaded data, for one scope: the chosen depot, or
/// every real depot.
struct HoldingFacts {
    let data: HoldingData
    let instrument: PortfolioInstrument
    let holding: PortfolioHolding?
    let unpriced: PortfolioUnpriced?
    /// The bookings the figures cover, newest first.
    let bookings: [PortfolioTransaction]
    let sales: [PortfolioRealizedGain]
    let dividendsCents: Int
    let dividendCount: Int

    init(data: HoldingData) {
        self.data = data
        instrument = data.history.instrument
        holding = data.holdings.holdings.first { $0.instrument.id == data.history.instrument.id }
        unpriced = data.holdings.unpriced.first { $0.instrument.id == data.history.instrument.id }
        let paper = Set(data.depots.filter(\.isPaper).map(\.id))
        bookings = data.bookings.filter { booking in
            data.scope.map { booking.accountID == $0 } ?? !paper.contains(booking.accountID)
        }
        sales = data.realized.sales.filter { $0.instrument.id == data.history.instrument.id }
        dividendsCents = data.dividends.instruments.first { $0.instrument.id == data.history.instrument.id }?.netCents ?? 0
        dividendCount = bookings.count { $0.kind == .dividend }
    }

    /// What the shares held cost per share, in price micros: from 1 € rounded to the cent,
    /// below it at a quote's precision, so a sub-cent position is not shown above its cost.
    /// Nil without shares held, or for a cost per share past what a price can hold.
    var averageCostMicros: Int? {
        let cost = holding?.costCents ?? unpriced?.costCents ?? 0
        guard heldQuantity > 0 else {
            return nil
        }
        // Cents × 1e12 passes Int64, and a few shares at a large carried cost pass it per share.
        let exact = (Int128(cost) * 1_000_000_000_000 + Int128(heldQuantity / 2)) / Int128(heldQuantity)
        let micros = exact >= 1_000_000 ? (exact + 5_000) / 10_000 * 10_000 : exact
        return Int(exactly: micros)
    }

    private var heldQuantity: Int {
        holding?.quantityE8 ?? unpriced?.quantityE8 ?? 0
    }

    /// Value, Unrealized gain and Average cost; Dividends and Realized gain only once the scope
    /// has one, and then Result. A position sold off leads with Realized gain, then Dividends.
    var metrics: [HoldingMetric] {
        var held: [HoldingMetric] = [.value, .unrealized]
        if heldQuantity > 0 {
            held.append(.averageCost)
        }
        var past: [HoldingMetric] = []
        if dividendCount > 0 {
            past.append(.dividends)
        }
        if !sales.isEmpty {
            past.append(.realized)
        }
        let result: [HoldingMetric] = past.isEmpty ? [] : [.result]
        return (holding != nil || unpriced != nil || past.isEmpty ? held + past : past.reversed()) + result
    }

    /// The unrealized gain, the known sales' realized gain and the dividends after their tax.
    /// The realized gain is before the sales' tax (proceeds before tax less cost), and the
    /// dividends' tax is already out of their net, so no tax counts twice. Nil while the
    /// shares held have no price, whose gain is unknown.
    var resultCents: Int? {
        guard unpriced == nil else {
            return nil
        }
        return (holding?.unrealizedGainCents ?? 0) + sales.compactMap(\.gainCents).reduce(0, +) + dividendsCents
    }

    /// The open lots, oldest first.
    var lots: [HoldingLot] {
        (holding?.accounts ?? [])
            .flatMap { account in
                account.lots.enumerated().map { HoldingLot(id: "\(account.accountID)-\($0.offset)", accountID: account.accountID, lot: $0.element) }
            }
            .sorted { $0.lot.acquiredOn < $1.lot.acquiredOn }
    }
}

enum HoldingMetric: Hashable {
    case value
    case unrealized
    case averageCost
    case dividends
    case realized
    case result
}

struct HoldingLot: Identifiable {
    let id: String
    let accountID: Int
    let lot: PortfolioLot
}

/// A booking's shares × price ("10 × 104,82 €") or a split's ratio; nil when it has neither.
/// The price hides with the amounts, as on the web.
func bookingDetail(_ booking: PortfolioTransaction, hidden: Bool) -> String? {
    if booking.kind == .split, let numerator = booking.splitNumerator, let denominator = booking.splitDenominator {
        return AppFormatters.splitRatio(numerator: numerator, denominator: denominator)
    }
    guard let quantity = booking.quantityE8 else {
        return nil
    }
    guard let price = booking.priceMicros else {
        return AppFormatters.shares(quantity)
    }
    return "\(AppFormatters.shares(quantity)) × \(privatePrice(price, hidden: hidden))"
}

/// A price in running text, masked like the web's while amounts are hidden: "•••• €".
func privatePrice(_ micros: Int, hidden: Bool) -> String {
    hidden ? "••••\u{00A0}€" : AppFormatters.price(micros)
}

// MARK: - Head and summary

/// The security's name, the depot while one is chosen, and the lead figure, on the cards' edge.
struct HoldingHeadSection: View {
    let facts: HoldingFacts
    let depotName: String?

    var body: some View {
        Section {
            VStack(alignment: .leading, spacing: Spacing.s) {
                VStack(alignment: .leading, spacing: Spacing.xxs) {
                    HStack(alignment: .firstTextBaseline, spacing: Spacing.s) {
                        SecurityGlyph(instrument: facts.instrument)
                        Text(facts.instrument.displayName)
                            .font(.title2.weight(.semibold))
                    }
                    if let depotName {
                        // The depot's glyph sits in the security glyph's column, at the line's size.
                        HStack(alignment: .firstTextBaseline, spacing: Spacing.s) {
                            Image(systemName: "building.columns")
                                .font(.footnote)
                                .glyphColumn()
                                .accessibilityHidden(true)
                            Text(depotName)
                        }
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                    }
                }
                if let lead = facts.metrics.first {
                    HoldingMetricView(metric: lead, facts: facts, lead: true)
                }
            }
        }
        .detailHeadSection()
    }
}

/// The figures after the lead, two to a row.
struct HoldingSummarySection: View {
    let facts: HoldingFacts

    var body: some View {
        let rest = Array(facts.metrics.dropFirst())
        if !rest.isEmpty {
            Section {
                MetricGrid {
                    ForEach(Array(stride(from: 0, to: rest.count, by: 2)), id: \.self) { start in
                        GridRow {
                            ForEach(rest[start..<min(start + 2, rest.count)], id: \.self) { metric in
                                HoldingMetricView(metric: metric, facts: facts, lead: false)
                            }
                        }
                    }
                }
                .padding(.vertical, Spacing.s)
            }
            .expensesRowBackground()
        }
    }
}

/// One summary figure with its label and detail; the lead one larger, in the head.
struct HoldingMetricView: View {
    let metric: HoldingMetric
    let facts: HoldingFacts
    let lead: Bool

    var body: some View {
        if lead {
            VStack(alignment: .leading, spacing: Spacing.xxs) {
                Text(label)
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                FittingAmount {
                    value
                }
                .font(.largeTitle.weight(.semibold))
                detail
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            }
            .accessibilityElement(children: .combine)
        } else {
            Metric(label) {
                FittingAmount {
                    value
                }
            } detail: {
                detail
            }
            .accessibilityElement(children: .combine)
        }
    }

    private var label: String {
        switch metric {
        case .value: "Value"
        case .unrealized: "Unrealized gain"
        case .averageCost: "Average cost"
        case .dividends: "Dividends"
        case .realized: "Realized gain"
        case .result: "Result"
        }
    }

    @ViewBuilder
    private var value: some View {
        switch metric {
        case .value:
            if let holding = facts.holding {
                AmountText(holding.valueCents)
            } else {
                Text("–")
            }
        case .unrealized:
            if let holding = facts.holding {
                GainText(holding.unrealizedGainCents)
            } else {
                Text("–")
            }
        case .averageCost:
            if let micros = facts.averageCostMicros {
                PriceText(micros)
            } else {
                Text("–")
            }
        case .dividends:
            AmountText(facts.dividendsCents)
        case .realized:
            let known = facts.sales.compactMap(\.gainCents)
            if known.isEmpty {
                Text("–")
            } else {
                GainText(known.reduce(0, +))
            }
        case .result:
            if let result = facts.resultCents {
                GainText(result)
            } else {
                Text("–")
            }
        }
    }

    @ViewBuilder
    private var detail: some View {
        switch metric {
        case .value:
            if let holding = facts.holding {
                if holding.price.stale {
                    Text("Price on \(AppFormatters.portfolioShortDate(holding.price.on))")
                } else if let change = holding.dayChangeCents {
                    FigureLine {
                        GainText(change)
                        if let fraction = holding.dayChangeFraction {
                            PercentChangeText(fraction)
                        }
                        Text(changeDay([holding.price.on]))
                    }
                }
            } else if facts.unpriced == nil {
                // Without a price, the warning below says so.
                Text("No shares held")
            }
        case .unrealized:
            if let holding = facts.holding {
                FigureLine {
                    Text(holding.unrealizedReturn.map { "\(AppFormatters.percentChange($0)) on" } ?? "on")
                    AmountText(holding.costCents)
                }
            }
        case .averageCost:
            let quantity = facts.holding?.quantityE8 ?? facts.unpriced?.quantityE8 ?? 0
            Text(quantity == 100_000_000 ? "1 share" : "\(AppFormatters.shares(quantity)) shares")
        case .dividends:
            Text(facts.dividendCount == 1 ? "1 payment" : "\(facts.dividendCount.formatted()) payments")
        case .realized:
            let unknown = facts.sales.count { $0.gainCents == nil }
            // Wraps in full at large text sizes; the metric's two lines would cut it.
            Text(unknown > 0 ? unknownCostText(unknown) : facts.sales.count == 1 ? "1 sale" : "\(facts.sales.count.formatted()) sales")
                .lineLimit(nil)
        case .result:
            let unknown = facts.sales.count { $0.gainCents == nil }
            if unknown > 0 {
                Text(unknownCostText(unknown))
                    .lineLimit(nil)
            }
        }
    }
}

// MARK: - Warnings

/// A pending split with Book Split, and an unpriced security with Set Symbol and Set Price.
struct HoldingWarningsSection: View {
    @Environment(\.colorScheme) private var scheme

    let facts: HoldingFacts
    let bookSplit: (PortfolioSplit) -> Void
    let setSymbol: () -> Void
    let setPrice: () -> Void

    var body: some View {
        if let split = facts.holding?.pendingSplit {
            Section {
                VStack(alignment: .leading, spacing: Spacing.s) {
                    warning("A \(split.ratio) split on \(AppFormatters.portfolioShortDate(split.on)) is not booked, so shares and gains do not match the price")
                    Button("Book Split") {
                        bookSplit(split)
                    }
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                }
            }
            .expensesRowBackground()
        }
        if facts.unpriced != nil {
            Section {
                VStack(alignment: .leading, spacing: Spacing.s) {
                    warning("No price for this security yet")
                    // Each button acts on its own; the row itself does nothing.
                    ViewThatFits(in: .horizontal) {
                        HStack(spacing: Spacing.l) {
                            actions
                        }
                        VStack(alignment: .leading, spacing: Spacing.s) {
                            actions
                        }
                    }
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                }
            }
            .expensesRowBackground()
        }
    }

    @ViewBuilder
    private var actions: some View {
        Button(facts.instrument.yahooSymbol == nil ? "Set Symbol" : "Change Symbol", action: setSymbol)
        Button("Set Price", action: setPrice)
    }

    private func warning(_ text: String) -> some View {
        Label {
            Text(text)
        } icon: {
            Image(systemName: "exclamationmark.triangle.fill")
                .foregroundStyle(ExpensesTheme.expense(for: scheme))
        }
    }
}

// MARK: - Lots, sales and bookings

/// The three oldest open lots, with a row that opens all of them, as the web's All N lots.
struct HoldingLotsSection: View {
    let facts: HoldingFacts
    let depots: [PortfolioAccount]
    let showAll: () -> Void

    var body: some View {
        let lots = facts.lots
        Section {
            if lots.isEmpty {
                Text(facts.unpriced == nil ? "No open lots" : "Lots show once the security has a price")
                    .foregroundStyle(.secondary)
            }
            ForEach(lots.prefix(3)) { lot in
                HoldingLotRow(lot: lot, depots: depots)
            }
            if lots.count > 3 {
                Button(action: showAll) {
                    HStack {
                        Text("All \(lots.count.formatted()) Lots")
                        Spacer()
                        Image(systemName: "chevron.forward")
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(.secondary)
                    }
                    .contentShape(.rect)
                }
                .tint(.primary)
            }
        } header: {
            HoldingColumnHeader(title: "Lots", figure: lots.isEmpty ? nil : "Value")
        }
        .expensesRowBackground()
    }
}

/// A section's title with the name of the figure its rows end with.
private struct HoldingColumnHeader: View {
    let title: String
    let figure: String?

    var body: some View {
        AdaptiveRow {
            Text(title)
        } trailing: {
            if let figure {
                Text(figure)
            }
        }
    }
}

/// Every open lot of the holding, oldest first.
struct HoldingLotsList: View {
    let facts: HoldingFacts
    let depots: [PortfolioAccount]

    var body: some View {
        let lots = facts.lots
        List {
            Section {
                ForEach(lots) { lot in
                    HoldingLotRow(lot: lot, depots: depots)
                }
            } header: {
                HoldingColumnHeader(title: "Acquired", figure: "Value")
            }
            .expensesRowBackground()
        }
        .navigationTitle("Lots")
        .navigationSubtitle(facts.instrument.displayName)
        .expensesScreenStyle()
    }
}

/// A lot: when it was acquired (or the holdings file's reason), its value, and its
/// unrealized gain under the value. Its shares, cost and depot are in its accessible label.
private struct HoldingLotRow: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dynamicTypeSize) private var typeSize

    let lot: HoldingLot
    let depots: [PortfolioAccount]

    var body: some View {
        let title = lot.lot.reason?.label ?? AppFormatters.portfolioDate(lot.lot.acquiredOn)
        let gain = lot.lot.valueCents - lot.lot.costCents
        TrailingRow {
            Text(title)
        } trailing: {
            VStack(alignment: typeSize.isAccessibilitySize ? .leading : .trailing, spacing: Spacing.xxs) {
                AmountText(lot.lot.valueCents)
                GainText(gain)
                    .font(.footnote)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(title)
        .accessibilityValue([
            "Value \(model.amountString(lot.lot.valueCents))",
            "unrealized gain \(model.signedAmountString(gain))",
            "\(AppFormatters.shares(lot.lot.quantityE8)) shares",
            "cost \(model.amountString(lot.lot.costCents))",
            "in \(depots.depotName(lot.accountID))",
        ].joined(separator: ", "))
    }
}

/// The scope's sales of the security: proceeds over the gain; a sale opens its booking.
struct HoldingSalesSection: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dynamicTypeSize) private var typeSize

    let facts: HoldingFacts
    let open: (PortfolioTransaction) -> Void

    var body: some View {
        if !facts.sales.isEmpty {
            Section {
                ForEach(facts.sales) { sale in
                    let booking = facts.bookings.first { $0.id == sale.transactionID }
                    Button {
                        if let booking {
                            open(booking)
                        }
                    } label: {
                        TrailingRow {
                            Text(AppFormatters.portfolioDate(sale.occurredOn))
                        } trailing: {
                            VStack(alignment: typeSize.isAccessibilitySize ? .leading : .trailing, spacing: Spacing.xxs) {
                                AmountText(sale.proceedsCents)
                                Group {
                                    if let gain = sale.gainCents {
                                        GainText(gain)
                                    } else {
                                        Text("–")
                                    }
                                }
                                .font(.footnote)
                            }
                        }
                    }
                    .tint(.primary)
                    .disabled(booking == nil)
                    .accessibilityLabel("Sale on \(AppFormatters.portfolioDate(sale.occurredOn))")
                    .accessibilityValue([
                        "Proceeds \(model.amountString(sale.proceedsCents))",
                        "gain \(sale.gainCents.map { model.signedAmountString($0) } ?? "unknown")",
                    ].joined(separator: ", "))
                    .accessibilityHint("Opens the booking")
                }
            } header: {
                HoldingColumnHeader(title: "Realized", figure: "Proceeds")
            }
            .expensesRowBackground()
        }
    }
}

/// The latest three bookings, with a link to the security's Activity.
struct HoldingBookingsSection: View {
    let facts: HoldingFacts
    let open: (PortfolioTransaction) -> Void
    let showAll: () -> Void

    var body: some View {
        Section {
            if facts.bookings.isEmpty {
                Text("No bookings")
                    .foregroundStyle(.secondary)
            }
            ForEach(facts.bookings.prefix(3)) { booking in
                Button {
                    open(booking)
                } label: {
                    HoldingBookingRow(booking: booking)
                }
                .tint(.primary)
            }
        } header: {
            if facts.bookings.count > 3 {
                SectionLink(title: "Bookings", destination: "all \(facts.bookings.count) bookings in Activity", action: showAll)
            } else {
                Text("Bookings")
            }
        }
        .expensesRowBackground()
    }
}

/// A booking: its type, what it moves as Activity shows it, and its shares × price on its
/// day below. A transfer's shares and a split's ratio are its trailing figure, so its line
/// below is the day.
private struct HoldingBookingRow: View {
    @Environment(AppModel.self) private var model

    let booking: PortfolioTransaction

    var body: some View {
        let day = AppFormatters.portfolioDate(booking.occurredOn)
        let detail = booking.priceMicros == nil ? nil : bookingDetail(booking, hidden: model.amountsHidden)
        TrailingRow {
            EmptyView()
        } content: {
            Text(booking.kind.label)
        } trailing: {
            BookingAmountText(
                kind: booking.kind,
                netCents: booking.netCents,
                quantityE8: booking.quantityE8,
                splitNumerator: booking.splitNumerator,
                splitDenominator: booking.splitDenominator
            )
        } below: {
            Text(detail.map { "\($0) on \(day)" } ?? day)
                .font(.footnote)
                .foregroundStyle(.secondary)
        }
        .accessibilityElement(children: .combine)
        .accessibilityHint("Opens the booking")
    }
}

// MARK: - Security

/// The security's properties: ISIN, symbol, kind, depots, shares, own price, tag and fund type.
struct HoldingSecuritySection: View {
    @Environment(AppModel.self) private var model

    let facts: HoldingFacts
    let extras: Result<HoldingExtras, APIErrorInfo>?
    let errors: [HoldingSetting: String]
    let retryExtras: () async -> Void
    let changeSymbol: () -> Void
    let setPrice: () -> Void
    let removePrice: (PortfolioManualPrice) -> Void
    let chooseTag: () -> Void
    let setFundType: (FundType?) -> Void
    let editTER: () -> Void

    var body: some View {
        let instrument = facts.instrument
        let depots = facts.data.depots
        Section("Security") {
            LabeledContent("ISIN") {
                Text(instrument.isin)
                    .foregroundStyle(.primary)
                    .textSelection(.enabled)
            }
            Button(action: changeSymbol) {
                LabeledContent("Yahoo symbol") {
                    EditableValue(opens: .sheet) {
                        Text(symbol(instrument))
                            .foregroundStyle(instrument.yahooSymbol == nil ? .secondary : .primary)
                    }
                }
            }
            .tint(.primary)
            .accessibilityHint(instrument.yahooSymbol == nil ? "Sets the symbol" : "Changes the symbol")
            LabeledContent("Kind") {
                Text(instrument.kind?.label ?? "Unknown")
                    .foregroundStyle(instrument.kind == nil ? .secondary : .primary)
            }
            if let holding = facts.holding {
                LabeledContent(holding.accounts.count > 1 ? "Depots" : "Depot") {
                    Text(holding.accounts.map { depots.depotName($0.accountID) }.formatted(.list(type: .and)))
                        .foregroundStyle(.primary)
                }
                LabeledContent("Shares") {
                    Text(AppFormatters.shares(holding.quantityE8))
                        .monospacedDigit()
                        .foregroundStyle(.primary)
                }
                // Of the scope's priced value, as the Allocation legend shows it.
                if facts.data.holdings.valueCents > 0 {
                    LabeledContent("Share") {
                        Text(AppFormatters.share(Double(holding.valueCents) / Double(facts.data.holdings.valueCents)))
                            .monospacedDigit()
                            .foregroundStyle(.primary)
                    }
                }
            }
            switch extras {
            case nil:
                EmptyView()
            case .failure:
                // The security's own price, tag, fund type and notes come from a second request.
                HStack(spacing: Spacing.m) {
                    Text("Couldn't load the own price, tag and notes")
                        .foregroundStyle(.secondary)
                    Spacer(minLength: 0)
                    Button("Try Again") {
                        Task { await retryExtras() }
                    }
                    .buttonStyle(.borderless)
                }
            case .success(let extras):
                properties(instrument, extras)
            }
        }
        .expensesRowBackground()
    }

    @ViewBuilder
    private func properties(_ instrument: PortfolioInstrument, _ extras: HoldingExtras) -> some View {
        let settings = extras.settings
        if let price = extras.manualPrices.first {
            Menu {
                Button("Set Price…", systemImage: "eurosign", action: setPrice)
                Button("Remove Price", systemImage: "trash", role: .destructive) {
                    removePrice(price)
                }
            } label: {
                LabeledContent("Own price") {
                    EditableValue(opens: .menu) {
                        HStack(spacing: Spacing.xs) {
                            PriceText(price.priceMicros)
                            Text("on \(AppFormatters.portfolioShortDate(price.priceDate))")
                        }
                        .foregroundStyle(.primary)
                        .accessibilityElement(children: .combine)
                    }
                }
            }
            .tint(.primary)
        }
        Button(action: chooseTag) {
            LabeledContent("Tag") {
                EditableValue(opens: .sheet) {
                    Text(settings.tag ?? "None")
                        .foregroundStyle(settings.tag == nil ? .secondary : .primary)
                }
            }
        }
        .tint(.primary)
        if instrument.holdsFundType || settings.fundType != nil {
            fundType(instrument, settings.fundType)
                .fieldError(errors[.fundType])
        }
        // The server takes a TER only for these kinds.
        if instrument.kind == .etf || instrument.kind == .fund || instrument.kind == .etc {
            Button(action: editTER) {
                LabeledContent("TER") {
                    EditableValue(opens: .sheet) {
                        Text(settings.terE5.map { AppFormatters.percent(Double($0) / 100_000, decimals: 3) } ?? "None")
                            .monospacedDigit()
                            .foregroundStyle(settings.terE5 == nil ? .secondary : .primary)
                    }
                }
            }
            .tint(.primary)
            .accessibilityHint("Changes the TER")
            .fieldError(errors[.ter])
        }
    }

    private func symbol(_ instrument: PortfolioInstrument) -> String {
        if let symbol = instrument.yahooSymbol {
            return symbol
        }
        return switch instrument.symbolStatus {
        case .pending: "Looking up"
        case .resolved, .unresolved: "Not found"
        }
    }

    // An ETF without a fund type counts as an equity fund.
    private func fundType(_ instrument: PortfolioInstrument, _ type: FundType?) -> some View {
        let etf = instrument.kind == .etf
        return Menu {
            // Toggles, since a menu picker drops its items' subtitles; the exemption is one.
            ForEach([FundType?.none] + FundType.allCases.map(Optional.some), id: \.self) { option in
                Toggle(isOn: Binding(get: { type == option }, set: { if $0 { setFundType(option) } })) {
                    if let option {
                        Text(option.label)
                        Text(AppFormatters.percent(Double(option.exemptPercent) / 100))
                    } else {
                        Text(etf ? "Equity fund, as an ETF" : "Not a fund")
                    }
                }
            }
        } label: {
            LabeledContent("Fund type") {
                EditableValue(opens: .menu) {
                    Text(type?.label ?? (etf ? "Equity fund" : "None"))
                        .foregroundStyle(type == nil && !etf ? .secondary : .primary)
                }
            }
        }
        .tint(.primary)
    }
}

/// A property's value with the mark of what a tap opens, as a form's rows show it: a sheet
/// (›) or a menu (up and down chevrons).
private struct EditableValue<Content: View>: View {
    enum Opens {
        case sheet, menu
    }

    let opens: Opens
    @ViewBuilder let content: Content

    var body: some View {
        HStack(spacing: Spacing.xs) {
            content
            Image(systemName: opens == .sheet ? "chevron.forward" : "chevron.up.chevron.down")
                .font(.footnote.weight(.semibold))
                .foregroundStyle(.tertiary)
                .accessibilityHidden(true)
        }
    }
}

/// A figure and the words beside it, or under it when they don't fit on one line.
struct FigureLine<Content: View>: View {
    @ViewBuilder let content: Content

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: Spacing.xs) {
                content
            }
            // A figure too wide even on its own line scales down, as the head's do.
            FittingAmount {
                VStack(alignment: .leading, spacing: Spacing.xxs) {
                    content
                }
            }
        }
    }
}
