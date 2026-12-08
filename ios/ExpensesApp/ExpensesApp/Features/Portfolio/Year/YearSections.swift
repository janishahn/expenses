// Owner: D
import SwiftUI
import UniformTypeIdentifiers

/// ‹ 2026 › in a toolbar menu, as Budgets steps its month, for the pages that run by
/// calendar year. "This Year" returns to the current one.
struct PortfolioYearMenu: View {
    @Binding var year: Int
    let years: ClosedRange<Int>

    var body: some View {
        let thisYear = PortfolioDay.year(PortfolioDay.today)
        Menu {
            MonthSteps(title: String(year)) { step in
                year += step
            } canStep: { step in
                years.contains(year + step)
            }
            Button("This Year", systemImage: "calendar") {
                year = thisYear
            }
            .disabled(year == thisYear)
        } label: {
            Label("Year", systemImage: "calendar")
        }
    }
}

/// A CSV file the server built, saved through the Files export dialog.
struct PortfolioCSVDocument: FileDocument {
    static let readableContentTypes: [UTType] = [.commaSeparatedText]

    let data: Data
    let filename: String

    init(_ download: AttachmentDownload) {
        data = download.data
        filename = download.filename
    }

    init(configuration: ReadConfiguration) throws {
        data = configuration.file.regularFileContents ?? Data()
        filename = configuration.file.filename ?? "portfolio.csv"
    }

    func fileWrapper(configuration: WriteConfiguration) throws -> FileWrapper {
        FileWrapper(regularFileWithContents: data)
    }
}

extension View {
    /// Saves `document` through the Files export dialog while it is set.
    func portfolioCSVExporter(_ document: Binding<PortfolioCSVDocument?>) -> some View {
        fileExporter(
            isPresented: Binding(get: { document.wrappedValue != nil }, set: { if !$0 { document.wrappedValue = nil } }),
            document: document.wrappedValue,
            contentType: .commaSeparatedText,
            defaultFilename: document.wrappedValue?.filename
        ) { _ in
            document.wrappedValue = nil
        }
    }
}

/// A section header that opens the screen with every figure of its list, with an optional
/// meta on the right, such as "3 funds".
struct PortfolioLinkHeader<Route: Hashable>: View {
    let title: String
    var meta: String?
    let route: Route

    var body: some View {
        NavigationLink(value: route) {
            HStack(alignment: .firstTextBaseline, spacing: Spacing.s) {
                // The meta goes under the title when the line can't hold both.
                ViewThatFits(in: .horizontal) {
                    HStack(alignment: .firstTextBaseline, spacing: Spacing.s) {
                        Text(title)
                            .fixedSize()
                        Spacer(minLength: Spacing.s)
                        metaText
                            .fixedSize()
                    }
                    VStack(alignment: .leading, spacing: Spacing.xxs) {
                        Text(title)
                        metaText
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                Image(systemName: "chevron.forward")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(.secondary)
            }
        }
        .buttonStyle(.plain)
        .accessibilityHint("Shows every figure")
    }

    @ViewBuilder
    private var metaText: some View {
        if let meta {
            Text(meta)
                .textCase(nil)
                .fontWeight(.regular)
                .foregroundStyle(.secondary)
        }
    }
}

/// A plain label and an amount, as the year's property lists show them; `day` names the day
/// it stands for below the label.
struct PortfolioAmountLine: View {
    let label: String
    let cents: Int
    var signed = false
    var strong = false
    var day: Date?

    var body: some View {
        LabeledContent {
            AmountText(cents, signed: signed)
                .foregroundStyle(strong ? AnyShapeStyle(.primary) : AnyShapeStyle(.secondary))
        } label: {
            Text(label)
            if let day {
                Text(AppFormatters.portfolioDate(day))
            }
        }
        .fontWeight(strong ? .semibold : nil)
        .accessibilityElement(children: .combine)
    }
}

/// A word and its amount, such as "Tax 39,15 €", on one line, or the amount under the word
/// when the line can't hold both.
struct PortfolioFigureLine: View {
    let label: String
    let cents: Int

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: Spacing.xs) {
                Text(label)
                AmountText(cents)
            }
            VStack(alignment: .leading, spacing: 0) {
                Text(label)
                AmountText(cents)
            }
        }
    }
}

/// The screens behind the year summary's section headers.
enum YearSummaryRoute: Hashable {
    case byKind
    case closed
    case funds
}

private func salesCount(_ count: Int) -> String {
    count == 1 ? AppLanguage.text("1 sale") : AppLanguage.text("\(count.formatted(.number.locale(AppLanguage.locale))) sales")
}

private func kindLabel(_ kind: InstrumentKind?) -> String {
    kind?.label ?? AppLanguage.text("Unknown kind")
}

// MARK: - Summary

/// Gain (the year's row of Returns), Realized gain, Dividends, and Taxes.
struct YearSummaryCard: View {
    @Environment(\.colorScheme) private var scheme

    let summary: PortfolioYearSummary
    let returns: Result<PortfolioReturns, APIErrorInfo>?

    var body: some View {
        Section {
            VStack(alignment: .leading, spacing: 0) {
                Text("Gain")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                FittingAmount {
                    gain
                }
                .font(.title.weight(.semibold))
                gainDetail
                    .font(.footnote)
                    .foregroundStyle(.secondary)

                Divider()
                    .padding(.vertical, Spacing.m)

                MetricGrid {
                    GridRow {
                        realized
                        dividends
                    }
                    GridRow {
                        taxes
                    }
                }
            }
            .padding(.vertical, Spacing.s)
        }
        .expensesRowBackground()
    }

    private var period: PortfolioPeriodReturn? {
        guard case .success(let data) = returns else {
            return nil
        }
        return data.years.first { $0.year == summary.year }
    }

    // The value line's gain, which adds up with it; the year's row of Returns without one.
    @ViewBuilder
    private var gain: some View {
        if let gain = summary.value?.gainCents ?? period?.gainCents {
            GainText(gain)
        } else {
            Text("–")
        }
    }

    // A year without a row has no gain to show; a failed request says so. One text, so it
    // wraps as a sentence at large sizes; the change is colored as PercentChangeText does.
    @ViewBuilder
    private var gainDetail: some View {
        if let ttwror = period?.ttwror {
            let change = Text(AppFormatters.percentChange(ttwror))
                .monospacedDigit()
                .foregroundStyle((ttwror * 1000).rounded() > 0 ? ExpensesTheme.income(for: scheme) : .primary)
            if summary.year == PortfolioDay.year(PortfolioDay.today) {
                Text("\(change) return so far")
            } else {
                Text("\(change) return")
            }
        } else if case .failure = returns {
            Text("Unavailable")
        }
    }

    private var sales: Int {
        summary.kinds.reduce(0) { $0 + $1.sales }
    }

    private var realized: some View {
        Metric(AppLanguage.text("Realized gain")) {
            // Only sales of shares never booked: no known cost to total.
            if sales > 0 && summary.unknownCostSales == sales {
                Text("–")
            } else {
                FittingAmount {
                    GainText(summary.realizedGainCents)
                }
            }
        } detail: {
            // Wraps in full at large text sizes; the metric's two lines would cut it.
            Text(summary.unknownCostSales > 0 ? unknownCostText(summary.unknownCostSales) : salesCount(sales))
                .lineLimit(nil)
        }
    }

    private var dividends: some View {
        Metric(AppLanguage.text("Dividends")) {
            FittingAmount {
                AmountText(summary.dividendsNetCents)
            }
        } detail: {
            if summary.dividendsTaxCents != 0 {
                PortfolioFigureLine(label: AppLanguage.text("Tax"), cents: summary.dividendsTaxCents)
            }
        }
    }

    private var taxes: some View {
        Metric(AppLanguage.text("Taxes")) {
            FittingAmount {
                AmountText(summary.taxes.totalCents, signed: summary.taxes.totalCents < 0)
            }
        } detail: {}
    }
}

// MARK: - Value

/// What the real depots held when the year began and at its end (or today), with the money
/// paid in between; the summary's Gain closes the gap.
struct YearValueSection: View {
    let value: PortfolioYearValue

    var body: some View {
        Section("Value") {
            PortfolioAmountLine(label: AppLanguage.text("Opening value"), cents: value.startValueCents, day: value.startOn)
            PortfolioAmountLine(label: AppLanguage.text("Net invested"), cents: value.netInvestedCents, signed: true)
            PortfolioAmountLine(label: AppLanguage.text("Closing value"), cents: value.endValueCents, day: value.endOn)
        }
        .expensesRowBackground()
    }
}

// MARK: - By kind

/// Realized gain per instrument kind, with its sale count below. Every figure is behind the
/// header.
struct YearByKindSection: View {
    let summary: PortfolioYearSummary

    var body: some View {
        Section {
            if summary.kinds.isEmpty {
                Text("No sales or dividends in \(String(summary.year))")
                    .foregroundStyle(.secondary)
            } else {
                ForEach(summary.kinds, id: \.kind) { totals in
                    TrailingRow {
                        EmptyView()
                    } content: {
                        Text(kindLabel(totals.kind))
                    } trailing: {
                        YearRealizedGain(totals: totals)
                    } below: {
                        Text(saleCount(totals))
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                    }
                    .accessibilityElement(children: .combine)
                }
            }
        } header: {
            if summary.kinds.isEmpty {
                Text("By kind")
            } else {
                PortfolioLinkHeader(title: AppLanguage.text("By kind"), route: YearSummaryRoute.byKind)
            }
        }
        .expensesRowBackground()
    }

    private func saleCount(_ totals: PortfolioKindTotals) -> String {
        if totals.sales == 0 {
            return AppLanguage.text("No sales")
        }
        return totals.unknownCostSales > 0 ? unknownCostText(totals.unknownCostSales) : salesCount(totals.sales)
    }
}

/// A kind's realized gain, or "–" when every sale of it has an unknown cost.
private struct YearRealizedGain: View {
    let totals: PortfolioKindTotals

    var body: some View {
        if totals.sales > 0 && totals.unknownCostSales == totals.sales {
            Text("–")
        } else {
            GainText(totals.realizedGainCents)
        }
    }
}

/// Every figure per kind: sales, realized gain, gross and net dividends.
struct YearByKindList: View {
    let summary: PortfolioYearSummary

    var body: some View {
        List {
            ForEach(summary.kinds, id: \.kind) { totals in
                Section(kindLabel(totals.kind)) {
                    LabeledContent("Sales", value: totals.sales.formatted(.number.locale(AppLanguage.locale)))
                    LabeledContent {
                        YearRealizedGain(totals: totals)
                    } label: {
                        Text("Realized gain")
                    }
                    .accessibilityElement(children: .combine)
                    PortfolioAmountLine(label: AppLanguage.text("Dividends, gross"), cents: totals.dividendsGrossCents)
                    PortfolioAmountLine(label: AppLanguage.text("Dividends"), cents: totals.dividendsNetCents)
                }
                .expensesRowBackground()
            }
        }
        .navigationTitle("By Kind")
        .navigationBarTitleDisplayMode(.inline)
        .navigationSubtitle(String(summary.year))
        .expensesScreenStyle()
    }
}

// MARK: - Closed positions

/// The securities the real depots sold out of in the year, with their result over the time
/// held. A row opens the holding.
struct YearClosedSection: View {
    let summary: PortfolioYearSummary

    var body: some View {
        Section {
            if summary.closed.isEmpty {
                Text("No positions closed in \(String(summary.year))")
                    .foregroundStyle(.secondary)
            } else {
                ForEach(summary.closed, id: \.self) { position in
                    NavigationLink(value: PortfolioRoute.holding(instrumentID: position.instrument.id, depotID: nil)) {
                        SecurityRow(instrument: position.instrument) {
                            YearResult(cents: position.resultCents)
                        } below: {
                            Text("Result over \(AppFormatters.dateRange(position.openedOn, position.closedOn))")
                                .font(.subheadline)
                                .foregroundStyle(.secondary)
                        }
                    }
                }
            }
        } header: {
            if summary.closed.isEmpty {
                Text("Closed positions")
            } else {
                // Each row's line names the time held, which earlier years' sales count in.
                PortfolioLinkHeader(title: AppLanguage.text("Closed positions"), route: YearSummaryRoute.closed)
            }
        }
        .expensesRowBackground()
    }
}

/// A gain, or "–" when it is unknown.
private struct YearResult: View {
    let cents: Int?

    var body: some View {
        if let cents {
            GainText(cents)
        } else {
            Text("–")
        }
    }
}

/// Every figure of each closed position: held dates, realized gain, dividends, tax on
/// sales, and the result.
struct YearClosedList: View {
    let summary: PortfolioYearSummary

    var body: some View {
        List {
            ForEach(summary.closed, id: \.self) { position in
                Section {
                    NavigationLink(value: PortfolioRoute.holding(instrumentID: position.instrument.id, depotID: nil)) {
                        SecurityRow(instrument: position.instrument) {}
                            .fontWeight(.semibold)
                    }
                    LabeledContent("Held", value: AppFormatters.dateRange(position.openedOn, position.closedOn))
                    LabeledContent {
                        YearResult(cents: position.realizedGainCents)
                    } label: {
                        Text("Realized gain")
                    }
                    .accessibilityElement(children: .combine)
                    PortfolioAmountLine(label: AppLanguage.text("Dividends"), cents: position.dividendsNetCents)
                    PortfolioAmountLine(label: AppLanguage.text("Tax on sales"), cents: position.taxesCents, signed: position.taxesCents < 0)
                    LabeledContent {
                        YearResult(cents: position.resultCents)
                    } label: {
                        Text("Result")
                    }
                    .fontWeight(.semibold)
                    .accessibilityElement(children: .combine)
                }
                .expensesRowBackground()
            }
        }
        .navigationTitle("Closed Positions")
        .navigationBarTitleDisplayMode(.inline)
        .navigationSubtitle(AppLanguage.text("Whole time held"))
        .expensesScreenStyle()
    }
}

// MARK: - Taxes and fees

/// The year's taxes by kind, adding up to the total. A refund is negative; a Vorabpauschale
/// booked in January is the one for the year before.
struct YearTaxesSection: View {
    let summary: PortfolioYearSummary

    var body: some View {
        let taxes = summary.taxes
        let otherLines: [(String, Int)] = [
            (AppLanguage.text("On purchases"), taxes.onPurchasesCents),
            (AppLanguage.text("Vorabpauschale for \(String(summary.year - 1))"), taxes.vorabpauschaleCents),
            (AppLanguage.text("Other tax"), taxes.otherCents),
            (AppLanguage.text("Refunds"), taxes.refundsCents),
        ]
        Section("Taxes") {
            PortfolioAmountLine(label: AppLanguage.text("On sales"), cents: taxes.onSalesCents, signed: taxes.onSalesCents < 0)
            PortfolioAmountLine(label: AppLanguage.text("On dividends"), cents: taxes.onDividendsCents, signed: taxes.onDividendsCents < 0)
            ForEach(otherLines.filter { $0.1 != 0 }, id: \.0) { label, cents in
                PortfolioAmountLine(label: label, cents: cents, signed: cents < 0)
            }
            PortfolioAmountLine(label: AppLanguage.text("Total"), cents: taxes.totalCents, signed: taxes.totalCents < 0, strong: true)
        }
        .expensesRowBackground()
    }
}

/// The year's fees, adding up to the total. Fees on trades are already in the realized gains.
struct YearFeesSection: View {
    let summary: PortfolioYearSummary

    var body: some View {
        let fees = summary.fees
        let otherLines: [(String, Int)] = [
            (AppLanguage.text("On dividends"), fees.onDividendsCents),
            (AppLanguage.text("Depot fees"), fees.standaloneCents),
        ]
        Section("Fees") {
            PortfolioAmountLine(label: AppLanguage.text("On purchases"), cents: fees.onPurchasesCents)
            PortfolioAmountLine(label: AppLanguage.text("On sales"), cents: fees.onSalesCents)
            ForEach(otherLines.filter { $0.1 != 0 }, id: \.0) { label, cents in
                PortfolioAmountLine(label: label, cents: cents)
            }
            PortfolioAmountLine(label: AppLanguage.text("Total"), cents: fees.totalCents, strong: true)
        }
        .expensesRowBackground()
    }
}

// MARK: - Vorabpauschale

/// The estimate for one year: what the depots likely owe in January of the next, then its
/// funds behind the header and the bands that ask for an action.
struct VorabpauschaleSections: View {
    let year: Int
    /// Nil while it loads.
    let estimate: Result<PortfolioVorabpauschale, APIErrorInfo>?
    let retry: () async -> Void

    private let title = AppLanguage.text("Vorabpauschale estimate")

    var body: some View {
        switch estimate {
        case nil:
            Section(title) {
                ChartMessage(text: AppLanguage.text("Loading…"), minHeight: 44)
            }
            .expensesRowBackground()
        case .failure:
            Section(title) {
                Text("The estimate is unavailable.")
                    .foregroundStyle(.secondary)
                Button("Try Again") {
                    Task { await retry() }
                }
            }
            .expensesRowBackground()
        case .success(let data):
            if data.basiszins == nil {
                Section(title) {
                    Text("No Basiszins for \(String(year))")
                        .foregroundStyle(.secondary)
                }
                .expensesRowBackground()
            } else {
                estimateSection(data)
                VorabpauschaleFundSections(data: data)
            }
        }
    }

    private func estimateSection(_ data: PortfolioVorabpauschale) -> some View {
        // The latest price the running estimate uses.
        let pricedOn = data.rows.map(\.lastPrice.on).max()
        let nothing = data.rows.isEmpty && data.missing.isEmpty && data.unclassified.isEmpty
        return Section {
            LabeledContent("Basiszins", value: AppFormatters.rate(data.basiszins ?? 0))
            PortfolioAmountLine(label: AppLanguage.text("Vorabpauschale"), cents: data.vorabpauschaleCents)
            PortfolioAmountLine(label: AppLanguage.text("Taxable"), cents: data.taxableCents)
            LabeledContent {
                AmountText(data.taxCents)
                    .foregroundStyle(.primary)
            } label: {
                Text("Tax before allowance")
                Text("At \(AppFormatters.rate(data.taxRate))")
                    .fontWeight(.regular)
            }
            .fontWeight(.semibold)
            .accessibilityElement(children: .combine)
            if !data.running {
                if data.bookedTaxCents != 0 {
                    PortfolioAmountLine(label: AppLanguage.text("Booked tax"), cents: data.bookedTaxCents)
                } else {
                    LabeledContent("Booked tax", value: AppLanguage.text("None in \(String(year + 1))"))
                }
            }
            LabeledContent("Debited", value: AppLanguage.text("January \(String(year + 1))"))
            if nothing {
                Text("No funds held at the end of \(String(year))")
                    .foregroundStyle(.secondary)
            }
            if !data.rows.isEmpty {
                // As All N Lots on a holding.
                let funds = Set(data.rows.map(\.instrument.id)).count
                NavigationLink(funds == 1 ? AppLanguage.text("1 Fund") : AppLanguage.text("All \(funds.formatted(.number.locale(AppLanguage.locale))) Funds"), value: YearSummaryRoute.funds)
            }
        } header: {
            HStack(alignment: .firstTextBaseline) {
                Text(title)
                Spacer(minLength: Spacing.s)
                if data.running, let pricedOn {
                    Text("Prices of \(AppFormatters.portfolioShortDate(pricedOn))")
                        .textCase(nil)
                        .fontWeight(.regular)
                        .foregroundStyle(.secondary)
                }
            }
        }
        .expensesRowBackground()
    }
}

/// The bands that stay open since they ask for an action: Not estimated and Set a fund type.
/// Their rows open the holding.
private struct VorabpauschaleFundSections: View {
    let data: PortfolioVorabpauschale

    var body: some View {
        if !data.missing.isEmpty {
            Section {
                ForEach(data.missing, id: \.self) { row in
                    holdingLink(row.instrument, accountID: row.accountID) {
                        Text(missingReason(row.reason))
                    }
                }
            } header: {
                bandHeader(AppLanguage.text("Not estimated"), count: data.missing.count)
            }
            .expensesRowBackground()
        }
        if !data.unclassified.isEmpty {
            Section {
                ForEach(data.unclassified) { instrument in
                    holdingLink(instrument, accountID: nil) {
                        Text(kindLabel(instrument.kind))
                    }
                }
            } header: {
                bandHeader(AppLanguage.text("Set a fund type"), count: data.unclassified.count)
            }
            .expensesRowBackground()
        }
    }

    private func bandHeader(_ title: String, count: Int) -> some View {
        HStack {
            Text(title)
            Spacer()
            Text(count.formatted(.number.locale(AppLanguage.locale)))
        }
    }

    private func holdingLink(_ instrument: PortfolioInstrument, accountID: Int?, @ViewBuilder below: () -> some View) -> some View {
        NavigationLink(value: PortfolioRoute.holding(instrumentID: instrument.id, depotID: accountID)) {
            SecurityRow(instrument: instrument) {
                EmptyView()
            } below: {
                below()
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            }
        }
    }

    private func missingReason(_ reason: VorabpauschaleMissingReason) -> String {
        switch reason {
        case .noFirstPrice: AppLanguage.text("No price at the start of the year")
        case .noLastPrice: AppLanguage.text("No price at the end of the year")
        case .splitNotBooked: AppLanguage.text("A split in the year is not booked here")
        }
    }
}

/// Each fund per depot with every figure of its estimate. A fund opens its holding, whose
/// Security card sets the fund type.
struct VorabpauschaleFundList: View {
    @Environment(AppModel.self) private var model

    let data: PortfolioVorabpauschale

    var body: some View {
        List {
            ForEach(data.rows, id: \.self) { row in
                Section {
                    NavigationLink(value: PortfolioRoute.holding(instrumentID: row.instrument.id, depotID: row.accountID)) {
                        SecurityRow(instrument: row.instrument) {}
                            .fontWeight(.semibold)
                    }
                    LabeledContent("Depot", value: model.depotList.depotName(row.accountID))
                    LabeledContent("Shares", value: AppFormatters.shares(row.quantityE8))
                    LabeledContent {
                        ViewThatFits(in: .horizontal) {
                            HStack(spacing: Spacing.xs) {
                                PriceText(row.firstPrice.priceMicros)
                                Text("to")
                                PriceText(row.lastPrice.priceMicros)
                            }
                            VStack(alignment: .leading, spacing: 0) {
                                PriceText(row.firstPrice.priceMicros)
                                HStack(spacing: Spacing.xs) {
                                    Text("to")
                                    PriceText(row.lastPrice.priceMicros)
                                }
                            }
                        }
                    } label: {
                        Text("Prices")
                    }
                    .accessibilityElement(children: .combine)
                    LabeledContent("Fund type", value: row.fundTypeAssumed ? AppLanguage.text("\(row.fundType.label), assumed") : row.fundType.label)
                    LabeledContent("Exempt", value: AppFormatters.percent(Double(row.partialExemptionBP) / 10_000))
                    PortfolioAmountLine(label: AppLanguage.text("Vorabpauschale"), cents: row.vorabpauschaleCents)
                    PortfolioAmountLine(label: AppLanguage.text("Tax before allowance"), cents: row.taxCents, strong: true)
                    if !data.running {
                        if let booked = row.bookedTaxCents {
                            PortfolioAmountLine(label: AppLanguage.text("Booked tax"), cents: booked)
                        } else {
                            LabeledContent("Booked tax", value: "–")
                        }
                    }
                }
                .expensesRowBackground()
            }
        }
        .navigationTitle("Vorabpauschale by Fund")
        .navigationBarTitleDisplayMode(.inline)
        .navigationSubtitle(String(data.year))
        .expensesScreenStyle()
        .task {
            if model.portfolio.depots == nil {
                await model.loadDepots()
            }
        }
    }
}
