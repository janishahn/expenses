import type { components } from "./api-schema"

type Schemas = components["schemas"]

export type CategorySummary = Schemas["CategorySummaryOut"]
export type CategoryListItem = Schemas["CategoryListItemOut"]
export type CategoriesResponse = {
  categories: Pick<CategoryListItem, "id" | "name" | "type" | "icon" | "color" | "order" | "archived_at">[]
}

export type TemplatesResponse = Schemas["TemplatesResponseOut"]
export type TemplateRow = TemplatesResponse["templates"][number]

export type TagOption = Omit<Schemas["TagOut"], "expense_cents" | "income_cents" | "usage_count">
export type TagsResponse = { tags: TagOption[] }

export type TransactionListItem = Schemas["TransactionListItemOut"]
export type TransactionsResponse = Schemas["TransactionsResponseOut"]

export type TransactionsSummary = {
  income_cents: number
  expense_cents: number
  net_cents: number
  count: number
}

export type TransactionRouteState = {
  returnTo?: string
  returnLabel?: string
  hasOriginContext?: boolean
}

export type ReceiptAttachment = Schemas["ReceiptAttachmentOut"]
export type TransactionDetail = Schemas["TransactionDetailOut"]

export type ReimbursementAllocationOut = Schemas["ReimbursementAllocationOut"]
export type ReimbursementAllocationIn = Schemas["ReimbursementAllocationInOut"]

export type TransactionReimbursementsIncome = {
  mode: "income"
  is_reimbursement: boolean
  allocated_total_cents: number
  remaining_to_allocate_cents: number
  allocations_out: ReimbursementAllocationOut[]
}

export type TransactionReimbursementsExpense = {
  mode: "expense"
  reimbursed_total_cents: number
  net_cost_cents: number
  allocations_in: ReimbursementAllocationIn[]
}

export type TransactionReimbursements =
  | TransactionReimbursementsIncome
  | TransactionReimbursementsExpense

export type ReimbursementExpenseSearchResponse = Schemas["ReimbursementExpenseSearchResponseOut"]
export type ReimbursementExpenseSearchResult = ReimbursementExpenseSearchResponse["results"][number]
export type OpenReimbursementsResponse = Schemas["OpenReimbursementsResponseOut"]

export type BankReconciliationTransaction = Schemas["BankReconciliationTransactionOut"]
export type BankStatementRow = Schemas["BankStatementRowOut"]
export type BankRowResolution = NonNullable<BankStatementRow["resolution"]>
export type BankRowsPage = Schemas["BankRowsPageOut"]
export type BankAccount = Schemas["BankAccountOut"]
export type BankStatementPreviewResponse = Schemas["BankStatementPreviewResponseOut"]

export type AssistantChatSummary = Schemas["AssistantChatSummaryOut"]
export type AssistantTurn = Schemas["AssistantTurnOut"]
export type AssistantChat = Schemas["AssistantChatOut"]
export type AssistantCapabilities = Schemas["AssistantCapabilitiesOut"]
export type AssistantTurnStatus = AssistantTurn["status"]
export type AssistantItem = AssistantTurn["items"][number]

export type AssistantStreamEvent =
  | { type: "start"; chat_id: string; title: string }
  | { type: "item"; item: AssistantItem }
  | { type: "delta"; id: string; text: string }
  | { type: "end"; status: AssistantTurnStatus; message?: string }

export type AIUsage = Schemas["AIUsageOut"]
export type AIUsagePeriod = AIUsage["period"]
export type AIUsageSlice = Schemas["AIUsageSlice"]
export type AIUsageChat = Schemas["AIUsageChat"]
export type AIUsageRun = Schemas["AIUsageRun"]
export type AIUsageChatDetail = Schemas["AIUsageChatDetailOut"]

export type PhoneTab = NonNullable<Schemas["AuthUserOut"]["phone_tabs"]>[number]
export type PortfolioPreferences = Schemas["PortfolioPreferencesOut"]
export type PortfolioAccount = Schemas["PortfolioAccountOut"]
export type PortfolioInstrument = Schemas["PortfolioInstrumentOut"]
export type PortfolioTransaction = Schemas["PortfolioTransactionOut"]
export type PortfolioTransactionIn = Schemas["PortfolioTransactionIn"]
export type PortfolioTransactionKind = PortfolioTransaction["kind"]
export type PortfolioHoldings = Schemas["PortfolioHoldingsOut"]
export type PortfolioCfd = Schemas["PortfolioCfdOut"]
export type PortfolioCfdFee = Schemas["PortfolioCfdFeeOut"]
export type PortfolioCfds = Schemas["PortfolioCfdsOut"]
export type PortfolioMarketSeriesLookup = Schemas["PortfolioMarketSeriesLookupOut"]
export type PortfolioHolding = Schemas["PortfolioHoldingOut"]
export type PortfolioUnpriced = Schemas["PortfolioUnpricedOut"]
export type PortfolioPerformance = Schemas["PortfolioPerformanceOut"]
export type PortfolioIntraday = Schemas["PortfolioIntradayOut"]
export type PortfolioNetWorth = Schemas["PortfolioNetWorthOut"]
export type PortfolioPriceHistory = Schemas["PortfolioPriceHistoryOut"]
export type PortfolioManualPrice = Schemas["PortfolioManualPriceOut"]
export type PortfolioRealizedGains = Schemas["PortfolioRealizedGainsOut"]
export type PortfolioDividends = Schemas["PortfolioDividendsOut"]
export type PortfolioFeesTaxes = Schemas["PortfolioFeesTaxesOut"]
export type PortfolioImportPreview = Schemas["PortfolioImportPreviewOut"]
export type PortfolioImportResult = Schemas["PortfolioImportResultOut"]
export type PortfolioInstrumentIntraday = Schemas["PortfolioInstrumentIntradayOut"]
export type PortfolioPriceOn = Schemas["PortfolioPriceOnOut"]
export type PortfolioReturns = Schemas["PortfolioReturnsOut"]
export type PortfolioSnapshot = Schemas["PortfolioSnapshotOut"]
export type PortfolioDerivedEntry = Schemas["PortfolioDerivedEntryOut"]
export type PortfolioYearSummary = Schemas["PortfolioYearSummaryOut"]
export type PortfolioDividendIncome = Schemas["PortfolioDividendIncomeOut"]
export type PortfolioInstrumentSettings = Schemas["PortfolioInstrumentSettingsOut"]
export type PortfolioInstrumentSettingsList = Schemas["PortfolioInstrumentSettingsListOut"]
export type PortfolioTagTargets = Schemas["PortfolioTagTargetsOut"]
export type PortfolioTagAllocation = Schemas["PortfolioTagAllocationOut"]
