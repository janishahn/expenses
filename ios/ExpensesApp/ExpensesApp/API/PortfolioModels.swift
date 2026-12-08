import Foundation

// The portfolio API's types (`/api/portfolio`, `src/expenses/api/portfolio_routes.py` and
// `portfolio_reports_routes.py`). Money is integer cents (`…Cents`), shares are units of
// 1e-8 (`quantityE8`), prices are micros of a euro (`priceMicros`). Days (`on`,
// `occurredOn`, …) decode as UTC midnight, as every API day does; send days back as
// `PortfolioDay.iso(_:)` strings.

// MARK: - Enums

/// A page the phone tab bar can hold, as the server stores it.
enum PhoneTab: String, Codable, CaseIterable, Hashable {
    case dashboard
    case transactions
    case budgets
    case insights
    case forecast
    case recurring
    case templates
    case rules
    case categories
    case tags
    case whatIf = "what-if"
    case reconcile
    case reports
    case digest
    case assistant
    case portfolio
    case portfolioActivity = "portfolio-activity"
    case portfolioDividends = "portfolio-dividends"
    case portfolioYear = "portfolio-year"
}

enum PortfolioAccountKind: String, Codable, Hashable {
    case real
    case paper
}

enum PortfolioTransactionKind: String, Codable, CaseIterable, Hashable, Identifiable {
    case buy
    case sell
    case dividend
    case fee
    case tax
    case transferIn = "transfer_in"
    case transferOut = "transfer_out"
    case split

    var id: String { rawValue }

    /// The web's type names (`BOOKING_KIND_LABEL`).
    var label: String {
        switch self {
        case .buy: "Buy"
        case .sell: "Sell"
        case .dividend: "Dividend"
        case .fee: "Fee"
        case .tax: "Tax"
        case .transferIn: "Shares transferred in"
        case .transferOut: "Shares transferred out"
        case .split: "Split"
        }
    }
}

enum InstrumentKind: String, Codable, CaseIterable, Hashable {
    case stock
    case etf
    case fund
    case etc
    case other

    var label: String {
        switch self {
        case .stock: "Stock"
        case .etf: "ETF"
        case .fund: "Fund"
        case .etc: "ETC"
        case .other: "Other"
        }
    }
}

enum SymbolStatus: String, Codable, Hashable {
    case pending
    case resolved
    case unresolved
}

enum PortfolioPriceSource: String, Codable, Hashable {
    case manual
    case close
    case intraday
}

enum PortfolioTransactionSource: String, Codable, Hashable {
    case manual
    case csv
    case consorsbankPDF = "consorsbank_pdf"
    case ingPDF = "ing_pdf"
}

enum PortfolioImportRowSource: String, Codable, Hashable {
    case csv
    case consorsbankPDF = "consorsbank_pdf"
    case ingPDF = "ing_pdf"
}

/// Why the ledger derives an entry or a lot from a holdings file or a sale (`DERIVED_LABEL`).
enum PortfolioDerivedReason: String, Codable, Hashable {
    case startingBalance = "starting_balance"
    case notInHistory = "not_in_history"
    case notAtBank = "not_at_bank"
    case missingShares = "missing_shares"

    var label: String {
        switch self {
        case .startingBalance: "Starting balance"
        case .notInHistory: "Not in your history"
        case .notAtBank: "No longer at the bank"
        case .missingShares: "Shares missing before this sale"
        }
    }
}

/// A fund type and its partial exemption (Teilfreistellung), as `FUND_TYPES` on the web.
enum FundType: String, Codable, CaseIterable, Hashable, Identifiable {
    case equity
    case mixed
    case realEstate = "real_estate"
    case foreignRealEstate = "foreign_real_estate"
    case other

    var id: String { rawValue }

    var label: String {
        switch self {
        case .equity: "Equity fund"
        case .mixed: "Mixed fund"
        case .realEstate: "Real estate fund"
        case .foreignRealEstate: "Foreign real estate fund"
        case .other: "Other fund"
        }
    }

    /// The exempt share in percent.
    var exemptPercent: Int {
        switch self {
        case .equity: 30
        case .mixed: 15
        case .realEstate: 60
        case .foreignRealEstate: 80
        case .other: 0
        }
    }
}

enum ISINLookup: String, Codable, Hashable {
    case found
    case unknown
    case unreachable
}

enum VorabpauschaleMissingReason: String, Codable, Hashable {
    case noFirstPrice = "no_first_price"
    case noLastPrice = "no_last_price"
    case splitNotBooked = "split_not_booked"
}

/// The intraday ranges: 1D and 1W draw delayed intraday points.
enum IntradayRange: String, Codable, Hashable {
    case oneDay = "1d"
    case fiveDays = "5d"
}

// MARK: - Preferences and depots

struct PortfolioPreferences: Decodable, Equatable {
    let expensesEnabled: Bool
    let portfolioEnabled: Bool
    let phoneTabs: [PhoneTab]?
    let benchmark: PortfolioInstrument?

    enum CodingKeys: String, CodingKey {
        case expensesEnabled = "expenses_enabled"
        case portfolioEnabled = "portfolio_enabled"
        case phoneTabs = "phone_tabs"
        case benchmark
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        expensesEnabled = try container.decode(Bool.self, forKey: .expensesEnabled)
        portfolioEnabled = try container.decode(Bool.self, forKey: .portfolioEnabled)
        phoneTabs = try PhoneTab.decodeStored(container, forKey: .phoneTabs)
        benchmark = try container.decodeIfPresent(PortfolioInstrument.self, forKey: .benchmark)
    }
}

extension PhoneTab {
    /// The stored tab choice. A page a newer server knows and this app doesn't is left out,
    /// so signing in never fails on it.
    static func decodeStored<Key: CodingKey>(_ container: KeyedDecodingContainer<Key>, forKey key: Key) throws -> [PhoneTab]? {
        try container.decodeIfPresent([String].self, forKey: key)?.compactMap(PhoneTab.init(rawValue:))
    }
}

/// A change to the preferences: each field is left out unless set. `.set(nil)` sends null,
/// which resets the tab bar to its default or removes the comparison security.
struct PortfolioPreferencesUpdate: Encodable {
    var expensesEnabled: Bool?
    var portfolioEnabled: Bool?
    var phoneTabs: Change<[PhoneTab]>?
    var benchmarkISIN: Change<String>?

    enum Change<Value: Encodable>: Encodable {
        case set(Value?)

        func encode(to encoder: Encoder) throws {
            var container = encoder.singleValueContainer()
            switch self {
            case .set(let value?): try container.encode(value)
            case .set(nil): try container.encodeNil()
            }
        }
    }

    enum CodingKeys: String, CodingKey {
        case expensesEnabled = "expenses_enabled"
        case portfolioEnabled = "portfolio_enabled"
        case phoneTabs = "phone_tabs"
        case benchmarkISIN = "benchmark_isin"
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encodeIfPresent(expensesEnabled, forKey: .expensesEnabled)
        try container.encodeIfPresent(portfolioEnabled, forKey: .portfolioEnabled)
        try container.encodeIfPresent(phoneTabs, forKey: .phoneTabs)
        try container.encodeIfPresent(benchmarkISIN, forKey: .benchmarkISIN)
    }
}

/// A depot. The API calls it an account.
struct PortfolioAccount: Decodable, Equatable, Hashable, Identifiable {
    let id: Int
    let name: String
    let institution: String?
    let archivedAt: Date?
    let kind: PortfolioAccountKind

    var isPaper: Bool { kind == .paper }
    var isArchived: Bool { archivedAt != nil }

    enum CodingKeys: String, CodingKey {
        case id
        case name
        case institution
        case archivedAt = "archived_at"
        case kind
    }
}

struct PortfolioAccountsResponse: Decodable {
    let accounts: [PortfolioAccount]
}

struct PortfolioAccountRequest: Encodable {
    let name: String
    let institution: String?
    let kind: PortfolioAccountKind

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(name, forKey: .name)
        // Null clears a stored institution.
        try container.encode(institution, forKey: .institution)
        try container.encode(kind, forKey: .kind)
    }

    enum CodingKeys: String, CodingKey {
        case name
        case institution
        case kind
    }
}

struct PortfolioStatus: Decodable {
    let status: String
}

// MARK: - Securities

struct PortfolioInstrument: Decodable, Equatable, Hashable, Identifiable {
    let id: Int
    let isin: String
    let name: String?
    let kind: InstrumentKind?
    let yahooSymbol: String?
    let symbolStatus: SymbolStatus
    let hasLogo: Bool

    enum CodingKeys: String, CodingKey {
        case id
        case isin
        case name
        case kind
        case yahooSymbol = "yahoo_symbol"
        case symbolStatus = "symbol_status"
        case hasLogo = "has_logo"
    }
}

struct PortfolioInstrumentRequest: Encodable {
    let isin: String
    /// A symbol to check and use instead of the looked-up one.
    var yahooSymbol: String?

    enum CodingKeys: String, CodingKey {
        case isin
        case yahooSymbol = "yahoo_symbol"
    }
}

struct PortfolioPricePoint: Decodable, Equatable, Hashable {
    let on: Date
    let priceMicros: Int
    /// `manual` or `close`.
    let source: PortfolioPriceSource

    enum CodingKeys: String, CodingKey {
        case on
        case priceMicros = "price_micros"
        case source
    }
}

struct PortfolioPriceHistory: Decodable {
    let instrument: PortfolioInstrument
    let prices: [PortfolioPricePoint]
}

struct PortfolioPriceIntradayPoint: Decodable, Equatable, Hashable {
    let at: Date
    let priceMicros: Int

    enum CodingKeys: String, CodingKey {
        case at
        case priceMicros = "price_micros"
    }
}

struct PortfolioInstrumentIntraday: Decodable {
    let range: IntradayRange
    let points: [PortfolioPriceIntradayPoint]
}

struct PortfolioManualPrice: Decodable, Equatable, Hashable {
    let priceDate: Date
    let priceMicros: Int

    enum CodingKeys: String, CodingKey {
        case priceDate = "price_date"
        case priceMicros = "price_micros"
    }
}

struct PortfolioManualPrices: Decodable {
    let prices: [PortfolioManualPrice]
}

struct PortfolioManualPriceRequest: Encodable {
    /// `PortfolioDay.iso(_:)`.
    let priceDate: String
    let priceMicros: Int

    enum CodingKeys: String, CodingKey {
        case priceDate = "price_date"
        case priceMicros = "price_micros"
    }
}

struct PortfolioPriceOn: Decodable {
    let price: PortfolioPricePoint?
}

struct PortfolioInstrumentSettings: Decodable, Equatable {
    let instrumentID: Int
    let note: String?
    let tag: String?
    let fundType: FundType?
    /// The fund's TER × 10^5: 120 is 0,12 %.
    let terE5: Int?

    enum CodingKeys: String, CodingKey {
        case instrumentID = "instrument_id"
        case note
        case tag
        case fundType = "fund_type"
        case terE5 = "ter_e5"
    }
}

struct PortfolioInstrumentSettingsList: Decodable {
    let settings: [PortfolioInstrumentSettings]
}

/// Saves only the fields given; `.some(nil)` clears one.
struct PortfolioInstrumentSettingsUpdate: Encodable {
    var note: String??
    var tag: String??
    var fundType: FundType??
    var terE5: Int??

    enum CodingKeys: String, CodingKey {
        case note
        case tag
        case fundType = "fund_type"
        case terE5 = "ter_e5"
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        // An outer value is a field to save; its inner nil is sent as null.
        if let note { try container.encode(note, forKey: .note) }
        if let tag { try container.encode(tag, forKey: .tag) }
        if let fundType { try container.encode(fundType, forKey: .fundType) }
        if let terE5 { try container.encode(terE5, forKey: .terE5) }
    }
}

// MARK: - Bookings

struct PortfolioTransaction: Decodable, Equatable, Hashable, Identifiable {
    let id: Int
    let accountID: Int
    let kind: PortfolioTransactionKind
    let occurredOn: Date
    let instrument: PortfolioInstrument?
    let quantityE8: Int?
    let priceMicros: Int?
    let grossCents: Int
    let feeCents: Int
    let taxCents: Int
    /// Signed: negative when money is paid out (a buy, a fee, a tax), positive when received.
    let netCents: Int
    let splitNumerator: Int?
    let splitDenominator: Int?
    let carriedCostCents: Int?
    let carriedAcquiredOn: Date?
    let source: PortfolioTransactionSource
    let note: String?
    let createdAt: Date

    enum CodingKeys: String, CodingKey {
        case id
        case accountID = "account_id"
        case kind
        case occurredOn = "occurred_on"
        case instrument
        case quantityE8 = "quantity_e8"
        case priceMicros = "price_micros"
        case grossCents = "gross_cents"
        case feeCents = "fee_cents"
        case taxCents = "tax_cents"
        case netCents = "net_cents"
        case splitNumerator = "split_numerator"
        case splitDenominator = "split_denominator"
        case carriedCostCents = "carried_cost_cents"
        case carriedAcquiredOn = "carried_acquired_on"
        case source
        case note
        case createdAt = "created_at"
    }
}

struct PortfolioTransactionsResponse: Decodable {
    let transactions: [PortfolioTransaction]
}

/// A booking to create or replace. The server checks which fields each kind holds.
struct PortfolioTransactionRequest: Encodable {
    var accountID: Int
    var kind: PortfolioTransactionKind
    /// `PortfolioDay.iso(_:)`.
    var occurredOn: String
    var isin: String?
    var quantityE8: Int?
    var priceMicros: Int?
    var grossCents = 0
    var feeCents = 0
    var taxCents = 0
    var netCents = 0
    var splitNumerator: Int?
    var splitDenominator: Int?
    var carriedCostCents: Int?
    /// `PortfolioDay.iso(_:)`.
    var carriedAcquiredOn: String?
    var note: String?

    enum CodingKeys: String, CodingKey {
        case accountID = "account_id"
        case kind
        case occurredOn = "occurred_on"
        case isin
        case quantityE8 = "quantity_e8"
        case priceMicros = "price_micros"
        case grossCents = "gross_cents"
        case feeCents = "fee_cents"
        case taxCents = "tax_cents"
        case netCents = "net_cents"
        case splitNumerator = "split_numerator"
        case splitDenominator = "split_denominator"
        case carriedCostCents = "carried_cost_cents"
        case carriedAcquiredOn = "carried_acquired_on"
        case note
    }
}

/// What the ledger derives from holdings files and from sales of shares never booked.
/// Never stored or edited; a booking that explains one makes it go away.
struct PortfolioDerivedEntry: Decodable, Equatable, Hashable, Identifiable {
    /// Negative and large; unique within one response.
    let id: Int
    let accountID: Int
    let reason: PortfolioDerivedReason
    /// `transferIn` or `transferOut`.
    let kind: PortfolioTransactionKind
    let occurredOn: Date
    let instrument: PortfolioInstrument
    let quantityE8: Int
    let costCents: Int?
    let acquiredOn: Date?
    let snapshotID: Int?
    let saleID: Int?

    enum CodingKeys: String, CodingKey {
        case id
        case accountID = "account_id"
        case reason
        case kind
        case occurredOn = "occurred_on"
        case instrument
        case quantityE8 = "quantity_e8"
        case costCents = "cost_cents"
        case acquiredOn = "acquired_on"
        case snapshotID = "snapshot_id"
        case saleID = "sale_id"
    }
}

struct PortfolioDerivedEntries: Decodable {
    let entries: [PortfolioDerivedEntry]
}

/// A bank's holdings file stored for a depot.
struct PortfolioSnapshot: Decodable, Equatable, Hashable, Identifiable {
    let id: Int
    let accountID: Int
    let takenOn: Date
    /// `consorsbank_csv`.
    let source: String
    let quantityDecimals: Int
    let createdAt: Date
    let positions: [PortfolioSnapshotPosition]

    enum CodingKeys: String, CodingKey {
        case id
        case accountID = "account_id"
        case takenOn = "taken_on"
        case source
        case quantityDecimals = "quantity_decimals"
        case createdAt = "created_at"
        case positions
    }
}

struct PortfolioSnapshotPosition: Decodable, Equatable, Hashable {
    let instrument: PortfolioInstrument
    let quantityE8: Int
    let costCents: Int

    enum CodingKeys: String, CodingKey {
        case instrument
        case quantityE8 = "quantity_e8"
        case costCents = "cost_cents"
    }
}

struct PortfolioSnapshots: Decodable {
    let snapshots: [PortfolioSnapshot]
}

// MARK: - Holdings

struct PortfolioPrice: Decodable, Equatable, Hashable {
    let on: Date
    /// Set for an intraday quote.
    let at: Date?
    let priceMicros: Int
    let source: PortfolioPriceSource
    /// Older than the market's latest close, so its change is not today's.
    let stale: Bool

    enum CodingKeys: String, CodingKey {
        case on
        case at
        case priceMicros = "price_micros"
        case source
        case stale
    }
}

struct PortfolioLot: Decodable, Equatable, Hashable {
    let acquiredOn: Date
    let quantityE8: Int
    let costCents: Int
    let valueCents: Int
    /// Set for a lot from a holdings file, which reads its reason in place of the date.
    let reason: PortfolioDerivedReason?

    enum CodingKeys: String, CodingKey {
        case acquiredOn = "acquired_on"
        case quantityE8 = "quantity_e8"
        case costCents = "cost_cents"
        case valueCents = "value_cents"
        case reason
    }
}

struct PortfolioHoldingAccount: Decodable, Equatable, Hashable {
    let accountID: Int
    let quantityE8: Int
    let costCents: Int
    let valueCents: Int
    let lots: [PortfolioLot]

    enum CodingKeys: String, CodingKey {
        case accountID = "account_id"
        case quantityE8 = "quantity_e8"
        case costCents = "cost_cents"
        case valueCents = "value_cents"
        case lots
    }
}

/// A split the market reports or another depot booked, held into by depots that have not booked it.
struct PortfolioSplit: Decodable, Equatable, Hashable {
    let on: Date
    /// "4:1".
    let ratio: String
    let accountIDs: [Int]

    enum CodingKeys: String, CodingKey {
        case on
        case ratio
        case accountIDs = "account_ids"
    }

    /// The ratio's numerator and denominator, as a split booking takes them.
    var parts: (numerator: Int, denominator: Int)? {
        let numbers = ratio.split(separator: ":").compactMap { Int($0) }
        return numbers.count == 2 ? (numbers[0], numbers[1]) : nil
    }
}

struct PortfolioHolding: Decodable, Equatable, Hashable, Identifiable {
    let instrument: PortfolioInstrument
    let quantityE8: Int
    let costCents: Int
    let valueCents: Int
    let unrealizedGainCents: Int
    /// Unrealized gain over cost, as a fraction.
    let unrealizedReturn: Double?
    let price: PortfolioPrice
    let dayChangeCents: Int?
    let accounts: [PortfolioHoldingAccount]
    let pendingSplit: PortfolioSplit?

    var id: Int { instrument.id }

    enum CodingKeys: String, CodingKey {
        case instrument
        case quantityE8 = "quantity_e8"
        case costCents = "cost_cents"
        case valueCents = "value_cents"
        case unrealizedGainCents = "unrealized_gain_cents"
        case unrealizedReturn = "unrealized_return"
        case price
        case dayChangeCents = "day_change_cents"
        case accounts
        case pendingSplit = "pending_split"
    }
}

/// A held security without any price, left out of every total.
struct PortfolioUnpriced: Decodable, Equatable, Hashable, Identifiable {
    let instrument: PortfolioInstrument
    let quantityE8: Int
    let costCents: Int

    var id: Int { instrument.id }

    enum CodingKeys: String, CodingKey {
        case instrument
        case quantityE8 = "quantity_e8"
        case costCents = "cost_cents"
    }
}

struct PortfolioKindValue: Decodable, Equatable, Hashable {
    let kind: InstrumentKind?
    let valueCents: Int

    enum CodingKeys: String, CodingKey {
        case kind
        case valueCents = "value_cents"
    }
}

struct PortfolioAccountValue: Decodable, Equatable, Hashable {
    let accountID: Int
    let valueCents: Int

    enum CodingKeys: String, CodingKey {
        case accountID = "account_id"
        case valueCents = "value_cents"
    }
}

struct PortfolioHoldings: Decodable, Equatable {
    let asOf: Date
    let valueCents: Int
    let costCents: Int
    let unrealizedGainCents: Int
    let dayChangeCents: Int
    /// The price day the change is from; nil without an earlier price.
    let dayChangeOn: Date?
    let holdings: [PortfolioHolding]
    let unpriced: [PortfolioUnpriced]
    let kinds: [PortfolioKindValue]
    let accounts: [PortfolioAccountValue]

    enum CodingKeys: String, CodingKey {
        case asOf = "as_of"
        case valueCents = "value_cents"
        case costCents = "cost_cents"
        case unrealizedGainCents = "unrealized_gain_cents"
        case dayChangeCents = "day_change_cents"
        case dayChangeOn = "day_change_on"
        case holdings
        case unpriced
        case kinds
        case accounts
    }
}

/// A security whose latest price is old.
struct PortfolioStale: Decodable, Equatable, Hashable {
    let instrument: PortfolioInstrument
    let priceOn: Date

    enum CodingKeys: String, CodingKey {
        case instrument
        case priceOn = "price_on"
    }
}

// MARK: - Performance and returns

struct PortfolioPerformancePoint: Decodable, Equatable, Hashable {
    let date: Date
    let valueCents: Int
    let investedCents: Int
    /// The time-weighted return since the range's start, as a fraction.
    let ttwror: Double

    enum CodingKeys: String, CodingKey {
        case date
        case valueCents = "value_cents"
        case investedCents = "invested_cents"
        case ttwror
    }
}

struct PortfolioBenchmarkPoint: Decodable, Equatable, Hashable {
    let date: Date
    let ttwror: Double
}

struct PortfolioBenchmark: Decodable, Equatable {
    let instrument: PortfolioInstrument
    let points: [PortfolioBenchmarkPoint]
    let maxDrawdown: Double?
    let maxDrawdownFrom: Date?
    let maxDrawdownTo: Date?

    enum CodingKeys: String, CodingKey {
        case instrument
        case points
        case maxDrawdown = "max_drawdown"
        case maxDrawdownFrom = "max_drawdown_from"
        case maxDrawdownTo = "max_drawdown_to"
    }
}

/// A security's gain over the range: its value at the end less its value before the start
/// and its flows in the range.
struct PortfolioHoldingGain: Decodable, Equatable, Hashable {
    let instrumentID: Int
    let gainCents: Int

    enum CodingKeys: String, CodingKey {
        case instrumentID = "instrument_id"
        case gainCents = "gain_cents"
    }
}

/// A security whose figures start at its first price, later than the range.
struct PortfolioPricedFrom: Decodable, Equatable, Hashable {
    let instrument: PortfolioInstrument
    let on: Date
}

struct PortfolioPerformance: Decodable, Equatable {
    let start: Date
    let end: Date
    let startValueCents: Int
    let endValueCents: Int
    /// Net invested within the range.
    let flowCents: Int
    let gainCents: Int
    /// The gain's parts: price gain + dividends − taxes − fees = gain. Dividends are gross;
    /// taxes and fees are positive when paid.
    let priceGainCents: Int
    let dividendsCents: Int
    let taxesCents: Int
    let feesCents: Int
    /// No entry for a security without a price or anything counted in the range.
    let holdingGains: [PortfolioHoldingGain]
    let ttwror: Double?
    /// Money-weighted return.
    let irr: Double?
    let irrAnnualized: Bool
    let maxDrawdown: Double?
    let maxDrawdownFrom: Date?
    let maxDrawdownTo: Date?
    let points: [PortfolioPerformancePoint]
    let benchmark: PortfolioBenchmark?
    let unpriced: [PortfolioUnpriced]
    let stale: [PortfolioStale]
    let pricedFrom: [PortfolioPricedFrom]

    enum CodingKeys: String, CodingKey {
        case start
        case end
        case startValueCents = "start_value_cents"
        case endValueCents = "end_value_cents"
        case flowCents = "flow_cents"
        case gainCents = "gain_cents"
        case priceGainCents = "price_gain_cents"
        case dividendsCents = "dividends_cents"
        case taxesCents = "taxes_cents"
        case feesCents = "fees_cents"
        case holdingGains = "holding_gains"
        case ttwror
        case irr
        case irrAnnualized = "irr_annualized"
        case maxDrawdown = "max_drawdown"
        case maxDrawdownFrom = "max_drawdown_from"
        case maxDrawdownTo = "max_drawdown_to"
        case points
        case benchmark
        case unpriced
        case stale
        case pricedFrom = "priced_from"
    }
}

/// A month's (`month` set) or a year's return.
struct PortfolioPeriodReturn: Decodable, Equatable, Hashable {
    let year: Int
    let month: Int?
    let gainCents: Int
    let ttwror: Double?

    enum CodingKeys: String, CodingKey {
        case year
        case month
        case gainCents = "gain_cents"
        case ttwror
    }
}

struct PortfolioReturns: Decodable, Equatable {
    let months: [PortfolioPeriodReturn]
    let years: [PortfolioPeriodReturn]
}

struct PortfolioIntradayPoint: Decodable, Equatable, Hashable {
    let at: Date
    let valueCents: Int

    enum CodingKeys: String, CodingKey {
        case at
        case valueCents = "value_cents"
    }
}

struct PortfolioIntraday: Decodable, Equatable {
    let range: IntradayRange
    let previousCloseValueCents: Int?
    let points: [PortfolioIntradayPoint]
    let unpriced: [PortfolioUnpriced]

    enum CodingKeys: String, CodingKey {
        case range
        case previousCloseValueCents = "previous_close_value_cents"
        case points
        case unpriced
    }
}

struct PortfolioNetWorthPoint: Decodable, Equatable, Hashable {
    let date: Date
    let balanceCents: Int
    let portfolioCents: Int
    let totalCents: Int

    enum CodingKeys: String, CodingKey {
        case date
        case balanceCents = "balance_cents"
        case portfolioCents = "portfolio_cents"
        case totalCents = "total_cents"
    }
}

/// The bank balance plus the value of all real depots, from the first booking.
struct PortfolioNetWorth: Decodable, Equatable {
    let points: [PortfolioNetWorthPoint]
    let unpriced: [PortfolioUnpriced]
    let stale: [PortfolioStale]
}

// MARK: - Gains, dividends, fees and taxes

struct PortfolioRealizedGain: Decodable, Equatable, Hashable, Identifiable {
    let transactionID: Int
    let accountID: Int
    let instrument: PortfolioInstrument
    let occurredOn: Date
    let quantityE8: Int
    let proceedsCents: Int
    /// Nil when the sale took missing shares, whose cost is unknown.
    let costCents: Int?
    let gainCents: Int?

    var id: Int { transactionID }

    enum CodingKeys: String, CodingKey {
        case transactionID = "transaction_id"
        case accountID = "account_id"
        case instrument
        case occurredOn = "occurred_on"
        case quantityE8 = "quantity_e8"
        case proceedsCents = "proceeds_cents"
        case costCents = "cost_cents"
        case gainCents = "gain_cents"
    }
}

struct PortfolioRealizedYear: Decodable, Equatable, Hashable {
    let year: Int
    let gainCents: Int
    let unknownCostSales: Int

    enum CodingKeys: String, CodingKey {
        case year
        case gainCents = "gain_cents"
        case unknownCostSales = "unknown_cost_sales"
    }
}

struct PortfolioRealizedGains: Decodable, Equatable {
    let sales: [PortfolioRealizedGain]
    let years: [PortfolioRealizedYear]
}

struct PortfolioDividendMonth: Decodable, Equatable, Hashable {
    let year: Int
    let month: Int
    let grossCents: Int
    let taxCents: Int
    let netCents: Int

    enum CodingKeys: String, CodingKey {
        case year
        case month
        case grossCents = "gross_cents"
        case taxCents = "tax_cents"
        case netCents = "net_cents"
    }
}

struct PortfolioIncomeByInstrument: Decodable, Equatable, Hashable {
    let instrument: PortfolioInstrument
    let grossCents: Int
    let netCents: Int

    enum CodingKeys: String, CodingKey {
        case instrument
        case grossCents = "gross_cents"
        case netCents = "net_cents"
    }
}

struct PortfolioDividends: Decodable, Equatable {
    let months: [PortfolioDividendMonth]
    let instruments: [PortfolioIncomeByInstrument]
}

struct PortfolioIncomeHolding: Decodable, Equatable, Hashable {
    let instrument: PortfolioInstrument
    let quantityE8: Int
    let costCents: Int
    let receivedGrossCents: Int
    let projectedGrossCents: Int
    /// The estimate over the value now; nil while unpriced or stale.
    let dividendYield: Double?
    let yieldOnCost: Double?

    enum CodingKeys: String, CodingKey {
        case instrument
        case quantityE8 = "quantity_e8"
        case costCents = "cost_cents"
        case receivedGrossCents = "received_gross_cents"
        case projectedGrossCents = "projected_gross_cents"
        case dividendYield = "dividend_yield"
        case yieldOnCost = "yield_on_cost"
    }
}

/// The 12 months through today: what was received and what the shares held now would get.
struct PortfolioDividendIncome: Decodable, Equatable {
    let start: Date
    let end: Date
    let grossCents: Int
    let taxCents: Int
    let netCents: Int
    let projectedGrossCents: Int
    let holdings: [PortfolioIncomeHolding]

    enum CodingKeys: String, CodingKey {
        case start
        case end
        case grossCents = "gross_cents"
        case taxCents = "tax_cents"
        case netCents = "net_cents"
        case projectedGrossCents = "projected_gross_cents"
        case holdings
    }
}

struct PortfolioFeesTaxesYear: Decodable, Equatable, Hashable {
    let year: Int
    let feeCents: Int
    let taxCents: Int

    enum CodingKeys: String, CodingKey {
        case year
        case feeCents = "fee_cents"
        case taxCents = "tax_cents"
    }
}

struct PortfolioFeesTaxes: Decodable, Equatable {
    let years: [PortfolioFeesTaxesYear]
}

// MARK: - Year summary and Vorabpauschale

struct PortfolioKindTotals: Decodable, Equatable, Hashable {
    let kind: InstrumentKind?
    let sales: Int
    let unknownCostSales: Int
    let realizedGainCents: Int
    let dividendsGrossCents: Int
    let dividendsTaxCents: Int
    let dividendsNetCents: Int

    enum CodingKeys: String, CodingKey {
        case kind
        case sales
        case unknownCostSales = "unknown_cost_sales"
        case realizedGainCents = "realized_gain_cents"
        case dividendsGrossCents = "dividends_gross_cents"
        case dividendsTaxCents = "dividends_tax_cents"
        case dividendsNetCents = "dividends_net_cents"
    }
}

struct PortfolioClosedPosition: Decodable, Equatable, Hashable {
    let instrument: PortfolioInstrument
    let accountIDs: [Int]
    let openedOn: Date
    let closedOn: Date
    let proceedsCents: Int
    let costCents: Int?
    let realizedGainCents: Int?
    let dividendsNetCents: Int
    let taxesCents: Int
    /// Gain plus dividends minus taxes; nil when the gain is unknown.
    let resultCents: Int?

    enum CodingKeys: String, CodingKey {
        case instrument
        case accountIDs = "account_ids"
        case openedOn = "opened_on"
        case closedOn = "closed_on"
        case proceedsCents = "proceeds_cents"
        case costCents = "cost_cents"
        case realizedGainCents = "realized_gain_cents"
        case dividendsNetCents = "dividends_net_cents"
        case taxesCents = "taxes_cents"
        case resultCents = "result_cents"
    }
}

struct PortfolioYearTaxes: Decodable, Equatable {
    let onSalesCents: Int
    let onDividendsCents: Int
    let onPurchasesCents: Int
    let vorabpauschaleCents: Int
    let otherCents: Int
    /// Negative: refunds lower the total.
    let refundsCents: Int
    let totalCents: Int

    enum CodingKeys: String, CodingKey {
        case onSalesCents = "on_sales_cents"
        case onDividendsCents = "on_dividends_cents"
        case onPurchasesCents = "on_purchases_cents"
        case vorabpauschaleCents = "vorabpauschale_cents"
        case otherCents = "other_cents"
        case refundsCents = "refunds_cents"
        case totalCents = "total_cents"
    }
}

struct PortfolioYearFees: Decodable, Equatable {
    let onPurchasesCents: Int
    let onSalesCents: Int
    let onDividendsCents: Int
    let standaloneCents: Int
    let totalCents: Int

    enum CodingKeys: String, CodingKey {
        case onPurchasesCents = "on_purchases_cents"
        case onSalesCents = "on_sales_cents"
        case onDividendsCents = "on_dividends_cents"
        case standaloneCents = "standalone_cents"
        case totalCents = "total_cents"
    }
}

/// A calendar year of the real depots.
struct PortfolioYearSummary: Decodable, Equatable {
    let year: Int
    /// Every year with a booking, for the stepper.
    let years: [Int]
    let realizedGainCents: Int
    let unknownCostSales: Int
    let dividendsGrossCents: Int
    let dividendsTaxCents: Int
    let dividendsNetCents: Int
    let kinds: [PortfolioKindTotals]
    let closed: [PortfolioClosedPosition]
    let taxes: PortfolioYearTaxes
    let fees: PortfolioYearFees
    /// Nil when the history has no day in the year.
    let value: PortfolioYearValue?
    /// The TERs' cost, an estimate already in the funds' prices: never part of Fees or Gain.
    let fundCostsCents: Int?

    enum CodingKeys: String, CodingKey {
        case year
        case years
        case realizedGainCents = "realized_gain_cents"
        case unknownCostSales = "unknown_cost_sales"
        case dividendsGrossCents = "dividends_gross_cents"
        case dividendsTaxCents = "dividends_tax_cents"
        case dividendsNetCents = "dividends_net_cents"
        case kinds
        case closed
        case taxes
        case fees
        case value
        case fundCostsCents = "fund_costs_cents"
    }
}

/// The year's value line: start + net invested + gain = end.
struct PortfolioYearValue: Decodable, Equatable {
    let startOn: Date
    let endOn: Date
    let startValueCents: Int
    let netInvestedCents: Int
    let gainCents: Int
    let endValueCents: Int

    enum CodingKeys: String, CodingKey {
        case startOn = "start_on"
        case endOn = "end_on"
        case startValueCents = "start_value_cents"
        case netInvestedCents = "net_invested_cents"
        case gainCents = "gain_cents"
        case endValueCents = "end_value_cents"
    }
}

/// The year summary's CSV tables.
enum YearSummaryTable: String {
    case bookings
    case closed
}

struct PortfolioVorabpauschalePrice: Decodable, Equatable, Hashable {
    let on: Date
    let priceMicros: Int
    let source: PortfolioPriceSource

    enum CodingKeys: String, CodingKey {
        case on
        case priceMicros = "price_micros"
        case source
    }
}

struct PortfolioVorabpauschaleRow: Decodable, Equatable, Hashable {
    let accountID: Int
    let instrument: PortfolioInstrument
    let quantityE8: Int
    let fundType: FundType
    /// An ETF without a fund type counts as an equity fund.
    let fundTypeAssumed: Bool
    /// Basis points: 3000 is 30 %.
    let partialExemptionBP: Int
    let firstPrice: PortfolioVorabpauschalePrice
    let lastPrice: PortfolioVorabpauschalePrice
    let distributionsPerShareMicros: Int
    let vorabpauschaleCents: Int
    let taxableCents: Int
    let taxCents: Int
    /// Set once the year is over.
    let bookedTaxCents: Int?

    enum CodingKeys: String, CodingKey {
        case accountID = "account_id"
        case instrument
        case quantityE8 = "quantity_e8"
        case fundType = "fund_type"
        case fundTypeAssumed = "fund_type_assumed"
        case partialExemptionBP = "partial_exemption_bp"
        case firstPrice = "first_price"
        case lastPrice = "last_price"
        case distributionsPerShareMicros = "distributions_per_share_micros"
        case vorabpauschaleCents = "vorabpauschale_cents"
        case taxableCents = "taxable_cents"
        case taxCents = "tax_cents"
        case bookedTaxCents = "booked_tax_cents"
    }
}

struct PortfolioVorabpauschaleMissing: Decodable, Equatable, Hashable {
    let accountID: Int
    let instrument: PortfolioInstrument
    let quantityE8: Int
    let reason: VorabpauschaleMissingReason

    enum CodingKeys: String, CodingKey {
        case accountID = "account_id"
        case instrument
        case quantityE8 = "quantity_e8"
        case reason
    }
}

struct PortfolioVorabpauschale: Decodable, Equatable {
    let year: Int
    let years: [Int]
    /// Nil for a year without a published Basiszins.
    let basiszins: Double?
    let taxRate: Double
    /// The day of the prices, while the year runs.
    let through: Date
    let running: Bool
    let vorabpauschaleCents: Int
    let taxableCents: Int
    let taxCents: Int
    let bookedTaxCents: Int
    let rows: [PortfolioVorabpauschaleRow]
    let missing: [PortfolioVorabpauschaleMissing]
    /// Funds without a fund type.
    let unclassified: [PortfolioInstrument]

    enum CodingKeys: String, CodingKey {
        case year
        case years
        case basiszins
        case taxRate = "tax_rate"
        case through
        case running
        case vorabpauschaleCents = "vorabpauschale_cents"
        case taxableCents = "taxable_cents"
        case taxCents = "tax_cents"
        case bookedTaxCents = "booked_tax_cents"
        case rows
        case missing
        case unclassified
    }
}

// MARK: - Tags

struct PortfolioTagTarget: Codable, Equatable, Hashable {
    let tag: String
    /// Basis points: 2500 is 25 %.
    let targetBP: Int

    enum CodingKeys: String, CodingKey {
        case tag
        case targetBP = "target_bp"
    }
}

/// Also the body of a replace, which sets every target at once.
struct PortfolioTagTargets: Codable, Equatable {
    let targets: [PortfolioTagTarget]
}

struct PortfolioTagRow: Decodable, Equatable, Hashable {
    /// Nil for the untagged holdings (No tag).
    let tag: String?
    let valueCents: Int
    let targetBP: Int?
    /// Where an invest amount goes; nil without one.
    let suggestedCents: Int?
    let instruments: [PortfolioInstrument]

    enum CodingKeys: String, CodingKey {
        case tag
        case valueCents = "value_cents"
        case targetBP = "target_bp"
        case suggestedCents = "suggested_cents"
        case instruments
    }
}

struct PortfolioTagAllocation: Decodable, Equatable {
    let valueCents: Int
    let investCents: Int
    let unassignedCents: Int
    let rows: [PortfolioTagRow]
    let unpriced: [PortfolioUnpriced]

    enum CodingKeys: String, CodingKey {
        case valueCents = "value_cents"
        case investCents = "invest_cents"
        case unassignedCents = "unassigned_cents"
        case rows
        case unpriced
    }
}

// MARK: - Imports

struct PortfolioImportDepot: Decodable, Equatable {
    /// Nil for a new depot the import would create, named `newName`.
    let accountID: Int?
    let name: String
    let newName: String
    /// The last digits of the depot number the files name.
    let numberEnding: String?
    /// The depot holds the files' number, or no depot could take it.
    let certain: Bool

    enum CodingKeys: String, CodingKey {
        case accountID = "account_id"
        case name
        case newName = "new_name"
        case numberEnding = "number_ending"
        case certain
    }
}

struct PortfolioImportHolding: Decodable, Equatable, Hashable {
    let fileName: String
    let wkn: String
    let isin: String?
    let isinLookup: ISINLookup
    let resolvedName: String?
    let quantityE8: Int
    let costCents: Int

    enum CodingKeys: String, CodingKey {
        case fileName = "file_name"
        case wkn
        case isin
        case isinLookup = "isin_lookup"
        case resolvedName = "resolved_name"
        case quantityE8 = "quantity_e8"
        case costCents = "cost_cents"
    }
}

struct PortfolioImportHoldings: Decodable, Equatable {
    let takenOn: Date
    let alreadyImported: Bool
    let positions: [PortfolioImportHolding]

    enum CodingKeys: String, CodingKey {
        case takenOn = "taken_on"
        case alreadyImported = "already_imported"
        case positions
    }
}

/// New entries the ledger will derive after the import.
struct PortfolioImportDerived: Decodable, Equatable {
    let startingBalances: Int
    let differences: Int
    let missingShares: Int

    enum CodingKeys: String, CodingKey {
        case startingBalances = "starting_balances"
        case differences
        case missingShares = "missing_shares"
    }
}

struct PortfolioImportRow: Decodable, Equatable, Hashable {
    /// Where the row comes from, such as "Row 2" or a file name.
    let origin: String
    let source: PortfolioImportRowSource
    let duplicate: Bool
    /// A booking from another source that this row repeats; the import skips it.
    let matchesTransactionID: Int?
    let kind: PortfolioTransactionKind
    let occurredOn: Date
    let isin: String?
    let quantityE8: Int?
    let priceMicros: Int?
    let grossCents: Int
    let feeCents: Int
    let taxCents: Int
    /// Signed like a booking's net.
    let netCents: Int
    let note: String?

    enum CodingKeys: String, CodingKey {
        case origin
        case source
        case duplicate
        case matchesTransactionID = "matches_transaction_id"
        case kind
        case occurredOn = "occurred_on"
        case isin
        case quantityE8 = "quantity_e8"
        case priceMicros = "price_micros"
        case grossCents = "gross_cents"
        case feeCents = "fee_cents"
        case taxCents = "tax_cents"
        case netCents = "net_cents"
        case note
    }
}

struct PortfolioImportSkipped: Decodable, Equatable, Hashable {
    let fileName: String
    let reason: String

    enum CodingKeys: String, CodingKey {
        case fileName = "file_name"
        case reason
    }
}

struct PortfolioImportOtherDepot: Decodable, Equatable, Hashable {
    let numberEnding: String
    let documentCount: Int

    enum CodingKeys: String, CodingKey {
        case numberEnding = "number_ending"
        case documentCount = "document_count"
    }
}

struct PortfolioImportPreview: Decodable, Equatable {
    let depot: PortfolioImportDepot
    let holdings: PortfolioImportHoldings?
    let derived: PortfolioImportDerived?
    let rows: [PortfolioImportRow]
    let newCount: Int
    let duplicateCount: Int
    let matchedCount: Int
    /// Documents without bookings, such as account statements.
    let notBookingCount: Int
    let otherDepots: [PortfolioImportOtherDepot]
    let skipped: [PortfolioImportSkipped]
    /// The import refuses the files as a whole while there are any.
    let errors: [String]

    enum CodingKeys: String, CodingKey {
        case depot
        case holdings
        case derived
        case rows
        case newCount = "new_count"
        case duplicateCount = "duplicate_count"
        case matchedCount = "matched_count"
        case notBookingCount = "not_booking_count"
        case otherDepots = "other_depots"
        case skipped
        case errors
    }
}

struct PortfolioImportResult: Decodable, Equatable {
    let accountID: Int
    let depotCreated: Bool
    let depotNumberSet: Bool
    let importedCount: Int
    let holdingsImported: Bool
    let duplicateCount: Int
    let matchedCount: Int
    let skipped: [PortfolioImportSkipped]
    let transactionIDs: [Int]
    let snapshotID: Int?

    enum CodingKeys: String, CodingKey {
        case accountID = "account_id"
        case depotCreated = "depot_created"
        case depotNumberSet = "depot_number_set"
        case importedCount = "imported_count"
        case holdingsImported = "holdings_imported"
        case duplicateCount = "duplicate_count"
        case matchedCount = "matched_count"
        case skipped
        case transactionIDs = "transaction_ids"
        case snapshotID = "snapshot_id"
    }

    /// The body that undoes this import.
    var undo: PortfolioImportUndoRequest {
        PortfolioImportUndoRequest(
            accountID: accountID,
            transactionIDs: transactionIDs,
            snapshotID: snapshotID,
            depotCreated: depotCreated,
            depotNumberSet: depotNumberSet
        )
    }
}

struct PortfolioImportUndoRequest: Encodable {
    let accountID: Int
    let transactionIDs: [Int]
    let snapshotID: Int?
    let depotCreated: Bool
    let depotNumberSet: Bool

    enum CodingKeys: String, CodingKey {
        case accountID = "account_id"
        case transactionIDs = "transaction_ids"
        case snapshotID = "snapshot_id"
        case depotCreated = "depot_created"
        case depotNumberSet = "depot_number_set"
    }
}

/// Where an import's bookings go: a depot, or a new one the commit creates.
enum PortfolioImportTarget: Equatable {
    /// The preview picks the depot the files' number names, else `suggested`.
    case automatic(suggested: Int?)
    case depot(Int)
    case newDepot(name: String)
}

/// A file picked for an import, read into memory.
struct PortfolioImportFile: Equatable {
    let name: String
    let data: Data

    var mimeType: String {
        switch (name as NSString).pathExtension.lowercased() {
        case "pdf": "application/pdf"
        case "zip": "application/zip"
        case "csv": "text/csv"
        default: "application/octet-stream"
        }
    }
}
