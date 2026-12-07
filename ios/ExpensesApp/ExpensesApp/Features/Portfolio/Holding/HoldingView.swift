// Owner: B
import SwiftUI

/// One security across every real depot (`depotID` nil) or within one depot.
struct HoldingView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.portfolioNavigator) private var navigator

    let instrumentID: Int
    let depotID: Int?

    // The depot the holding was opened in. It belongs to this screen: widening it here leaves
    // the page it came from as it was, as the web keeps it in the holding's own URL.
    @State private var scope: Int?
    @State private var data: Result<HoldingData, APIErrorInfo>?
    @State private var sheet: HoldingSheet?
    @State private var removingPrice: PortfolioManualPrice?
    @State private var failure: String?
    @State private var settingErrors: [HoldingSetting: String] = [:]
    @State private var notesDraft = ""
    @FocusState private var notesFocused: Bool
    @State private var removed = 0
    @State private var showsAllLots = false

    init(instrumentID: Int, depotID: Int?) {
        self.instrumentID = instrumentID
        self.depotID = depotID
        _scope = State(initialValue: depotID)
    }

    private struct LoadKey: Hashable {
        let revision: Int
        let scope: Int?
    }

    /// The scope while its depot exists; a depot that is gone counts as all depots. Until the
    /// depots load, the depot the holding was opened in stands.
    private var shownScope: Int? {
        guard let scope, case .success(let depots) = model.portfolio.depots else {
            return scope
        }
        return depots.contains { $0.id == scope } ? scope : nil
    }

    var body: some View {
        List {
            switch data {
            case nil:
                LoadingStateSection(title: "Loading the holding")
            case .failure(let error) where error.statusCode == 404:
                UnavailableStateSection(title: "This security is not in your portfolio", systemImage: "questionmark.folder")
            case .failure(let error):
                UnavailableStateSection(title: "Couldn't load the holding", systemImage: "exclamationmark.triangle", message: error.message) {
                    await load()
                }
            case .success(let data):
                content(HoldingFacts(data: data, depots: model.depotList, scope: shownScope))
            }
        }
        .refreshable {
            await load()
        }
        .detailTitle(title)
        .navigationBarTitleDisplayMode(.inline)
        .expensesScreenStyle()
        .toolbar {
            toolbar
        }
        .sheet(item: $sheet) { sheet in
            if case .success(let data) = data {
                switch sheet {
                case .price:
                    ManualPriceSheet(instrument: data.history.instrument)
                case .symbol:
                    SymbolSheet(instrument: data.history.instrument)
                case .tag:
                    HoldingTagSheet(current: data.settings.tag) { tag in
                        save(.tag, PortfolioInstrumentSettingsUpdate(tag: .some(tag)))
                    }
                }
            }
        }
        .alert(
            "Remove this price?",
            isPresented: Binding(get: { removingPrice != nil }, set: { if !$0 { removingPrice = nil } }),
            presenting: removingPrice
        ) { price in
            Button("Cancel", role: .cancel) {}
            Button("Remove", role: .destructive) {
                Task { await removePrice(price) }
            }
        } message: { price in
            Text("Your price of \(model.priceString(price.priceMicros)) on \(AppFormatters.portfolioDate(price.priceDate)).")
        }
        .navigationDestination(isPresented: $showsAllLots) {
            if case .success(let data) = data {
                HoldingLotsList(facts: HoldingFacts(data: data, depots: model.depotList, scope: shownScope), depots: model.depotList)
            }
        }
        .failureAlert("Couldn't remove the price", message: $failure)
        .sensoryFeedback(.success, trigger: removed)
        .onChange(of: notesFocused) { _, focused in
            if !focused {
                commitNotes()
            }
        }
        // Back can close the screen before the notes field reports losing focus.
        .onDisappear {
            commitNotes()
        }
        .task(id: LoadKey(revision: model.portfolio.revision, scope: shownScope)) {
            await load()
        }
        .task {
            if model.portfolio.depots == nil {
                await model.loadDepots()
            }
        }
    }

    private var title: String {
        if case .success(let data) = data {
            return data.history.instrument.displayName
        }
        return ""
    }

    @ToolbarContentBuilder
    private var toolbar: some ToolbarContent {
        if notesFocused {
            // While the notes are edited, Done takes the place of the actions.
            ToolbarItem(placement: .topBarTrailing) {
                Button("Done", role: .confirm) {
                    notesFocused = false
                }
            }
        } else if case .success(let data) = data {
            // Opened in one depot, the page can widen to all depots or move to another.
            if depotID != nil, DepotScopeMenu.offers(model.depotList) {
                ToolbarItem(placement: .topBarTrailing) {
                    DepotScopeMenu(depots: model.depotList, scope: $scope)
                }
            }
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    Button("Add Booking", systemImage: "plus") {
                        addBooking(HoldingFacts(data: data, depots: model.depotList, scope: shownScope))
                    }
                    Button("Set Price…", systemImage: "eurosign") {
                        sheet = .price
                    }
                    Button("Change Symbol…", systemImage: "character.cursor.ibeam") {
                        sheet = .symbol
                    }
                    Divider()
                    HideAmountsButton()
                } label: {
                    Label("More Actions", systemImage: "ellipsis")
                }
            }
        }
    }

    @ViewBuilder
    private func content(_ facts: HoldingFacts) -> some View {
        HoldingHeadSection(facts: facts, depotName: shownScope.map { model.depotList.depotName($0) })
        HoldingWarningsSection(facts: facts) {
            navigator.addBooking(.split($0, isin: facts.instrument.isin), preferredDepotID: shownScope)
        } setSymbol: {
            sheet = .symbol
        } setPrice: {
            sheet = .price
        }
        HoldingSummarySection(facts: facts)
        HoldingPriceSection(facts: facts)
        HoldingLotsSection(facts: facts, depots: model.depotList) {
            showsAllLots = true
        }
        HoldingSalesSection(facts: facts) { booking in
            navigator.editBooking(booking)
        }
        HoldingBookingsSection(facts: facts) { booking in
            navigator.editBooking(booking)
        } showAll: {
            navigator.open(.activity(PortfolioActivityFilter(depotID: shownScope, instrumentID: instrumentID)))
        }
        HoldingSecuritySection(
            facts: facts,
            depots: model.depotList,
            errors: settingErrors,
            changeSymbol: { sheet = .symbol },
            setPrice: { sheet = .price },
            removePrice: { removingPrice = $0 },
            chooseTag: { sheet = .tag },
            setFundType: { save(.fundType, PortfolioInstrumentSettingsUpdate(fundType: .some($0))) }
        )
        Section("Notes") {
            TextField("Add notes", text: $notesDraft, axis: .vertical)
                .lineLimit(3...)
                .focused($notesFocused)
                .fieldError(settingErrors[.note])
        }
        .expensesRowBackground()
    }

    // MARK: Actions

    // A new booking starts in an active depot that holds the security, else the likely one.
    private func addBooking(_ facts: HoldingFacts) {
        let active = facts.holding?.accounts.map(\.accountID).first { id in
            model.depotList.contains { $0.id == id && !$0.isArchived }
        }
        navigator.addBooking(
            BookingDraft(depot: active.map(BookingDraft.Depot.id) ?? .likely, isin: facts.instrument.isin),
            preferredDepotID: shownScope
        )
    }

    private func save(_ setting: HoldingSetting, _ update: PortfolioInstrumentSettingsUpdate) {
        settingErrors[setting] = nil
        Task {
            let result = await model.portfolioWrite {
                try await $0.updatePortfolioInstrumentSettings(instrumentID: instrumentID, update, token: $1)
            }
            if case .failure(let error) = result {
                settingErrors[setting] = error.message
            }
        }
    }

    private func commitNotes() {
        guard case .success(let data) = data else {
            return
        }
        let notes = notesDraft.trimmingCharacters(in: .whitespacesAndNewlines)
        notesDraft = notes
        let note = notes.isEmpty ? nil : notes
        if note != data.settings.note || settingErrors[.note] != nil {
            save(.note, PortfolioInstrumentSettingsUpdate(note: .some(note)))
        }
    }

    private func removePrice(_ price: PortfolioManualPrice) async {
        let result = await model.portfolioWrite {
            try await $0.deletePortfolioManualPrice(instrumentID: instrumentID, on: price.priceDate, token: $1)
        }
        switch result {
        case .success:
            removed += 1
        case .failure(let error):
            failure = error.message
        }
    }

    private func load() async {
        let scope = shownScope
        let instrumentID = instrumentID
        async let history = model.chart { try await $0.portfolioPriceHistory(instrumentID: instrumentID, token: $1) }
        async let holdings = model.chart { try await $0.portfolioHoldings(depotID: scope, token: $1) }
        async let bookings = model.chart { try await $0.portfolioTransactions(instrumentID: instrumentID, token: $1) }
        async let realized = model.chart { try await $0.portfolioRealizedGains(depotID: scope, token: $1) }
        async let dividends = model.chart { try await $0.portfolioDividends(depotID: scope, token: $1) }
        async let manualPrices = model.chart { try await $0.portfolioManualPrices(instrumentID: instrumentID, token: $1) }
        async let settings = model.chart { try await $0.portfolioInstrumentSettings(instrumentID: instrumentID, token: $1) }
        let result: Result<HoldingData, APIErrorInfo>
        do throws(APIErrorInfo) {
            result = .success(HoldingData(
                history: try await history.get(),
                holdings: try await holdings.get(),
                bookings: try await bookings.get(),
                realized: try await realized.get(),
                dividends: try await dividends.get(),
                manualPrices: try await manualPrices.get(),
                settings: try await settings.get()
            ))
        } catch {
            result = .failure(error)
        }
        guard !Task.isCancelled else {
            return
        }
        // A failed reload keeps the holding already shown.
        if case .failure = result, case .success = data {
            return
        }
        data = result
        if case .success(let loaded) = result, !notesFocused, settingErrors[.note] == nil {
            notesDraft = loaded.settings.note ?? ""
        }
    }
}

/// Everything the holding shows, as loaded for one scope.
struct HoldingData {
    let history: PortfolioPriceHistory
    let holdings: PortfolioHoldings
    /// The security's bookings in every depot, paper ones too.
    let bookings: [PortfolioTransaction]
    let realized: PortfolioRealizedGains
    let dividends: PortfolioDividends
    /// Newest first.
    let manualPrices: [PortfolioManualPrice]
    let settings: PortfolioInstrumentSettings
}

private enum HoldingSheet: Identifiable {
    case price
    case symbol
    case tag

    var id: Self { self }
}

enum HoldingSetting: Hashable {
    case tag
    case fundType
    case note
}
