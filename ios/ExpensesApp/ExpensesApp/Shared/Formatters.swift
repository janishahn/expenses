import Foundation

enum AppLanguage: String {
    case system, english = "en", german = "de"

    static let preferenceKey = "expenses.language"

    private static var selected: Self {
        UserDefaults.standard.string(forKey: preferenceKey).flatMap(Self.init(rawValue:)) ?? .system
    }

    static var code: String {
        selected == .system ? (Bundle.main.preferredLocalizations.first ?? "en") : selected.rawValue
    }

    static var locale: Locale {
        selected == .system ? .current : Locale(identifier: code == "de" ? "de_DE" : "en_GB")
    }

    private static let englishBundle = Bundle(url: Bundle.main.bundleURL.appendingPathComponent("en.lproj"))
    private static let germanBundle = Bundle(url: Bundle.main.bundleURL.appendingPathComponent("de.lproj"))

    static func text(_ value: String.LocalizationValue) -> String {
        String(localized: value, bundle: bundle, locale: locale)
    }

    static var bundle: Bundle {
        switch selected {
        case .system: .main
        case .english: englishBundle ?? .main
        case .german: germanBundle ?? .main
        }
    }
}

enum AppFormatters {
    static var displayLocale: Locale { AppLanguage.locale }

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
        let month = Date.FormatStyle(locale: AppFormatters.displayLocale, timeZone: .gmt).month(.abbreviated)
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

    static func list(_ parts: [String]) -> String {
        let formatter = ListFormatter()
        formatter.locale = displayLocale
        return formatter.string(from: parts) ?? parts.joined(separator: ", ")
    }

    static func day(_ date: Date) -> String {
        date.formatted(Date.FormatStyle(date: .abbreviated, locale: displayLocale))
    }

    /// "Today", "Yesterday", or "Thu 22 Oct" for a booking day, with the year outside the
    /// current one. Days decode as UTC midnight, so they format in UTC.
    static func bookingDay(_ date: Date) -> String {
        let day = localDay(date)
        if Calendar.current.isDateInToday(day) {
            return AppLanguage.text("Today")
        }
        if Calendar.current.isDateInYesterday(day) {
            return AppLanguage.text("Yesterday")
        }
        let style = Date.FormatStyle(locale: AppFormatters.displayLocale, timeZone: .gmt).weekday(.abbreviated).day().month(.abbreviated)
        let year = Calendar(identifier: .gregorian).dateComponents(in: .gmt, from: date).year
        return date.formatted(year == Calendar.gregorianDays.component(.year, from: .now) ? style : style.year())
    }

    /// "Today, 14:32", "Yesterday, 14:32", or "Thu 22 Oct, 20:15".
    static func occurred(_ date: Date) -> String {
        let calendar = Calendar.current
        let time = date.formatted(Date.FormatStyle(time: .shortened, locale: displayLocale))
        if calendar.isDateInToday(date) {
            return AppLanguage.text("Today, \(time)")
        }
        if calendar.isDateInYesterday(date) {
            return AppLanguage.text("Yesterday, \(time)")
        }
        let style = Date.FormatStyle(locale: AppFormatters.displayLocale).weekday(.abbreviated).day().month(.abbreviated)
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
        (Double(cents) / 100).formatted(.number.locale(AppLanguage.locale).precision(.fractionLength(2)).grouping(.never))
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
        let style = Date.FormatStyle(locale: AppFormatters.displayLocale).day().month(.abbreviated)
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
        date.formatted(Date.FormatStyle(date: .abbreviated, time: .shortened, locale: AppFormatters.displayLocale, timeZone: timeZone))
    }

    static func time(_ date: Date) -> String {
        date.formatted(Date.FormatStyle(time: .shortened, locale: displayLocale))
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

// MARK: - Portfolio

extension AppFormatters {
    /// Shares from units of 1e-8, exact: "217,6971", "1 200", "0,00125".
    static func shares(_ quantityE8: Int) -> String {
        let magnitude = quantityE8.magnitude
        let whole = Int(magnitude / 100_000_000)
        let fraction = magnitude % 100_000_000
        var text = groupedInteger(whole)
        if fraction > 0 {
            let digits = String(fraction)
            let padded = String(repeating: "0", count: 8 - digits.count) + digits
            text += "," + padded.replacing(/0+$/, with: "")
        }
        return (quantityE8 < 0 ? "\u{2212}" : "") + text
    }

    /// A price per share from micros (1e-6 €), exact with at least two decimals:
    /// "104,82 €", "0,3125 €".
    static func price(_ priceMicros: Int) -> String {
        let magnitude = priceMicros.magnitude
        let cents = magnitude / 10_000
        let rest = magnitude % 10_000
        var extra = ""
        if rest > 0 {
            let digits = String(rest)
            extra = (String(repeating: "0", count: 4 - digits.count) + digits).replacing(/0+$/, with: "")
        }
        let euros = groupedInteger(Int(cents / 100))
        let decimals = String(format: "%02d", Int(cents % 100))
        return (priceMicros < 0 ? "\u{2212}" : "") + "\(euros),\(decimals)\(extra)\u{00A0}€"
    }

    /// A change as a signed percent to one decimal, as returns and price changes read:
    /// "+0,6 %", "−1,2 %", "0,0 %". `fraction` is 0.006 for 0,6 %.
    static func percentChange(_ fraction: Double) -> String {
        let rounded = (fraction * 1000).rounded() / 10
        return sign(rounded) + tenths(abs(rounded)) + "\u{00A0}%"
    }

    /// A share of a whole as a percent: "43 %", and "<1 %" for a share that is not zero
    /// but rounds to it.
    static func share(_ fraction: Double) -> String {
        let percent = fraction * 100
        if percent > 0 && percent.rounded() == 0 {
            return "<1\u{00A0}%"
        }
        return self.percent(fraction)
    }

    /// A difference of two percentages in percentage points: "+5,0 pp", "−23,2 pp".
    /// `points` is 5.0 for 5 points.
    static func points(_ points: Double) -> String {
        let rounded = (points * 10).rounded() / 10
        return sign(rounded) + tenths(abs(rounded)) + "\u{00A0}pp"
    }

    /// A published rate as given, such as the Basiszins or a tax rate: "3,20 %", "26,375 %".
    static func rate(_ ratio: Double) -> String {
        let formatter = NumberFormatter()
        formatter.locale = Locale(identifier: "de_DE")
        formatter.numberStyle = .decimal
        formatter.minimumFractionDigits = 2
        formatter.maximumFractionDigits = 3
        return (formatter.string(from: NSNumber(value: ratio * 100)) ?? "\(ratio * 100)") + "\u{00A0}%"
    }

    /// A split's ratio: "4:1".
    static func splitRatio(numerator: Int, denominator: Int) -> String {
        "\(numerator):\(denominator)"
    }

    /// "6 Dec 2025": an API day (UTC midnight), always with its year.
    static func portfolioDate(_ day: Date) -> String {
        "\(dayMonth(day)) \(CalendarMonth.calendar.component(.year, from: day))"
    }

    /// "6 Nov", with the year outside the current one: an API day (UTC midnight).
    static func portfolioShortDate(_ day: Date) -> String {
        let year = CalendarMonth.calendar.component(.year, from: day)
        return year == Calendar.gregorianDays.component(.year, from: .now) ? dayMonth(day) : "\(dayMonth(day)) \(year)"
    }

    /// "6 Dec" for an API day, whatever the device's region writes, as the web names days.
    private static func dayMonth(_ day: Date) -> String {
        day.formatted(Date.FormatStyle(locale: displayLocale, timeZone: .gmt).day().month(.abbreviated))
    }

    /// A window in words: "from 3 Mar 2026 to 9 Apr 2026", or "on 3 Mar 2026" for one day.
    static func fromTo(_ start: Date, _ end: Date) -> String {
        start == end ? AppLanguage.text("on \(portfolioDate(start))") : AppLanguage.text("from \(portfolioDate(start)) to \(portfolioDate(end))")
    }

    /// A window as one label: "1 – 20 Apr 2026", "28 Mar – 3 Apr 2026",
    /// "28 Dec 2025 – 3 Jan 2026".
    static func dateRange(_ start: Date, _ end: Date) -> String {
        let calendar = CalendarMonth.calendar
        let first = calendar.dateComponents([.year, .month], from: start)
        let last = calendar.dateComponents([.year, .month], from: end)
        let tail = portfolioDate(end)
        if start == end {
            return tail
        }
        if first.year != last.year {
            return "\(portfolioDate(start)) – \(tail)"
        }
        if first.month != last.month {
            return "\(dayMonth(start)) – \(tail)"
        }
        return "\(calendar.component(.day, from: start)) – \(tail)"
    }

    /// A quote's time on the device's clock: "15:42".
    static func clockTime(_ date: Date) -> String {
        date.formatted(Date.FormatStyle(locale: Locale(identifier: "de_DE")).hour(.twoDigits(amPM: .omitted)).minute(.twoDigits))
    }

    /// An intraday point's time: "Fri 6 Sep, 14:20".
    static func pointTime(_ date: Date) -> String {
        "\(date.formatted(Date.FormatStyle(locale: AppFormatters.displayLocale).weekday(.abbreviated).day().month(.abbreviated))), \(clockTime(date))"
    }

    /// Units of 10^-places as a field value that `parseScaled` reads back the same:
    /// "1234,5678" for shares (8 places) or a price (6 places).
    static func scaledInput(_ units: Int, places: Int) -> String {
        let digits = String(units.magnitude)
        let padded = String(repeating: "0", count: max(0, places + 1 - digits.count)) + digits
        let whole = padded.dropLast(places)
        let fraction = String(padded.suffix(places)).replacing(/0+$/, with: "")
        return (units < 0 ? "-" : "") + whole + (fraction.isEmpty ? "" : ",\(fraction)")
    }

    /// A non-negative decimal typed by the user as an integer of `places` decimal places,
    /// exactly: "238,15" with 6 places is 238150000. With both marks the last is the decimal
    /// mark ("1.234,56", "1,234.56"); a lone comma is a decimal mark, and so is a lone dot
    /// unless it reads as grouping ("1.500"), which is ambiguous and refused. Nil when the
    /// text is no such number or has more decimals than `places`.
    static func parseScaled(_ raw: String, places: Int) -> Int? {
        var text = raw.filter { !$0.isWhitespace && $0 != "€" }
        let comma = text.lastIndex(of: ",")
        let dot = text.lastIndex(of: ".")
        if let comma, let dot, dot > comma {
            text = text.replacingOccurrences(of: ",", with: "")
        } else if comma != nil {
            text = text.replacingOccurrences(of: ".", with: "").replacingOccurrences(of: ",", with: ".")
        } else if text.wholeMatch(of: /\d{1,3}(\.\d{3})+/) != nil {
            return nil
        }
        guard let match = text.wholeMatch(of: /(\d+)(?:\.(\d*))?/) else {
            return nil
        }
        let fraction = String(match.output.2 ?? "")
        guard fraction.count <= places else {
            return nil
        }
        return Int(String(match.output.1) + fraction.padding(toLength: places, withPad: "0", startingAt: 0))
    }

    /// Like `parseAmountCents`, also reading a leading minus, as a tax refund is typed.
    static func parseSignedAmountCents(_ raw: String) -> Int? {
        let trimmed = raw.trimmingCharacters(in: .whitespaces)
        if let first = trimmed.first, first == "-" || first == "\u{2212}" {
            return parseAmountCents(String(trimmed.dropFirst())).map { -$0 }
        }
        return parseAmountCents(trimmed)
    }

    /// Shares × price in cents, rounded half up. The product passes Int64, so it is taken
    /// in 128 bits.
    static func marketValueCents(quantityE8: Int, priceMicros: Int) -> Int {
        Int((Int128(quantityE8) * Int128(priceMicros) + 500_000_000_000) / 1_000_000_000_000)
    }

    private static func groupedInteger(_ value: Int) -> String {
        let formatter = NumberFormatter()
        formatter.locale = Locale(identifier: "de_DE")
        formatter.numberStyle = .decimal
        formatter.groupingSeparator = "\u{00A0}"
        formatter.maximumFractionDigits = 0
        return formatter.string(from: NSNumber(value: value)) ?? String(value)
    }

    private static func tenths(_ value: Double) -> String {
        let formatter = NumberFormatter()
        formatter.locale = Locale(identifier: "de_DE")
        formatter.numberStyle = .decimal
        formatter.groupingSeparator = "\u{00A0}"
        formatter.minimumFractionDigits = 1
        formatter.maximumFractionDigits = 1
        return formatter.string(from: NSNumber(value: value)) ?? String(value)
    }

    private static func sign(_ value: Double) -> String {
        value < 0 ? "\u{2212}" : value > 0 ? "+" : ""
    }
}

/// API days are calendar days that decode as UTC midnight. These convert them for requests,
/// date pickers and day arithmetic.
enum PortfolioDay {
    /// "2026-12-06", as a request sends a day.
    static func iso(_ day: Date) -> String {
        AppFormatters.isoDay(day, in: .gmt)
    }

    /// The day in an API string, such as "2026-12-06".
    static func date(_ iso: String) -> Date? {
        let parts = iso.split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3 else {
            return nil
        }
        return CalendarMonth.calendar.date(from: DateComponents(year: parts[0], month: parts[1], day: parts[2]))
    }

    /// Today on the device's calendar, as an API day.
    static var today: Date {
        fromLocal(.now)
    }

    /// The calendar day a date picker shows, as an API day.
    static func fromLocal(_ date: Date) -> Date {
        let parts = Calendar.gregorianDays.dateComponents([.year, .month, .day], from: date)
        return CalendarMonth.calendar.date(from: parts)!
    }

    /// An API day as a date a picker shows on the same calendar day.
    static func toLocal(_ day: Date) -> Date {
        AppFormatters.localDay(day)
    }

    static func adding(days: Int = 0, to day: Date) -> Date {
        CalendarMonth.calendar.date(byAdding: .day, value: days, to: day)!
    }

    static func year(_ day: Date) -> Int {
        CalendarMonth.calendar.component(.year, from: day)
    }
}
