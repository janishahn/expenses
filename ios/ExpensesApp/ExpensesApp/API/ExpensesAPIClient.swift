import Foundation

struct ExpensesAPIClient {
    var baseURL: URL?
    var session: URLSession = Self.ephemeralSession

    private static let ephemeralSession = URLSession(configuration: .ephemeral)

    let decoder: JSONDecoder = {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .custom { decoder in
            let container = try decoder.singleValueContainer()
            let value = try container.decode(String.self)
            if let date = BackendDateParser.parse(value) {
                return date
            }
            throw DecodingError.dataCorruptedError(
                in: container,
                debugDescription: AppLanguage.text("Invalid backend date: \(value)")
            )
        }
        return decoder
    }()

    let encoder: JSONEncoder = {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        return encoder
    }()

    func mobileStatus() async throws -> MobileStatus {
        try await request(path: "/api/mobile/status")
    }

    func mobileSetup(_ body: MobileAuthRequest, setupToken: String?) async throws -> MobileAuthIdentity {
        try await request(
            path: "/api/mobile/auth/setup",
            method: "POST",
            extraHeaders: setupToken.map { ["X-Setup-Token": $0] },
            body: body
        )
    }

    func mobileSignup(_ body: MobileAuthRequest) async throws -> MobileAuthIdentity {
        try await request(path: "/api/mobile/auth/signup", method: "POST", body: body)
    }

    func mobileLogin(_ body: MobileAuthRequest) async throws -> MobileAuthIdentity {
        try await request(path: "/api/mobile/auth/login", method: "POST", body: body)
    }

    func mobileMe(token: String) async throws -> MobileAuthIdentity {
        try await request(path: "/api/mobile/auth/me", bearerToken: token)
    }

    func mobileAdminElevation(password: String, token: String) async throws -> AdminElevationResponse {
        try await request(
            path: "/api/mobile/auth/admin-elevation",
            method: "POST",
            bearerToken: token,
            body: AdminElevationRequest(password: password)
        )
    }

    func mobileLogout(token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/mobile/auth/logout",
            method: "POST",
            bearerToken: token
        )
    }

    func mobileSessions(token: String) async throws -> MobileSessionsResponse {
        try await request(path: "/api/mobile/auth/sessions", bearerToken: token)
    }

    func revokeMobileSession(id: Int, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/mobile/auth/sessions/\(id)",
            method: "DELETE",
            bearerToken: token
        )
    }

    func adminAISettings(token: String) async throws -> AISettingsResponse {
        try await request(path: "/api/admin/ai/settings", bearerToken: token)
    }

    func saveAdminAISettings(_ features: [AIFeatureSettings], token: String) async throws -> AISettingsResponse {
        let body = AISettingsUpdate(features: Dictionary(uniqueKeysWithValues: features.map {
            ($0.id, AIFeatureChoice(enabled: $0.enabled, backend: $0.backend, model: $0.model, thinking: $0.thinking))
        }))
        return try await request(path: "/api/admin/ai/settings", method: "PUT", bearerToken: token, body: body)
    }

    func adminAIModels(backend: String, token: String) async throws -> AIModelCatalog {
        var components = URLComponents()
        components.path = "/api/admin/ai/models"
        components.queryItems = [URLQueryItem(name: "backend", value: backend)]
        return try await request(path: components.string ?? "/api/admin/ai/models", bearerToken: token)
    }

    func settings(token: String) async throws -> SettingsResponse {
        try await request(path: "/api/settings", bearerToken: token)
    }

    func saveAutoCategorization(_ body: AutoCategorizationUpdate, token: String) async throws -> AutoCategorizationSettings {
        try await request(path: "/api/settings/auto-categorization", method: "PUT", bearerToken: token, body: body)
    }

    func createOrRotateIngestToken(token: String) async throws -> IngestTokenCreateResponse {
        try await request(path: "/api/settings/ingest-token", method: "POST", bearerToken: token)
    }

    func revokeIngestToken(token: String) async throws {
        let _: EmptyResponse = try await request(path: "/api/settings/ingest-token", method: "DELETE", bearerToken: token)
    }

    func saveBalanceAnchor(id: Int?, body: BalanceAnchorRequest, token: String) async throws -> IDResponse {
        if let id {
            try await request(
                path: "/api/settings/balance-anchors/\(id)",
                method: "PUT",
                bearerToken: token,
                body: body
            )
        } else {
            try await request(path: "/api/settings/balance-anchors", method: "POST", bearerToken: token, body: body)
        }
    }

    func deleteBalanceAnchor(id: Int, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/settings/balance-anchors/\(id)",
            method: "DELETE",
            bearerToken: token
        )
    }

    func previewCSV(filename: String, data: Data, token: String) async throws -> CSVPreviewResponse {
        try await fileUpload(
            path: "/api/import/csv/preview",
            filename: filename,
            mimeType: "text/csv",
            data: data,
            token: token
        )
    }

    func commitCSV(filename: String, data: Data, token: String) async throws -> CSVCommitResponse {
        try await fileUpload(
            path: "/api/import/csv/commit",
            filename: filename,
            mimeType: "text/csv",
            data: data,
            token: token
        )
    }

    func dashboard(
        period: PeriodSelection,
        excludedTagIDs: [Int] = [],
        token: String
    ) async throws -> DashboardResponse {
        var components = URLComponents()
        components.path = "/api/dashboard"
        var items = period.queryItems
        appendExcludedTags(excludedTagIDs, to: &items)
        components.queryItems = items
        return try await request(path: components.string!, bearerToken: token)
    }

    func balanceHistory(months: Int, token: String) async throws -> BalanceHistoryResponse {
        try await request(path: "/api/dashboard/balance-history?months=\(months)", bearerToken: token)
    }

    func categorySpendingBands(
        period: PeriodSelection,
        excludedTagIDs: [Int],
        months: Int,
        token: String
    ) async throws -> CategoryBandsResponse {
        var components = URLComponents()
        components.path = "/api/category-breakdown"
        var items = period.queryItems + [
            URLQueryItem(name: "view", value: "monthly"),
            URLQueryItem(name: "months", value: String(months)),
        ]
        appendExcludedTags(excludedTagIDs, to: &items)
        components.queryItems = items
        return try await request(path: components.string!, bearerToken: token)
    }

    func transactions(_ query: TransactionQuery, page: Int, limit: Int = 50, token: String) async throws -> TransactionsResponse {
        try await request(path: listPath("/api/transactions", query.queryItems, page: page, limit: limit), bearerToken: token)
    }

    func uncategorizedTransactions(
        _ query: TransactionQuery,
        page: Int,
        limit: Int = 50,
        token: String
    ) async throws -> UncategorizedTransactionsResponse {
        try await request(
            path: listPath("/api/transactions/uncategorized", query.queryItems, page: page, limit: limit),
            bearerToken: token
        )
    }

    func exportTransactionsCSV(_ query: TransactionQuery, token: String) async throws -> AttachmentDownload {
        var components = URLComponents()
        components.path = "/api/transactions/export.csv"
        components.queryItems = query.queryItems
        let (data, response) = try await dataRequest(path: components.string!, bearerToken: token)
        return AttachmentDownload(
            data: data,
            filename: filename(from: response) ?? "transactions.csv",
            mimeType: response.value(forHTTPHeaderField: "Content-Type") ?? "text/csv"
        )
    }

    func dismissCategorySuggestion(transactionID: Int, categoryID: Int, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/transactions/\(transactionID)/category-suggestion/dismiss",
            method: "POST",
            bearerToken: token,
            body: CategorySuggestionDismissRequest(categoryID: categoryID)
        )
    }

    func transactionDetail(id: Int, token: String) async throws -> TransactionDetail {
        try await request(path: "/api/transactions/\(id)", bearerToken: token)
    }

    func transactionReimbursements(id: Int, token: String) async throws -> TransactionReimbursementsResponse {
        try await request(path: "/api/transactions/\(id)/reimbursements", bearerToken: token)
    }

    func openReimbursements(expenseID: Int, token: String) async throws -> OpenReimbursementsResponse {
        try await request(path: "/api/transactions/\(expenseID)/open-reimbursements", bearerToken: token)
    }

    func searchReimbursementExpenses(
        reimbursementID: Int,
        query: String,
        token: String
    ) async throws -> ReimbursementExpenseSearchResponse {
        var components = URLComponents()
        components.path = "/api/reimbursements/\(reimbursementID)/expense-search"
        components.queryItems = [URLQueryItem(name: "q", value: query)]
        return try await request(
            path: components.string ?? "/api/reimbursements/\(reimbursementID)/expense-search",
            bearerToken: token
        )
    }

    func saveReimbursementAllocation(
        reimbursementID: Int,
        body: ReimbursementAllocationRequest,
        token: String
    ) async throws -> AllocationIDResponse {
        try await request(
            path: "/api/reimbursements/\(reimbursementID)/allocations",
            method: "POST",
            bearerToken: token,
            body: body
        )
    }

    func deleteReimbursementAllocation(id: Int, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/reimbursements/allocations/\(id)",
            method: "DELETE",
            bearerToken: token
        )
    }

    func deletedTransactions(page: Int, token: String) async throws -> DeletedTransactionsResponse {
        try await request(path: "/api/transactions/deleted?page=\(page)&limit=50", bearerToken: token)
    }

    func restoreDeletedTransactions(ids: [Int], token: String) async throws -> TransactionsRestoredResponse {
        try await request(
            path: "/api/transactions/deleted/restore",
            method: "POST",
            bearerToken: token,
            body: TransactionIDsRequest(ids: ids)
        )
    }

    func purgeDeletedTransactions(ids: [Int], token: String) async throws -> TransactionsPurgedResponse {
        try await request(
            path: "/api/transactions/deleted/purge",
            method: "POST",
            bearerToken: token,
            body: TransactionIDsRequest(ids: ids)
        )
    }

    func assistantSettings(token: String) async throws -> AssistantSettings {
        try await request(path: "/api/assistant/settings", bearerToken: token)
    }

    func saveAssistantSettings(_ body: AssistantSettings, token: String) async throws -> AssistantSettings {
        try await request(path: "/api/assistant/settings", method: "PUT", bearerToken: token, body: body)
    }

    func assistantChats(token: String) async throws -> [AssistantChatSummary] {
        try await request(path: "/api/assistant/chats", bearerToken: token)
    }

    func assistantChat(id: String, token: String) async throws -> AssistantChat {
        try await request(path: "/api/assistant/chats/\(id)", bearerToken: token)
    }

    func assistantMessageStream(
        _ body: AssistantMessageRequest,
        token: String
    ) -> AsyncThrowingStream<AssistantStreamEvent, Error> {
        let boundary = "Boundary-\(UUID().uuidString)"
        var form = Data()
        func field(_ name: String, _ value: String) {
            form.append("--\(boundary)\r\nContent-Disposition: form-data; name=\"\(name)\"\r\n\r\n\(value)\r\n".data(using: .utf8)!)
        }
        if let chatID = body.chatID {
            field("chat_id", chatID)
        }
        field("message", body.message)
        for (index, image) in body.images.enumerated() {
            form.append(
                "--\(boundary)\r\nContent-Disposition: form-data; name=\"images\"; filename=\"image-\(index + 1).jpg\"\r\nContent-Type: image/jpeg\r\n\r\n"
                    .data(using: .utf8)!
            )
            form.append(image)
            form.append("\r\n".data(using: .utf8)!)
        }
        form.append("--\(boundary)--\r\n".data(using: .utf8)!)
        return assistantStream(
            path: "/api/assistant/messages/stream",
            body: form,
            contentType: "multipart/form-data; boundary=\(boundary)",
            token: token
        )
    }

    func assistantCapabilities(token: String) async throws -> AssistantCapabilities {
        try await request(path: "/api/assistant/capabilities", bearerToken: token)
    }

    func assistantImage(id: Int, token: String) async throws -> Data {
        try await dataRequest(path: "/api/assistant/images/\(id)", bearerToken: token).0
    }

    func assistantRetryStream(chatID: String, token: String) -> AsyncThrowingStream<AssistantStreamEvent, Error> {
        assistantStream(path: "/api/assistant/chats/\(chatID)/retry/stream", body: nil, token: token)
    }

    func assistantFollowStream(chatID: String, token: String) -> AsyncThrowingStream<AssistantStreamEvent, Error> {
        assistantStream(path: "/api/assistant/chats/\(chatID)/stream", method: "GET", body: nil, token: token)
    }

    func stopAssistantTurn(chatID: String, token: String) async throws {
        let _: EmptyResponse = try await request(path: "/api/assistant/chats/\(chatID)/stop", method: "POST", bearerToken: token)
    }

    func assistantDecisionStream(
        chatID: String,
        _ body: AssistantDecisionRequest,
        token: String
    ) -> AsyncThrowingStream<AssistantStreamEvent, Error> {
        assistantStream(path: "/api/assistant/chats/\(chatID)/approvals/stream", body: try? encoder.encode(body), token: token)
    }

    private func assistantStream(
        path: String,
        method: String = "POST",
        body: Data?,
        contentType: String = "application/json",
        token: String
    ) -> AsyncThrowingStream<AssistantStreamEvent, Error> {
        AsyncThrowingStream { continuation in
            let producer = Task {
                do {
                    let baseURL = try validatedBaseURL()
                    guard let url = URL(string: path, relativeTo: baseURL) else {
                        throw APIErrorInfo(message: AppLanguage.text("Request URL is invalid."))
                    }
                    var request = URLRequest(url: url)
                    request.setValue(AppLanguage.code, forHTTPHeaderField: "Accept-Language")
                    request.httpMethod = method
                    request.setValue("application/x-ndjson", forHTTPHeaderField: "Accept")
                    request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
                    if let body {
                        request.setValue(contentType, forHTTPHeaderField: "Content-Type")
                        request.httpBody = body
                    }

                    let (bytes, response) = try await session.bytes(for: request)
                    guard let http = response as? HTTPURLResponse else {
                        throw APIErrorInfo(message: AppLanguage.text("Backend returned an invalid response."))
                    }
                    guard (200..<300).contains(http.statusCode) else {
                        var data = Data()
                        for try await byte in bytes {
                            data.append(byte)
                        }
                        throw APIErrorInfo(
                            message: parseErrorMessage(data) ?? AppLanguage.text("Request failed."),
                            statusCode: http.statusCode,
                            requestID: http.value(forHTTPHeaderField: "X-Request-ID")
                        )
                    }
                    for try await line in bytes.lines {
                        let trimmed = line.trimmingCharacters(in: .whitespacesAndNewlines)
                        if trimmed.isEmpty {
                            continue
                        }
                        continuation.yield(
                            try decoder.decode(AssistantStreamEvent.self, from: Data(trimmed.utf8))
                        )
                    }
                    continuation.finish()
                } catch {
                    continuation.finish(throwing: error)
                }
            }
            continuation.onTermination = { _ in
                producer.cancel()
            }
        }
    }

    func categories(period: PeriodSelection, token: String) async throws -> CategoriesResponse {
        var components = URLComponents()
        components.path = "/api/categories"
        components.queryItems = period.queryItems
        return try await request(path: components.string!, bearerToken: token)
    }

    func categoryOptions(token: String) async throws -> CategoryOptionsResponse {
        try await request(path: "/api/categories/options", bearerToken: token)
    }

    func tagOptions(token: String) async throws -> TagOptionsResponse {
        try await request(path: "/api/tags/options?include_archived=1", bearerToken: token)
    }

    func tags(period: PeriodSelection, token: String) async throws -> TagsResponse {
        var components = URLComponents()
        components.path = "/api/tags"
        components.queryItems = period.queryItems + [URLQueryItem(name: "include_archived", value: "1")]
        return try await request(path: components.string!, bearerToken: token)
    }

    func tagDetail(id: Int, period: PeriodSelection, token: String) async throws -> TagDetailResponse {
        var components = URLComponents()
        components.path = "/api/tags/\(id)"
        components.queryItems = period.queryItems
        return try await request(path: components.string!, bearerToken: token)
    }

    func templates(token: String) async throws -> TemplatesResponse {
        try await request(path: "/api/templates", bearerToken: token)
    }

    func rules(token: String) async throws -> RulesResponse {
        try await request(path: "/api/rules", bearerToken: token)
    }

    func createRule(_ body: RuleMutationRequest, token: String) async throws -> IDResponse {
        try await request(path: "/api/rules", method: "POST", bearerToken: token, body: body)
    }

    func updateRule(id: Int, body: RuleMutationRequest, token: String) async throws -> IDResponse {
        try await request(path: "/api/rules/\(id)", method: "PUT", bearerToken: token, body: body)
    }

    func deleteRule(id: Int, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/rules/\(id)",
            method: "DELETE",
            bearerToken: token
        )
    }

    func previewRule(_ body: RuleMutationRequest, token: String) async throws -> RulePreview {
        try await request(path: "/api/rules/preview", method: "POST", bearerToken: token, body: body)
    }

    func ruleSuggestions(token: String) async throws -> [RuleSuggestion] {
        try await request(path: "/api/ai/rules/suggestions", bearerToken: token)
    }

    func mineRuleSuggestions(token: String) async throws -> [RuleSuggestion] {
        try await request(path: "/api/ai/rules/mine", method: "POST", bearerToken: token)
    }

    func acceptRuleSuggestion(id: Int, token: String) async throws -> IDResponse {
        try await request(path: "/api/ai/rules/suggestions/\(id)/accept", method: "POST", bearerToken: token)
    }

    func rejectRuleSuggestion(id: Int, token: String) async throws -> IDResponse {
        try await request(path: "/api/ai/rules/suggestions/\(id)/reject", method: "POST", bearerToken: token)
    }

    func budgets(month: String, token: String) async throws -> BudgetsResponse {
        try await request(path: "/api/budgets?view=workspace&month=\(month)&year=\(month.prefix(4))", bearerToken: token)
    }

    func budgetBurndown(
        month: String,
        scope: String,
        compareMonth: String?,
        token: String
    ) async throws -> BudgetBurndownResponse {
        var components = URLComponents()
        components.path = "/api/budgets/burndown"
        var items = [
            URLQueryItem(name: "month", value: month),
            URLQueryItem(name: "scope", value: scope),
        ]
        if let compareMonth {
            items.append(URLQueryItem(name: "compare_month", value: compareMonth))
        }
        components.queryItems = items
        return try await request(path: components.string ?? "/api/budgets/burndown", bearerToken: token)
    }

    func digest(weekOf: String?, token: String) async throws -> DigestResponse {
        if let weekOf {
            try await request(path: "/api/digest?week_of=\(weekOf)", bearerToken: token)
        } else {
            try await request(path: "/api/digest", bearerToken: token)
        }
    }

    func forecast(horizon: Int, mode: String, token: String) async throws -> ForecastResponse {
        try await request(path: "/api/forecast?horizon=\(horizon)&mode=\(mode)", bearerToken: token)
    }

    func forecastScenario(
        horizon: Int,
        mode: String,
        modifications: [ForecastScenarioModificationRequest],
        token: String
    ) async throws -> ForecastScenarioResponse {
        try await request(
            path: "/api/forecast/scenario?mode=\(mode)",
            method: "POST",
            bearerToken: token,
            body: ForecastScenarioRequest(horizon: horizon, modifications: modifications)
        )
    }

    func insights(_ query: TransactionQuery, spreadDurables: Bool, token: String) async throws -> InsightsResponse {
        var components = URLComponents()
        components.path = "/api/insights"
        components.queryItems = query.queryItems + [URLQueryItem(name: "spread_durables", value: String(spreadDurables))]
        return try await request(path: components.string!, bearerToken: token)
    }

    func insightsMonthGrid(kind: String, spreadDurables: Bool, token: String) async throws -> InsightsMonthGridResponse {
        try await request(path: "/api/insights/month-grid?kind=\(kind)&spread_durables=\(spreadDurables)", bearerToken: token)
    }

    func insightsRecurringSplit(spreadDurables: Bool, token: String) async throws -> InsightsRecurringSplitResponse {
        try await request(path: "/api/insights/recurring-split?spread_durables=\(spreadDurables)", bearerToken: token)
    }

    func insightsDayCalendar(spreadDurables: Bool, token: String) async throws -> InsightsDayCalendarResponse {
        try await request(path: "/api/insights/day-calendar?spread_durables=\(spreadDurables)", bearerToken: token)
    }

    func insightsBudgetHistory(token: String) async throws -> InsightsBudgetHistoryResponse {
        try await request(path: "/api/insights/budget-history", bearerToken: token)
    }

    func generateReportPDF(_ body: ReportOptionsRequest, token: String) async throws -> AttachmentDownload {
        let (data, response) = try await dataRequest(
            path: "/api/reports/pdf",
            method: "POST",
            bearerToken: token,
            contentType: "application/json",
            bodyData: encoder.encode(body)
        )
        return AttachmentDownload(
            data: data,
            filename: filename(from: response) ?? "expense_report.pdf",
            mimeType: response.value(forHTTPHeaderField: "Content-Type") ?? "application/pdf"
        )
    }

    func exportUserCSV(token: String) async throws -> AttachmentDownload {
        let (data, response) = try await dataRequest(
            path: "/api/export/csv",
            bearerToken: token
        )
        return AttachmentDownload(
            data: data,
            filename: filename(from: response) ?? "expenses_export.csv",
            mimeType: response.value(forHTTPHeaderField: "Content-Type") ?? "text/csv"
        )
    }

    func downloadPortableArchive(token: String) async throws -> URL {
        let baseURL = try validatedBaseURL()
        guard let url = URL(string: "/api/export/portable.zip", relativeTo: baseURL) else {
            throw APIErrorInfo(message: AppLanguage.text("Request URL is invalid."))
        }
        var request = URLRequest(url: url)
        request.setValue(AppLanguage.code, forHTTPHeaderField: "Accept-Language")
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        let (location, response) = try await session.download(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw APIErrorInfo(message: AppLanguage.text("Backend returned an invalid response."))
        }
        guard (200..<300).contains(http.statusCode) else {
            throw APIErrorInfo(
                message: parseErrorMessage((try? Data(contentsOf: location)) ?? Data()) ?? AppLanguage.text("Request failed."),
                statusCode: http.statusCode,
                requestID: http.value(forHTTPHeaderField: "X-Request-ID")
            )
        }
        let destination = FileManager.default.temporaryDirectory
            .appendingPathComponent(filename(from: http) ?? "expenses_portable_export.zip")
        try? FileManager.default.removeItem(at: destination)
        try FileManager.default.moveItem(at: location, to: destination)
        return destination
    }

    func bankRows(
        resolved: Bool,
        outcome: BankRowResolution?,
        account: String?,
        page: Int,
        limit: Int,
        token: String
    ) async throws -> BankRowsPage {
        var components = URLComponents()
        components.path = "/api/reconciliation/bank-rows"
        var items = [
            URLQueryItem(name: "view", value: resolved ? "resolved" : "open"),
            URLQueryItem(name: "page", value: "\(page)"),
            URLQueryItem(name: "limit", value: "\(limit)"),
        ]
        if let outcome {
            items.append(URLQueryItem(name: "outcome", value: outcome.rawValue))
        }
        if let account {
            items.append(URLQueryItem(name: "account", value: account))
        }
        components.queryItems = items
        return try await request(path: components.string ?? components.path, bearerToken: token)
    }

    func bankAccounts(token: String) async throws -> [BankAccount] {
        let response: BankAccountsResponse = try await request(path: "/api/reconciliation/accounts", bearerToken: token)
        return response.accounts
    }

    func bankRowCandidates(rowID: Int, query: String, token: String) async throws -> [BankReconciliationTransaction] {
        var components = URLComponents()
        components.path = "/api/reconciliation/bank-rows/\(rowID)/candidates"
        components.queryItems = [URLQueryItem(name: "query", value: query), URLQueryItem(name: "limit", value: "8")]
        let response: BankRowCandidatesResponse = try await request(
            path: components.string ?? components.path,
            bearerToken: token
        )
        return response.items
    }

    func previewCommerzbankCSV(
        accountLabel: String,
        filename: String,
        data: Data,
        token: String
    ) async throws -> BankStatementPreviewResponse {
        try await commerzbankCSVUpload(
            path: "/api/reconciliation/commerzbank-csv/preview",
            accountLabel: accountLabel,
            filename: filename,
            data: data,
            token: token
        )
    }

    func commitCommerzbankCSV(
        accountLabel: String,
        filename: String,
        data: Data,
        token: String
    ) async throws -> BankStatementImportResponse {
        try await commerzbankCSVUpload(
            path: "/api/reconciliation/commerzbank-csv/commit",
            accountLabel: accountLabel,
            filename: filename,
            data: data,
            token: token
        )
    }

    func acceptBankRowSuggestion(rowID: Int, token: String) async throws -> BankRowActionResponse {
        try await request(
            path: "/api/reconciliation/bank-rows/\(rowID)/accept-suggestion",
            method: "POST",
            bearerToken: token
        )
    }

    func acceptBankRowSuggestions(rowIDs: [Int], token: String) async throws -> BankAcceptSuggestionsResponse {
        try await request(
            path: "/api/reconciliation/bank-rows/accept-suggestions",
            method: "POST",
            bearerToken: token,
            body: BankRowIDsRequest(rowIDs: rowIDs)
        )
    }

    func ignoreOpenBankRows(account: String?, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/reconciliation/bank-rows/ignore-open",
            method: "POST",
            bearerToken: token,
            body: BankIgnoreOpenRequest(account: account)
        )
    }

    func ignoreBankRow(rowID: Int, reason: String, token: String) async throws -> BankRowActionResponse {
        try await request(
            path: "/api/reconciliation/bank-rows/\(rowID)/ignore",
            method: "POST",
            bearerToken: token,
            body: BankRowIgnoreRequest(reason: reason)
        )
    }

    func reopenBankRow(rowID: Int, body: BankRowReopenRequest, token: String) async throws -> BankRowActionResponse {
        try await request(
            path: "/api/reconciliation/bank-rows/\(rowID)/reopen",
            method: "POST",
            bearerToken: token,
            body: body
        )
    }

    func matchBankRow(rowID: Int, body: BankRowMatchRequest, token: String) async throws -> BankRowActionResponse {
        try await request(
            path: "/api/reconciliation/bank-rows/\(rowID)/match-transaction",
            method: "POST",
            bearerToken: token,
            body: body
        )
    }

    func createTransactionFromBankRow(
        rowID: Int,
        body: BankTransactionCreateRequest,
        token: String
    ) async throws -> BankRowActionResponse {
        try await request(
            path: "/api/reconciliation/bank-rows/\(rowID)/create-transaction",
            method: "POST",
            bearerToken: token,
            body: body
        )
    }

    func adminInfo(token: String) async throws -> AdminInfo {
        try await request(path: "/api/admin/info", bearerToken: token)
    }

    func adminSystemHealth(token: String) async throws -> AdminSystemHealth {
        try await request(path: "/api/admin/system-health", bearerToken: token)
    }

    func adminLogs(
        filter: AdminLogFilter,
        search: String,
        cursor: String?,
        token: String
    ) async throws -> AdminLogsResponse {
        try await request(
            path: adminLogsPath(filter: filter, search: search, cursor: cursor),
            bearerToken: token
        )
    }

    func downloadAdminDatabase(token: String) async throws -> AttachmentDownload {
        let (data, response) = try await dataRequest(path: "/api/admin/download-db", bearerToken: token)
        return AttachmentDownload(
            data: data,
            filename: filename(from: response) ?? "expenses_backup.db",
            mimeType: response.value(forHTTPHeaderField: "Content-Type") ?? "application/octet-stream"
        )
    }

    func exportAdminCSV(token: String) async throws -> AttachmentDownload {
        let (data, response) = try await dataRequest(path: "/api/admin/export-csv", bearerToken: token)
        return AttachmentDownload(
            data: data,
            filename: filename(from: response) ?? "expenses_admin_export.csv",
            mimeType: response.value(forHTTPHeaderField: "Content-Type") ?? "text/csv"
        )
    }

    func purgeDeleted(days: Int, token: String) async throws -> AdminPurgeDeletedResponse {
        try await request(
            path: "/api/admin/purge-deleted",
            method: "POST",
            bearerToken: token,
            body: AdminPurgeDeletedRequest(days: days)
        )
    }

    func purgeDeletedPreview(days: Int, token: String) async throws -> AdminPurgeDeletedPreview {
        try await request(path: "/api/admin/purge-deleted/preview?days=\(days)", bearerToken: token)
    }

    func aiUsage(period: AIUsage.Period, scope: AIUsageScope?, chats: Int, token: String) async throws -> AIUsage {
        var components = URLComponents()
        components.path = "/api/admin/ai/usage"
        var items = [URLQueryItem(name: "period", value: period.rawValue), URLQueryItem(name: "chats", value: String(chats))]
        if let scope {
            items.append(URLQueryItem(name: "feature", value: scope.feature))
            items.append(URLQueryItem(name: "model", value: scope.model))
            if let backend = scope.backend {
                items.append(URLQueryItem(name: "backend", value: backend))
            }
        }
        components.queryItems = items
        return try await request(path: components.string ?? "/api/admin/ai/usage", bearerToken: token)
    }

    func aiUsageChat(id: String, token: String) async throws -> AIUsageChatDetail {
        try await request(path: "/api/admin/ai/usage/chats/\(id)", bearerToken: token)
    }

    func rebuildRollups(token: String) async throws -> AdminRebuildRollupsResponse {
        try await request(path: "/api/admin/rebuild-rollups", method: "POST", bearerToken: token)
    }

    func recurringCatchUp(token: String) async throws -> AdminRecurringCatchUpResponse {
        try await request(path: "/api/admin/recurring-catch-up", method: "POST", bearerToken: token)
    }

    func previewLegacySQLite(filename: String, data: Data, token: String) async throws -> LegacySQLitePreviewResponse {
        try await fileUpload(
            path: "/api/import/sqlite/preview",
            filename: filename,
            mimeType: "application/octet-stream",
            data: data,
            token: token
        )
    }

    func commitLegacySQLite(_ body: LegacySQLiteCommitRequest, token: String) async throws -> LegacySQLiteCommitResponse {
        try await request(path: "/api/import/sqlite/commit", method: "POST", bearerToken: token, body: body)
    }

    func saveBudgetOverride(_ body: BudgetOverrideRequest, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/budgets/overrides",
            method: "POST",
            bearerToken: token,
            body: body
        )
    }

    func deleteBudgetOverride(id: Int, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/budgets/overrides/\(id)",
            method: "DELETE",
            bearerToken: token
        )
    }

    func saveBudgetTemplate(_ body: BudgetTemplateRequest, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/budgets/templates",
            method: "POST",
            bearerToken: token,
            body: body
        )
    }

    func applyBudgetTemplateFrom(_ body: BudgetTemplateRequest, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/budgets/templates/apply-from",
            method: "POST",
            bearerToken: token,
            body: body
        )
    }

    func deleteBudgetTemplate(id: Int, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/budgets/templates/\(id)",
            method: "DELETE",
            bearerToken: token
        )
    }

    func recurring(token: String) async throws -> RecurringResponse {
        try await request(path: "/api/recurring", bearerToken: token)
    }

    func recurringOccurrences(ruleID: Int, token: String) async throws -> RecurringOccurrencesResponse {
        try await request(path: "/api/recurring/\(ruleID)/occurrences", bearerToken: token)
    }

    func previewRecurring(_ body: RecurringPreviewRequest, token: String) async throws -> RecurringPreviewResponse {
        try await request(path: "/api/recurring/preview", method: "POST", bearerToken: token, body: body)
    }

    func createRecurringRule(_ body: RecurringRuleRequest, token: String) async throws -> IDResponse {
        try await request(path: "/api/recurring", method: "POST", bearerToken: token, body: body)
    }

    func updateRecurringRule(id: Int, body: RecurringRuleRequest, token: String) async throws -> IDResponse {
        try await request(path: "/api/recurring/\(id)", method: "PUT", bearerToken: token, body: body)
    }

    func deleteRecurringRule(id: Int, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/recurring/\(id)",
            method: "DELETE",
            bearerToken: token
        )
    }

    func createCategory(_ body: CategoryCreateRequest, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/categories",
            method: "POST",
            bearerToken: token,
            body: body
        )
    }

    func updateCategory(id: Int, body: CategoryUpdateRequest, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/categories/\(id)",
            method: "PUT",
            bearerToken: token,
            body: body
        )
    }

    func archiveCategory(id: Int, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/categories/\(id)/archive",
            method: "POST",
            bearerToken: token
        )
    }

    func restoreCategory(id: Int, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/categories/\(id)/restore",
            method: "POST",
            bearerToken: token
        )
    }

    func previewCategoryMerge(_ body: CategoryMergeRequest, token: String) async throws -> MergeResponse {
        try await request(
            path: "/api/categories/merge/preview",
            method: "POST",
            bearerToken: token,
            body: body
        )
    }

    func mergeCategories(_ body: CategoryMergeRequest, token: String) async throws -> MergeResponse {
        try await request(
            path: "/api/categories/merge",
            method: "POST",
            bearerToken: token,
            body: body
        )
    }

    func createTag(_ body: TagMutationRequest, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/tags",
            method: "POST",
            bearerToken: token,
            body: body
        )
    }

    func updateTag(id: Int, body: TagMutationRequest, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/tags/\(id)",
            method: "PUT",
            bearerToken: token,
            body: body
        )
    }

    func deleteTag(id: Int, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/tags/\(id)",
            method: "DELETE",
            bearerToken: token
        )
    }

    func archiveTag(id: Int, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/tags/\(id)/archive",
            method: "POST",
            bearerToken: token
        )
    }

    func restoreTag(id: Int, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/tags/\(id)/restore",
            method: "POST",
            bearerToken: token
        )
    }

    func previewTagMerge(_ body: TagMergeRequest, token: String) async throws -> MergeResponse {
        try await request(
            path: "/api/tags/merge/preview",
            method: "POST",
            bearerToken: token,
            body: body
        )
    }

    func mergeTags(_ body: TagMergeRequest, token: String) async throws -> MergeResponse {
        try await request(
            path: "/api/tags/merge",
            method: "POST",
            bearerToken: token,
            body: body
        )
    }

    func createTemplate(_ body: TemplateMutationRequest, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/templates",
            method: "POST",
            bearerToken: token,
            body: body
        )
    }

    func updateTemplate(id: Int, body: TemplateMutationRequest, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/templates/\(id)",
            method: "PUT",
            bearerToken: token,
            body: body
        )
    }

    func deleteTemplate(id: Int, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/templates/\(id)",
            method: "DELETE",
            bearerToken: token
        )
    }

    func reorderTemplates(_ body: TemplateReorderRequest, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/templates/reorder",
            method: "POST",
            bearerToken: token,
            body: body
        )
    }

    func createTransaction(_ body: TransactionMutationRequest, token: String) async throws -> IDResponse {
        try await request(path: "/api/transactions", method: "POST", bearerToken: token, body: body)
    }

    func updateTransaction(id: Int, body: TransactionMutationRequest, token: String) async throws -> TransactionSavedResponse {
        try await request(path: "/api/transactions/\(id)", method: "PUT", bearerToken: token, body: body)
    }

    func deleteTransaction(id: Int, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/transactions/\(id)",
            method: "DELETE",
            bearerToken: token
        )
    }

    func uploadAttachment(
        transactionID: Int,
        filename: String,
        mimeType: String,
        data: Data,
        replacing: Int? = nil,
        token: String
    ) async throws -> ReceiptAttachment {
        let boundary = "Boundary-\(UUID().uuidString)"
        var body = Data()
        if let replacing {
            body.append("--\(boundary)\r\n".data(using: .utf8)!)
            body.append("Content-Disposition: form-data; name=\"replaces_attachment_id\"\r\n\r\n\(replacing)\r\n".data(using: .utf8)!)
        }
        body.append("--\(boundary)\r\n".data(using: .utf8)!)
        body.append(
            "Content-Disposition: form-data; name=\"file\"; filename=\"\(filename)\"\r\n"
                .data(using: .utf8)!
        )
        body.append("Content-Type: \(mimeType)\r\n\r\n".data(using: .utf8)!)
        body.append(data)
        body.append("\r\n--\(boundary)--\r\n".data(using: .utf8)!)

        return try await request(
            path: "/api/transactions/\(transactionID)/attachments",
            method: "POST",
            bearerToken: token,
            contentType: "multipart/form-data; boundary=\(boundary)",
            bodyData: body
        )
    }

    func attachmentThumbnail(id: Int, token: String) async throws -> Data {
        try await dataRequest(path: "/api/attachments/\(id)/thumbnail", bearerToken: token).0
    }

    func saveDurablePurchase(transactionID: Int, body: DurablePurchaseRequest, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/transactions/\(transactionID)/durable",
            method: "POST",
            bearerToken: token,
            body: body
        )
    }

    func deleteDurablePurchase(transactionID: Int, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/transactions/\(transactionID)/durable",
            method: "DELETE",
            bearerToken: token
        )
    }

    func downloadAttachment(_ attachment: ReceiptAttachment, token: String) async throws -> AttachmentDownload {
        let (data, response) = try await dataRequest(
            path: "/api/attachments/\(attachment.id)/download",
            bearerToken: token
        )
        return AttachmentDownload(
            data: data,
            filename: filename(from: response) ?? attachment.originalFilename,
            mimeType: response.value(forHTTPHeaderField: "Content-Type") ?? attachment.mimeType
        )
    }

    func readReceiptItems(attachmentID: Int, token: String) async throws -> ReceiptAttachment {
        try await request(path: "/api/attachments/\(attachmentID)/items/read", method: "POST", bearerToken: token)
    }

    func renameReceiptItem(attachmentID: Int, itemID: Int, product: String, token: String) async throws -> ReceiptAttachment {
        try await request(
            path: "/api/attachments/\(attachmentID)/items/\(itemID)",
            method: "PUT",
            bearerToken: token,
            body: ReceiptItemProductRequest(product: product)
        )
    }

    func deleteAttachment(id: Int, token: String) async throws {
        let _: EmptyResponse = try await request(
            path: "/api/attachments/\(id)",
            method: "DELETE",
            bearerToken: token
        )
    }

    func previewBulkEdit(_ body: BulkEditRequest, token: String) async throws -> BulkEditResponse {
        try await request(path: "/api/transactions/bulk/preview", method: "POST", bearerToken: token, body: body)
    }

    func applyBulkEdit(_ body: BulkEditRequest, token: String) async throws -> BulkEditResponse {
        try await request(path: "/api/transactions/bulk/apply", method: "POST", bearerToken: token, body: body)
    }

    private func commerzbankCSVUpload<ResponseBody: Decodable>(
        path: String,
        accountLabel: String,
        filename: String,
        data: Data,
        token: String
    ) async throws -> ResponseBody {
        let boundary = "Boundary-\(UUID().uuidString)"
        var body = Data()
        body.append("--\(boundary)\r\n".data(using: .utf8)!)
        body.append("Content-Disposition: form-data; name=\"account_label\"\r\n\r\n".data(using: .utf8)!)
        body.append(accountLabel.data(using: .utf8)!)
        body.append("\r\n--\(boundary)\r\n".data(using: .utf8)!)
        body.append(
            "Content-Disposition: form-data; name=\"file\"; filename=\"\(filename)\"\r\n"
                .data(using: .utf8)!
        )
        body.append("Content-Type: text/csv\r\n\r\n".data(using: .utf8)!)
        body.append(data)
        body.append("\r\n--\(boundary)--\r\n".data(using: .utf8)!)

        return try await request(
            path: path,
            method: "POST",
            bearerToken: token,
            contentType: "multipart/form-data; boundary=\(boundary)",
            bodyData: body
        )
    }

    private func listPath(_ base: String, _ queryItems: [URLQueryItem], page: Int, limit: Int = 50) -> String {
        var components = URLComponents()
        components.path = base
        components.queryItems = queryItems + [
            URLQueryItem(name: "page", value: String(page)),
            URLQueryItem(name: "limit", value: String(limit)),
        ]
        return components.string!
    }

    private func appendExcludedTags(_ tagIDs: [Int], to items: inout [URLQueryItem]) {
        let value = Array(Set(tagIDs)).sorted().map(String.init).joined(separator: ",")
        if !value.isEmpty {
            items.append(URLQueryItem(name: "exclude_tags", value: value))
        }
    }

    private func adminLogsPath(filter: AdminLogFilter, search: String, cursor: String?) -> String {
        var components = URLComponents()
        components.path = "/api/admin/logs"
        var items = [URLQueryItem(name: "limit", value: "40")]
        if let cursor {
            items.append(URLQueryItem(name: "cursor", value: cursor))
        }
        switch filter {
        case .errors:
            items.append(URLQueryItem(name: "error_only", value: "true"))
        case .ingest:
            items.append(URLQueryItem(name: "path", value: "/api/ingest"))
        case .imports:
            items.append(URLQueryItem(name: "q", value: "import_"))
        case .scheduler:
            items.append(URLQueryItem(name: "q", value: "scheduler_"))
        case .all:
            break
        }
        let trimmedSearch = search.trimmingCharacters(in: .whitespacesAndNewlines)
        if !trimmedSearch.isEmpty {
            items.removeAll { $0.name == "q" }
            items.append(URLQueryItem(name: "q", value: trimmedSearch))
        }
        components.queryItems = items
        return components.string ?? "/api/admin/logs?limit=40"
    }

    private func fileUpload<ResponseBody: Decodable>(
        path: String,
        filename: String,
        mimeType: String,
        data: Data,
        token: String
    ) async throws -> ResponseBody {
        let boundary = "Boundary-\(UUID().uuidString)"
        var body = Data()
        body.append("--\(boundary)\r\n".data(using: .utf8)!)
        body.append(
            "Content-Disposition: form-data; name=\"file\"; filename=\"\(filename)\"\r\n"
                .data(using: .utf8)!
        )
        body.append("Content-Type: \(mimeType)\r\n\r\n".data(using: .utf8)!)
        body.append(data)
        body.append("\r\n--\(boundary)--\r\n".data(using: .utf8)!)

        return try await request(
            path: path,
            method: "POST",
            bearerToken: token,
            contentType: "multipart/form-data; boundary=\(boundary)",
            bodyData: body
        )
    }

    func request<ResponseBody: Decodable, RequestBody: Encodable>(
        path: String,
        method: String = "GET",
        bearerToken: String? = nil,
        extraHeaders: [String: String]? = nil,
        body: RequestBody
    ) async throws -> ResponseBody {
        try await request(
            path: path,
            method: method,
            bearerToken: bearerToken,
            extraHeaders: extraHeaders,
            bodyData: encoder.encode(body)
        )
    }

    func request<ResponseBody: Decodable>(
        path: String,
        method: String = "GET",
        bearerToken: String? = nil
    ) async throws -> ResponseBody {
        try await request(
            path: path,
            method: method,
            bearerToken: bearerToken,
            bodyData: nil
        )
    }

    func request<ResponseBody: Decodable>(
        path: String,
        method: String,
        bearerToken: String?,
        extraHeaders: [String: String]? = nil,
        bodyData: Data?
    ) async throws -> ResponseBody {
        try await request(
            path: path,
            method: method,
            bearerToken: bearerToken,
            extraHeaders: extraHeaders,
            contentType: bodyData == nil ? nil : "application/json",
            bodyData: bodyData
        )
    }

    func request<ResponseBody: Decodable>(
        path: String,
        method: String,
        bearerToken: String?,
        extraHeaders: [String: String]? = nil,
        contentType: String?,
        bodyData: Data?
    ) async throws -> ResponseBody {
        let url = try urlKeepingPlusSigns(path)

        var request = URLRequest(url: url)

        request.setValue(AppLanguage.code, forHTTPHeaderField: "Accept-Language")
        request.httpMethod = method
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let bearerToken {
            request.setValue("Bearer \(bearerToken)", forHTTPHeaderField: "Authorization")
        }
        extraHeaders?.forEach { name, value in
            request.setValue(value, forHTTPHeaderField: name)
        }
        if let bodyData {
            request.httpBody = bodyData
            request.setValue(contentType ?? "application/octet-stream", forHTTPHeaderField: "Content-Type")
        }

        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw APIErrorInfo(message: AppLanguage.text("Backend returned an invalid response."))
        }
        guard (200..<300).contains(http.statusCode) else {
            throw APIErrorInfo(
                message: parseErrorMessage(data) ?? AppLanguage.text("Request failed."),
                statusCode: http.statusCode,
                requestID: http.value(forHTTPHeaderField: "X-Request-ID")
            )
        }
        if ResponseBody.self == EmptyResponse.self {
            return EmptyResponse() as! ResponseBody
        }
        return try decoder.decode(ResponseBody.self, from: data)
    }

    func dataRequest(
        path: String,
        method: String = "GET",
        bearerToken: String,
        contentType: String? = nil,
        bodyData: Data? = nil
    ) async throws -> (Data, HTTPURLResponse) {
        let url = try urlKeepingPlusSigns(path)

        var request = URLRequest(url: url)

        request.setValue(AppLanguage.code, forHTTPHeaderField: "Accept-Language")
        request.httpMethod = method
        request.setValue("Bearer \(bearerToken)", forHTTPHeaderField: "Authorization")
        if let bodyData {
            request.httpBody = bodyData
            request.setValue(contentType ?? "application/octet-stream", forHTTPHeaderField: "Content-Type")
        }
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw APIErrorInfo(message: AppLanguage.text("Backend returned an invalid response."))
        }
        guard (200..<300).contains(http.statusCode) else {
            throw APIErrorInfo(
                message: parseErrorMessage(data) ?? AppLanguage.text("Request failed."),
                statusCode: http.statusCode,
                requestID: http.value(forHTTPHeaderField: "X-Request-ID")
            )
        }
        return (data, http)
    }

    func urlKeepingPlusSigns(_ path: String) throws -> URL {
        guard let url = URL(string: path.replacingOccurrences(of: "+", with: "%2B"), relativeTo: try validatedBaseURL()) else {
            throw APIErrorInfo(message: AppLanguage.text("Request URL is invalid."))
        }
        return url
    }

    private func validatedBaseURL() throws -> URL {
        guard let baseURL else {
            throw APIErrorInfo(message: AppLanguage.text("Backend URL is invalid."))
        }
        let scheme = baseURL.scheme?.lowercased()
        if scheme == "https" {
            return baseURL
        }
        guard scheme == "http" else {
            throw APIErrorInfo(message: AppLanguage.text("Backend URL must use HTTPS or local HTTP."))
        }
        let host = baseURL.host?.lowercased() ?? ""
        if host == "localhost" || host == "127.0.0.1" || host == "::1" {
            return baseURL
        }
        throw APIErrorInfo(message: AppLanguage.text("HTTPS is required for non-local backend URLs."))
    }

    func filename(from response: HTTPURLResponse) -> String? {
        guard let disposition = response.value(forHTTPHeaderField: "Content-Disposition") else {
            return nil
        }
        let rawFilename: String
        if let range = disposition.range(of: "filename*=UTF-8''") {
            let encoded = String(disposition[range.upperBound...])
            rawFilename = encoded.removingPercentEncoding ?? encoded
        } else {
            guard let range = disposition.range(of: "filename=\"") else {
                return nil
            }
            let remainder = disposition[range.upperBound...]
            guard let end = remainder.firstIndex(of: "\"") else {
                return nil
            }
            rawFilename = String(remainder[..<end])
        }
        return sanitizedFilename(rawFilename)
    }

    private func sanitizedFilename(_ raw: String) -> String? {
        let basename = raw.components(separatedBy: CharacterSet(charactersIn: "/\\")).last ?? ""
        let allowed = CharacterSet.alphanumerics.union(CharacterSet(charactersIn: " ._-"))
        let cleaned = basename.unicodeScalars
            .map { allowed.contains($0) ? String($0) : "_" }
            .joined()
            .trimmingCharacters(in: .whitespacesAndNewlines)
        if cleaned.isEmpty || cleaned == "." || cleaned == ".." {
            return nil
        }
        return String(cleaned.prefix(120))
    }

    func parseErrorMessage(_ data: Data) -> String? {
        guard let payload = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return String(data: data, encoding: .utf8)
        }
        if let detail = payload["detail"] as? String {
            return detail
        }
        let messages = (payload["detail"] as? [Any] ?? [])
            .compactMap { (($0 as? [String: Any])?["msg"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
        return messages.isEmpty ? nil : messages.joined(separator: " ")
    }
}

struct EmptyResponse: Decodable {}

private enum BackendDateParser {
    private static let iso8601Fractional: ISO8601DateFormatter = {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return formatter
    }()
    private static let iso8601 = ISO8601DateFormatter()
    private static let fractional = formatter("yyyy-MM-dd'T'HH:mm:ss.SSSSSS")
    private static let seconds = formatter("yyyy-MM-dd'T'HH:mm:ss")
    private static let dateOnly = formatter("yyyy-MM-dd")

    static func parse(_ value: String) -> Date? {
        parseServerFormat(value)
            ?? iso8601Fractional.date(from: value)
            ?? iso8601.date(from: value)
            ?? fractional.date(from: value)
            ?? seconds.date(from: value)
            ?? dateOnly.date(from: value)
    }

    private static func parseServerFormat(_ value: String) -> Date? {
        var value = value
        return value.withUTF8 { text in
            func digits(_ range: Range<Int>) -> Int? {
                var number = 0
                for index in range {
                    let digit = Int(text[index]) - 48
                    guard (0...9).contains(digit) else { return nil }
                    number = number * 10 + digit
                }
                return number
            }
            guard text.count >= 10, text[4] == UInt8(ascii: "-"), text[7] == UInt8(ascii: "-"),
                  let year = digits(0..<4), let month = digits(5..<7), let day = digits(8..<10),
                  year >= 1600, (1...12).contains(month), day >= 1, day <= daysInMonth(month, year: year) else {
                return nil
            }
            let midnight = daysSince1970(year: year, month: month, day: day) * 86_400
            if text.count == 10 {
                return Date(timeIntervalSince1970: Double(midnight))
            }
            guard text.count >= 19, text[10] == UInt8(ascii: "T"), text[13] == UInt8(ascii: ":"), text[16] == UInt8(ascii: ":"),
                  let hour = digits(11..<13), let minute = digits(14..<16), let second = digits(17..<19),
                  hour < 24, minute < 60, second < 60 else {
                return nil
            }
            var end = 19
            var milliseconds = 0
            if end < text.count, text[end] == UInt8(ascii: ".") {
                guard text.count >= 26, let fraction = digits(20..<26) else { return nil }
                milliseconds = fraction / 1000
                end = 26
            }
            var offset = 0
            switch text.count - end {
            case 0:
                break
            case 1 where text[end] == UInt8(ascii: "Z"):
                break
            case 6 where text[end + 3] == UInt8(ascii: ":") && (text[end] == UInt8(ascii: "+") || text[end] == UInt8(ascii: "-")):
                guard let hours = digits(end + 1..<end + 3), let minutes = digits(end + 4..<end + 6), hours < 24, minutes < 60 else { return nil }
                offset = (hours * 60 + minutes) * (text[end] == UInt8(ascii: "+") ? 60 : -60)
            default:
                return nil
            }
            let seconds = midnight + hour * 3600 + minute * 60 + second - offset
            return Date(timeIntervalSince1970: Double(seconds) + Double(milliseconds) / 1000)
        }
    }

    private static func daysInMonth(_ month: Int, year: Int) -> Int {
        switch month {
        case 2: year % 4 == 0 && (year % 100 != 0 || year % 400 == 0) ? 29 : 28
        case 4, 6, 9, 11: 30
        default: 31
        }
    }

    private static func daysSince1970(year: Int, month: Int, day: Int) -> Int {
        let shifted = month <= 2 ? year - 1 : year
        let dayOfYear = (153 * (month > 2 ? month - 3 : month + 9) + 2) / 5 + day - 1
        return 365 * shifted + shifted / 4 - shifted / 100 + shifted / 400 + dayOfYear - 719_468
    }

    private static func formatter(_ format: String) -> DateFormatter {
        let formatter = DateFormatter()
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = TimeZone(identifier: "UTC")
        formatter.dateFormat = format
        return formatter
    }
}
