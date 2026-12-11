import SwiftUI

enum PortfolioRoute: Hashable {
    case holding(instrumentID: Int, depotID: Int?)
    case activity(PortfolioActivityFilter)
    case depots
}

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

struct BookingDraft: Hashable {
    enum Depot: Hashable {
        case likely
        case none
        case id(Int)
    }

    var kind: PortfolioTransactionKind?
    var depot = Depot.likely
    var isin: String?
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

struct BookingRequest: Identifiable {
    enum Mode {
        case new(BookingDraft)
        case edit(PortfolioTransaction)
    }

    let id = UUID()
    let mode: Mode
    var preferredDepotID: Int?
}

struct ImportRequest: Identifiable {
    let id = UUID()
    var depotID: Int?
}

struct PortfolioNavigator {
    fileprivate var push: (PortfolioRoute) -> Void = { _ in }
    fileprivate var presentBooking: (BookingRequest) -> Void = { _ in }
    fileprivate var presentImport: (ImportRequest) -> Void = { _ in }

    func open(_ route: PortfolioRoute) {
        push(route)
    }

    func addBooking(_ draft: BookingDraft = BookingDraft(), preferredDepotID: Int? = nil) {
        presentBooking(BookingRequest(mode: .new(draft), preferredDepotID: preferredDepotID))
    }

    func editBooking(_ booking: PortfolioTransaction) {
        presentBooking(BookingRequest(mode: .edit(booking)))
    }

    func importStatements(depotID: Int? = nil) {
        presentImport(ImportRequest(depotID: depotID))
    }
}

extension EnvironmentValues {
    @Entry var portfolioNavigator = PortfolioNavigator()
}

extension View {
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
