import XCTest
@testable import ExpensesApp

final class APIContractTests: XCTestCase {
    private static let fixturesDirectory = Bundle(for: APIContractTests.self)
        .resourceURL!
        .appendingPathComponent("Fixtures")

    private static let client = ExpensesAPIClient()

    private static func decodes<T: Decodable>(_ type: T.Type) -> (Data) throws -> Void {
        { data in _ = try client.decoder.decode(T.self, from: data) }
    }

    private static func readsErrorMessage(_ data: Data) throws {
        let message = try XCTUnwrap(client.parseErrorMessage(data))
        XCTAssertFalse(message.isEmpty)
        XCTAssertNotEqual(message, String(decoding: data, as: UTF8.self))
    }

    private static func amountFieldsReadTheImportCentsOrReject(_ data: Data) throws {
        struct Row: Decodable {
            let text: String
            let cents: Int?
        }
        let fields: [(String, (String) -> Int?)] = [
            ("parseAmountCents", AppFormatters.parseAmountCents),
            ("parseSignedAmountCents", AppFormatters.parseSignedAmountCents),
            ("parseScaled", { AppFormatters.parseScaled($0, places: 2) }),
            ("bookingCents", bookingCents),
            ("bookingSignedCents", bookingSignedCents),
        ]
        for row in try JSONDecoder().decode([Row].self, from: data) {
            for (name, read) in fields {
                if let cents = read(row.text) {
                    XCTAssertEqual(cents, row.cents, "\(name) read \(row.text)")
                }
            }
        }
    }

    private static let checks: [String: (Data) throws -> Void] = [
        "accept_bank_row_suggestion": decodes(BankRowActionResponse.self),
        "accept_bank_row_suggestions": decodes(BankAcceptSuggestionsResponse.self),
        "accept_rule_suggestion": decodes(IDResponse.self),
        "admin_ai_models": decodes(AIModelCatalog.self),
        "admin_ai_settings": decodes(AISettingsResponse.self),
        "admin_info": decodes(AdminInfo.self),
        "admin_logs": decodes(AdminLogsResponse.self),
        "admin_system_health": decodes(AdminSystemHealth.self),
        "ai_usage": decodes(AIUsage.self),
        "ai_usage_chat": decodes(AIUsageChatDetail.self),
        "amount_inputs": amountFieldsReadTheImportCentsOrReject,
        "api_error_setup_done": readsErrorMessage,
        "api_error_unauthorized": readsErrorMessage,
        "api_error_validation": readsErrorMessage,
        "apply_bulk_edit": decodes(BulkEditResponse.self),
        "archive_portfolio_account": decodes(PortfolioAccount.self),
        "assistant_capabilities": decodes(AssistantCapabilities.self),
        "assistant_chat": decodes(AssistantChat.self),
        "assistant_chats": decodes([AssistantChatSummary].self),
        "assistant_decision_stream": decodes([AssistantStreamEvent].self),
        "assistant_follow_stream": decodes([AssistantStreamEvent].self),
        "assistant_message_stream": decodes([AssistantStreamEvent].self),
        "assistant_proposal_stream": decodes([AssistantStreamEvent].self),
        "assistant_retry_stream": decodes([AssistantStreamEvent].self),
        "assistant_settings": decodes(AssistantSettings.self),
        "balance_history": decodes(BalanceHistoryResponse.self),
        "bank_accounts": decodes(BankAccountsResponse.self),
        "bank_row_candidates": decodes(BankRowCandidatesResponse.self),
        "bank_rows": decodes(BankRowsPage.self),
        "bank_rows_resolved": decodes(BankRowsPage.self),
        "budget_burndown": decodes(BudgetBurndownResponse.self),
        "budgets": decodes(BudgetsResponse.self),
        "categories": decodes(CategoriesResponse.self),
        "category_options": decodes(CategoryOptionsResponse.self),
        "category_spending_bands": decodes(CategoryBandsResponse.self),
        "commit_commerzbank_csv": decodes(BankStatementImportResponse.self),
        "commit_csv": decodes(CSVCommitResponse.self),
        "commit_legacy_sqlite": decodes(LegacySQLiteCommitResponse.self),
        "create_ingest_token": decodes(IngestTokenCreateResponse.self),
        "create_recurring_rule": decodes(IDResponse.self),
        "create_rule": decodes(IDResponse.self),
        "create_transaction": decodes(IDResponse.self),
        "create_transaction_from_bank_row": decodes(BankRowActionResponse.self),
        "dashboard": decodes(DashboardResponse.self),
        "deleted_transactions": decodes(DeletedTransactionsResponse.self),
        "digest": decodes(DigestResponse.self),
        "forecast": decodes(ForecastResponse.self),
        "forecast_scenario": decodes(ForecastScenarioResponse.self),
        "ignore_bank_row": decodes(BankRowActionResponse.self),
        "insights": decodes(InsightsResponse.self),
        "insights_budget_history": decodes(InsightsBudgetHistoryResponse.self),
        "insights_day_calendar": decodes(InsightsDayCalendarResponse.self),
        "insights_month_grid": decodes(InsightsMonthGridResponse.self),
        "insights_recurring_split": decodes(InsightsRecurringSplitResponse.self),
        "lookup_cfd_underlying": decodes(PortfolioMarketSeriesLookup.self),
        "match_bank_row": decodes(BankRowActionResponse.self),
        "merge_categories": decodes(MergeResponse.self),
        "merge_tags": decodes(MergeResponse.self),
        "mine_rule_suggestions": decodes([RuleSuggestion].self),
        "mobile_admin_elevation": decodes(AdminElevationResponse.self),
        "mobile_login": decodes(MobileAuthIdentity.self),
        "mobile_me": decodes(MobileAuthIdentity.self),
        "mobile_sessions": decodes(MobileSessionsResponse.self),
        "mobile_signup": decodes(MobileAuthIdentity.self),
        "mobile_status": decodes(MobileStatus.self),
        "open_reimbursements": decodes(OpenReimbursementsResponse.self),
        "portfolio_account": decodes(PortfolioAccount.self),
        "portfolio_accounts": decodes(PortfolioAccountsResponse.self),
        "portfolio_all_instrument_settings": decodes(PortfolioInstrumentSettingsList.self),
        "portfolio_cfd": decodes(PortfolioCfd.self),
        "portfolio_cfd_fee": decodes(PortfolioCfdFee.self),
        "portfolio_cfds": decodes(PortfolioCfds.self),
        "portfolio_derived_entries": decodes(PortfolioDerivedEntries.self),
        "portfolio_dividend_income": decodes(PortfolioDividendIncome.self),
        "portfolio_dividends": decodes(PortfolioDividends.self),
        "portfolio_fees_and_taxes": decodes(PortfolioFeesTaxes.self),
        "portfolio_holdings": decodes(PortfolioHoldings.self),
        "portfolio_import_preview": decodes(PortfolioImportPreview.self),
        "portfolio_import_result": decodes(PortfolioImportResult.self),
        "portfolio_instrument": decodes(PortfolioInstrument.self),
        "portfolio_instrument_intraday": decodes(PortfolioInstrumentIntraday.self),
        "portfolio_instrument_settings": decodes(PortfolioInstrumentSettings.self),
        "portfolio_intraday": decodes(PortfolioIntraday.self),
        "portfolio_manual_price": decodes(PortfolioManualPrice.self),
        "portfolio_manual_prices": decodes(PortfolioManualPrices.self),
        "portfolio_net_worth": decodes(PortfolioNetWorth.self),
        "portfolio_performance": decodes(PortfolioPerformance.self),
        "portfolio_preferences": decodes(PortfolioPreferences.self),
        "portfolio_price_history": decodes(PortfolioPriceHistory.self),
        "portfolio_price_on": decodes(PortfolioPriceOn.self),
        "portfolio_realized_gains": decodes(PortfolioRealizedGains.self),
        "portfolio_refresh_status": decodes(PortfolioRefreshStatus.self),
        "portfolio_returns": decodes(PortfolioReturns.self),
        "portfolio_snapshots": decodes(PortfolioSnapshots.self),
        "portfolio_tag_allocation": decodes(PortfolioTagAllocation.self),
        "portfolio_tag_targets": decodes(PortfolioTagTargets.self),
        "portfolio_transaction": decodes(PortfolioTransaction.self),
        "portfolio_transactions": decodes(PortfolioTransactionsResponse.self),
        "portfolio_year_summary": decodes(PortfolioYearSummary.self),
        "preview_bulk_edit": decodes(BulkEditResponse.self),
        "preview_category_merge": decodes(MergeResponse.self),
        "preview_commerzbank_csv": decodes(BankStatementPreviewResponse.self),
        "preview_csv": decodes(CSVPreviewResponse.self),
        "preview_legacy_sqlite": decodes(LegacySQLitePreviewResponse.self),
        "preview_recurring": decodes(RecurringPreviewResponse.self),
        "preview_rule": decodes(RulePreview.self),
        "preview_tag_merge": decodes(MergeResponse.self),
        "purge_deleted": decodes(AdminPurgeDeletedResponse.self),
        "purge_deleted_preview": decodes(AdminPurgeDeletedPreview.self),
        "purge_deleted_transactions": decodes(TransactionsPurgedResponse.self),
        "read_receipt_items": decodes(ReceiptAttachment.self),
        "rebuild_rollups": decodes(AdminRebuildRollupsResponse.self),
        "recurring": decodes(RecurringResponse.self),
        "recurring_catch_up": decodes(AdminRecurringCatchUpResponse.self),
        "recurring_occurrences": decodes(RecurringOccurrencesResponse.self),
        "reject_rule_suggestion": decodes(IDResponse.self),
        "rename_receipt_item": decodes(ReceiptAttachment.self),
        "reopen_bank_row": decodes(BankRowActionResponse.self),
        "replace_portfolio_tag_targets": decodes(PortfolioTagTargets.self),
        "restore_deleted_transactions": decodes(TransactionsRestoredResponse.self),
        "restore_portfolio_account": decodes(PortfolioAccount.self),
        "rule_suggestions": decodes([RuleSuggestion].self),
        "rules": decodes(RulesResponse.self),
        "save_admin_ai_settings": decodes(AISettingsResponse.self),
        "save_assistant_settings": decodes(AssistantSettings.self),
        "save_auto_categorization": decodes(AutoCategorizationSettings.self),
        "save_balance_anchor": decodes(IDResponse.self),
        "save_portfolio_preferences": decodes(PortfolioPreferences.self),
        "save_reimbursement_allocation": decodes(AllocationIDResponse.self),
        "search_reimbursement_expenses": decodes(ReimbursementExpenseSearchResponse.self),
        "settings": decodes(SettingsResponse.self),
        "tag_detail": decodes(TagDetailResponse.self),
        "tag_options": decodes(TagOptionsResponse.self),
        "tags": decodes(TagsResponse.self),
        "templates": decodes(TemplatesResponse.self),
        "transaction_detail": decodes(TransactionDetail.self),
        "transaction_detail_with_attachment": decodes(TransactionDetail.self),
        "transaction_detail_with_bank_row": decodes(TransactionDetail.self),
        "transaction_reimbursements": decodes(TransactionReimbursementsResponse.self),
        "transactions": decodes(TransactionsResponse.self),
        "uncategorized_transactions": decodes(UncategorizedTransactionsResponse.self),
        "update_balance_anchor": decodes(IDResponse.self),
        "update_portfolio_account": decodes(PortfolioAccount.self),
        "update_portfolio_cfd": decodes(PortfolioCfd.self),
        "update_portfolio_instrument_settings": decodes(PortfolioInstrumentSettings.self),
        "update_portfolio_transaction": decodes(PortfolioTransaction.self),
        "update_recurring_rule": decodes(IDResponse.self),
        "update_rule": decodes(IDResponse.self),
        "update_transaction": decodes(TransactionSavedResponse.self),
        "upload_attachment": decodes(ReceiptAttachment.self),
    ]

    func testEveryFixtureDecodesAsTheAppReadsIt() throws {
        let names = try FileManager.default
            .contentsOfDirectory(at: Self.fixturesDirectory, includingPropertiesForKeys: nil)
            .filter { $0.pathExtension == "json" }
            .map { $0.deletingPathExtension().lastPathComponent }
        XCTAssertFalse(names.isEmpty, "No fixtures: run `uv run export-ios-fixtures` first.")
        XCTAssertEqual(Set(names).subtracting(Self.checks.keys).sorted(), [], "Fixtures without a check")
        XCTAssertEqual(Set(Self.checks.keys).subtracting(names).sorted(), [], "Checks without a fixture")

        for name in names.sorted() {
            guard let check = Self.checks[name] else {
                continue
            }
            let data = try Data(contentsOf: Self.fixturesDirectory.appendingPathComponent("\(name).json"))
            XCTAssertNoThrow(try check(data), name)
        }
    }

    func testAPlusInAQueryReachesTheServerAsAPlus() throws {
        var components = URLComponents()
        components.path = "/api/transactions"
        components.queryItems = [URLQueryItem(name: "q", value: "C++ & more")]
        let client = ExpensesAPIClient(baseURL: URL(string: "http://localhost:8000"))

        let url = try client.urlKeepingPlusSigns(components.string!)

        let query = try XCTUnwrap(URLComponents(url: url, resolvingAgainstBaseURL: true)?.percentEncodedQuery)
        XCTAssertEqual(query.replacingOccurrences(of: "+", with: " ").removingPercentEncoding, "q=C++ & more")
    }
}
