import Foundation

/// One method per portfolio endpoint. `depotID` nil means every real depot. Days go out as
/// `PortfolioDay.iso(_:)` strings. Screens call these through `AppModel.chart` (reads) and
/// `AppModel.perform` (writes).
extension ExpensesAPIClient {
    // MARK: Preferences

    func portfolioPreferences(token: String) async throws -> PortfolioPreferences {
        try await request(path: "/api/portfolio/preferences", bearerToken: token)
    }

    func savePortfolioPreferences(_ body: PortfolioPreferencesUpdate, token: String) async throws -> PortfolioPreferences {
        try await request(path: "/api/portfolio/preferences", method: "PUT", bearerToken: token, body: body)
    }

    // MARK: Depots

    func portfolioAccounts(token: String) async throws -> [PortfolioAccount] {
        let response: PortfolioAccountsResponse = try await request(path: "/api/portfolio/accounts", bearerToken: token)
        return response.accounts
    }

    func createPortfolioAccount(_ body: PortfolioAccountRequest, token: String) async throws -> PortfolioAccount {
        try await request(path: "/api/portfolio/accounts", method: "POST", bearerToken: token, body: body)
    }

    func updatePortfolioAccount(id: Int, body: PortfolioAccountRequest, token: String) async throws -> PortfolioAccount {
        try await request(path: "/api/portfolio/accounts/\(id)", method: "PUT", bearerToken: token, body: body)
    }

    func archivePortfolioAccount(id: Int, token: String) async throws -> PortfolioAccount {
        try await request(path: "/api/portfolio/accounts/\(id)/archive", method: "POST", bearerToken: token)
    }

    func restorePortfolioAccount(id: Int, token: String) async throws -> PortfolioAccount {
        try await request(path: "/api/portfolio/accounts/\(id)/restore", method: "POST", bearerToken: token)
    }

    /// Refused (409) while the depot has bookings.
    func deletePortfolioAccount(id: Int, token: String) async throws {
        let _: EmptyResponse = try await request(path: "/api/portfolio/accounts/\(id)", method: "DELETE", bearerToken: token)
    }

    func portfolioSnapshots(accountID: Int, token: String) async throws -> [PortfolioSnapshot] {
        let response: PortfolioSnapshots = try await request(path: "/api/portfolio/accounts/\(accountID)/snapshots", bearerToken: token)
        return response.snapshots
    }

    func deletePortfolioSnapshot(id: Int, token: String) async throws {
        let _: EmptyResponse = try await request(path: "/api/portfolio/snapshots/\(id)", method: "DELETE", bearerToken: token)
    }

    // MARK: Bookings

    /// Every booking, newest first; filtered to a depot or a security, or only the newest `limit`.
    func portfolioTransactions(accountID: Int? = nil, instrumentID: Int? = nil, limit: Int? = nil, token: String) async throws -> [PortfolioTransaction] {
        let path = portfolioPath("/api/portfolio/transactions", [
            "account_id": accountID.map(String.init),
            "instrument_id": instrumentID.map(String.init),
            "limit": limit.map(String.init),
        ])
        let response: PortfolioTransactionsResponse = try await request(path: path, bearerToken: token)
        return response.transactions
    }

    func createPortfolioTransaction(_ body: PortfolioTransactionRequest, token: String) async throws -> PortfolioTransaction {
        try await request(path: "/api/portfolio/transactions", method: "POST", bearerToken: token, body: body)
    }

    func updatePortfolioTransaction(id: Int, body: PortfolioTransactionRequest, token: String) async throws -> PortfolioTransaction {
        try await request(path: "/api/portfolio/transactions/\(id)", method: "PUT", bearerToken: token, body: body)
    }

    func deletePortfolioTransaction(id: Int, token: String) async throws {
        let _: EmptyResponse = try await request(path: "/api/portfolio/transactions/\(id)", method: "DELETE", bearerToken: token)
    }

    func portfolioDerivedEntries(depotID: Int?, token: String) async throws -> [PortfolioDerivedEntry] {
        let response: PortfolioDerivedEntries = try await request(
            path: portfolioPath("/api/portfolio/derived-entries", ["depot_id": depotID.map(String.init)]),
            bearerToken: token
        )
        return response.entries
    }

    // MARK: CFDs

    func portfolioCfds(depotID: Int, token: String) async throws -> PortfolioCfds {
        try await request(path: "/api/portfolio/accounts/\(depotID)/cfds", bearerToken: token)
    }

    /// The underlying a Yahoo symbol names, with its latest close; 422 when Yahoo has none.
    func lookupCfdUnderlying(symbol: String, token: String) async throws -> PortfolioMarketSeriesLookup {
        try await request(path: portfolioPath("/api/portfolio/cfd-underlyings/lookup", ["symbol": symbol]), bearerToken: token)
    }

    func addPortfolioCfd(_ body: PortfolioCfdRequest, token: String) async throws -> PortfolioCfd {
        try await request(path: "/api/portfolio/cfds", method: "POST", bearerToken: token, body: body)
    }

    func updatePortfolioCfd(id: Int, body: PortfolioCfdRequest, token: String) async throws -> PortfolioCfd {
        try await request(path: "/api/portfolio/cfds/\(id)", method: "PUT", bearerToken: token, body: body)
    }

    func deletePortfolioCfd(id: Int, token: String) async throws {
        let _: EmptyResponse = try await request(path: "/api/portfolio/cfds/\(id)", method: "DELETE", bearerToken: token)
    }

    func addPortfolioCfdFee(_ body: PortfolioCfdFeeRequest, token: String) async throws -> PortfolioCfdFee {
        try await request(path: "/api/portfolio/cfd-fees", method: "POST", bearerToken: token, body: body)
    }

    func deletePortfolioCfdFee(id: Int, token: String) async throws {
        let _: EmptyResponse = try await request(path: "/api/portfolio/cfd-fees/\(id)", method: "DELETE", bearerToken: token)
    }

    // MARK: Securities

    /// Finds or adds a security by ISIN; with `yahooSymbol`, checks and sets that symbol
    /// for everyone holding it.
    func addPortfolioInstrument(_ body: PortfolioInstrumentRequest, token: String) async throws -> PortfolioInstrument {
        try await request(path: "/api/portfolio/instruments", method: "POST", bearerToken: token, body: body)
    }

    /// The company logo as PNG data, for an instrument with `hasLogo`.
    func portfolioInstrumentLogo(instrumentID: Int, token: String) async throws -> Data {
        try await dataRequest(path: "/api/portfolio/instruments/\(instrumentID)/logo", bearerToken: token).0
    }

    func portfolioPriceHistory(instrumentID: Int, start: Date? = nil, end: Date? = nil, token: String) async throws -> PortfolioPriceHistory {
        try await request(
            path: portfolioPath("/api/portfolio/instruments/\(instrumentID)/prices", [
                "start": start.map(PortfolioDay.iso),
                "end": end.map(PortfolioDay.iso),
            ]),
            bearerToken: token
        )
    }

    func portfolioInstrumentIntraday(instrumentID: Int, range: IntradayRange, token: String) async throws -> PortfolioInstrumentIntraday {
        try await request(
            path: portfolioPath("/api/portfolio/instruments/\(instrumentID)/intraday", ["range": range.rawValue]),
            bearerToken: token
        )
    }

    func portfolioManualPrices(instrumentID: Int, token: String) async throws -> [PortfolioManualPrice] {
        let response: PortfolioManualPrices = try await request(path: "/api/portfolio/instruments/\(instrumentID)/manual-prices", bearerToken: token)
        return response.prices
    }

    func setPortfolioManualPrice(instrumentID: Int, body: PortfolioManualPriceRequest, token: String) async throws -> PortfolioManualPrice {
        try await request(path: "/api/portfolio/instruments/\(instrumentID)/manual-prices", method: "PUT", bearerToken: token, body: body)
    }

    func deletePortfolioManualPrice(instrumentID: Int, on day: Date, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/portfolio/instruments/\(instrumentID)/manual-prices/\(PortfolioDay.iso(day))",
            method: "DELETE",
            bearerToken: token
        )
    }

    /// The security's stored close or own price on a day, as a buy or sell starts its price.
    func portfolioPriceOn(isin: String, on day: Date, depotID: Int?, token: String) async throws -> PortfolioPricePoint? {
        let response: PortfolioPriceOn = try await request(
            path: portfolioPath("/api/portfolio/price-on", [
                "isin": isin,
                "on": PortfolioDay.iso(day),
                "depot_id": depotID.map(String.init),
            ]),
            bearerToken: token
        )
        return response.price
    }

    func portfolioInstrumentSettings(instrumentID: Int, token: String) async throws -> PortfolioInstrumentSettings {
        try await request(path: "/api/portfolio/instruments/\(instrumentID)/settings", bearerToken: token)
    }

    /// Every security's settings, for the tags already in use.
    func portfolioAllInstrumentSettings(token: String) async throws -> [PortfolioInstrumentSettings] {
        let response: PortfolioInstrumentSettingsList = try await request(path: "/api/portfolio/instrument-settings", bearerToken: token)
        return response.settings
    }

    func updatePortfolioInstrumentSettings(
        instrumentID: Int,
        _ body: PortfolioInstrumentSettingsUpdate,
        token: String
    ) async throws -> PortfolioInstrumentSettings {
        try await request(path: "/api/portfolio/instruments/\(instrumentID)/settings", method: "PATCH", bearerToken: token, body: body)
    }

    // MARK: Analytics

    /// `asOf` nil for today.
    func portfolioHoldings(depotID: Int?, asOf: Date? = nil, token: String) async throws -> PortfolioHoldings {
        try await request(
            path: portfolioPath("/api/portfolio/holdings", [
                "as_of": asOf.map(PortfolioDay.iso),
                "depot_id": depotID.map(String.init),
            ]),
            bearerToken: token
        )
    }

    /// `start` nil for all time, `end` nil for today (`PortfolioRangeSelection.window`).
    func portfolioPerformance(start: Date?, end: Date?, depotID: Int?, token: String) async throws -> PortfolioPerformance {
        try await request(
            path: portfolioPath("/api/portfolio/performance", [
                "start": start.map(PortfolioDay.iso),
                "end": end.map(PortfolioDay.iso),
                "depot_id": depotID.map(String.init),
            ]),
            bearerToken: token
        )
    }

    func portfolioReturns(depotID: Int?, token: String) async throws -> PortfolioReturns {
        try await request(path: portfolioPath("/api/portfolio/returns", ["depot_id": depotID.map(String.init)]), bearerToken: token)
    }

    func portfolioIntraday(range: IntradayRange, depotID: Int?, token: String) async throws -> PortfolioIntraday {
        try await request(
            path: portfolioPath("/api/portfolio/intraday", ["range": range.rawValue, "depot_id": depotID.map(String.init)]),
            bearerToken: token
        )
    }

    func portfolioRealizedGains(depotID: Int?, token: String) async throws -> PortfolioRealizedGains {
        try await request(path: portfolioPath("/api/portfolio/realized-gains", ["depot_id": depotID.map(String.init)]), bearerToken: token)
    }

    func portfolioDividends(depotID: Int?, token: String) async throws -> PortfolioDividends {
        try await request(path: portfolioPath("/api/portfolio/dividends", ["depot_id": depotID.map(String.init)]), bearerToken: token)
    }

    func portfolioDividendIncome(depotID: Int?, token: String) async throws -> PortfolioDividendIncome {
        try await request(path: portfolioPath("/api/portfolio/dividend-income", ["depot_id": depotID.map(String.init)]), bearerToken: token)
    }

    func portfolioFeesAndTaxes(depotID: Int?, token: String) async throws -> PortfolioFeesTaxes {
        try await request(path: portfolioPath("/api/portfolio/fees-and-taxes", ["depot_id": depotID.map(String.init)]), bearerToken: token)
    }

    func portfolioNetWorth(start: Date? = nil, end: Date? = nil, token: String) async throws -> PortfolioNetWorth {
        try await request(
            path: portfolioPath("/api/portfolio/net-worth", ["start": start.map(PortfolioDay.iso), "end": end.map(PortfolioDay.iso)]),
            bearerToken: token
        )
    }

    // MARK: Year summary

    /// `year` nil for the current one.
    func portfolioYearSummary(year: Int?, token: String) async throws -> PortfolioYearSummary {
        try await request(path: portfolioPath("/api/portfolio/year-summary", ["year": year.map(String.init)]), bearerToken: token)
    }

    func portfolioYearSummaryCSV(year: Int, table: YearSummaryTable, token: String) async throws -> AttachmentDownload {
        let (data, response) = try await dataRequest(
            path: portfolioPath("/api/portfolio/year-summary.csv", ["year": String(year), "table": table.rawValue]),
            bearerToken: token
        )
        return AttachmentDownload(
            data: data,
            filename: filename(from: response) ?? "portfolio_\(year)_\(table.rawValue).csv",
            mimeType: response.value(forHTTPHeaderField: "Content-Type") ?? "text/csv"
        )
    }

    // MARK: Tags

    func portfolioTagTargets(token: String) async throws -> [PortfolioTagTarget] {
        let response: PortfolioTagTargets = try await request(path: "/api/portfolio/tag-targets", bearerToken: token)
        return response.targets
    }

    /// Replaces every target; together at most 100 %.
    func replacePortfolioTagTargets(_ targets: [PortfolioTagTarget], token: String) async throws -> [PortfolioTagTarget] {
        let response: PortfolioTagTargets = try await request(
            path: "/api/portfolio/tag-targets",
            method: "PUT",
            bearerToken: token,
            body: PortfolioTagTargets(targets: targets)
        )
        return response.targets
    }

    /// Every real depot's value by tag; with `investCents`, where that amount goes.
    func portfolioTagAllocation(investCents: Int?, token: String) async throws -> PortfolioTagAllocation {
        try await request(path: portfolioPath("/api/portfolio/allocation/tags", ["invest_cents": investCents.map(String.init)]), bearerToken: token)
    }

    // MARK: Imports

    /// The bookings csv's columns with one example per type.
    func portfolioImportTemplate(token: String) async throws -> AttachmentDownload {
        let (data, response) = try await dataRequest(path: "/api/portfolio/imports/template.csv", bearerToken: token)
        return AttachmentDownload(
            data: data,
            filename: filename(from: response) ?? "portfolio_bookings.csv",
            mimeType: response.value(forHTTPHeaderField: "Content-Type") ?? "text/csv"
        )
    }

    /// What the files hold and the depot they go to, without storing anything.
    func previewPortfolioImport(files: [PortfolioImportFile], target: PortfolioImportTarget, token: String) async throws -> PortfolioImportPreview {
        var fields: [(String, String)] = []
        switch target {
        case .automatic(let suggested):
            if let suggested {
                fields.append(("suggested_account_id", String(suggested)))
            }
        case .depot(let id):
            fields.append(("account_id", String(id)))
        case .newDepot(let name):
            fields.append(("new_depot_name", name))
        }
        return try await portfolioImportUpload(path: "/api/portfolio/imports/preview", files: files, fields: fields, token: token)
    }

    /// Stores the files' new bookings in a depot or a new one. `isins` maps each holdings
    /// row's WKN to its ISIN, as the preview showed it or the user typed it.
    func commitPortfolioImport(
        files: [PortfolioImportFile],
        target: PortfolioImportTarget,
        isins: [String: String],
        token: String
    ) async throws -> PortfolioImportResult {
        var fields: [(String, String)] = []
        switch target {
        case .automatic:
            throw APIErrorInfo(message: AppLanguage.text("Choose a depot."))
        case .depot(let id):
            fields.append(("account_id", String(id)))
        case .newDepot(let name):
            fields.append(("new_depot_name", name))
        }
        if !isins.isEmpty {
            let json = try JSONSerialization.data(withJSONObject: isins, options: [.sortedKeys])
            fields.append(("isins", String(decoding: json, as: UTF8.self)))
        }
        return try await portfolioImportUpload(path: "/api/portfolio/imports/commit", files: files, fields: fields, token: token)
    }

    /// Removes what an import stored, and a depot it created.
    func undoPortfolioImport(_ body: PortfolioImportUndoRequest, token: String) async throws {
        let _: EmptyResponse = try await request(path: "/api/portfolio/imports/undo", method: "POST", bearerToken: token, body: body)
    }

    // MARK: Helpers

    private func portfolioPath(_ base: String, _ query: KeyValuePairs<String, String?>) -> String {
        var components = URLComponents()
        components.path = base
        let items = query.compactMap { name, value in value.map { URLQueryItem(name: name, value: $0) } }
        components.queryItems = items.isEmpty ? nil : items
        return components.string!
    }

    private func portfolioImportUpload<ResponseBody: Decodable>(
        path: String,
        files: [PortfolioImportFile],
        fields: [(String, String)],
        token: String
    ) async throws -> ResponseBody {
        let boundary = "Boundary-\(UUID().uuidString)"
        var body = Data()
        for (name, value) in fields {
            body.append("--\(boundary)\r\nContent-Disposition: form-data; name=\"\(name)\"\r\n\r\n\(value)\r\n".data(using: .utf8)!)
        }
        for file in files {
            // A quote would end the header's filename early.
            let name = file.name.replacingOccurrences(of: "\"", with: "_")
            body.append("--\(boundary)\r\nContent-Disposition: form-data; name=\"files\"; filename=\"\(name)\"\r\n".data(using: .utf8)!)
            body.append("Content-Type: \(file.mimeType)\r\n\r\n".data(using: .utf8)!)
            body.append(file.data)
            body.append("\r\n".data(using: .utf8)!)
        }
        body.append("--\(boundary)--\r\n".data(using: .utf8)!)
        return try await request(
            path: path,
            method: "POST",
            bearerToken: token,
            contentType: "multipart/form-data; boundary=\(boundary)",
            bodyData: body
        )
    }
}
