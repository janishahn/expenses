import SwiftUI

struct PortfolioOverviewView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.portfolioNavigator) private var navigator
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    @State private var shown: Page?
    @State private var next: Page?
    @State private var hasBookings: Result<Bool, APIErrorInfo>?
    @State private var tagTargets: Result<[PortfolioTagTarget], APIErrorInfo>?
    @State private var tagSettings: Result<[PortfolioInstrumentSettings], APIErrorInfo>?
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
    @AppStorage("portfolio.dismissedGaps") private var dismissedGaps = ""

    private struct Loaded<Key: Equatable, Value> {
        let key: Key
        let result: Result<Value, APIErrorInfo>
    }

    private struct WindowKey: Equatable {
        let start: Date?
        let end: Date?
    }

    private struct Page {
        let scope: Int?
        var holdings: Result<PortfolioHoldings, APIErrorInfo>?
        var derived: Result<[PortfolioDerivedEntry], APIErrorInfo>?
        var performance: Loaded<WindowKey, PortfolioPerformance>?
        var intraday: Loaded<IntradayRange, PortfolioIntraday>?
        var returns: Result<PortfolioReturns, APIErrorInfo>?
        var realized: Result<PortfolioRealizedGains, APIErrorInfo>?
        var cfds: Result<PortfolioCfds, APIErrorInfo>?
    }

    private var scope: Int? {
        model.depotScope
    }

    private var shownScope: Int? {
        if let shown {
            return shown.scope
        }
        return scope
    }

    private var revision: Int {
        model.portfolio.revision
    }

    private var windowKey: WindowKey {
        let window = range.window()
        return WindowKey(start: window.start, end: window.end)
    }

    private var intradayRange: IntradayRange? {
        chartView == .value || range.range == .oneDay ? range.range.intraday : nil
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
            .portfolioSubtitle(subtitle)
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
            if let paperDepotID = paperDepotID(shownScope) {
                CfdSheet(depotID: paperDepotID, mode: mode)
            }
        }
        .sheet(item: $cfdFee) { mode in
            if let paperDepotID = paperDepotID(shownScope) {
                CfdFeeSheet(depotID: paperDepotID, cfds: (try? shown?.cfds?.get().cfds) ?? [], fee: {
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
        .task(id: "\(String(describing: scope))-\(String(describing: windowKey))-\(revision)") {
            await loadPerformance()
        }
        .task(id: "\(String(describing: scope))-\(String(describing: intradayRange))-\(revision)") {
            await loadIntraday()
        }
        .task(id: "\(String(describing: scope))-\(holdingsView)-\(revision)") {
            await loadRealized()
        }
        .task(id: "\(String(describing: paperDepotID(scope)))-\(revision)") {
            await loadCfds()
        }
        .task(id: "\(String(describing: scope))-\(investCents)-\(revision)") {
            if tagAllocation != nil, tagAllocation?.key != investCents {
                try? await Task.sleep(for: .milliseconds(300))
                guard !Task.isCancelled else {
                    return
                }
            }
            await loadTags()
        }
    }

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
                    VStack(spacing: Spacing.s) {
                        Button("Import Statements") {
                            navigator.importStatements(depotID: scope)
                        }
                        Button("Add Booking") {
                            navigator.addBooking(preferredDepotID: scope)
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
        guard let depots = model.portfolio.depots, let holdings = shown?.holdings, let hasBookings else {
            return .loading
        }
        switch (depots, holdings, hasBookings) {
        case (.failure(let error), _, _), (_, .failure(let error), _), (_, _, .failure(let error)):
            return .failed(error)
        case (.success, .success(let data), .success(let booked)):
            if shownScope == nil && !booked && data.holdings.isEmpty && data.unpriced.isEmpty {
                return .empty
            }
            return .loaded(data)
        }
    }

    @ViewBuilder
    private func loaded(_ data: PortfolioHoldings, proxy: ScrollViewProxy) -> some View {
        let scope = shownScope
        let performance = shown?.performance?.key == windowKey ? shown?.performance?.result : nil
        let intraday = shown?.intraday?.key == intradayRange ? shown?.intraday?.result : nil
        OverviewSummarySection(holdings: data, range: range, performance: performance) {
            let wasClosed = holdingsView == .closed
            holdingsView = .open
            Task {
                if wasClosed {
                    try? await Task.sleep(for: .milliseconds(150))
                }
                withAnimation(reduceMotion ? nil : .default) {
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
            latest: try? shown?.performance?.result.get(),
            intraday: intraday,
            loadingIntraday: intradayRange != nil && intraday == nil,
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
            closed: shown?.realized?.map { closedPositions($0.sales, holdings: data) }
        )
        if !data.unpriced.isEmpty && holdingsView == .open {
            OverviewUnpricedSection(unpriced: data.unpriced, scope: scope)
        }
        if paperDepotID(scope) != nil {
            OverviewCfdsSection(
                cfds: shown?.cfds,
                edit: { editingCfd = $0 },
                openFee: { cfdFee = $0 }
            )
            .disabled(scope != self.scope)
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
        if range.range != .oneDay {
            OverviewPeriodSection(performance: performance, latest: try? shown?.performance?.result.get(), range: range)
        }
        OverviewReturnsSection(returns: shown?.returns)
    }

    @ToolbarContentBuilder
    private var toolbar: some ToolbarContent {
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
                DepotScopeMenu(depots: model.depotList, scope: Bindable(model).depotScope)
            }
            if !isEmpty {
                Button("Add Booking", systemImage: "plus") {
                    navigator.addBooking(preferredDepotID: scope)
                }
                Menu {
                    Button("Import Statements", systemImage: "square.and.arrow.down") {
                        navigator.importStatements(depotID: scope)
                    }
                    Divider()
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

    private var showsScope: Bool {
        (!isEmpty || model.depotList.contains(where: \.isPaper)) && (DepotScopeMenu.offers(model.depotList) || scope != nil)
    }

    private var subtitle: String {
        shownScope.map { model.depotList.depotName($0) } ?? AppLanguage.text("All depots")
    }

    private func paperDepotID(_ scope: Int?) -> Int? {
        model.depotList.first { $0.id == scope && $0.isPaper }?.id
    }

    private var missing: [PortfolioDerivedEntry] {
        guard case .success(let entries) = shown?.derived else {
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

    private var tags: [String] {
        let used = (try? tagSettings?.get())?.compactMap(\.tag) ?? []
        let targeted = (try? tagTargets?.get())?.map(\.tag) ?? []
        return Set(used + targeted).sorted { $0.localizedStandardCompare($1) == .orderedAscending }
    }

    private func reload() async {
        async let base: Void = loadBase()
        async let performance: Void = loadPerformance()
        async let intraday: Void = loadIntraday()
        async let realized: Void = loadRealized()
        async let tags: Void = loadTags()
        async let cfds: Void = loadCfds()
        _ = await (base, performance, intraday, realized, tags, cfds)
    }

    private func loadBase() async {
        async let holdings: Void = loadHoldings()
        async let returns: Void = loadReturns()
        _ = await (holdings, returns)
    }

    private func store(_ scope: Int?, _ change: (inout Page) -> Void) {
        if var page = shown, page.scope == scope {
            change(&page)
            shown = page
            return
        }
        var page = Page(scope: scope)
        if let next, next.scope == scope {
            page = next
        }
        change(&page)
        next = page
    }

    private func loadHoldings() async {
        let scope = scope
        async let depots: Void = model.loadDepots()
        async let holdings = model.chart { try await $0.portfolioHoldings(depotID: scope, token: $1) }
        async let derived = model.chart { try await $0.portfolioDerivedEntries(depotID: scope, token: $1) }
        async let bookings = model.chart { try await $0.portfolioTransactions(limit: 1, token: $1) }
        let results = await (depots, holdings, derived, bookings)
        guard !Task.isCancelled, scope == self.scope else {
            return
        }
        hasBookings = results.3.map { !$0.isEmpty }
        store(scope) {
            $0.holdings = results.1
            $0.derived = results.2
        }
        if let next, next.scope == scope {
            shown = next
            self.next = nil
        }
    }

    private func loadReturns() async {
        let scope = scope
        let result = await model.chart { try await $0.portfolioReturns(depotID: scope, token: $1) }
        if !Task.isCancelled, scope == self.scope {
            store(scope) { $0.returns = result }
        }
    }

    private func loadPerformance() async {
        let scope = scope
        let key = windowKey
        let result = await model.chart { try await $0.portfolioPerformance(start: key.start, end: key.end, depotID: scope, token: $1) }
        if !Task.isCancelled, scope == self.scope, key == windowKey {
            store(scope) { $0.performance = Loaded(key: key, result: result) }
        }
    }

    private func loadIntraday() async {
        guard let range = intradayRange else {
            return
        }
        let scope = scope
        let result = await model.chart { try await $0.portfolioIntraday(range: range, depotID: scope, token: $1) }
        if !Task.isCancelled, scope == self.scope, range == intradayRange {
            store(scope) { $0.intraday = Loaded(key: range, result: result) }
        }
    }

    private func loadRealized() async {
        guard holdingsView == .closed else {
            return
        }
        let scope = scope
        let result = await model.chart { try await $0.portfolioRealizedGains(depotID: scope, token: $1) }
        if !Task.isCancelled, scope == self.scope {
            store(scope) { $0.realized = result }
        }
    }

    private func loadCfds() async {
        guard let depotID = paperDepotID(scope) else {
            return
        }
        let result = await model.chart { try await $0.portfolioCfds(depotID: depotID, token: $1) }
        if !Task.isCancelled, depotID == scope {
            store(depotID) { $0.cfds = result }
        }
    }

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
        if invest == investCents {
            tagAllocation = Loaded(key: invest, result: results.2)
        }
    }
}

enum OverviewChartView: Hashable {
    case value
    case `return`
}

enum OverviewHoldingsView: Hashable {
    case open
    case closed
}

struct OverviewClosedPosition: Identifiable {
    let instrument: PortfolioInstrument
    let lastSold: Date
    let gainCents: Int?

    var id: Int { instrument.id }
}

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
