import Charts
import SwiftUI

struct DepotScopeMenu: View {
    @Environment(\.portfolioNavigator) private var navigator

    let depots: [PortfolioAccount]
    @Binding var scope: Int?

    static func offers(_ depots: [PortfolioAccount]) -> Bool {
        depots.count > 1 || depots.contains(where: \.isPaper)
    }

    var body: some View {
        let real = depots.filter { !$0.isPaper }.archivedLast
        let paper = depots.filter(\.isPaper).archivedLast
        Menu {
            Picker("Depot", selection: $scope) {
                Text("All Depots").tag(Int?.none)
                ForEach(real) { depot in
                    Text(depots.depotName(depot.id)).tag(Optional(depot.id))
                }
            }
            if !paper.isEmpty {
                Picker("Paper Depots", selection: $scope) {
                    ForEach(paper) { depot in
                        Text(depots.depotName(depot.id)).tag(Optional(depot.id))
                    }
                }
            }
            Divider()
            Button("Manage Depots…", systemImage: "gearshape") {
                navigator.open(.depots)
            }
        } label: {
            Label("Depot", systemImage: scope == nil ? "building.columns" : "building.columns.fill")
        }
        .accessibilityValue(scope.map { depots.depotName($0) } ?? AppLanguage.text("All depots"))
    }
}

struct PortfolioRangePicker: View {
    @Binding var selection: PortfolioRangeSelection
    var ranges: [PortfolioRange] = PortfolioRange.allCases
    @State private var editingWindow = false

    var body: some View {
        VStack(alignment: .leading, spacing: Spacing.s) {
            RangeSegments(ranges: ranges, selection: selection.range, pick: pick)

            if selection.range == .custom {
                let window = selection.window()
                Button {
                    editingWindow = true
                } label: {
                    Label(AppFormatters.dateRange(window.start!, window.end ?? PortfolioDay.today), systemImage: "calendar")
                        .font(.subheadline)
                }
                .accessibilityHint("Changes the custom range")
            }
        }
        .sheet(isPresented: $editingWindow) {
            RangeWindowSheet(selection: $selection)
        }
    }

    private func pick(_ range: PortfolioRange) {
        selection.range = range
        if range == .custom && selection.customStart == nil {
            editingWindow = true
        }
    }
}

private struct RangeSegments: UIViewRepresentable {
    let ranges: [PortfolioRange]
    let selection: PortfolioRange
    let pick: (PortfolioRange) -> Void

    func makeUIView(context: Context) -> UISegmentedControl {
        let control = UISegmentedControl(items: ranges.map(\.label))
        control.apportionsSegmentWidthsByContent = true
        control.setContentHuggingPriority(.defaultLow, for: .horizontal)
        control.addTarget(context.coordinator, action: #selector(Coordinator.changed(_:)), for: .valueChanged)
        return control
    }

    func updateUIView(_ control: UISegmentedControl, context: Context) {
        context.coordinator.parent = self
        control.selectedSegmentIndex = ranges.firstIndex(of: selection) ?? UISegmentedControl.noSegment
    }

    func makeCoordinator() -> Coordinator {
        Coordinator(parent: self)
    }

    final class Coordinator: NSObject {
        var parent: RangeSegments

        init(parent: RangeSegments) {
            self.parent = parent
        }

        @objc func changed(_ control: UISegmentedControl) {
            parent.pick(parent.ranges[control.selectedSegmentIndex])
        }
    }
}

private struct RangeWindowSheet: View {
    @Environment(\.dismiss) private var dismiss
    @Binding var selection: PortfolioRangeSelection
    @State private var start: Date
    @State private var end: Date

    init(selection: Binding<PortfolioRangeSelection>) {
        _selection = selection
        let window = selection.wrappedValue.window()
        _start = State(initialValue: PortfolioDay.toLocal(window.start!))
        _end = State(initialValue: PortfolioDay.toLocal(window.end ?? PortfolioDay.today))
    }

    var body: some View {
        let today = PortfolioDay.toLocal(PortfolioDay.today)
        NavigationStack {
            Form {
                DatePicker("From", selection: $start, in: ...today, displayedComponents: .date)
                DatePicker("To", selection: $end, in: min(start, today)...today, displayedComponents: .date)
            }
            .environment(\.locale, AppFormatters.displayLocale)
            .navigationTitle("Custom Range")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel", role: .cancel) {
                        dismiss()
                    }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done", role: .confirm) {
                        selection.customStart = PortfolioDay.fromLocal(start)
                        selection.customEnd = PortfolioDay.fromLocal(max(start, end))
                        dismiss()
                    }
                }
            }
        }
        .presentationDetents([.medium])
    }
}

struct SecurityGlyph: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    @ScaledMetric(relativeTo: .callout) private var logoSize = 22.0
    @State private var logo: UIImage?

    let instrument: PortfolioInstrument

    var body: some View {
        Group {
            if let logo {
                Image(uiImage: logo)
                    .resizable()
                    .scaledToFit()
                    .frame(width: logoSize, height: logoSize)
                    .clipShape(.rect(cornerRadius: 5))
                    .centeredOnFirstLine(.callout)
            } else {
                Image(systemName: symbol)
                    .font(.callout)
                    .foregroundStyle(ExpensesTheme.category(instrument.slot, for: scheme))
            }
        }
        .glyphColumn()
        .accessibilityHidden(true)
        .task(id: "\(instrument.id)-\(instrument.hasLogo)") {
            logo = instrument.hasLogo ? await model.instrumentLogo(instrument) : nil
        }
    }

    private var symbol: String {
        switch instrument.kind {
        case .stock: "building.2"
        case .etf: "square.stack.3d.up"
        case .fund: "briefcase"
        case .etc: "cube"
        case .other, nil: "eurosign.circle"
        }
    }
}

struct SecurityRow<Trailing: View, Below: View>: View {
    let instrument: PortfolioInstrument
    @ViewBuilder let trailing: Trailing
    @ViewBuilder let below: Below

    var body: some View {
        TrailingRow {
            SecurityGlyph(instrument: instrument)
        } content: {
            Text(instrument.displayName)
        } trailing: {
            trailing
        } below: {
            below
        }
    }
}

extension SecurityRow where Below == EmptyView {
    init(instrument: PortfolioInstrument, @ViewBuilder trailing: () -> Trailing) {
        self.instrument = instrument
        self.trailing = trailing()
        below = EmptyView()
    }
}

struct GainText: View {
    @Environment(\.colorScheme) private var scheme

    let cents: Int
    var decimals = true

    init(_ cents: Int, decimals: Bool = true) {
        self.cents = cents
        self.decimals = decimals
    }

    var body: some View {
        AmountText(cents, decimals: decimals, signed: true)
            .foregroundStyle(cents > 0 ? ExpensesTheme.income(for: scheme) : .primary)
    }
}

struct PercentChangeText: View {
    @Environment(\.colorScheme) private var scheme

    let fraction: Double

    init(_ fraction: Double) {
        self.fraction = fraction
    }

    var body: some View {
        Text(AppFormatters.percentChange(fraction))
            .monospacedDigit()
            .fixedSize()
            .foregroundStyle((fraction * 1000).rounded() > 0 ? ExpensesTheme.income(for: scheme) : .primary)
    }
}

struct PriceText: View {
    @Environment(AppModel.self) private var model

    let micros: Int
    let currency: String

    init(_ micros: Int, currency: String = "EUR") {
        self.micros = micros
        self.currency = currency
    }

    var body: some View {
        if model.amountsHidden {
            AmountText(0)
        } else {
            Text(AppFormatters.price(micros, currency: currency))
                .monospacedDigit()
                .fixedSize()
        }
    }
}

private enum DateAxisUnit {
    case hour
    case weekday
    case day
    case month
    case year
}

func portfolioDateAxis(_ dates: [Date], daily: Bool) -> some AxisContent {
    let ticks = portfolioDateTicks(dates, daily: daily)
    let labels = Dictionary(ticks.map { (dates[$0.index], $0.label) }) { first, _ in first }
    return AxisMarks(values: ticks.map { dates[$0.index] }) { value in
        AxisGridLine()
        AxisValueLabel(anchor: value.as(Date.self) == dates.last ? .topTrailing : nil, collisionResolution: .greedy) {
            if let date = value.as(Date.self), let label = labels[date] {
                Text(label)
            }
        }
    }
}

func portfolioDateTicks(_ dates: [Date], daily: Bool) -> [(index: Int, label: String)] {
    let span = dates.first.flatMap { first in dates.last.map { $0.timeIntervalSince(first) } } ?? 0
    let calendar = daily ? CalendarMonth.calendar : Calendar.current
    let unit: DateAxisUnit = if daily {
        span > 3 * 366 * 86_400 ? .year : span > 62 * 86_400 ? .month : .day
    } else {
        Set(dates.map { calendar.startOfDay(for: $0) }).count > 1 ? .weekday : .hour
    }
    let crossesYear = unit == .month && Set(dates.map { calendar.component(.year, from: $0) }).count > 1
    lazy var weekdays: [String] = DateFormatter.localizedSymbols.shortWeekdaySymbols
    lazy var months: [String] = DateFormatter.localizedSymbols.shortMonthSymbols
    func label(_ date: Date) -> String {
        let parts = calendar.dateComponents([.year, .month, .day, .weekday], from: date)
        switch unit {
        case .hour:
            return AppFormatters.clockTime(date)
        case .weekday:
            return weekdays[parts.weekday! - 1]
        case .day:
            return "\(parts.day!) \(months[parts.month! - 1])"
        case .month:
            return crossesYear && parts.month == 1 ? String(parts.year!) : months[parts.month! - 1]
        case .year:
            return String(parts.year!)
        }
    }
    let labels = dates.map(label)
    var ticks = dates.indices.filter { index in
        switch unit {
        case .day:
            true
        case .hour:
            index == 0 ? calendar.component(.minute, from: dates[0]) == 0
                : calendar.component(.hour, from: dates[index]) != calendar.component(.hour, from: dates[index - 1])
        case .weekday:
            index == 0 || labels[index] != labels[index - 1]
        default:
            index > 0 && labels[index] != labels[index - 1]
        }
    }
    if unit == .month {
        let months = ticks.map { calendar.component(.month, from: dates[$0]) }
        let every = [1, 2, 3, 6, 12].first { every in months.count(where: { ($0 - 1) % every == 0 }) <= 4 } ?? 12
        ticks = zip(ticks, months).filter { ($0.1 - 1) % every == 0 }.map(\.0)
    } else {
        let step = max(1, Int((Double(ticks.count) / (unit == .weekday ? 6 : 4)).rounded(.up)))
        ticks = ticks.enumerated().filter { $0.offset % step == 0 }.map(\.element)
    }
    if ticks.isEmpty, !dates.isEmpty {
        return Set([0, dates.count - 1]).sorted().map { ($0, daily ? AppFormatters.portfolioShortDate(dates[$0]) : labels[$0]) }
    }
    return ticks.map { ($0, labels[$0]) }
}

extension DateFormatter {
    static var localizedSymbols: DateFormatter {
        let formatter = DateFormatter()
        formatter.locale = AppFormatters.displayLocale
        formatter.calendar = CalendarMonth.calendar
        return formatter
    }
}

extension AppModel {
    func priceString(_ micros: Int) -> String {
        amountsHidden ? AppLanguage.text("Hidden amount") : AppFormatters.price(micros)
    }

    func signedAmountString(_ cents: Int, decimals: Bool = true) -> String {
        amountsHidden ? AppLanguage.text("Hidden amount") : AppFormatters.signedEuros(cents, decimals: decimals)
    }
}

extension View {
    func portfolioSubtitle(_ subtitle: String) -> some View {
        navigationSubtitle(subtitle)
            .toolbar {
                ToolbarItem(placement: .subtitle) {
                    Text(subtitle)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .frame(maxWidth: 120, alignment: .leading)
                }
            }
    }
}
