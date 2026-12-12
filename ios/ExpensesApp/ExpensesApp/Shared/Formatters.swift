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

    static func signedEuros(_ cents: Int, decimals: Bool = true) -> String {
        sign(cents) + euros(abs(cents), decimals: decimals)
    }

    static func sign(_ cents: Int) -> String {
        cents < 0 ? "\u{2212}" : cents > 0 ? "+" : ""
    }

    static func percent(_ fraction: Double, decimals: Int = 0) -> String {
        let formatter = percentFormatters.indices.contains(decimals) ? percentFormatters[decimals] : percentFormatter(decimals)
        return (formatter.string(from: NSNumber(value: fraction * 100)) ?? "\(Int((fraction * 100).rounded()))") + "\u{00A0}%"
    }

    private static let percentFormatters = (0...2).map(percentFormatter)

    private static func percentFormatter(_ decimals: Int) -> NumberFormatter {
        let formatter = NumberFormatter()
        formatter.locale = Locale(identifier: "de_DE")
        formatter.numberStyle = .decimal
        formatter.minusSign = "\u{2212}"
        formatter.maximumFractionDigits = decimals
        formatter.minimumFractionDigits = 0
        return formatter
    }

    static func percent(_ part: Int, of whole: Int) -> String {
        percent(Double(part) / Double(whole))
    }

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

    static func localDay(_ utcDay: Date, in timeZone: TimeZone = .current) -> Date {
        let parts = Calendar(identifier: .gregorian).dateComponents(in: .gmt, from: utcDay)
        return Calendar.gregorianDays.date(from: DateComponents(timeZone: timeZone, year: parts.year, month: parts.month, day: parts.day, hour: 12))!
    }

    static func amountInput(_ cents: Int) -> String {
        (Double(cents) / 100).formatted(.number.locale(AppLanguage.locale).precision(.fractionLength(2)).grouping(.never))
    }

    static func parseAmountCents(_ raw: String) -> Int? {
        let normalized = raw.filter { !$0.isWhitespace && $0 != "€" }.replacingOccurrences(of: ",", with: ".")
        guard normalized.wholeMatch(of: #/\d*\.?\d{0,2}/#) != nil, let value = Double(normalized), value.isFinite, value >= 0 else {
            return nil
        }
        return Int(exactly: (value * 100).rounded())
    }

    static func shortDay(_ date: Date) -> String {
        let style = Date.FormatStyle(locale: AppFormatters.displayLocale).day().month(.abbreviated)
        let sameYear = Calendar.current.isDate(date, equalTo: .now, toGranularity: .year)
        return date.formatted(sameYear ? style : style.year())
    }

    static func isoDateTime(_ date: Date, in timeZone: TimeZone = .current) -> String {
        date.formatted(Date.ISO8601FormatStyle(timeZone: timeZone).year().month().day().time(includingFractionalSeconds: false))
    }

    static func isoDay(_ date: Date) -> String {
        isoDay(date, in: .current)
    }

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
        formatter.roundingMode = .halfUp
        return formatter
    }()
}

extension AppFormatters {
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

    static func currencySymbol(_ code: String) -> String {
        ["EUR": "€", "USD": "$", "HKD": "HK$", "GBP": "£"][code] ?? code
    }

    static func price(_ priceMicros: Int, currency: String = "EUR") -> String {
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
        return (priceMicros < 0 ? "\u{2212}" : "") + "\(euros),\(decimals)\(extra)\u{00A0}\(currencySymbol(currency))"
    }

    static func percentChange(_ fraction: Double) -> String {
        let rounded = (fraction * 1000).rounded() / 10
        return sign(rounded) + tenths(abs(rounded)) + "\u{00A0}%"
    }

    static func share(_ fraction: Double) -> String {
        let percent = fraction * 100
        if percent > 0 && percent.rounded() == 0 {
            return "<1\u{00A0}%"
        }
        return self.percent(fraction)
    }

    static func points(_ points: Double) -> String {
        let rounded = (points * 10).rounded() / 10
        return sign(rounded) + tenths(abs(rounded)) + "\u{00A0}pp"
    }

    static func splitRatio(numerator: Int, denominator: Int) -> String {
        "\(numerator):\(denominator)"
    }

    static func portfolioDate(_ day: Date) -> String {
        "\(dayMonth(day)) \(CalendarMonth.calendar.component(.year, from: day))"
    }

    static func portfolioShortDate(_ day: Date) -> String {
        let year = CalendarMonth.calendar.component(.year, from: day)
        return year == Calendar.gregorianDays.component(.year, from: .now) ? dayMonth(day) : "\(dayMonth(day)) \(year)"
    }

    private static func dayMonth(_ day: Date) -> String {
        day.formatted(Date.FormatStyle(locale: displayLocale, timeZone: .gmt).day().month(.abbreviated))
    }

    static func fromTo(_ start: Date, _ end: Date) -> String {
        start == end ? AppLanguage.text("on \(portfolioDate(start))") : AppLanguage.text("from \(portfolioDate(start)) to \(portfolioDate(end))")
    }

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

    static func clockTime(_ date: Date) -> String {
        date.formatted(Date.FormatStyle(locale: Locale(identifier: "de_DE")).hour(.twoDigits(amPM: .omitted)).minute(.twoDigits))
    }

    static func pointTime(_ date: Date) -> String {
        "\(date.formatted(Date.FormatStyle(locale: AppFormatters.displayLocale).weekday(.abbreviated).day().month(.abbreviated))), \(clockTime(date))"
    }

    static func scaledInput(_ units: Int, places: Int) -> String {
        let digits = String(units.magnitude)
        let padded = String(repeating: "0", count: max(0, places + 1 - digits.count)) + digits
        let whole = padded.dropLast(places)
        let fraction = String(padded.suffix(places)).replacing(/0+$/, with: "")
        return (units < 0 ? "-" : "") + whole + (fraction.isEmpty ? "" : ",\(fraction)")
    }

    static func parseScaled(_ raw: String, places: Int) -> Int? {
        var text = raw.filter { !$0.isWhitespace && $0 != "€" }
        let comma = text.lastIndex(of: ",")
        let dot = text.lastIndex(of: ".")
        if let comma, let dot {
            if dot > comma {
                guard text.wholeMatch(of: /\d{1,3}(,\d{3})+\.\d*/) != nil else { return nil }
                text = text.replacingOccurrences(of: ",", with: "")
            } else {
                guard text.wholeMatch(of: /\d{1,3}(\.\d{3})+,\d*/) != nil else { return nil }
                text = text.replacingOccurrences(of: ".", with: "").replacingOccurrences(of: ",", with: ".")
            }
        } else if comma != nil {
            text = text.replacingOccurrences(of: ",", with: ".")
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

    static func parseSignedAmountCents(_ raw: String) -> Int? {
        let trimmed = raw.trimmingCharacters(in: .whitespaces)
        if let first = trimmed.first, first == "-" || first == "\u{2212}" {
            return parseAmountCents(String(trimmed.dropFirst())).map { -$0 }
        }
        return parseAmountCents(trimmed)
    }

    static func marketValueCents(quantityE8: Int, priceMicros: Int) -> Int {
        Int((Int128(quantityE8) * Int128(priceMicros) + 500_000_000_000) / 1_000_000_000_000)
    }

    private static let integerFormatter = groupedFormatter(decimals: 0)
    private static let tenthsFormatter = groupedFormatter(decimals: 1)

    private static func groupedFormatter(decimals: Int) -> NumberFormatter {
        let formatter = NumberFormatter()
        formatter.locale = Locale(identifier: "de_DE")
        formatter.numberStyle = .decimal
        formatter.groupingSeparator = "\u{00A0}"
        formatter.maximumFractionDigits = decimals
        formatter.minimumFractionDigits = decimals
        return formatter
    }

    private static func groupedInteger(_ value: Int) -> String {
        integerFormatter.string(from: NSNumber(value: value)) ?? String(value)
    }

    private static func tenths(_ value: Double) -> String {
        tenthsFormatter.string(from: NSNumber(value: value)) ?? String(value)
    }

    private static func sign(_ value: Double) -> String {
        value < 0 ? "\u{2212}" : value > 0 ? "+" : ""
    }
}

enum PortfolioDay {
    static func iso(_ day: Date) -> String {
        AppFormatters.isoDay(day, in: .gmt)
    }

    static func date(_ iso: String) -> Date? {
        let parts = iso.split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3 else {
            return nil
        }
        return CalendarMonth.calendar.date(from: DateComponents(year: parts[0], month: parts[1], day: parts[2]))
    }

    static var today: Date {
        fromLocal(.now)
    }

    static func fromLocal(_ date: Date) -> Date {
        let parts = Calendar.gregorianDays.dateComponents([.year, .month, .day], from: date)
        return CalendarMonth.calendar.date(from: parts)!
    }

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
