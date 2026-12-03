import Foundation

enum AppFormatters {
    static func euros(_ cents: Int, decimals: Bool = true) -> String {
        let amount = NSDecimalNumber(value: Double(cents) / 100.0)
        let formatter = decimals ? currencyFormatter : wholeCurrencyFormatter
        return formatter.string(from: amount) ?? "EUR \(cents)"
    }

    // A sign on either side of zero, as the web shows changes and nets: "+3 050,00 €".
    static func signedEuros(_ cents: Int, decimals: Bool = true) -> String {
        sign(cents) + euros(abs(cents), decimals: decimals)
    }

    /// A true minus or a plus, attached to the figure that follows.
    static func sign(_ cents: Int) -> String {
        cents < 0 ? "\u{2212}" : cents > 0 ? "+" : ""
    }

    /// "43 %": a share as a percent with a no-break space before the sign, as the web
    /// writes it. `fraction` is 0.43 for 43 %.
    static func percent(_ fraction: Double, decimals: Int = 0) -> String {
        let formatter = NumberFormatter()
        formatter.locale = Locale(identifier: "de_DE")
        formatter.numberStyle = .decimal
        formatter.minusSign = "\u{2212}"
        formatter.maximumFractionDigits = decimals
        formatter.minimumFractionDigits = 0
        return (formatter.string(from: NSNumber(value: fraction * 100)) ?? "\(Int((fraction * 100).rounded()))") + "\u{00A0}%"
    }

    /// "25 %": `part` as a whole percent of `whole`.
    static func percent(_ part: Int, of whole: Int) -> String {
        percent(Double(part) / Double(whole))
    }

    /// The window a figure is compared with: "1–2 Nov", "28 Oct–3 Nov", or "Nov" for a
    /// whole month, with the year when it is not the current one. Days decode as UTC
    /// midnight, so they read in UTC.
    static func comparisonWindow(start: Date, end: Date) -> String {
        let calendar = CalendarMonth.calendar
        let currentYear = Calendar.gregorianDays.component(.year, from: .now)
        let first = calendar.dateComponents([.year, .month, .day], from: start)
        let last = calendar.dateComponents([.year, .month, .day], from: end)
        let month = Date.FormatStyle(timeZone: .gmt).month(.abbreviated)
        let year = { (parts: DateComponents) in parts.year == currentYear ? "" : " \(parts.year!)" }
        let monthLength = calendar.range(of: .day, in: .month, for: start)!.count
        if first.year == last.year && first.month == last.month {
            if first.day == 1 && last.day == monthLength {
                return start.formatted(month) + year(first)
            }
            let days = first.day == last.day ? "\(first.day!)" : "\(first.day!)–\(last.day!)"
            return "\(days) \(start.formatted(month))\(year(first))"
        }
        let startYear = first.year == last.year ? "" : year(first)
        return "\(first.day!) \(start.formatted(month))\(startYear)–\(last.day!) \(end.formatted(month))\(year(last))"
    }

    static func amount(_ cents: Int, currencyCode: String) -> String {
        if currencyCode == "EUR" {
            return euros(cents)
        }
        let formatter = NumberFormatter()
        formatter.numberStyle = .currency
        formatter.currencyCode = currencyCode
        formatter.minusSign = "\u{2212}"
        formatter.maximumFractionDigits = 2
        formatter.minimumFractionDigits = 2
        let amount = NSDecimalNumber(value: Double(cents) / 100.0)
        return formatter.string(from: amount) ?? "\(currencyCode) \(cents)"
    }

    static func day(_ date: Date) -> String {
        date.formatted(date: .abbreviated, time: .omitted)
    }

    /// "Today", "Yesterday", or "Thu 22 Oct" for a booking day, with the year outside the
    /// current one. Days decode as UTC midnight, so they format in UTC.
    static func bookingDay(_ date: Date) -> String {
        let day = localDay(date)
        if Calendar.current.isDateInToday(day) {
            return "Today"
        }
        if Calendar.current.isDateInYesterday(day) {
            return "Yesterday"
        }
        let style = Date.FormatStyle(timeZone: .gmt).weekday(.abbreviated).day().month(.abbreviated)
        let year = Calendar(identifier: .gregorian).dateComponents(in: .gmt, from: date).year
        return date.formatted(year == Calendar.gregorianDays.component(.year, from: .now) ? style : style.year())
    }

    /// "Today, 14:32", "Yesterday, 14:32", or "Thu 22 Oct, 20:15".
    static func occurred(_ date: Date) -> String {
        let calendar = Calendar.current
        let time = date.formatted(date: .omitted, time: .shortened)
        if calendar.isDateInToday(date) {
            return "Today, \(time)"
        }
        if calendar.isDateInYesterday(date) {
            return "Yesterday, \(time)"
        }
        let style = Date.FormatStyle().weekday(.abbreviated).day().month(.abbreviated)
        let sameYear = calendar.isDate(date, equalTo: .now, toGranularity: .year)
        return "\(date.formatted(sameYear ? style : style.year())), \(time)"
    }

    /// A day that decoded as UTC midnight, as noon of the same calendar day in `timeZone`,
    /// the device's unless given.
    static func localDay(_ utcDay: Date, in timeZone: TimeZone = .current) -> Date {
        let parts = Calendar(identifier: .gregorian).dateComponents(in: .gmt, from: utcDay)
        return Calendar.gregorianDays.date(from: DateComponents(timeZone: timeZone, year: parts.year, month: parts.month, day: parts.day, hour: 12))!
    }

    /// "12,34" for an amount field: the locale's decimal separator and no grouping.
    static func amountInput(_ cents: Int) -> String {
        (Double(cents) / 100).formatted(.number.precision(.fractionLength(2)).grouping(.never))
    }

    /// Accepts "12,34", "12.34", and "1 234,56"; nil for anything else.
    static func parseAmountCents(_ raw: String) -> Int? {
        let normalized = raw.filter { !$0.isWhitespace && $0 != "€" }.replacingOccurrences(of: ",", with: ".")
        // A third decimal, as in "12,345", is no cent amount to round.
        guard normalized.wholeMatch(of: #/\d*\.?\d{0,2}/#) != nil, let value = Double(normalized), value.isFinite, value >= 0 else {
            return nil
        }
        return Int(exactly: (value * 100).rounded())
    }

    /// "22 Oct", with the year outside the current one.
    static func shortDay(_ date: Date) -> String {
        let style = Date.FormatStyle().day().month(.abbreviated)
        let sameYear = Calendar.current.isDate(date, equalTo: .now, toGranularity: .year)
        return date.formatted(sameYear ? style : style.year())
    }

    /// "2026-10-22T20:15:00", the wall-clock time in `timeZone` as the server stores it.
    static func isoDateTime(_ date: Date, in timeZone: TimeZone = .current) -> String {
        date.formatted(Date.ISO8601FormatStyle(timeZone: timeZone).year().month().day().time(includingFractionalSeconds: false))
    }

    /// "2026-10-22" for a calendar day in the device's time zone.
    static func isoDay(_ date: Date) -> String {
        isoDay(date, in: .current)
    }

    /// "2026-10-22" for a calendar day in `timeZone`.
    static func isoDay(_ date: Date, in timeZone: TimeZone) -> String {
        date.formatted(Date.ISO8601FormatStyle(timeZone: timeZone).year().month().day())
    }

    static func dateTime(_ date: Date) -> String {
        dateTime(date, in: .current)
    }

    static func dateTime(_ date: Date, in timeZone: TimeZone) -> String {
        date.formatted(Date.FormatStyle(date: .abbreviated, time: .shortened, timeZone: timeZone))
    }

    static func time(_ date: Date) -> String {
        date.formatted(date: .omitted, time: .shortened)
    }

    // Euros read "1 234,56 €" and "−4,20 €" on every device, as the web and the Assistant's
    // text write them. The spaces don't break, so an amount stays on one line inside
    // wrapping text.
    private static let currencyFormatter: NumberFormatter = {
        let formatter = NumberFormatter()
        formatter.locale = Locale(identifier: "de_DE")
        formatter.numberStyle = .currency
        formatter.currencyCode = "EUR"
        formatter.currencyGroupingSeparator = "\u{00A0}"
        formatter.minusSign = "\u{2212}"
        formatter.maximumFractionDigits = 2
        formatter.minimumFractionDigits = 2
        return formatter
    }()

    private static let wholeCurrencyFormatter: NumberFormatter = {
        let formatter = NumberFormatter()
        formatter.locale = Locale(identifier: "de_DE")
        formatter.numberStyle = .currency
        formatter.currencyCode = "EUR"
        formatter.currencyGroupingSeparator = "\u{00A0}"
        formatter.minusSign = "\u{2212}"
        formatter.maximumFractionDigits = 0
        // Halves round away from zero, as the web's Intl formatting does.
        formatter.roundingMode = .halfUp
        return formatter
    }()
}
