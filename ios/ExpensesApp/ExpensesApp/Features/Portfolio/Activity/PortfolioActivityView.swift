// Owner: C
import SwiftUI

/// The ledger of bookings with its filters, missing bookings and the ledger's own entries.
/// A tab root (`filter` empty) or pushed with filters set.
struct PortfolioActivityView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    @Environment(\.portfolioNavigator) private var navigator

    @State private var filter: PortfolioActivityFilter
    @State private var ledger: Result<ActivityLedger, APIErrorInfo>?
    /// Why the last reload failed while the list from before stays shown.
    @State private var refreshFailure: APIErrorInfo?
    /// Pending splits by security, in the depots the list shows, which explain a file's extra
    /// shares. Until they load, the purchase is offered.
    @State private var splits: [Int: PortfolioSplit] = [:]
    @State private var shownPages = 1
    // Counts loads, so one that finishes after a later one is dropped.
    @State private var loads = 0
    @State private var presentingFilters = false
    @State private var openSnapshot: PortfolioSnapshot?
    // Kept after the alert closes, so its title never empties while it animates away.
    @State private var deleting: PortfolioTransaction?
    @State private var confirmingDelete = false
    @State private var removing: PortfolioSnapshot?
    @State private var committed = 0
    @State private var failure: String?

    init(filter: PortfolioActivityFilter = PortfolioActivityFilter()) {
        _filter = State(initialValue: filter)
    }

    var body: some View {
        List {
            switch ledger {
            case nil:
                LoadingStateSection(title: AppLanguage.text("Loading bookings"))
            case .failure(let error):
                UnavailableStateSection(title: AppLanguage.text("Couldn't load bookings"), systemImage: "exclamationmark.triangle", message: error.message) {
                    await load()
                }
            case .success(let ledger):
                if let refreshFailure {
                    refreshFailureSection(refreshFailure)
                }
                content(ledger)
            }
        }
        .refreshable {
            await load()
        }
        .navigationTitle("Activity")
        .navigationSubtitle(subtitle)
        .expensesScreenStyle()
        .searchable(text: $filter.query, placement: .navigationBarDrawer(displayMode: .automatic))
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                Button {
                    presentingFilters = true
                } label: {
                    Label("Filter", systemImage: filter.hasFilters ? "line.3.horizontal.decrease.circle.fill" : "line.3.horizontal.decrease")
                }
                .disabled(loaded == nil)
                Button("Add Booking", systemImage: "plus") {
                    navigator.addBooking(preferredDepotID: filter.depotID)
                }
                Button("Import Statements", systemImage: "square.and.arrow.down") {
                    navigator.importStatements(depotID: filter.depotID)
                }
                Menu {
                    HideAmountsButton()
                } label: {
                    Label("More", systemImage: "ellipsis")
                }
            }
        }
        .task(id: model.portfolio.revision) {
            await load()
        }
        .task(id: SplitsKey(load: loads, depotID: filter.depotID, needed: needsSplits)) {
            await loadSplits()
        }
        .onChange(of: filter) {
            shownPages = 1
        }
        .sheet(isPresented: $presentingFilters) {
            if let ledger = loaded {
                ActivityFilterSheet(filter: $filter, years: ledger.years, depots: ledger.depots, instruments: ledger.instruments)
            }
        }
        .sheet(item: $openSnapshot) { snapshot in
            ActivitySnapshotSheet(snapshot: snapshot, depots: depots)
        }
        .alert(
            deleting.map(bookingDeleteTitle) ?? "",
            isPresented: $confirmingDelete,
            presenting: deleting
        ) { booking in
            Button("Cancel", role: .cancel) {}
            Button("Delete", role: .destructive) {
                Task { await delete(booking) }
            }
        } message: { _ in
            Text("This cannot be undone.")
        }
        .activitySnapshotRemoval(isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } })) { [removing] in
            if let removing {
                await remove(removing)
            }
        }
        .failureAlert(AppLanguage.text("Couldn't complete the action"), message: $failure)
        .sensoryFeedback(.success, trigger: committed)
    }

    @ViewBuilder
    private func content(_ ledger: ActivityLedger) -> some View {
        let shown = ledger.shown(filter)
        let missing = ledger.missing(filter)
        if !missing.isEmpty {
            ActivityMissingSection(entries: missing, transfersOut: ledger.transfersOut, splits: splits, depotID: filter.depotID)
        }
        if shown.items.isEmpty {
            emptyState(ledger)
        } else {
            let pages = ActivityMonth.pages(shown.items)
            // A month's net counts real depots only, unless the list shows one depot.
            let paper = Set(ledger.depots.filter(\.isPaper).map(\.id))
            ForEach(Array(pages.prefix(shownPages).joined())) { month in
                Section {
                    ForEach(month.rows) { item in
                        row(item, depots: ledger.depots)
                    }
                } header: {
                    AdaptiveRow {
                        Text(month.title)
                    } trailing: {
                        let cash = month.rows.compactMap { item -> PortfolioTransaction? in
                            guard case .booking(let booking) = item, filter.depotID != nil || !paper.contains(booking.accountID) else {
                                return nil
                            }
                            return booking
                        }
                        // Transfers and splits move no cash; a month of only those has no net.
                        if cash.contains(where: { $0.netCents != 0 }) {
                            AmountText(cash.reduce(0) { $0 + $1.netCents }, signed: true)
                        }
                    }
                }
                .expensesRowBackground()
            }
            if shownPages < pages.count {
                NextPageSection(page: shownPages) {
                    shownPages += 1
                }
            }
        }
    }

    @ViewBuilder
    private func row(_ item: ActivityItem, depots: [PortfolioAccount]) -> some View {
        // Rows name their depot while the list can show several.
        let showsDepot = filter.depotID == nil && depots.count > 1
        switch item {
        case .booking(let booking):
            Button {
                navigator.editBooking(booking)
            } label: {
                ActivityBookingRow(booking: booking, depots: depots, showsDepot: showsDepot)
            }
            .tint(.primary)
            .swipeActions {
                Button("Delete", systemImage: "trash") {
                    deleting = booking
                    confirmingDelete = true
                }
                .tint(ExpensesTheme.expense(for: scheme))
            }
            .contextMenu {
                Button("Edit", systemImage: "pencil") {
                    navigator.editBooking(booking)
                }
                Divider()
                Button("Delete", systemImage: "trash", role: .destructive) {
                    deleting = booking
                    confirmingDelete = true
                }
            }
        case .derived(let entry, let transfer, let alone):
            Button {
                navigator.open(.holding(instrumentID: entry.instrument.id, depotID: entry.accountID))
            } label: {
                ActivityDerivedRow(entry: entry, transfer: transfer, alone: alone, depot: showsDepot ? depots.depotName(entry.accountID) : nil)
            }
            .tint(.primary)
        case .snapshot(let snapshot):
            Button {
                openSnapshot = snapshot
            } label: {
                ActivitySnapshotRow(snapshot: snapshot, depot: showsDepot ? depots.depotName(snapshot.accountID) : nil)
            }
            .tint(.primary)
            .swipeActions {
                Button("Remove", systemImage: "trash") {
                    removing = snapshot
                }
                .tint(ExpensesTheme.expense(for: scheme))
            }
            .contextMenu {
                Button("Remove", systemImage: "trash", role: .destructive) {
                    removing = snapshot
                }
            }
        }
    }

    private func refreshFailureSection(_ failure: APIErrorInfo) -> some View {
        Section {
            VStack(alignment: .leading, spacing: Spacing.s) {
                // A status line, so it reads as a sentence.
                // ast-grep-ignore: ios-title-case
                Label("Couldn't refresh the bookings", systemImage: "exclamationmark.triangle")
                Text(failure.message)
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                Button("Try Again") {
                    Task { await load() }
                }
                .buttonStyle(.borderless)
            }
        }
        .expensesRowBackground()
    }

    @ViewBuilder
    private func emptyState(_ ledger: ActivityLedger) -> some View {
        Section {
            if ledger.isEmpty {
                ContentUnavailableView {
                    Label("No bookings yet", systemImage: "arrow.left.arrow.right")
                } actions: {
                    VStack(spacing: Spacing.s) {
                        Button("Import Statements") {
                            navigator.importStatements(depotID: filter.depotID)
                        }
                        Button("Add Booking") {
                            navigator.addBooking(preferredDepotID: filter.depotID)
                        }
                    }
                    .buttonStyle(.borderless)
                }
            } else {
                ContentUnavailableView {
                    Label("No matching bookings", systemImage: "magnifyingglass")
                } actions: {
                    Button("Clear Filters") {
                        filter = PortfolioActivityFilter()
                    }
                }
            }
        }
        .listRowBackground(Color.clear)
    }

    private var loaded: ActivityLedger? {
        if case .success(let ledger) = ledger {
            return ledger
        }
        return nil
    }

    private var depots: [PortfolioAccount] {
        loaded?.depots ?? []
    }

    // "All time, Buy, Trading, Meridian World Equity UCITS ETF": what the list is filtered to.
    private var subtitle: String {
        var parts = [filter.year.map(String.init) ?? AppLanguage.text("All time")]
        if let kind = filter.kind {
            parts.append(kind.label)
        }
        if let depotID = filter.depotID {
            parts.append(depots.depotName(depotID))
        }
        if let instrumentID = filter.instrumentID, let instrument = loaded?.instruments.first(where: { $0.id == instrumentID }) {
            parts.append(instrument.displayName)
        }
        return parts.joined(separator: ", ")
    }

    // Splits explain only a file's extra shares, so they load only while one is missing.
    private var needsSplits: Bool {
        loaded?.missing(filter).contains { $0.reason == .notInHistory } ?? false
    }

    private struct SplitsKey: Hashable {
        let load: Int
        let depotID: Int?
        let needed: Bool
    }

    /// Bookings, depots, and each depot's holdings files and derived entries. A reload that
    /// fails keeps the list already shown.
    private func load() async {
        loads += 1
        let load = loads
        let result = await model.chart { client, token in
            async let bookings = client.portfolioTransactions(token: token)
            let depots = try await client.portfolioAccounts(token: token)
            let corrections = try await withThrowingTaskGroup(of: (Int, [PortfolioSnapshot], [PortfolioDerivedEntry]).self) { group in
                for (index, depot) in depots.enumerated() {
                    group.addTask {
                        async let snapshots = client.portfolioSnapshots(accountID: depot.id, token: token)
                        let entries = try await client.portfolioDerivedEntries(depotID: depot.id, token: token)
                        return (index, try await snapshots, entries)
                    }
                }
                var byDepot: [(Int, [PortfolioSnapshot], [PortfolioDerivedEntry])] = []
                for try await loaded in group {
                    byDepot.append(loaded)
                }
                return byDepot.sorted { $0.0 < $1.0 }
            }
            return ActivityLedger(
                bookings: try await bookings,
                depots: depots,
                snapshots: corrections.flatMap(\.1),
                entries: corrections.flatMap(\.2)
            )
        }
        guard load == loads else {
            return
        }
        switch result {
        case .failure(let error) where loaded != nil:
            refreshFailure = error
        default:
            refreshFailure = nil
            ledger = result
        }
    }

    private func loadSplits() async {
        guard needsSplits else {
            return
        }
        let depotID = filter.depotID
        let result = await model.chart { try await $0.portfolioHoldings(depotID: depotID, token: $1) }
        if !Task.isCancelled, case .success(let holdings) = result {
            splits = Dictionary(holdings.holdings.compactMap { holding in holding.pendingSplit.map { (holding.instrument.id, $0) } }) { first, _ in first }
        }
    }

    private func delete(_ booking: PortfolioTransaction) async {
        switch await model.portfolioWrite({ try await $0.deletePortfolioTransaction(id: booking.id, token: $1) }) {
        case .success:
            // Gone at once, whether or not the reload that follows succeeds.
            if var list = loaded {
                list.bookings.removeAll { $0.id == booking.id }
                ledger = .success(list)
            }
            committed += 1
        case .failure(let error):
            failure = error.message
        }
    }

    private func remove(_ snapshot: PortfolioSnapshot) async {
        switch await model.portfolioWrite({ try await $0.deletePortfolioSnapshot(id: snapshot.id, token: $1) }) {
        case .success:
            if var list = loaded {
                list.snapshots.removeAll { $0.id == snapshot.id }
                ledger = .success(list)
            }
            committed += 1
        case .failure(let error):
            failure = error.message
        }
    }
}
