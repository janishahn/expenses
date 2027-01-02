import Foundation
import Observation
import UIKit

@MainActor
@Observable
final class PortfolioState {
    private(set) var revision: Int
    private(set) var depots: Result<[PortfolioAccount], APIErrorInfo>?
    var scope: Int?
    private var logos: [Int: UIImage] = [:]
    private var refreshWatch: Task<Void, Never>?
    fileprivate var depotLoads = 0

    init(after previous: PortfolioState? = nil) {
        revision = (previous?.revision ?? 0) + 1
    }

    func changed() {
        revision += 1
    }

    fileprivate func watchRefresh(_ refreshing: @escaping @MainActor () async -> Bool?) {
        refreshWatch?.cancel()
        refreshWatch = Task { [weak self] in
            var failures = 0
            repeat {
                try? await Task.sleep(for: .seconds(2))
                guard !Task.isCancelled, self != nil else {
                    return
                }
                guard let busy = await refreshing() else {
                    failures += 1
                    continue
                }
                guard busy else {
                    break
                }
                failures = 0
            } while failures < 5
            self?.revision += 1
        }
    }

    fileprivate func setDepots(_ result: Result<[PortfolioAccount], APIErrorInfo>) {
        if case .failure = result, case .success = depots {
            return
        }
        depots = result
    }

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
    var depotList: [PortfolioAccount] {
        if case .success(let depots) = portfolio.depots {
            return depots
        }
        return []
    }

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

    @discardableResult
    func loadDepots() async -> Result<[PortfolioAccount], APIErrorInfo> {
        let state = portfolio
        state.depotLoads += 1
        let load = state.depotLoads
        let result = await chart { try await $0.portfolioAccounts(token: $1) }
        if state === portfolio, load == state.depotLoads {
            state.setDepots(result)
        }
        return result
    }

    func portfolioWrite<Response>(
        lookingUp: Bool = false,
        _ operation: (ExpensesAPIClient, String) async throws -> Response
    ) async -> Result<Response, APIErrorInfo> {
        let result = await perform(operation)
        if case .success = result {
            portfolioChanged(lookingUp: lookingUp)
        }
        return result
    }

    func portfolioChanged(lookingUp: Bool = false) {
        portfolio.changed()
        guard lookingUp else {
            return
        }
        portfolio.watchRefresh { [weak self] in
            guard let self, case .success(let busy) = await chart({ try await $0.portfolioRefreshing(token: $1) }) else {
                return nil
            }
            return busy
        }
    }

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

    func deleteDepot(id: Int) async -> Result<Void, APIErrorInfo> {
        let result = await portfolioWrite { try await $0.deletePortfolioAccount(id: id, token: $1) }
        if case .success = result {
            portfolio.deleted(id)
        }
        await loadDepots()
        return result
    }

    func savePreferences(_ update: PortfolioPreferencesUpdate) async -> Result<PortfolioPreferences, APIErrorInfo> {
        let userID = currentUser?.id
        let result = await portfolioWrite(lookingUp: update.benchmarkISIN != nil) {
            try await $0.savePortfolioPreferences(update, token: $1)
        }
        if case .success(let saved) = result, identity?.user?.id == userID {
            if update.expensesEnabled != nil || update.portfolioEnabled != nil {
                UserDefaults.standard.removeObject(forKey: ExpensesAppStorage.pendingModulesKey)
            }
            identity?.user?.expensesEnabled = saved.expensesEnabled
            identity?.user?.portfolioEnabled = saved.portfolioEnabled
            identity?.user?.phoneTabs = saved.phoneTabs
        }
        return result
    }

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

extension PortfolioInstrument {
    var displayName: String {
        name ?? isin
    }

    var slot: Int {
        (id - 1) % 8 + 1
    }
}

extension Array where Element == PortfolioAccount {
    func depot(_ id: Int) -> PortfolioAccount? {
        first { $0.id == id }
    }

    func depotName(_ id: Int) -> String {
        guard let depot = depot(id) else {
            return AppLanguage.text("Depot")
        }
        return depot.isPaper ? "\(depot.name) (paper)" : depot.name
    }

    var archivedLast: [PortfolioAccount] {
        filter { !$0.isArchived } + filter(\.isArchived)
    }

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
    func title(depots: [PortfolioAccount]) -> String {
        instrument?.displayName ?? depots.depotName(accountID)
    }
}

func bookedInstruments(_ bookings: [PortfolioTransaction]) -> [PortfolioInstrument] {
    var byID: [Int: PortfolioInstrument] = [:]
    for booking in bookings {
        if let instrument = booking.instrument {
            byID[instrument.id] = instrument
        }
    }
    return byID.values.sorted { $0.displayName.localizedStandardCompare($1.displayName) == .orderedAscending }
}

func missingBookings(_ entries: [PortfolioDerivedEntry]) -> [PortfolioDerivedEntry] {
    entries.filter { $0.reason != .startingBalance }
}

extension PortfolioHolding {
    var dayChangeFraction: Double? {
        guard let change = dayChangeCents, !price.stale else {
            return nil
        }
        let before = valueCents - change
        return before > 0 ? Double(change) / Double(before) : nil
    }
}

func changeDay(_ priceDays: [Date]) -> String {
    guard let latest = priceDays.max(), latest != PortfolioDay.today else {
        return AppLanguage.text("today")
    }
    return AppLanguage.text("on \(AppFormatters.portfolioShortDate(latest))")
}

func unpricedText(_ count: Int) -> String {
    count == 1 ? AppLanguage.text("Excludes 1 unpriced holding") : AppLanguage.text("Excludes \(count.formatted(.number.locale(AppLanguage.locale))) unpriced holdings")
}

func unknownCostText(_ count: Int) -> String {
    count == 1 ? AppLanguage.text("Leaves out 1 sale with unknown cost") : AppLanguage.text("Leaves out \(count) sales with unknown cost")
}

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

    static func name(_ instrument: PortfolioInstrument) -> String {
        all.first { $0.isin == instrument.isin }?.label ?? instrument.displayName
    }
}

enum PortfolioRange: String, CaseIterable, Identifiable, Hashable {
    case oneDay = "1d"
    case oneWeek = "1w"
    case oneMonth = "1m"
    case yearToDate = "ytd"
    case oneYear = "1y"
    case max
    case custom

    var id: String { rawValue }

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

    var intraday: IntradayRange? {
        switch self {
        case .oneDay: .oneDay
        case .oneWeek: .fiveDays
        default: nil
        }
    }

    func base(today: Date = PortfolioDay.today) -> Date? {
        let calendar = CalendarMonth.calendar
        let parts = calendar.dateComponents([.year, .month, .day], from: today)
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

struct PortfolioRangeSelection: Hashable {
    var range: PortfolioRange
    var customStart: Date?
    var customEnd: Date?

    init(_ range: PortfolioRange, customStart: Date? = nil, customEnd: Date? = nil) {
        self.range = range
        self.customStart = customStart
        self.customEnd = customEnd
    }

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

    func sinceDay(first: Date, today: Date = PortfolioDay.today) -> Date? {
        guard range != .custom else {
            return nil
        }
        return first == window(today: today).start ? range.base(today: today) : first
    }
}

func thinned<Point>(_ points: [Point], max: Int = 600, keep: (Int) -> Bool = { _ in false }) -> [Point] {
    guard points.count > max else {
        return points
    }
    let step = (points.count + max - 1) / max
    return points.enumerated().filter { index, _ in
        index % step == 0 || index == points.count - 1 || keep(index)
    }.map(\.element)
}
