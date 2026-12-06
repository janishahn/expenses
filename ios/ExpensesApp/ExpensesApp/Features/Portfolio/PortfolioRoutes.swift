import SwiftUI

/// A screen one portfolio page opens from another. Push one with
/// `NavigationLink(value: PortfolioRoute.holding(instrumentID: 3, depotID: nil))` or
/// `portfolioNavigator.open(_:)`. Every stack that can show a portfolio page registers them
/// with `.portfolioDestinations()` inside and `.portfolioNavigator(path:)` outside.
enum PortfolioRoute: Hashable {
    /// A holding across every real depot (`depotID` nil), or within one depot.
    case holding(instrumentID: Int, depotID: Int?)
    /// Activity with its filters set, such as one security, or one depot's missing bookings.
    case activity(PortfolioActivityFilter)
    /// Settings › Depots, as Manage Depots… opens it.
    case depots
}

/// Activity's filters, as the web keeps them in its URL. Empty shows every booking.
struct PortfolioActivityFilter: Hashable {
    var year: Int?
    var kind: PortfolioTransactionKind?
    var depotID: Int?
    var instrumentID: Int?
    var query = ""

    init(year: Int? = nil, kind: PortfolioTransactionKind? = nil, depotID: Int? = nil, instrumentID: Int? = nil, query: String = "") {
        self.year = year
        self.kind = kind
        self.depotID = depotID
        self.instrumentID = instrumentID
        self.query = query
    }
}

/// The fields a new booking starts with, as missing bookings, a holding's Add Booking and its
/// Book Split fill them in. Every field left nil starts empty or at its default.
struct BookingDraft: Hashable {
    /// Which depot the booking starts in.
    enum Depot: Hashable {
        /// The likely depot (`[PortfolioAccount].likelyDepot`), preferring the sheet's
        /// `preferredDepotID`.
        case likely
        /// No depot: the user chooses one.
        case none
        case id(Int)
    }

    /// Nil starts at Buy.
    var kind: PortfolioTransactionKind?
    var depot = Depot.likely
    var isin: String?
    /// An API day (UTC midnight); nil starts today.
    var occurredOn: Date?
    var quantityE8: Int?
    var priceMicros: Int?
    var splitNumerator: Int?
    var splitDenominator: Int?

    init(
        kind: PortfolioTransactionKind? = nil,
        depot: Depot = .likely,
        isin: String? = nil,
        occurredOn: Date? = nil,
        quantityE8: Int? = nil,
        priceMicros: Int? = nil,
        splitNumerator: Int? = nil,
        splitDenominator: Int? = nil
    ) {
        self.kind = kind
        self.depot = depot
        self.isin = isin
        self.occurredOn = occurredOn
        self.quantityE8 = quantityE8
        self.priceMicros = priceMicros
        self.splitNumerator = splitNumerator
        self.splitDenominator = splitDenominator
    }

    /// Books a split the holding reports: in its first unbooked depot, on its day.
    static func split(_ split: PortfolioSplit, isin: String) -> BookingDraft {
        BookingDraft(
            kind: .split,
            depot: split.accountIDs.first.map(Depot.id) ?? .none,
            isin: isin,
            occurredOn: split.on,
            splitNumerator: split.parts?.numerator,
            splitDenominator: split.parts?.denominator
        )
    }
}

/// What the booking sheet opens on: a booking to edit, or a new one from a draft.
struct BookingRequest: Identifiable {
    enum Mode {
        case new(BookingDraft)
        case edit(PortfolioTransaction)
    }

    let id = UUID()
    let mode: Mode
    /// The depot to start a new booking in while it is active, such as the one Activity is
    /// filtered to.
    var preferredDepotID: Int?
}

/// What the import sheet opens on.
struct ImportRequest: Identifiable {
    let id = UUID()
    /// The depot the page is filtered to; without a depot number in the files, the import
    /// goes there.
    var depotID: Int?
}

/// Opens portfolio screens and sheets from any portfolio page:
/// `@Environment(\.portfolioNavigator) private var navigator`.
struct PortfolioNavigator {
    fileprivate var push: (PortfolioRoute) -> Void = { _ in }
    fileprivate var presentBooking: (BookingRequest) -> Void = { _ in }
    fileprivate var presentImport: (ImportRequest) -> Void = { _ in }

    func open(_ route: PortfolioRoute) {
        push(route)
    }

    /// Opens the booking sheet on a new booking.
    func addBooking(_ draft: BookingDraft = BookingDraft(), preferredDepotID: Int? = nil) {
        presentBooking(BookingRequest(mode: .new(draft), preferredDepotID: preferredDepotID))
    }

    /// Opens the booking sheet on a stored booking, with Delete.
    func editBooking(_ booking: PortfolioTransaction) {
        presentBooking(BookingRequest(mode: .edit(booking)))
    }

    /// Opens the import sheet.
    func importStatements(depotID: Int? = nil) {
        presentImport(ImportRequest(depotID: depotID))
    }
}

extension EnvironmentValues {
    @Entry var portfolioNavigator = PortfolioNavigator()
}

extension View {
    /// The portfolio screens a stack pushes. Apply it to the stack's root view, inside the
    /// `NavigationStack`.
    func portfolioDestinations() -> some View {
        navigationDestination(for: PortfolioRoute.self) { route in
            switch route {
            case let .holding(instrumentID, depotID):
                HoldingView(instrumentID: instrumentID, depotID: depotID)
            case let .activity(filter):
                PortfolioActivityView(filter: filter)
            case .depots:
                DepotsView()
            }
        }
    }

    /// Hosts the portfolio navigator and its booking and import sheets for a stack. Apply it
    /// to the `NavigationStack` whose path it pushes onto.
    func portfolioNavigator(path: Binding<NavigationPath>) -> some View {
        modifier(PortfolioNavigatorHost(path: path))
    }
}

private struct PortfolioNavigatorHost: ViewModifier {
    @Binding var path: NavigationPath
    @State private var booking: BookingRequest?
    @State private var importing: ImportRequest?

    func body(content: Content) -> some View {
        content
            .environment(\.portfolioNavigator, PortfolioNavigator(
                push: { path.append($0) },
                presentBooking: { booking = $0 },
                presentImport: { importing = $0 }
            ))
            .sheet(item: $booking) { request in
                BookingSheet(request: request)
            }
            .sheet(item: $importing) { request in
                PortfolioImportSheet(request: request)
            }
    }
}
