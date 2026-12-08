import Foundation
import Observation
import UIKit

/// The portfolio state several pages share, kept for the session. Each page loads and keeps
/// its own data and reloads it when `revision` changes.
@MainActor
@Observable
final class PortfolioState {
    /// Bumped by every saved portfolio change, as the web refreshes every portfolio query
    /// after one. Pages key their loads on it: `.task(id: model.portfolio.revision)`.
    private(set) var revision: Int
    /// Every depot, archived and paper ones too. Nil until the first load.
    private(set) var depots: Result<[PortfolioAccount], APIErrorInfo>?
    /// The depot the overview and a holding cover, nil for All depots (every real depot).
    /// Read it through `AppModel.depotScope`, which drops a depot that no longer exists.
    var scope: Int?
    private var logos: [Int: UIImage] = [:]
    private var lookupRefresh: Task<Void, Never>?
    // Counts depot loads, so one that finishes after a later one is dropped.
    fileprivate var depotLoads = 0

    /// A new session's state starts past the last session's revision, so pages still on
    /// screen load again for it.
    init(after previous: PortfolioState? = nil) {
        revision = (previous?.revision ?? 0) + 1
    }

    /// Marks a saved change. `lookingUp` refreshes again a few times while the server looks
    /// up a new security or fetches the prices a backdated booking needs, as the web does.
    func changed(lookingUp: Bool = false) {
        revision += 1
        guard lookingUp else {
            return
        }
        lookupRefresh?.cancel()
        lookupRefresh = Task { [weak self] in
            var waited = 0
            for delay in [3, 10, 30] {
                try? await Task.sleep(for: .seconds(delay - waited))
                waited = delay
                guard !Task.isCancelled else {
                    return
                }
                self?.revision += 1
            }
        }
    }

    fileprivate func setDepots(_ result: Result<[PortfolioAccount], APIErrorInfo>) {
        // A failed reload keeps the depots already shown.
        if case .failure = result, case .success = depots {
            return
        }
        depots = result
    }

    /// Puts a saved depot in the list at once, before the reload confirms it.
    fileprivate func saved(_ depot: PortfolioAccount) {
        guard case .success(var list) = depots else {
            return
        }
        if let index = list.firstIndex(where: { $0.id == depot.id }) {
            list[index] = depot
        } else {
            list.append(depot)
        }
        depots = .success(list)
    }

    fileprivate func deleted(_ id: Int) {
        if case .success(let list) = depots {
            depots = .success(list.filter { $0.id != id })
        }
    }

    fileprivate func logo(_ id: Int) -> UIImage? {
        logos[id]
    }

    fileprivate func setLogo(_ image: UIImage, for id: Int) {
        logos[id] = image
    }
}

extension AppModel {
    /// Every depot once loaded, else none.
    var depotList: [PortfolioAccount] {
        if case .success(let depots) = portfolio.depots {
            return depots
        }
        return []
    }

    /// The depot scope of the overview and holdings: nil for All depots. A depot that is gone
    /// counts as none.
    var depotScope: Int? {
        get {
            guard let scope = portfolio.scope, depotList.contains(where: { $0.id == scope }) else {
                return nil
            }
            return scope
        }
        set {
            portfolio.scope = newValue
        }
    }

    func loadDepots() async {
        // A load that a later one, or another session, overtook is dropped.
        let state = portfolio
        state.depotLoads += 1
        let load = state.depotLoads
        let result = await chart { try await $0.portfolioAccounts(token: $1) }
        if state === portfolio, load == state.depotLoads {
            state.setDepots(result)
        }
    }

    /// A portfolio write: on success every portfolio page reloads. `lookingUp` for a change
    /// that makes the server look up a security or fetch prices after it answers, such as a
    /// booking with a new security or an earlier date.
    func portfolioWrite<Response>(
        lookingUp: Bool = false,
        _ operation: (ExpensesAPIClient, String) async throws -> Response
    ) async -> Result<Response, APIErrorInfo> {
        let result = await perform(operation)
        if case .success = result {
            portfolio.changed(lookingUp: lookingUp)
        }
        return result
    }

    /// Adds a depot (`id` nil) or saves one, then reloads the depots.
    func saveDepot(id: Int?, _ body: PortfolioAccountRequest) async -> Result<PortfolioAccount, APIErrorInfo> {
        let result = await portfolioWrite { client, token in
            if let id {
                try await client.updatePortfolioAccount(id: id, body: body, token: token)
            } else {
                try await client.createPortfolioAccount(body, token: token)
            }
        }
        if case .success(let depot) = result {
            portfolio.saved(depot)
        }
        await loadDepots()
        return result
    }

    func setDepotArchived(id: Int, archived: Bool) async -> Result<PortfolioAccount, APIErrorInfo> {
        let result = await portfolioWrite { client, token in
            archived
                ? try await client.archivePortfolioAccount(id: id, token: token)
                : try await client.restorePortfolioAccount(id: id, token: token)
        }
        if case .success(let depot) = result {
            portfolio.saved(depot)
        }
        await loadDepots()
        return result
    }

    /// Refused while the depot has bookings.
    func deleteDepot(id: Int) async -> Result<Void, APIErrorInfo> {
        let result = await portfolioWrite { try await $0.deletePortfolioAccount(id: id, token: $1) }
        if case .success = result {
            portfolio.deleted(id)
        }
        await loadDepots()
        return result
    }

    /// Saves module, tab bar or comparison choices; the tabs follow the saved modules.
    func savePreferences(_ update: PortfolioPreferencesUpdate) async -> Result<PortfolioPreferences, APIErrorInfo> {
        let userID = currentUser?.id
        let result = await portfolioWrite(lookingUp: update.benchmarkISIN != nil) {
            try await $0.savePortfolioPreferences(update, token: $1)
        }
        // A session that changed meanwhile keeps its own preferences.
        if case .success(let saved) = result, identity?.user?.id == userID {
            if update.expensesEnabled != nil || update.portfolioEnabled != nil {
                // A module change made since sign-up replaces a choice still waiting to save.
                UserDefaults.standard.removeObject(forKey: ExpensesAppStorage.pendingModulesKey)
            }
            identity?.user?.expensesEnabled = saved.expensesEnabled
            identity?.user?.portfolioEnabled = saved.portfolioEnabled
            identity?.user?.phoneTabs = saved.phoneTabs
        }
        return result
    }

    /// The company logo of an instrument with `hasLogo`, kept in memory for the session.
    func instrumentLogo(_ instrument: PortfolioInstrument) async -> UIImage? {
        if let cached = portfolio.logo(instrument.id) {
            return cached
        }
        guard instrument.hasLogo,
              case .success(let data) = await chart({ try await $0.portfolioInstrumentLogo(instrumentID: instrument.id, token: $1) }),
              let image = UIImage(data: data) else {
            return nil
        }
        portfolio.setLogo(image, for: instrument.id)
        return image
    }
}

// MARK: - Rules shared by the portfolio pages (the web's app/portfolio.ts)

extension PortfolioInstrument {
    /// The security's name, or its ISIN until a lookup finds one.
    var displayName: String {
        name ?? isin
    }

    /// The security's palette slot (1–8), the same on every page; two may share one.
    var slot: Int {
        (id - 1) % 8 + 1
    }

    /// Owes a Vorabpauschale and takes a fund type: an ETF, a fund, or a security of unknown kind.
    var holdsFundType: Bool {
        kind == nil || kind == .etf || kind == .fund
    }
}

extension Array where Element == PortfolioAccount {
    func depot(_ id: Int) -> PortfolioAccount? {
        first { $0.id == id }
    }

    /// A depot's name wherever it is named; a paper depot says so: "Ideas (paper)".
    func depotName(_ id: Int) -> String {
        guard let depot = depot(id) else {
            return AppLanguage.text("Depot")
        }
        return depot.isPaper ? "\(depot.name) (paper)" : depot.name
    }

    /// Active depots first, archived ones last, each in the server's order.
    var archivedLast: [PortfolioAccount] {
        filter { !$0.isArchived } + filter(\.isArchived)
    }

    /// The depot a new booking or import most likely goes to: `preferred` (such as the depot a
    /// list is filtered to) while it is active, else the latest booking's while it is an active
    /// real depot, else the first of those. A paper depot is only ever chosen on purpose.
    func likelyDepot(bookings: [PortfolioTransaction], preferred: Int? = nil) -> Int? {
        let active = filter { !$0.isArchived }
        if let preferred, active.contains(where: { $0.id == preferred }) {
            return preferred
        }
        let real = active.filter { !$0.isPaper }
        let latest = bookings.first?.accountID
        return real.first { $0.id == latest }?.id ?? real.first?.id
    }
}

extension PortfolioTransaction {
    /// A booking's name in a list: its security, or for a fee or tax without one, its depot.
    func title(depots: [PortfolioAccount]) -> String {
        instrument?.displayName ?? depots.depotName(accountID)
    }
}

/// The securities the bookings name, by name; also those sold off, which holdings leave out.
func bookedInstruments(_ bookings: [PortfolioTransaction]) -> [PortfolioInstrument] {
    var byID: [Int: PortfolioInstrument] = [:]
    for booking in bookings {
        if let instrument = booking.instrument {
            byID[instrument.id] = instrument
        }
    }
    return byID.values.sorted { $0.displayName.localizedStandardCompare($1.displayName) == .orderedAscending }
}

/// The derived entries that ask for a booking: all but starting balances, which a holdings
/// file explains.
func missingBookings(_ entries: [PortfolioDerivedEntry]) -> [PortfolioDerivedEntry] {
    entries.filter { $0.reason != .startingBalance }
}

extension PortfolioHolding {
    /// The price change since the price before, as a fraction of the earlier value. Nil for a
    /// stale price, whose change is not today's.
    var dayChangeFraction: Double? {
        guard let change = dayChangeCents, !price.stale else {
            return nil
        }
        let before = valueCents - change
        return before > 0 ? Double(change) / Double(before) : nil
    }
}

/// Names the day of a price change: "today", or "on 6 Nov" for the latest price's day, such as
/// before the market opens.
func changeDay(_ priceDays: [Date]) -> String {
    guard let latest = priceDays.max(), latest != PortfolioDay.today else {
        return AppLanguage.text("today")
    }
    return AppLanguage.text("on \(AppFormatters.portfolioShortDate(latest))")
}

/// A figure that leaves out holdings without any price says so: "Excludes 1 unpriced holding".
func unpricedText(_ count: Int) -> String {
    count == 1 ? AppLanguage.text("Excludes 1 unpriced holding") : AppLanguage.text("Excludes \(count.formatted(.number.locale(AppLanguage.locale))) unpriced holdings")
}

/// A realized total leaves out sales of shares never booked: "Leaves out 1 sale with unknown cost".
func unknownCostText(_ count: Int) -> String {
    count == 1 ? AppLanguage.text("Leaves out 1 sale with unknown cost") : AppLanguage.text("Leaves out \(count) sales with unknown cost")
}

/// The comparison ETFs on offer. Each is accumulating, so its price includes its dividends.
struct BenchmarkPreset: Identifiable {
    let isin: String
    let label: String
    var id: String { isin }

    static let all = [
        BenchmarkPreset(isin: "IE00B4L5Y983", label: AppLanguage.text("MSCI World (EUNL)")),
        BenchmarkPreset(isin: "IE00B6R52259", label: AppLanguage.text("MSCI ACWI (IUSQ)")),
        BenchmarkPreset(isin: "IE00B5BMR087", label: "S&P 500 (SXR8)"),
        BenchmarkPreset(isin: "DE0005933931", label: AppLanguage.text("DAX (EXS1)")),
        BenchmarkPreset(isin: "IE00B53L3W79", label: AppLanguage.text("EURO STOXX 50 (SXRT)")),
    ]

    /// The comparison security's name in a legend: its preset label, else its own name.
    static func name(_ instrument: PortfolioInstrument) -> String {
        all.first { $0.isin == instrument.isin }?.label ?? instrument.displayName
    }
}

// MARK: - Ranges (the web's portfolio-ranges.ts)

/// The portfolio's chart ranges. 1D and 1W draw delayed intraday points, the others daily
/// values; the overview's value also takes a custom window.
enum PortfolioRange: String, CaseIterable, Identifiable, Hashable {
    case oneDay = "1d"
    case oneWeek = "1w"
    case oneMonth = "1m"
    case yearToDate = "ytd"
    case oneYear = "1y"
    case max
    case custom

    var id: String { rawValue }

    /// The ranges without Custom, as the holding's price chart offers them.
    static let chartRanges: [PortfolioRange] = [.oneDay, .oneWeek, .oneMonth, .yearToDate, .oneYear, .max]

    var label: String {
        switch self {
        case .oneDay: AppLanguage.text("1D")
        case .oneWeek: AppLanguage.text("1W")
        case .oneMonth: AppLanguage.text("1M")
        case .yearToDate: AppLanguage.text("YTD")
        case .oneYear: AppLanguage.text("1Y")
        case .max: AppLanguage.text("Max")
        case .custom: AppLanguage.text("Custom")
        }
    }

    /// The intraday request of 1D and 1W; nil for the daily ranges.
    var intraday: IntradayRange? {
        switch self {
        case .oneDay: .oneDay
        case .oneWeek: .fiveDays
        default: nil
        }
    }

    /// The day whose close the range compares with, a change "since" that day. Nil for Max
    /// and Custom.
    func base(today: Date = PortfolioDay.today) -> Date? {
        let calendar = CalendarMonth.calendar
        let parts = calendar.dateComponents([.year, .month, .day], from: today)
        // The same day of an earlier month, or its last day when that month is shorter.
        func shifted(months: Int = 0, years: Int = 0) -> Date {
            let month = CalendarMonth(year: parts.year!, month: parts.month!).adding(-months - years * 12)
            return month.day(Swift.min(parts.day!, month.days))
        }
        switch self {
        case .oneDay: return PortfolioDay.adding(days: -1, to: today)
        case .oneWeek: return PortfolioDay.adding(days: -7, to: today)
        case .oneMonth: return shifted(months: 1)
        case .yearToDate: return calendar.date(from: DateComponents(year: parts.year! - 1, month: 12, day: 31))
        case .oneYear: return shifted(years: 1)
        case .max, .custom: return nil
        }
    }
}

/// A chosen range with its custom window. Custom days are API days (UTC midnight).
struct PortfolioRangeSelection: Hashable {
    var range: PortfolioRange
    var customStart: Date?
    var customEnd: Date?

    init(_ range: PortfolioRange, customStart: Date? = nil, customEnd: Date? = nil) {
        self.range = range
        self.customStart = customStart
        self.customEnd = customEnd
    }

    /// The days the range covers, as `/performance` takes them: from `start` (nil for all
    /// time) to `end` (nil for today). A custom window defaults to this year so far; days in
    /// the wrong order swap, and none passes today.
    func window(today: Date = PortfolioDay.today) -> (start: Date?, end: Date?) {
        guard range == .custom else {
            return (range.base(today: today).map { PortfolioDay.adding(days: 1, to: $0) }, nil)
        }
        let yearStart = CalendarMonth.calendar.date(from: DateComponents(year: PortfolioDay.year(today), month: 1, day: 1))!
        let first = Swift.min(customStart ?? yearStart, today)
        let last = Swift.min(customEnd ?? today, today)
        let (start, end) = first <= last ? (first, last) : (last, first)
        return (start, end == today ? nil : end)
    }

    /// The day a range's change counts from, as Gain and Period name it ("since 6 Dec 2025"):
    /// the range's base, or `first`, the day the scope's figures start (`/performance`'s
    /// `start`), when that is later. Nil for a custom window, which names both its days.
    func sinceDay(first: Date, today: Date = PortfolioDay.today) -> Date? {
        guard range != .custom else {
            return nil
        }
        return first == window(today: today).start ? range.base(today: today) : first
    }
}

/// At most about `max` of the points, evenly spaced, always with the last and those `keep`
/// names, so long ranges stay light to draw and every drawn point is a real one.
func thinned<Point>(_ points: [Point], max: Int = 600, keep: (Int) -> Bool = { _ in false }) -> [Point] {
    guard points.count > max else {
        return points
    }
    let step = (points.count + max - 1) / max
    return points.enumerated().filter { index, _ in
        index % step == 0 || index == points.count - 1 || keep(index)
    }.map(\.element)
}
