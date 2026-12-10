// Owner: A
import SwiftUI

/// The portfolio overview: summary, value chart, allocation, holdings, tags, period and returns.
/// A tab root or a More page; the scope is `model.depotScope`.
struct PortfolioOverviewView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.portfolioNavigator) private var navigator

    @State private var holdings: Loaded<Int?, PortfolioHoldings>?
    // Only whether anything is booked anywhere, for the empty state.
    @State private var hasBookings: Result<Bool, APIErrorInfo>?
    @State private var derived: Loaded<Int?, [PortfolioDerivedEntry]>?
    @State private var performance: Loaded<WindowKey, PortfolioPerformance>?
    @State private var intraday: Loaded<IntradayKey, PortfolioIntraday>?
    @State private var returns: Loaded<Int?, PortfolioReturns>?
    @State private var realized: Loaded<Int?, PortfolioRealizedGains>?
    @State private var cfds: Loaded<Int, PortfolioCfds>?
    @State private var tagTargets: Result<[PortfolioTagTarget], APIErrorInfo>?
    @State private var tagSettings: Result<[PortfolioInstrumentSettings], APIErrorInfo>?
    // Kept while another amount to invest loads, as the web does.
    @State private var tagAllocation: Loaded<Int, PortfolioTagAllocation>?

    @State private var range = PortfolioRangeSelection(.oneYear)
    @State private var chartView = OverviewChartView.value
    @State private var holdingsView = OverviewHoldingsView.open
    @State private var investInput = ""
    @FocusState private var editingInvest: Bool
    @State private var comparing = false
    @State private var compareFailure: String?
    @State private var compared = 0
    @State private var editingTargets = false
    @State private var editingCfd: CfdSheetMode?
    @State private var cfdFee: CfdFeeSheetMode?
    // The missing bookings dismissed on this device, until a new gap appears.
    @AppStorage("portfolio.dismissedGaps") private var dismissedGaps = ""

    /// A result with the request it answers, so one for another scope or range never shows.
    private struct Loaded<Key: Equatable, Value> {
        let key: Key
        let result: Result<Value, APIErrorInfo>
    }

    private struct WindowKey: Equatable {
        let start: Date?
        let end: Date?
        let scope: Int?
    }

    private struct IntradayKey: Equatable {
        let range: IntradayRange
        let scope: Int?
    }

    private var scope: Int? {
        model.depotScope
    }

    private var revision: Int {
        model.portfolio.revision
    }

    private var windowKey: WindowKey {
        let window = range.window()
        return WindowKey(start: window.start, end: window.end, scope: scope)
    }

    /// The intraday request the value chart draws from: 1D and 1W while it shows values.
    private var intradayKey: IntradayKey? {
        guard chartView == .value || range.range == .oneDay, let intraday = range.range.intraday else {
            return nil
        }
        return IntradayKey(range: intraday, scope: scope)
    }

    private var investCents: Int {
        AppFormatters.parseScaled(investInput, places: 2) ?? 0
    }

    var body: some View {
        ScrollViewReader { proxy in
            List {
                content(proxy)
            }
            .refreshable {
                await reload()
            }
            .scrollDismissesKeyboard(.interactively)
            .navigationTitle("Portfolio")
            .navigationSubtitle(subtitle)
            .expensesScreenStyle()
            .toolbar {
                toolbar
            }
        }
        .sheet(isPresented: $comparing) {
            OverviewCompareSheet()
        }
        .sheet(isPresented: $editingTargets) {
            if case .success(let targets) = tagTargets {
                OverviewTargetsSheet(tags: tags, targets: targets)
            }
        }
        .sheet(item: $editingCfd) { mode in
            if let paperDepotID {
                CfdSheet(depotID: paperDepotID, mode: mode)
            }
        }
        .sheet(item: $cfdFee) { mode in
            if let paperDepotID {
                CfdFeeSheet(depotID: paperDepotID, cfds: (try? cfds?.result.get().cfds) ?? [], fee: {
                    if case .view(let fee) = mode {
                        return fee
                    }
                    return nil
                }())
            }
        }
        .failureAlert(AppLanguage.text("Couldn't save the comparison"), message: $compareFailure)
        .sensoryFeedback(.success, trigger: compared)
        .navigationDestination(for: OverviewReturnsRoute.self) { route in
            OverviewReturnsList(route: route)
        }
        .task(id: "\(String(describing: scope))-\(revision)") {
            await loadBase()
        }
        .task(id: "\(String(describing: windowKey))-\(revision)") {
            await loadPerformance()
        }
        .task(id: "\(String(describing: intradayKey))-\(revision)") {
            await loadIntraday()
        }
        .task(id: "\(String(describing: scope))-\(holdingsView)-\(revision)") {
            await loadRealized()
        }
        .task(id: "\(String(describing: paperDepotID))-\(revision)") {
            await loadCfds()
        }
        .task(id: "\(String(describing: scope))-\(investCents)-\(revision)") {
            // Typing an amount waits for a pause before asking where it goes.
            if tagAllocation != nil, tagAllocation?.key != investCents {
                try? await Task.sleep(for: .milliseconds(300))
                guard !Task.isCancelled else {
                    return
                }
            }
            await loadTags()
        }
    }

    // MARK: - States

    @ViewBuilder
    private func content(_ proxy: ScrollViewProxy) -> some View {
        switch state {
        case .loading:
            LoadingStateSection(title: AppLanguage.text("Loading portfolio"))
        case .failed(let error):
            UnavailableStateSection(title: AppLanguage.text("Couldn't load the portfolio"), systemImage: "exclamationmark.triangle", message: error.message) {
                await reload()
            }
        case .empty:
            Section {
                ContentUnavailableView {
                    Label("No bookings yet", systemImage: "chart.pie")
                } actions: {
                    // Borderless, so a tap in the list row runs only the button tapped.
                    VStack(spacing: Spacing.s) {
                        Button("Import Statements") {
                            navigator.importStatements()
                        }
                        Button("Add Booking") {
                            navigator.addBooking()
                        }
                    }
                    .buttonStyle(.borderless)
                }
            }
            .listRowBackground(Color.clear)
        case .loaded(let data):
            loaded(data, proxy: proxy)
        }
    }

    private enum ScreenState {
        case loading
        case failed(APIErrorInfo)
        case empty
        case loaded(PortfolioHoldings)
    }

    private var state: ScreenState {
        // Without the depots, a chosen depot cannot be told from the real ones.
        guard let depots = model.portfolio.depots, let holdings = holdings?.key == scope ? holdings?.result : nil, let hasBookings else {
            return .loading
        }
        switch (depots, holdings, hasBookings) {
        case (.failure(let error), _, _), (_, .failure(let error), _), (_, _, .failure(let error)):
            return .failed(error)
        case (.success, .success(let data), .success(let booked)):
            // A depot from a bank's holdings file alone holds shares without any booking.
            if scope == nil && !booked && data.holdings.isEmpty && data.unpriced.isEmpty {
                return .empty
            }
            return .loaded(data)
        }
    }

    @ViewBuilder
    private func loaded(_ data: PortfolioHoldings, proxy: ScrollViewProxy) -> some View {
        let performance = performanceResult
        OverviewSummarySection(holdings: data, range: range, performance: performance) {
            let wasClosed = holdingsView == .closed
            holdingsView = .open
            Task {
                // From Closed, the unpriced rows appear first.
                if wasClosed {
                    try? await Task.sleep(for: .milliseconds(150))
                }
                withAnimation {
                    proxy.scrollTo(OverviewUnpricedSection.anchor, anchor: .top)
                }
            }
        }
        if missingCount > 0 {
            OverviewMissingSection(count: missingCount, dismiss: dismissGaps) {
                navigator.open(.activity(PortfolioActivityFilter(depotID: scope)))
            }
        }
        OverviewValueSection(
            holdings: data,
            range: $range,
            chartView: $chartView,
            performance: performance,
            intraday: intradayKey.flatMap { key in intraday?.key == key ? intraday?.result : nil },
            loadingIntraday: intradayKey != nil && intraday?.key != intradayKey,
            compareWith: { isin in
                Task {
                    switch await model.savePreferences(PortfolioPreferencesUpdate(benchmarkISIN: .set(isin))) {
                    case .success:
                        compared += 1
                    case .failure(let error):
                        compareFailure = error.message
                    }
                }
            },
            compareOther: { comparing = true }
        )
        OverviewAllocationSection(holdings: data, depots: model.depotList, scope: scope)
        OverviewHoldingsSection(
            holdings: data,
            scope: scope,
            range: range.range,
            rangeGains: (try? performance?.get()).map { Dictionary($0.holdingGains.map { ($0.instrumentID, $0.gainCents) }, uniquingKeysWith: +) },
            view: $holdingsView,
            closed: realized?.key == scope ? realized?.result.map { closedPositions($0.sales, holdings: data) } : nil
        )
        if !data.unpriced.isEmpty && holdingsView == .open {
            OverviewUnpricedSection(unpriced: data.unpriced, scope: scope)
        }
        if let paperDepotID {
            OverviewCfdsSection(
                cfds: cfds?.key == paperDepotID ? cfds?.result : nil,
                edit: { editingCfd = $0 },
                openFee: { cfdFee = $0 }
            )
        }
        if scope == nil, !tags.isEmpty, let allocation = tagAllocation {
            OverviewTagsSection(
                allocation: allocation.result,
                values: Dictionary(data.holdings.map { ($0.instrument.id, $0.valueCents) }, uniquingKeysWith: +),
                investing: investCents > 0 && allocation.key == investCents,
                investInput: $investInput,
                investFocus: $editingInvest,
                canEditTargets: tagTargets.map { (try? $0.get()) != nil } ?? false,
                editTargets: { editingTargets = true }
            )
        }
        // 1D's change is today's change in the summary; a period of daily closes would
        // contradict it.
        if range.range != .oneDay {
            OverviewPeriodSection(performance: performance, range: range)
        }
        OverviewReturnsSection(returns: returns?.key == scope ? returns?.result : nil)
    }

    // MARK: - Toolbar

    @ToolbarContentBuilder
    private var toolbar: some ToolbarContent {
        // While the amount to invest is edited, Done takes the place of the actions.
        if editingInvest {
            ToolbarItem(placement: .topBarTrailing) {
                Button("Done", role: .confirm) {
                    editingInvest = false
                }
            }
        } else {
            actions
        }
    }

    @ToolbarContentBuilder
    private var actions: some ToolbarContent {
        ToolbarItemGroup(placement: .topBarTrailing) {
            if showsScope {
                DepotScopeMenu(depots: model.depotList, scope: Binding(get: { model.depotScope }, set: { model.depotScope = $0 }))
            }
            // An empty portfolio has nothing to hide, and its own Import.
            if !isEmpty {
                Button("Import", systemImage: "square.and.arrow.down") {
                    navigator.importStatements(depotID: scope)
                }
                Menu {
                    HideAmountsButton()
                } label: {
                    Label("More", systemImage: "ellipsis")
                }
            }
        }
    }

    private var isEmpty: Bool {
        if case .empty = state {
            return true
        }
        return false
    }

    // A sole paper depot is reachable only through the scope, also while the real depots are
    // empty, as with a paper depot from a holdings file alone; a chosen depot can always be left.
    private var showsScope: Bool {
        (!isEmpty || model.depotList.contains(where: \.isPaper)) && (DepotScopeMenu.offers(model.depotList) || scope != nil)
    }

    private var subtitle: String {
        guard showsScope else {
            return ""
        }
        return scope.map { model.depotList.depotName($0) } ?? AppLanguage.text("All depots")
    }

    // MARK: - Derived figures

    // The chosen depot while it is a paper one, which can hold CFDs.
    private var paperDepotID: Int? {
        model.depotList.first { $0.id == scope && $0.isPaper }?.id
    }

    private var performanceResult: Result<PortfolioPerformance, APIErrorInfo>? {
        performance?.key == windowKey ? performance?.result : nil
    }

    private var missing: [PortfolioDerivedEntry] {
        guard derived?.key == scope, case .success(let entries) = derived?.result else {
            return []
        }
        return missingBookings(entries)
    }

    private var dismissedIDs: Set<Int> {
        Set(dismissedGaps.split(separator: ",").compactMap { Int($0) })
    }

    private var missingCount: Int {
        let dismissed = dismissedIDs
        return missing.filter { !dismissed.contains($0.id) }.count
    }

    private func dismissGaps() {
        let ids = dismissedIDs.union(missing.map(\.id))
        dismissedGaps = ids.sorted().map(String.init).joined(separator: ",")
    }

    /// Every tag in use or with a target, by name.
    private var tags: [String] {
        let used = (try? tagSettings?.get())?.compactMap(\.tag) ?? []
        let targeted = (try? tagTargets?.get())?.map(\.tag) ?? []
        return Set(used + targeted).sorted { $0.localizedStandardCompare($1) == .orderedAscending }
    }

    // MARK: - Loading

    private func reload() async {
        async let base: Void = loadBase()
        async let performance: Void = loadPerformance()
        async let intraday: Void = loadIntraday()
        async let realized: Void = loadRealized()
        async let tags: Void = loadTags()
        async let cfds: Void = loadCfds()
        _ = await (base, performance, intraday, realized, tags, cfds)
    }

    // Each result lands as it arrives, and only while its scope is still the one shown, so a
    // refresh of another depot never overwrites this one's.
    private func loadBase() async {
        async let holdings: Void = loadHoldings()
        async let derived: Void = loadDerived()
        async let returns: Void = loadReturns()
        _ = await (holdings, derived, returns)
    }

    private func loadHoldings() async {
        let scope = scope
        async let depots: Void = model.loadDepots()
        async let holdings = model.chart { try await $0.portfolioHoldings(depotID: scope, token: $1) }
        async let bookings = model.chart { try await $0.portfolioTransactions(limit: 1, token: $1) }
        let results = await (depots, holdings, bookings)
        guard !Task.isCancelled, scope == self.scope else {
            return
        }
        self.holdings = Loaded(key: scope, result: results.1)
        hasBookings = results.2.map { !$0.isEmpty }
    }

    private func loadDerived() async {
        let scope = scope
        let result = await model.chart { try await $0.portfolioDerivedEntries(depotID: scope, token: $1) }
        if !Task.isCancelled, scope == self.scope {
            derived = Loaded(key: scope, result: result)
        }
    }

    private func loadReturns() async {
        let scope = scope
        let result = await model.chart { try await $0.portfolioReturns(depotID: scope, token: $1) }
        if !Task.isCancelled, scope == self.scope {
            returns = Loaded(key: scope, result: result)
        }
    }

    private func loadPerformance() async {
        let key = windowKey
        let result = await model.chart { try await $0.portfolioPerformance(start: key.start, end: key.end, depotID: key.scope, token: $1) }
        if !Task.isCancelled, key == windowKey {
            performance = Loaded(key: key, result: result)
        }
    }

    private func loadIntraday() async {
        guard let key = intradayKey else {
            return
        }
        let result = await model.chart { try await $0.portfolioIntraday(range: key.range, depotID: key.scope, token: $1) }
        if !Task.isCancelled, key == intradayKey {
            intraday = Loaded(key: key, result: result)
        }
    }

    // Closed positions load once Closed is chosen.
    private func loadRealized() async {
        guard holdingsView == .closed else {
            return
        }
        let scope = scope
        let result = await model.chart { try await $0.portfolioRealizedGains(depotID: scope, token: $1) }
        if !Task.isCancelled, scope == self.scope {
            realized = Loaded(key: scope, result: result)
        }
    }

    private func loadCfds() async {
        guard let depotID = paperDepotID else {
            return
        }
        let result = await model.chart { try await $0.portfolioCfds(depotID: depotID, token: $1) }
        if !Task.isCancelled, depotID == paperDepotID {
            cfds = Loaded(key: depotID, result: result)
        }
    }

    // Tags cover every real depot, so they show only while All depots is chosen.
    private func loadTags() async {
        guard scope == nil else {
            return
        }
        let invest = investCents
        async let targets = model.chart { try await $0.portfolioTagTargets(token: $1) }
        async let settings = model.chart { try await $0.portfolioAllInstrumentSettings(token: $1) }
        async let allocation = model.chart { try await $0.portfolioTagAllocation(investCents: invest, token: $1) }
        let results = await (targets, settings, allocation)
        guard !Task.isCancelled, scope == nil else {
            return
        }
        tagTargets = results.0
        tagSettings = results.1
        // A slow load must not replace the allocation for a newer amount.
        if invest == investCents {
            tagAllocation = Loaded(key: invest, result: results.2)
        }
    }
}

/// Which chart the value card draws.
enum OverviewChartView: Hashable {
    case value
    case `return`
}

enum OverviewHoldingsView: Hashable {
    case open
    case closed
}

/// A security sold off in every depot, with its realized gain.
struct OverviewClosedPosition: Identifiable {
    let instrument: PortfolioInstrument
    let lastSold: Date
    /// Nil once any of its sales has an unknown cost.
    let gainCents: Int?

    var id: Int { instrument.id }
}

/// Securities sold off in every depot, the latest sale first. A position that only left by a
/// transfer out has no sale and is not one.
private func closedPositions(_ sales: [PortfolioRealizedGain], holdings: PortfolioHoldings) -> [OverviewClosedPosition] {
    let open = Set(holdings.holdings.map(\.instrument.id) + holdings.unpriced.map(\.instrument.id))
    var byID: [Int: OverviewClosedPosition] = [:]
    for sale in sales where !open.contains(sale.instrument.id) {
        let entry = byID[sale.instrument.id]
        let gain: Int? = if let entry {
            entry.gainCents.flatMap { total in sale.gainCents.map { total + $0 } }
        } else {
            sale.gainCents
        }
        byID[sale.instrument.id] = OverviewClosedPosition(
            instrument: sale.instrument,
            lastSold: max(entry?.lastSold ?? sale.occurredOn, sale.occurredOn),
            gainCents: gain
        )
    }
    return byID.values.sorted { $0.lastSold > $1.lastSold }
}
