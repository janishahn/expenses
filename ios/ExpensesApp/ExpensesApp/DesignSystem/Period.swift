import SwiftUI

/// A page period as the server resolves it: this month, last month, all time, or a
/// range of calendar days.
enum PeriodSelection: Hashable {
    case thisMonth
    case lastMonth
    case all
    case custom(start: Date, end: Date)

    var slug: String {
        switch self {
        case .thisMonth:
            "this_month"
        case .lastMonth:
            "last_month"
        case .all:
            "all"
        case .custom:
            "custom"
        }
    }

    /// The custom range as ISO days, which the server needs next to the slug.
    var range: (start: String, end: String)? {
        if case let .custom(start, end) = self {
            return (AppFormatters.isoDay(start), AppFormatters.isoDay(end))
        }
        return nil
    }

    var queryItems: [URLQueryItem] {
        var items = [URLQueryItem(name: "period", value: slug)]
        if let range {
            items.append(URLQueryItem(name: "start", value: range.start))
            items.append(URLQueryItem(name: "end", value: range.end))
        }
        return items
    }

    /// "October 2026" for one calendar month, "All time", or the custom range.
    var title: String {
        if self == .all {
            return AppLanguage.text("All time")
        }
        if let offset = monthOffset {
            return CalendarMonth.current.adding(offset).title
        }
        guard case let .custom(start, end) = self else {
            return ""
        }
        return (min(start, end)..<max(start, end)).formatted(.interval.locale(AppFormatters.displayLocale).day().month(.abbreviated).year())
    }

    /// "Oct 2026" for one calendar month, otherwise the full title.
    var abbreviatedTitle: String {
        monthOffset.map { CalendarMonth.current.adding($0).abbreviatedTitle } ?? title
    }

    /// The neighbouring month, or nil when the period is not one calendar month.
    func stepped(by months: Int) -> PeriodSelection? {
        monthOffset.map { Self.month(offset: $0 + months) }
    }

    static func month(offset: Int) -> PeriodSelection {
        switch offset {
        case 0:
            return .thisMonth
        case -1:
            return .lastMonth
        default:
            let start = monthStart(offset: offset)
            let end = Calendar.gregorianDays.date(byAdding: DateComponents(month: 1, day: -1), to: start)!
            return .custom(start: start, end: end)
        }
    }

    // Months from the current one, or nil when the period is not exactly one month.
    private var monthOffset: Int? {
        switch self {
        case .thisMonth:
            return 0
        case .lastMonth:
            return -1
        case .all:
            return nil
        case let .custom(start, end):
            let calendar = Calendar.gregorianDays
            let month = calendar.dateInterval(of: .month, for: start)!
            let lastDay = calendar.date(byAdding: .day, value: -1, to: month.end)!
            guard calendar.isDate(start, inSameDayAs: month.start), calendar.isDate(end, inSameDayAs: lastDay) else {
                return nil
            }
            return calendar.dateComponents([.month], from: Self.monthStart(offset: 0), to: month.start).month
        }
    }

    private static func monthStart(offset: Int) -> Date {
        let calendar = Calendar.gregorianDays
        let current = calendar.dateInterval(of: .month, for: .now)!.start
        return calendar.date(byAdding: .month, value: offset, to: current)!
    }
}

extension Calendar {
    /// Gregorian days and months in the device's zone. The API counts in them whatever
    /// calendar the device is set to, so dates and months for it come from this one.
    static var gregorianDays: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.locale = .current
        return calendar
    }
}

/// A calendar month as the API names it, such as "2026-10".
struct CalendarMonth: Hashable, Comparable {
    let year: Int
    let month: Int

    static var current: CalendarMonth {
        let parts = Calendar.gregorianDays.dateComponents([.year, .month], from: .now)
        return CalendarMonth(year: parts.year!, month: parts.month!)
    }

    var value: String {
        String(format: "%04d-%02d", year, month)
    }

    var days: Int {
        Self.calendar.range(of: .day, in: .month, for: start)!.count
    }

    /// The first day at UTC midnight, as the API's days decode.
    var start: Date {
        Self.calendar.date(from: DateComponents(year: year, month: month, day: 1))!
    }

    /// "October 2026".
    var title: String {
        start.formatted(Date.FormatStyle(locale: AppFormatters.displayLocale, timeZone: .gmt).month(.wide).year())
    }

    /// "Oct 2026".
    var abbreviatedTitle: String {
        start.formatted(Date.FormatStyle(locale: AppFormatters.displayLocale, timeZone: .gmt).month(.abbreviated).year())
    }

    /// "Oct".
    var shortTitle: String {
        start.formatted(Date.FormatStyle(locale: AppFormatters.displayLocale, timeZone: .gmt).month(.abbreviated))
    }

    /// The month as a page period, as a ledger opens on it.
    var period: PeriodSelection {
        let current = Self.current
        return .month(offset: (year - current.year) * 12 + month - current.month)
    }

    /// Days that have passed: all of a past month, none of a future one.
    var daysElapsed: Int {
        let current = Self.current
        if self < current {
            return days
        }
        return self > current ? 0 : Calendar.gregorianDays.component(.day, from: .now)
    }

    /// The share of the month that has passed, while it is under way.
    var pace: Double? {
        self == .current ? Double(daysElapsed) / Double(days) : nil
    }

    func adding(_ months: Int) -> CalendarMonth {
        let index = year * 12 + month - 1 + months
        return CalendarMonth(year: index / 12, month: index % 12 + 1)
    }

    func day(_ day: Int) -> Date {
        Self.calendar.date(byAdding: .day, value: day - 1, to: start)!
    }

    static func < (lhs: CalendarMonth, rhs: CalendarMonth) -> Bool {
        (lhs.year, lhs.month) < (rhs.year, rhs.month)
    }

    static let calendar: Calendar = {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = .gmt
        return calendar
    }()
}

extension CalendarMonth {
    /// "2026-10".
    init(_ value: String) {
        self.init(year: Int(value.prefix(4))!, month: Int(value.suffix(2))!)
    }
}

/// The page period as a toolbar menu: step by month, pick a preset, or set a range.
struct PeriodMenu: View {
    @Binding var period: PeriodSelection
    @State private var editingRange = false

    private var picked: Binding<PeriodSelection> {
        Binding(get: { period }, set: { pick($0) })
    }

    var body: some View {
        Menu {
            MonthSteps(title: period.abbreviatedTitle) { months in
                period.stepped(by: months).map(pick)
            } canStep: { months in
                period.stepped(by: months) != nil
            }
            Picker("Period", selection: picked) {
                Text("This Month").tag(PeriodSelection.thisMonth)
                Text("Last Month").tag(PeriodSelection.lastMonth)
                Text("All Time").tag(PeriodSelection.all)
            }
            Button("Custom Range", systemImage: "calendar") {
                editingRange = true
            }
        } label: {
            Label("Period", systemImage: "calendar")
        }
        .sheet(isPresented: $editingRange) {
            PeriodRangeSheet(period: picked)
        }
    }

    private func pick(_ next: PeriodSelection) {
        if next != period {
            period = next
        }
    }
}

/// ‹ Oct 2026 › in one menu row. The menu stays open, so several taps step
/// several months, and the label between the chevrons follows.
struct MonthSteps: View {
    let title: String
    let step: (Int) -> Void
    var canStep: (Int) -> Bool = { _ in true }

    var body: some View {
        ControlGroup {
            button(-1, "chevron.backward")
            Button(title) {}
                .disabled(true)
            button(1, "chevron.forward")
        }
        .menuActionDismissBehavior(.disabled)
    }

    // Menus read the chevrons as "Back" and "Forward" and drop any other label.
    private func button(_ months: Int, _ image: String) -> some View {
        Button {
            step(months)
        } label: {
            Image(systemName: image)
        }
        .disabled(!canStep(months))
    }
}

private struct PeriodRangeSheet: View {
    @Environment(\.dismiss) private var dismiss
    @Binding var period: PeriodSelection
    @State private var start: Date
    @State private var end: Date

    init(period: Binding<PeriodSelection>) {
        _period = period
        let calendar = Calendar.gregorianDays
        let month = calendar.dateInterval(of: .month, for: .now)!
        if case let .custom(start, end) = period.wrappedValue {
            _start = State(initialValue: start)
            _end = State(initialValue: end)
        } else {
            _start = State(initialValue: month.start)
            _end = State(initialValue: calendar.startOfDay(for: .now))
        }
    }

    var body: some View {
        NavigationStack {
            Form {
                DatePicker("Start", selection: $start, displayedComponents: .date)
                DatePicker("End", selection: $end, in: start..., displayedComponents: .date)
            }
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
                        let calendar = Calendar.gregorianDays
                        period = .custom(start: calendar.startOfDay(for: start), end: calendar.startOfDay(for: max(start, end)))
                        dismiss()
                    }
                }
            }
        }
        .presentationDetents([.medium])
    }
}
