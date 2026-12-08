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
    // The holding as loaded for one scope; its figures and depot name always go together.
    @State private var data: Result<HoldingData, APIErrorInfo>?
    // Tag, fund type, notes and own prices, which load and retry on their own.
    @State private var extras: Result<HoldingExtras, APIErrorInfo>?
    @State private var sheet: HoldingSheet?
    @State private var removingPrice: PortfolioManualPrice?
    @State private var failure: String?
    @State private var settingErrors: [HoldingSetting: String] = [:]
    @State private var notesDraft = ""
    // The notes last sent, until a reload shows them saved; nil when none is on its way.
    @State private var sentNote: String??
    @FocusState private var notesFocused: Bool
    @State private var removed = 0
    @State private var editingTER = false
    @State private var terDraft = ""
    @State private var showsAllLots = false
    // Pull to refresh also reloads the intraday prices.
    @State private var refreshes = 0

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
                content(HoldingFacts(data: data))
            }
        }
        .refreshable {
            refreshes += 1
            async let extras: Void = loadExtras()
            await load()
            await extras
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
                    ManualPriceSheet(
                        instrument: data.history.instrument,
                        lastPriceMicros: HoldingFacts(data: data).holding?.price.priceMicros ?? data.history.prices.last?.priceMicros
                    )
                case .symbol:
                    SymbolSheet(instrument: data.history.instrument)
                case .tag:
                    HoldingTagSheet(current: (try? extras?.get())?.settings.tag) { tag in
                        await saveSetting(PortfolioInstrumentSettingsUpdate(tag: .some(tag)))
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
            Text("Your price of \(privatePrice(price.priceMicros, hidden: model.amountsHidden)) on \(AppFormatters.portfolioDate(price.priceDate)).")
        }
        .alert("TER", isPresented: $editingTER) {
            TextField("0,2", text: $terDraft)
                .keyboardType(.decimalPad)
                .accessibilityLabel("TER in percent")
            Button("Cancel", role: .cancel) {}
            Button("Save") {
                saveTER()
            }
        }
        .navigationDestination(isPresented: $showsAllLots) {
            if case .success(let data) = data {
                HoldingLotsList(facts: HoldingFacts(data: data), depots: data.depots)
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
        .task(id: model.portfolio.revision) {
            await loadExtras()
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
                    Button("Add Booking…", systemImage: "plus") {
                        addBooking(HoldingFacts(data: data))
                    }
                    // A new booking starts in the shown depot, so it waits for that depot's holding.
                    .disabled(data.scope != shownScope)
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
        HoldingHeadSection(facts: facts, depotName: facts.data.scope.map { facts.data.depots.depotName($0) })
        HoldingWarningsSection(facts: facts) {
            navigator.addBooking(.split($0, isin: facts.instrument.isin), preferredDepotID: facts.data.scope)
        } setSymbol: {
            sheet = .symbol
        } setPrice: {
            sheet = .price
        }
        // Until the chosen depot's holding loads, actions for the depot shown wait.
        .disabled(facts.data.scope != shownScope)
        HoldingSummarySection(facts: facts)
        HoldingPriceSection(facts: facts, refreshes: refreshes)
        HoldingLotsSection(facts: facts, depots: facts.data.depots) {
            showsAllLots = true
        }
        HoldingSalesSection(facts: facts) { booking in
            navigator.editBooking(booking)
        }
        HoldingBookingsSection(facts: facts) { booking in
            navigator.editBooking(booking)
        } showAll: {
            navigator.open(.activity(PortfolioActivityFilter(depotID: facts.data.scope, instrumentID: instrumentID)))
        }
        .disabled(facts.data.scope != shownScope)
        HoldingSecuritySection(
            facts: facts,
            extras: extras,
            errors: settingErrors,
            retryExtras: { await loadExtras() },
            changeSymbol: { sheet = .symbol },
            setPrice: { sheet = .price },
            removePrice: { removingPrice = $0 },
            chooseTag: { sheet = .tag },
            setFundType: { type in
                settingErrors[.fundType] = nil
                Task {
                    settingErrors[.fundType] = await saveSetting(PortfolioInstrumentSettingsUpdate(fundType: .some(type)))
                }
            },
            editTER: {
                terDraft = ((try? extras?.get())?.settings.terE5).map { AppFormatters.scaledInput($0, places: 3) } ?? ""
                editingTER = true
            }
        )
        // The notes wait for the security's settings; a failed load says so in Security.
        if case .success = extras {
            Section("Notes") {
                TextField("Add notes", text: $notesDraft, axis: .vertical)
                    .lineLimit(3...)
                    .focused($notesFocused)
                    .onChange(of: notesDraft) {
                        // The server counts code points, so a flag emoji counts as two.
                        if notesDraft.unicodeScalars.count > 2000 {
                            var scalars = 0
                            notesDraft = String(notesDraft.prefix { character in
                                scalars += character.unicodeScalars.count
                                return scalars <= 2000
                            })
                        }
                    }
                    .fieldError(settingErrors[.note])
            }
            .expensesRowBackground()
        }
    }

    // MARK: Actions

    // A new booking starts in an active depot that holds the security, else the likely one.
    private func addBooking(_ facts: HoldingFacts) {
        let active = facts.holding?.accounts.map(\.accountID).first { id in
            facts.data.depots.contains { $0.id == id && !$0.isArchived }
        }
        navigator.addBooking(
            BookingDraft(depot: active.map(BookingDraft.Depot.id) ?? .likely, isin: facts.instrument.isin),
            preferredDepotID: facts.data.scope
        )
    }

    // A percent with up to three decimals, as TER × 10^5; an empty field clears it.
    private func saveTER() {
        let trimmed = terDraft.trimmingCharacters(in: .whitespaces)
        let ter = trimmed.isEmpty ? nil : AppFormatters.parseScaled(trimmed, places: 3)
        guard trimmed.isEmpty || (ter.map { $0 <= 100_000 } ?? false) else {
            settingErrors[.ter] = "Enter a percent from 0 to 100 with up to three decimals"
            return
        }
        settingErrors[.ter] = nil
        Task {
            settingErrors[.ter] = await saveSetting(PortfolioInstrumentSettingsUpdate(terE5: .some(ter)))
        }
    }

    /// Saves one setting; returns why it failed, or nil.
    private func saveSetting(_ update: PortfolioInstrumentSettingsUpdate) async -> String? {
        let result = await model.portfolioWrite {
            try await $0.updatePortfolioInstrumentSettings(instrumentID: instrumentID, update, token: $1)
        }
        if case .failure(let error) = result {
            return error.message
        }
        return nil
    }

    // Securities are shared, so another account or server on this phone never sees the draft.
    private var unsavedNotesKey: String? {
        model.currentUser.map { "\(model.baseURLString)/\($0.id)/\(instrumentID)" }
    }

    // Compares with the notes last sent, so an edit made while an earlier one saves is sent too.
    private func commitNotes() {
        guard case .success(let extras) = extras else {
            return
        }
        let notes = notesDraft.trimmingCharacters(in: .whitespacesAndNewlines)
        notesDraft = notes
        let note = notes.isEmpty ? nil : notes
        guard note != (sentNote ?? extras.settings.note) || settingErrors[.note] != nil else {
            return
        }
        sentNote = .some(note)
        settingErrors[.note] = nil
        let key = unsavedNotesKey
        Task {
            let error = await saveSetting(PortfolioInstrumentSettingsUpdate(note: .some(note)))
            settingErrors[.note] = error
            // Kept for the holding's next visit, as Back may have closed the screen.
            if let key {
                unsavedHoldingNotes[key] = error.map { (note, $0) }
            }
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
        // Without the depots the paper ones can't be told apart, so the holding waits for them.
        if case .success = model.portfolio.depots {} else {
            await model.loadDepots()
        }
        async let history = model.chart { try await $0.portfolioPriceHistory(instrumentID: instrumentID, token: $1) }
        async let holdings = model.chart { try await $0.portfolioHoldings(depotID: scope, token: $1) }
        async let bookings = model.chart { try await $0.portfolioTransactions(instrumentID: instrumentID, token: $1) }
        async let realized = model.chart { try await $0.portfolioRealizedGains(depotID: scope, token: $1) }
        async let dividends = model.chart { try await $0.portfolioDividends(depotID: scope, token: $1) }
        let result: Result<HoldingData, APIErrorInfo>
        do throws(APIErrorInfo) {
            guard let depots = model.portfolio.depots else {
                throw APIErrorInfo(message: "Unable to load the depots.")
            }
            result = .success(HoldingData(
                scope: scope,
                depots: try depots.get(),
                history: try await history.get(),
                holdings: try await holdings.get(),
                bookings: try await bookings.get(),
                realized: try await realized.get(),
                dividends: try await dividends.get()
            ))
        } catch {
            result = .failure(error)
        }
        // A load for a scope since left is dropped.
        guard !Task.isCancelled, scope == shownScope else {
            return
        }
        // A failed reload keeps the same scope's holding already shown, unless the security is gone.
        if case .failure(let error) = result, error.statusCode != 404, case .success(let shown) = data, shown.scope == scope {
            return
        }
        data = result
    }

    private func loadExtras() async {
        let instrumentID = instrumentID
        async let settings = model.chart { try await $0.portfolioInstrumentSettings(instrumentID: instrumentID, token: $1) }
        async let manualPrices = model.chart { try await $0.portfolioManualPrices(instrumentID: instrumentID, token: $1) }
        let result: Result<HoldingExtras, APIErrorInfo>
        do throws(APIErrorInfo) {
            result = .success(HoldingExtras(settings: try await settings.get(), manualPrices: try await manualPrices.get()))
        } catch {
            result = .failure(error)
        }
        guard !Task.isCancelled else {
            return
        }
        if case .failure = result, case .success = extras {
            return
        }
        extras = result
        // Notes that failed to save when the holding was last left come back with their error,
        // and are sent again once the field is left.
        if case .success = result, !notesFocused, sentNote == nil, let key = unsavedNotesKey, let unsaved = unsavedHoldingNotes[key] {
            notesDraft = unsaved.note ?? ""
            sentNote = .some(unsaved.note)
            settingErrors[.note] = unsaved.error
        }
        // A reload shows the saved notes, unless newer ones are being edited or are on their way.
        if case .success(let loaded) = result, !notesFocused, settingErrors[.note] == nil, sentNote == nil || sentNote == .some(loaded.settings.note) {
            notesDraft = loaded.settings.note ?? ""
            sentNote = nil
        }
    }
}

/// Notes whose save failed, with why, by user and security, until the app quits.
@MainActor private var unsavedHoldingNotes: [String: (note: String?, error: String)] = [:]

/// The holding's figures, as loaded for one scope: a depot, or every real depot (nil).
struct HoldingData {
    let scope: Int?
    /// Every depot, as the figures were loaded.
    let depots: [PortfolioAccount]
    let history: PortfolioPriceHistory
    let holdings: PortfolioHoldings
    /// The security's bookings in every depot, paper ones too.
    let bookings: [PortfolioTransaction]
    let realized: PortfolioRealizedGains
    let dividends: PortfolioDividends
}

/// The security's own settings and prices, loaded apart from its figures.
struct HoldingExtras {
    let settings: PortfolioInstrumentSettings
    /// Newest first.
    let manualPrices: [PortfolioManualPrice]
}

private enum HoldingSheet: Identifiable {
    case price
    case symbol
    case tag

    var id: Self { self }
}

enum HoldingSetting: Hashable {
    case fundType
    case ter
    case note
}
