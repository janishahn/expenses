import Foundation

struct Period: Codable, Equatable {
    let slug: String
    let start: Date
    let end: Date
}

/// Calendar days from `start` through `end`.
struct DateRange: Codable, Equatable {
    let start: Date
    let end: Date
}

struct CategorySummary: Codable, Equatable, Identifiable {
    let id: Int
    let name: String
    let type: String?
    let icon: String?
    /// The category's palette slot, 1 to 8.
    let color: Int
}

struct CategoryListItem: Codable, Equatable, Identifiable {
    let id: Int
    let name: String
    let type: TransactionKind
    let icon: String?
    let color: Int
    let archivedAt: Date?
    let order: Int
    let usageCount: Int
    let expenseCents: Int
    let incomeCents: Int

    enum CodingKeys: String, CodingKey {
        case id
        case name
        case type
        case icon
        case color
        case archivedAt = "archived_at"
        case order
        case usageCount = "usage_count"
        case expenseCents = "expense_cents"
        case incomeCents = "income_cents"
    }
}

struct CategoriesResponse: Codable, Equatable {
    let period: Period
    let categories: [CategoryListItem]
}

/// Every category with its color, archived ones too, for rows that carry only a
/// category's id.
struct CategoryOption: Codable, Equatable, Identifiable {
    let id: Int
    let name: String
    let color: Int
}

struct CategoryOptionsResponse: Codable, Equatable {
    let categories: [CategoryOption]
}

struct TransactionTag: Codable, Equatable, Identifiable {
    let id: Int
    let name: String
}

struct TagAutoAttachPeriod: Codable, Equatable {
    let start: String
    let end: String
}

struct TagRow: Codable, Equatable, Identifiable {
    let id: Int
    let name: String
    let color: String?
    let isHiddenFromBudget: Bool
    let isHiddenFromFilters: Bool
    let autoAttachPeriod: TagAutoAttachPeriod?
    let archivedAt: Date?
    let usageCount: Int
    let expenseCents: Int
    let incomeCents: Int
    let createdAt: Date

    enum CodingKeys: String, CodingKey {
        case id
        case name
        case color
        case isHiddenFromBudget = "is_hidden_from_budget"
        case isHiddenFromFilters = "is_hidden_from_filters"
        case autoAttachPeriod = "auto_attach_period"
        case archivedAt = "archived_at"
        case usageCount = "usage_count"
        case expenseCents = "expense_cents"
        case incomeCents = "income_cents"
        case createdAt = "created_at"
    }
}

struct TagsResponse: Codable, Equatable {
    let period: Period
    let tags: [TagRow]
}

struct TemplateRow: Codable, Equatable, Identifiable {
    let id: Int
    let name: String
    let type: TransactionKind
    let categoryID: Int
    let category: CategorySummary?
    let defaultAmountCents: Int?
    let title: String?
    let tags: [String]
    let sortOrder: Int

    enum CodingKeys: String, CodingKey {
        case id
        case name
        case type
        case categoryID = "category_id"
        case category
        case defaultAmountCents = "default_amount_cents"
        case title
        case tags
        case sortOrder = "sort_order"
    }
}

struct TemplatesResponse: Codable, Equatable {
    let templates: [TemplateRow]
}

struct RuleTag: Codable, Equatable, Identifiable {
    let id: Int
    let name: String
    let isHiddenFromBudget: Bool

    enum CodingKeys: String, CodingKey {
        case id
        case name
        case isHiddenFromBudget = "is_hidden_from_budget"
    }
}

struct RuleBudgetExcludeTag: Codable, Equatable, Identifiable {
    let id: Int
    let name: String
}

enum MatchType: String, Codable, CaseIterable, Identifiable {
    case contains
    case startsWith = "starts_with"
    case equals
    case regex

    var id: Self { self }

    var title: String {
        switch self {
        case .contains:
            AppLanguage.text("Contains")
        case .startsWith:
            AppLanguage.text("Starts with")
        case .equals:
            AppLanguage.text("Equals")
        case .regex:
            AppLanguage.text("Regex")
        }
    }
}

struct RuleRow: Codable, Equatable, Identifiable {
    let id: Int
    let name: String
    let enabled: Bool
    let priority: Int
    let matchType: MatchType
    let matchValue: String
    let transactionType: TransactionKind?
    let minAmountCents: Int?
    let maxAmountCents: Int?
    let setCategoryID: Int?
    let setCategory: CategorySummary?
    let addTags: [String]
    let budgetExcludeTagID: Int?
    let budgetExcludeTag: RuleBudgetExcludeTag?

    enum CodingKeys: String, CodingKey {
        case id
        case name
        case enabled
        case priority
        case matchType = "match_type"
        case matchValue = "match_value"
        case transactionType = "transaction_type"
        case minAmountCents = "min_amount_cents"
        case maxAmountCents = "max_amount_cents"
        case setCategoryID = "set_category_id"
        case setCategory = "set_category"
        case addTags = "add_tags"
        case budgetExcludeTagID = "budget_exclude_tag_id"
        case budgetExcludeTag = "budget_exclude_tag"
    }
}

struct RulesResponse: Codable, Equatable {
    let rules: [RuleRow]
    let categories: [CategorySummary]
    let tags: [RuleTag]
}

struct RuleMutationRequest: Codable, Equatable {
    var name: String
    var enabled: Bool
    var priority: Int
    var matchType: MatchType
    var matchValue: String
    var transactionType: TransactionKind?
    var minAmountCents: Int?
    var maxAmountCents: Int?
    var setCategoryID: Int?
    var addTags: [String]
    var budgetExcludeTagID: Int?

    enum CodingKeys: String, CodingKey {
        case name
        case enabled
        case priority
        case matchType = "match_type"
        case matchValue = "match_value"
        case transactionType = "transaction_type"
        case minAmountCents = "min_amount_cents"
        case maxAmountCents = "max_amount_cents"
        case setCategoryID = "set_category_id"
        case addTags = "add_tags"
        case budgetExcludeTagID = "budget_exclude_tag_id"
    }
}

extension RuleMutationRequest {
    init(_ rule: RuleRow) {
        self.init(
            name: rule.name,
            enabled: rule.enabled,
            priority: rule.priority,
            matchType: rule.matchType,
            matchValue: rule.matchValue,
            transactionType: rule.transactionType,
            minAmountCents: rule.minAmountCents,
            maxAmountCents: rule.maxAmountCents,
            setCategoryID: rule.setCategoryID,
            addTags: rule.addTags,
            budgetExcludeTagID: rule.budgetExcludeTagID
        )
    }
}

struct RulePreviewSample: Codable, Equatable, Identifiable {
    let id: Int
    let title: String?
    let amountCents: Int
    let type: String
    let beforeCategory: String
    let afterCategory: String
    let addTags: [String]

    enum CodingKeys: String, CodingKey {
        case id
        case title
        case amountCents = "amount_cents"
        case type
        case beforeCategory = "before_category"
        case afterCategory = "after_category"
        case addTags = "add_tags"
    }
}

struct RulePreview: Codable, Equatable {
    let matchesCount: Int
    let sample: [RulePreviewSample]

    enum CodingKeys: String, CodingKey {
        case matchesCount = "matches_count"
        case sample
    }
}

struct RuleSuggestion: Codable, Equatable, Identifiable {
    let id: Int
    let status: String
    let name: String
    let matchType: MatchType
    let matchValue: String
    let transactionType: TransactionKind?
    let minAmountCents: Int?
    let maxAmountCents: Int?
    let setCategoryID: Int?
    let setCategoryName: String?
    let addTags: [String]
    let confidence: Double
    let reason: String
    let evidenceTransactionIDs: [Int]
    let previewMatchesCount: Int

    enum CodingKeys: String, CodingKey {
        case id
        case status
        case name
        case matchType = "match_type"
        case matchValue = "match_value"
        case transactionType = "transaction_type"
        case minAmountCents = "min_amount_cents"
        case maxAmountCents = "max_amount_cents"
        case setCategoryID = "set_category_id"
        case setCategoryName = "set_category_name"
        case addTags = "add_tags"
        case confidence
        case reason
        case evidenceTransactionIDs = "evidence_transaction_ids"
        case previewMatchesCount = "preview_matches_count"
    }
}

struct BudgetCategory: Codable, Equatable, Identifiable {
    let id: Int
    let name: String
    let type: String
    let icon: String?
    let color: Int
    let archivedAt: Date?

    enum CodingKeys: String, CodingKey {
        case id
        case name
        case type
        case icon
        case color
        case archivedAt = "archived_at"
    }
}

struct BudgetScope: Codable, Equatable, Identifiable {
    var id: String { "\(scopeCategoryID.map(String.init) ?? "overall")-\(source)-\(sourceID)" }
    let scopeCategoryID: Int?
    let scopeLabel: String
    let amountCents: Int
    let source: String
    let sourceID: Int

    enum CodingKeys: String, CodingKey {
        case scopeCategoryID = "scope_category_id"
        case scopeLabel = "scope_label"
        case amountCents = "amount_cents"
        case source
        case sourceID = "source_id"
    }
}

struct BudgetProgress: Codable, Equatable, Identifiable {
    var id: String { scopeCategoryID.map(String.init) ?? "overall" }
    let scopeCategoryID: Int?
    let spentCents: Int
    let remainingCents: Int
    let dailyRemainingCents: Int
    let projectedTotalCents: Int
    let daysElapsed: Int
    let daysRemaining: Int

    enum CodingKeys: String, CodingKey {
        case scopeCategoryID = "scope_category_id"
        case spentCents = "spent_cents"
        case remainingCents = "remaining_cents"
        case dailyRemainingCents = "daily_remaining_cents"
        case projectedTotalCents = "projected_total_cents"
        case daysElapsed = "days_elapsed"
        case daysRemaining = "days_remaining"
    }
}

struct BudgetTemplateRow: Codable, Equatable, Identifiable {
    let id: Int
    let frequency: String
    let category: CategorySummary?
    let amountCents: Int
    let startsOn: Date
    let endsOn: Date?

    enum CodingKeys: String, CodingKey {
        case id
        case frequency
        case category
        case amountCents = "amount_cents"
        case startsOn = "starts_on"
        case endsOn = "ends_on"
    }
}

struct BudgetYearSpent: Codable, Equatable, Identifiable {
    var id: String { scopeCategoryID.map(String.init) ?? "overall" }
    let scopeCategoryID: Int?
    let spentCents: Int

    enum CodingKeys: String, CodingKey {
        case scopeCategoryID = "scope_category_id"
        case spentCents = "spent_cents"
    }
}

struct BudgetsResponse: Codable, Equatable {
    let year: Int
    let month: Int
    let monthValue: String
    let budgets: [BudgetScope]
    let progress: [BudgetProgress]
    let categories: [BudgetCategory]
    let templates: [BudgetTemplateRow]
    let yearValue: Int
    let yearlyBudgets: [BudgetScope]
    let yearlySpent: [BudgetYearSpent]

    enum CodingKeys: String, CodingKey {
        case year
        case month
        case monthValue = "month_value"
        case budgets
        case progress
        case categories
        case templates
        case yearValue = "year_value"
        case yearlyBudgets = "yearly_budgets"
        case yearlySpent = "yearly_spent"
    }
}

struct BudgetOverrideRequest: Codable, Equatable {
    let year: Int
    let month: Int
    let categoryID: Int?
    let amountCents: Int

    enum CodingKeys: String, CodingKey {
        case year
        case month
        case categoryID = "category_id"
        case amountCents = "amount_cents"
    }
}

struct BudgetTemplateRequest: Codable, Equatable {
    let frequency: String
    let categoryID: Int?
    let amountCents: Int
    let startsOn: String
    let endsOn: String?

    enum CodingKeys: String, CodingKey {
        case frequency
        case categoryID = "category_id"
        case amountCents = "amount_cents"
        case startsOn = "starts_on"
        case endsOn = "ends_on"
    }
}

struct BudgetBurndownTransaction: Codable, Equatable, Identifiable {
    let id: Int
    let title: String
    let amountCents: Int

    enum CodingKeys: String, CodingKey {
        case id
        case title
        case amountCents = "amount_cents"
    }
}

struct BudgetBurndownTopDay: Codable, Equatable, Identifiable {
    let day: Int
    let date: Date?
    let totalCents: Int
    let transactions: [BudgetBurndownTransaction]

    var id: Int { day }

    enum CodingKeys: String, CodingKey {
        case day
        case date
        case totalCents = "total_cents"
        case transactions
    }
}

struct BudgetBurndownPoint: Codable, Equatable, Identifiable {
    let day: Int
    let cumulativeCents: Int

    var id: Int { day }

    enum CodingKeys: String, CodingKey {
        case day
        case cumulativeCents = "cumulative_cents"
    }
}

struct BudgetBurndownResponse: Codable, Equatable {
    let budgetAmountCents: Int
    let daysInMonth: Int
    let dailySeries: [BudgetBurndownPoint]
    let compareDailySeries: [BudgetBurndownPoint]
    let topSpendingDays: [BudgetBurndownTopDay]

    enum CodingKeys: String, CodingKey {
        case budgetAmountCents = "budget_amount_cents"
        case daysInMonth = "days_in_month"
        case dailySeries = "daily_series"
        case compareDailySeries = "compare_daily_series"
        case topSpendingDays = "top_spending_days"
    }
}

struct DigestHeadline: Codable, Equatable {
    let totalSpentCents: Int
    let vsLastWeekCents: Int
    let vsFourWeekAvgCents: Int
    let transactionCount: Int
    /// The days of last week `vsLastWeekCents` compares with.
    let comparisonPeriod: DateRange

    enum CodingKeys: String, CodingKey {
        case totalSpentCents = "total_spent_cents"
        case vsLastWeekCents = "vs_last_week_cents"
        case vsFourWeekAvgCents = "vs_four_week_avg_cents"
        case transactionCount = "transaction_count"
        case comparisonPeriod = "comparison_period"
    }
}

struct DigestCategory: Codable, Equatable, Identifiable {
    var id: Int { categoryID }
    let categoryID: Int
    let name: String
    let icon: String?
    let color: Int
    let amountCents: Int
    let trailingWeeklyAvgCents: Int
    let isAboveTrailing50: Bool

    enum CodingKeys: String, CodingKey {
        case categoryID = "category_id"
        case name
        case icon
        case color
        case amountCents = "amount_cents"
        case trailingWeeklyAvgCents = "trailing_weekly_avg_cents"
        case isAboveTrailing50 = "is_above_trailing_50"
    }
}

struct DigestBudgetPulse: Codable, Equatable, Identifiable {
    var id: String { "\(scopeCategoryID.map(String.init) ?? "overall")-\(scopeLabel)" }
    let scopeCategoryID: Int?
    let scopeLabel: String
    let amountCents: Int
    let spentCents: Int
    let paceState: String

    enum CodingKeys: String, CodingKey {
        case scopeCategoryID = "scope_category_id"
        case scopeLabel = "scope_label"
        case amountCents = "amount_cents"
        case spentCents = "spent_cents"
        case paceState = "pace_state"
    }
}

struct DigestCategoryReference: Codable, Equatable, Identifiable {
    let id: Int
    let name: String
    let icon: String?
    let color: Int
}

struct DigestUnusualTransaction: Codable, Equatable, Identifiable {
    let id: Int
    let date: Date
    let title: String
    let amountCents: Int
    let trailingAvgCents: Int
    let category: DigestCategoryReference?

    enum CodingKeys: String, CodingKey {
        case id
        case date
        case title
        case amountCents = "amount_cents"
        case trailingAvgCents = "trailing_avg_cents"
        case category
    }
}

struct DigestRecurringPosting: Codable, Equatable, Identifiable {
    var id: Int { transactionID }
    let transactionID: Int
    let ruleID: Int?
    let ruleName: String
    let date: Date
    let type: String
    let amountCents: Int
    let category: DigestCategoryReference?

    enum CodingKeys: String, CodingKey {
        case transactionID = "transaction_id"
        case ruleID = "rule_id"
        case ruleName = "rule_name"
        case date
        case type
        case amountCents = "amount_cents"
        case category
    }
}

struct DigestResponse: Codable, Equatable {
    let weekStart: Date
    let weekEnd: Date
    let headline: DigestHeadline
    let topCategories: [DigestCategory]
    let budgetPulse: [DigestBudgetPulse]
    let unusualTransactions: [DigestUnusualTransaction]
    let recurringPostings: [DigestRecurringPosting]

    enum CodingKeys: String, CodingKey {
        case weekStart = "week_start"
        case weekEnd = "week_end"
        case headline
        case topCategories = "top_categories"
        case budgetPulse = "budget_pulse"
        case unusualTransactions = "unusual_transactions"
        case recurringPostings = "recurring_postings"
    }
}

struct ForecastRecurringRule: Codable, Equatable, Identifiable {
    var id: String { "\(ruleID.map(String.init) ?? name)-\(occurrenceDate.timeIntervalSince1970)" }
    let ruleID: Int?
    let name: String
    let type: String
    let amountCents: Int
    let occurrenceDate: Date
    let categoryID: Int?
    let categoryName: String?

    enum CodingKeys: String, CodingKey {
        case ruleID = "rule_id"
        case name
        case type
        case amountCents = "amount_cents"
        case occurrenceDate = "occurrence_date"
        case categoryID = "category_id"
        case categoryName = "category_name"
    }
}

struct ForecastVariableEstimate: Codable, Equatable, Identifiable {
    let categoryID: Int
    let name: String
    let icon: String?
    let amountCents: Int

    var id: Int { categoryID }

    enum CodingKeys: String, CodingKey {
        case categoryID = "category_id"
        case name
        case icon
        case amountCents = "amount_cents"
    }
}

struct ForecastOneTimeEvent: Codable, Equatable, Identifiable {
    var id: String { "\(type)-\(name)-\(amountCents)" }
    let name: String
    let type: String
    let amountCents: Int

    enum CodingKeys: String, CodingKey {
        case name
        case type
        case amountCents = "amount_cents"
    }
}

struct ForecastBreakdown: Codable, Equatable {
    let recurringRules: [ForecastRecurringRule]
    let variableEstimates: [ForecastVariableEstimate]
    let variableIncomeEstimates: [ForecastVariableEstimate]?
    let oneTimeEvents: [ForecastOneTimeEvent]

    enum CodingKeys: String, CodingKey {
        case recurringRules = "recurring_rules"
        case variableEstimates = "variable_estimates"
        case variableIncomeEstimates = "variable_income_estimates"
        case oneTimeEvents = "one_time_events"
    }
}

struct ForecastMonth: Codable, Equatable, Identifiable {
    var id: String { month }
    let month: String
    let projectedIncomeCents: Int
    let projectedExpensesCents: Int
    let projectedNetCents: Int
    let endBalanceCents: Int
    let endBalanceP10Cents: Int?
    let endBalanceP90Cents: Int?
    let minimumBalanceCents: Int?
    let crossesNegative: Bool
    let breakdown: ForecastBreakdown

    enum CodingKeys: String, CodingKey {
        case month
        case projectedIncomeCents = "projected_income_cents"
        case projectedExpensesCents = "projected_expenses_cents"
        case projectedNetCents = "projected_net_cents"
        case endBalanceCents = "end_balance_cents"
        case endBalanceP10Cents = "end_balance_p10_cents"
        case endBalanceP90Cents = "end_balance_p90_cents"
        case minimumBalanceCents = "minimum_balance_cents"
        case crossesNegative = "crosses_negative"
        case breakdown
    }
}

struct ForecastSummary: Codable, Equatable {
    let projectedBalanceCents: Int
    let projectedBalanceP10Cents: Int?
    let projectedBalanceP90Cents: Int?
    let averageMonthlyNetCents: Int
    let monthsUntilNegative: Int?
    let riskMonthsUntilNegative: Int?

    enum CodingKeys: String, CodingKey {
        case projectedBalanceCents = "projected_balance_cents"
        case projectedBalanceP10Cents = "projected_balance_p10_cents"
        case projectedBalanceP90Cents = "projected_balance_p90_cents"
        case averageMonthlyNetCents = "average_monthly_net_cents"
        case monthsUntilNegative = "months_until_negative"
        case riskMonthsUntilNegative = "risk_months_until_negative"
    }
}

struct ForecastModel: Codable, Equatable {
    let method: String
    let historyMonths: Int
    let seasonalityApplied: Bool
    let predictionIntervalAvailable: Bool

    enum CodingKeys: String, CodingKey {
        case method
        case historyMonths = "history_months"
        case seasonalityApplied = "seasonality_applied"
        case predictionIntervalAvailable = "prediction_interval_available"
    }
}

struct ForecastResponse: Codable, Equatable {
    let horizon: Int
    let mode: String
    let startBalanceCents: Int
    let currentMonthNetCents: Int?
    let months: [ForecastMonth]
    let model: ForecastModel?
    let summary: ForecastSummary

    enum CodingKeys: String, CodingKey {
        case horizon
        case mode
        case startBalanceCents = "start_balance_cents"
        case currentMonthNetCents = "current_month_net_cents"
        case months
        case model
        case summary
    }
}

struct ForecastScenarioModificationRequest: Encodable, Equatable, Identifiable {
    let id = UUID()
    let type: String
    var ruleID: Int?
    var name: String?
    var txType: String?
    var amountCents: Int?
    var interval: String?
    var newAmountCents: Int?
    var effectiveMonth: String?
    var month: String?
    var categoryID: Int?
    var newMonthlyCents: Int?

    init(
        type: String,
        ruleID: Int? = nil,
        name: String? = nil,
        txType: String? = nil,
        amountCents: Int? = nil,
        interval: String? = nil,
        newAmountCents: Int? = nil,
        effectiveMonth: String? = nil,
        month: String? = nil,
        categoryID: Int? = nil,
        newMonthlyCents: Int? = nil
    ) {
        self.type = type
        self.ruleID = ruleID
        self.name = name
        self.txType = txType
        self.amountCents = amountCents
        self.interval = interval
        self.newAmountCents = newAmountCents
        self.effectiveMonth = effectiveMonth
        self.month = month
        self.categoryID = categoryID
        self.newMonthlyCents = newMonthlyCents
    }

    enum CodingKeys: String, CodingKey {
        case type
        case ruleID = "rule_id"
        case name
        case txType = "tx_type"
        case amountCents = "amount_cents"
        case interval
        case newAmountCents = "new_amount_cents"
        case effectiveMonth = "effective_month"
        case month
        case categoryID = "category_id"
        case newMonthlyCents = "new_monthly_cents"
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(type, forKey: .type)
        try container.encodeIfPresent(ruleID, forKey: .ruleID)
        try container.encodeIfPresent(name, forKey: .name)
        try container.encodeIfPresent(txType, forKey: .txType)
        try container.encodeIfPresent(amountCents, forKey: .amountCents)
        try container.encodeIfPresent(interval, forKey: .interval)
        try container.encodeIfPresent(newAmountCents, forKey: .newAmountCents)
        try container.encodeIfPresent(effectiveMonth, forKey: .effectiveMonth)
        try container.encodeIfPresent(month, forKey: .month)
        try container.encodeIfPresent(categoryID, forKey: .categoryID)
        try container.encodeIfPresent(newMonthlyCents, forKey: .newMonthlyCents)
    }
}

struct ForecastScenarioRequest: Encodable, Equatable {
    let horizon: Int
    let modifications: [ForecastScenarioModificationRequest]
}

struct ForecastProjection: Codable, Equatable {
    let mode: String
    let startBalanceCents: Int
    let currentMonthNetCents: Int?
    let months: [ForecastMonth]
    let model: ForecastModel?
    let summary: ForecastSummary

    enum CodingKeys: String, CodingKey {
        case mode
        case startBalanceCents = "start_balance_cents"
        case currentMonthNetCents = "current_month_net_cents"
        case months
        case model
        case summary
    }
}

struct ForecastScenarioMonthlyDelta: Codable, Equatable, Identifiable {
    var id: String { month }
    let month: String
    let deltaEndBalanceCents: Int

    enum CodingKeys: String, CodingKey {
        case month
        case deltaEndBalanceCents = "delta_end_balance_cents"
    }
}

struct ForecastScenarioModificationImpact: Codable, Equatable, Identifiable {
    var id: Int { index }
    let index: Int
    let label: String
    let finalDeltaCents: Int
    let averageMonthlyDeltaCents: Int
    let monthlyDelta: [ForecastScenarioMonthlyDelta]

    enum CodingKeys: String, CodingKey {
        case index
        case label
        case finalDeltaCents = "final_delta_cents"
        case averageMonthlyDeltaCents = "average_monthly_delta_cents"
        case monthlyDelta = "monthly_delta"
    }
}

struct ForecastScenarioImpact: Codable, Equatable {
    let finalDeltaCents: Int
    let averageMonthlyDeltaCents: Int
    let monthlyDelta: [ForecastScenarioMonthlyDelta]
    let byModification: [ForecastScenarioModificationImpact]

    enum CodingKeys: String, CodingKey {
        case finalDeltaCents = "final_delta_cents"
        case averageMonthlyDeltaCents = "average_monthly_delta_cents"
        case monthlyDelta = "monthly_delta"
        case byModification = "by_modification"
    }
}

struct ForecastScenarioResponse: Codable, Equatable {
    let horizon: Int
    let mode: String
    let startBalanceCents: Int
    let currentMonthNetCents: Int?
    let months: [ForecastMonth]
    let model: ForecastModel?
    let summary: ForecastSummary
    let baseline: ForecastProjection
    let impact: ForecastScenarioImpact

    enum CodingKeys: String, CodingKey {
        case horizon
        case mode
        case startBalanceCents = "start_balance_cents"
        case currentMonthNetCents = "current_month_net_cents"
        case months
        case model
        case summary
        case baseline
        case impact
    }
}

enum IntervalUnit: String, Codable, CaseIterable, Identifiable {
    case day
    case week
    case month
    case year

    var id: Self { self }
}

/// Where a monthly or yearly rule posts in a month that lacks its day.
enum MonthDayPolicy: String, Codable, CaseIterable, Identifiable {
    case snapToEnd = "snap_to_end"
    case skip
    case carryForward = "carry_forward"

    var id: Self { self }
}

struct RecurringRuleCounts: Codable, Equatable {
    let income: Int
    let expense: Int
    let total: Int
}

struct RecurringStats: Codable, Equatable {
    let totalMonthlyIncome: Int
    let totalMonthlyExpenses: Int
    let netMonthly: Int
    let coverageRatio: Double
    let ruleCounts: RecurringRuleCounts

    enum CodingKeys: String, CodingKey {
        case totalMonthlyIncome = "total_monthly_income"
        case totalMonthlyExpenses = "total_monthly_expenses"
        case netMonthly = "net_monthly"
        case coverageRatio = "coverage_ratio"
        case ruleCounts = "rule_counts"
    }
}

struct RecurringRule: Codable, Equatable, Identifiable {
    let id: Int
    let name: String?
    let type: TransactionKind
    let currencyCode: String
    let amountCents: Int
    // In euros, converted for dollar rules.
    let monthlyEquivalentCents: Int
    let categoryID: Int
    let category: CategorySummary?
    let anchorDate: Date
    let intervalUnit: IntervalUnit
    let intervalCount: Int
    let nextOccurrence: Date
    let endDate: Date?
    let autoPost: Bool
    let skipWeekends: Bool
    let monthDayPolicy: MonthDayPolicy
    // Past its end date, so the server's totals leave it out; older servers don't send it.
    let ended: Bool?

    enum CodingKeys: String, CodingKey {
        case id
        case name
        case type
        case currencyCode = "currency_code"
        case amountCents = "amount_cents"
        case monthlyEquivalentCents = "monthly_equivalent_cents"
        case categoryID = "category_id"
        case category
        case anchorDate = "anchor_date"
        case intervalUnit = "interval_unit"
        case intervalCount = "interval_count"
        case nextOccurrence = "next_occurrence"
        case endDate = "end_date"
        case autoPost = "auto_post"
        case skipWeekends = "skip_weekends"
        case monthDayPolicy = "month_day_policy"
        case ended
    }
}

struct RecurringResponse: Codable, Equatable {
    let rules: [RecurringRule]
    let stats: RecurringStats
    let categories: [CategorySummary]
}

/// The body of POST and PUT /api/recurring. Days are "yyyy-MM-dd".
struct RecurringRuleRequest: Codable, Equatable {
    var name: String?
    var type: TransactionKind
    var currencyCode: String
    var amountCents: Int
    var categoryID: Int
    var anchorDate: String
    var intervalUnit: IntervalUnit
    var intervalCount: Int
    var nextOccurrence: String
    var endDate: String?
    var autoPost: Bool
    var skipWeekends: Bool
    var monthDayPolicy: MonthDayPolicy

    enum CodingKeys: String, CodingKey {
        case name
        case type
        case currencyCode = "currency_code"
        case amountCents = "amount_cents"
        case categoryID = "category_id"
        case anchorDate = "anchor_date"
        case intervalUnit = "interval_unit"
        case intervalCount = "interval_count"
        case nextOccurrence = "next_occurrence"
        case endDate = "end_date"
        case autoPost = "auto_post"
        case skipWeekends = "skip_weekends"
        case monthDayPolicy = "month_day_policy"
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        // A rule stored without a name saves with null, as it is stored.
        try container.encode(name, forKey: .name)
        try container.encode(type, forKey: .type)
        try container.encode(currencyCode, forKey: .currencyCode)
        try container.encode(amountCents, forKey: .amountCents)
        try container.encode(categoryID, forKey: .categoryID)
        try container.encode(anchorDate, forKey: .anchorDate)
        try container.encode(intervalUnit, forKey: .intervalUnit)
        try container.encode(intervalCount, forKey: .intervalCount)
        try container.encode(nextOccurrence, forKey: .nextOccurrence)
        try container.encodeIfPresent(endDate, forKey: .endDate)
        try container.encode(autoPost, forKey: .autoPost)
        try container.encode(skipWeekends, forKey: .skipWeekends)
        try container.encode(monthDayPolicy, forKey: .monthDayPolicy)
    }
}

extension RecurringRuleRequest {
    init(_ rule: RecurringRule) {
        let day = Date.ISO8601FormatStyle().year().month().day()
        self.init(
            name: rule.name,
            type: rule.type,
            currencyCode: rule.currencyCode,
            amountCents: rule.amountCents,
            categoryID: rule.categoryID,
            anchorDate: rule.anchorDate.formatted(day),
            intervalUnit: rule.intervalUnit,
            intervalCount: rule.intervalCount,
            nextOccurrence: rule.nextOccurrence.formatted(day),
            endDate: rule.endDate?.formatted(day),
            autoPost: rule.autoPost,
            skipWeekends: rule.skipWeekends,
            monthDayPolicy: rule.monthDayPolicy
        )
    }
}

struct RecurringPreviewRequest: Codable, Equatable {
    let startDate: String
    // A saved rule's anchor, when previewing from its next occurrence.
    var ruleAnchorDate: String?
    let intervalUnit: IntervalUnit
    let intervalCount: Int
    let monthDayPolicy: MonthDayPolicy
    let skipWeekends: Bool

    enum CodingKeys: String, CodingKey {
        case startDate = "start_date"
        case ruleAnchorDate = "rule_anchor_date"
        case intervalUnit = "interval_unit"
        case intervalCount = "interval_count"
        case monthDayPolicy = "month_day_policy"
        case skipWeekends = "skip_weekends"
    }
}

struct RecurringPreviewResponse: Codable, Equatable {
    let occurrences: [Date]
    let error: String?
}

struct RecurringOccurrence: Codable, Equatable, Identifiable {
    let id: Int
    let occurrenceDate: Date?
    let amountCents: Int

    enum CodingKeys: String, CodingKey {
        case id
        case occurrenceDate = "occurrence_date"
        case amountCents = "amount_cents"
    }
}

struct RecurringOccurrencesResponse: Codable, Equatable {
    let occurrences: [RecurringOccurrence]
}

struct CategoryCreateRequest: Codable, Equatable {
    let name: String
    let type: TransactionKind
    let icon: String?
    /// Nil lets the server pick the slot its categories of this type use least.
    let color: Int?
    let order: Int
}

struct CategoryUpdateRequest: Codable, Equatable {
    var name: String
    var icon: String?
    var color: Int
    var order: Int
}

extension CategoryUpdateRequest {
    init(_ category: CategoryListItem) {
        self.init(name: category.name, icon: category.icon, color: category.color, order: category.order)
    }
}

struct TagMutationRequest: Encodable, Equatable {
    var name: String
    var color: String?
    var isHiddenFromBudget: Bool
    var isHiddenFromFilters: Bool
    var autoAttachPeriod: TagAutoAttachPeriod?

    enum CodingKeys: String, CodingKey {
        case name
        case color
        case isHiddenFromBudget = "is_hidden_from_budget"
        case isHiddenFromFilters = "is_hidden_from_filters"
        case autoAttachPeriod = "auto_attach_period"
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(name, forKey: .name)
        try container.encodeIfPresent(color, forKey: .color)
        try container.encode(isHiddenFromBudget, forKey: .isHiddenFromBudget)
        try container.encode(isHiddenFromFilters, forKey: .isHiddenFromFilters)
        if let autoAttachPeriod {
            try container.encode(autoAttachPeriod, forKey: .autoAttachPeriod)
        } else {
            try container.encodeNil(forKey: .autoAttachPeriod)
        }
    }
}

extension TagMutationRequest {
    init(_ tag: TagRow) {
        self.init(
            name: tag.name,
            color: tag.color,
            isHiddenFromBudget: tag.isHiddenFromBudget,
            isHiddenFromFilters: tag.isHiddenFromFilters,
            autoAttachPeriod: tag.autoAttachPeriod
        )
    }
}

/// Where a tag's money went, for one period.
struct TagDetailResponse: Codable, Equatable {
    let donut: TagDonut
}

struct TagDonut: Codable, Equatable {
    let expenseBreakdown: [TagBreakdownItem]
    let incomeBreakdown: [TagBreakdownItem]

    enum CodingKeys: String, CodingKey {
        case expenseBreakdown = "expense_breakdown"
        case incomeBreakdown = "income_breakdown"
    }
}

/// A category's share of a tag's money.
struct TagBreakdownItem: Codable, Equatable, Identifiable {
    let id: Int
    let name: String
    let amountCents: Int
    let percent: Double

    enum CodingKeys: String, CodingKey {
        case id
        case name
        case amountCents = "amount_cents"
        case percent
    }
}

struct CategoryMergeRequest: Codable, Equatable {
    let sourceCategoryID: Int
    let targetCategoryID: Int

    enum CodingKeys: String, CodingKey {
        case sourceCategoryID = "source_category_id"
        case targetCategoryID = "target_category_id"
    }
}

struct TagMergeRequest: Codable, Equatable {
    let sourceTagID: Int
    let targetTagID: Int

    enum CodingKeys: String, CodingKey {
        case sourceTagID = "source_tag_id"
        case targetTagID = "target_tag_id"
    }
}

struct MergeResponse: Codable, Equatable {
    let counts: [String: Int]
}

struct TemplateMutationRequest: Codable, Equatable {
    var name: String
    var type: TransactionKind
    var categoryID: Int
    var defaultAmountCents: Int?
    var title: String?
    var tags: [String]

    enum CodingKeys: String, CodingKey {
        case name
        case type
        case categoryID = "category_id"
        case defaultAmountCents = "default_amount_cents"
        case title
        case tags
    }
}

extension TemplateMutationRequest {
    init(_ template: TemplateRow) {
        self.init(
            name: template.name,
            type: template.type,
            categoryID: template.categoryID,
            defaultAmountCents: template.defaultAmountCents,
            title: template.title,
            tags: template.tags
        )
    }
}

struct TemplateReorderRequest: Codable, Equatable {
    let templateIDs: [Int]

    enum CodingKeys: String, CodingKey {
        case templateIDs = "template_ids"
    }
}

struct TransactionListItem: Codable, Equatable, Identifiable {
    let id: Int
    let date: Date
    let occurredAt: Date
    let type: String
    let amountCents: Int
    let netAmountCents: Int
    let reimbursedTotalCents: Int
    let isReimbursement: Bool
    let category: CategorySummary?
    let title: String?
    let description: String?
    let latitude: Double?
    let longitude: Double?
    let tags: [TransactionTag]
    let hasAttachments: Bool
    // The server's text, as an edit sends it back; older servers leave it out.
    let updatedAt: String?

    enum CodingKeys: String, CodingKey {
        case id
        case date
        case occurredAt = "occurred_at"
        case type
        case amountCents = "amount_cents"
        case netAmountCents = "net_amount_cents"
        case reimbursedTotalCents = "reimbursed_total_cents"
        case isReimbursement = "is_reimbursement"
        case category
        case title
        case description
        case latitude
        case longitude
        case tags
        case hasAttachments = "has_attachments"
        case updatedAt = "updated_at"
    }
}

/// A date-time with the text the server sent, so a save can send it back unchanged.
struct ServerDateTime: Codable, Equatable {
    let text: String
    let date: Date

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        text = try container.decode(String.self)
        date = try container.decode(Date.self)
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(text)
    }

    /// "2026-05-17T03:00:00" from "2026-05-17T03:00:00+02:00": the wall-clock time the
    /// server stores, without the offset it adds when it sends one.
    var wallClock: String {
        text.replacing(#/(?:Z|[+-]\d{2}:\d{2})$/#, with: "")
    }
}

struct TransactionDetail: Codable, Equatable, Identifiable {
    let id: Int
    let date: Date
    let occurredAt: ServerDateTime?
    let type: String
    let amountCents: Int
    let categoryID: Int?
    let category: CategorySummary?
    let title: String
    let description: String?
    let latitude: Double?
    let longitude: Double?
    let isReimbursement: Bool
    let tags: [String]
    let netAmountCents: Int
    let reimbursedTotalCents: Int
    let durablePurchase: DurablePurchase?
    let attachments: [ReceiptAttachment]
    let bankRow: TransactionBankRow?
    // The server's text, sent back so a save can't overwrite a newer edit; older servers leave it out.
    // A save sets it to the version the server returned.
    var updatedAt: String?

    enum CodingKeys: String, CodingKey {
        case id
        case date
        case occurredAt = "occurred_at"
        case type
        case amountCents = "amount_cents"
        case categoryID = "category_id"
        case category
        case title
        case description
        case latitude
        case longitude
        case isReimbursement = "is_reimbursement"
        case tags
        case netAmountCents = "net_amount_cents"
        case reimbursedTotalCents = "reimbursed_total_cents"
        case durablePurchase = "durable_purchase"
        case attachments
        case bankRow = "bank_row"
        case updatedAt = "updated_at"
    }
}

/// The bank statement row a transaction was matched to or created from.
struct TransactionBankRow: Codable, Equatable {
    let id: Int
    let accountLabel: String
    let bookingDate: Date

    enum CodingKeys: String, CodingKey {
        case id
        case accountLabel = "account_label"
        case bookingDate = "booking_date"
    }
}

struct DurablePurchase: Codable, Equatable {
    let expectedLifespanDays: Int
    let acquiredOn: Date
    /// When it was sold or stopped being used; nil while in use.
    let endedOn: Date?

    enum CodingKeys: String, CodingKey {
        case expectedLifespanDays = "expected_lifespan_days"
        case acquiredOn = "acquired_on"
        case endedOn = "ended_on"
    }
}

struct DurablePurchaseRequest: Encodable, Equatable {
    let expectedLifespanDays: Int
    let acquiredOn: String
    let endedOn: String?

    enum CodingKeys: String, CodingKey {
        case expectedLifespanDays = "expected_lifespan_days"
        case acquiredOn = "acquired_on"
        case endedOn = "ended_on"
    }
}

struct ReceiptAttachment: Codable, Equatable, Identifiable {
    let id: Int
    let transactionID: Int
    let originalFilename: String
    let mimeType: String
    let sizeBytes: Int
    let sha256Hex: String
    let createdAt: Date
    /// Nil when the server never read it: a PDF, or receipt reading was off at upload.
    let itemsStatus: ReceiptItemsStatus?
    let itemsError: String?
    let items: [ReceiptItem]

    enum CodingKeys: String, CodingKey {
        case id
        case transactionID = "transaction_id"
        case originalFilename = "original_filename"
        case mimeType = "mime_type"
        case sizeBytes = "size_bytes"
        case sha256Hex = "sha256_hex"
        case createdAt = "created_at"
        case itemsStatus = "items_status"
        case itemsError = "items_error"
        case items
    }
}

enum ReceiptItemsStatus: String, Codable {
    case reading
    /// Read; with an error, reading again failed and the earlier items were kept.
    case read
    case notReceipt = "not_receipt"
    case failed
}

/// Names an item's product; the server renames every item with the same label.
struct ReceiptItemProductRequest: Encodable, Equatable {
    let product: String
}

/// One line of a read receipt, in receipt order. Discounts and deposit returns are negative.
struct ReceiptItem: Codable, Equatable, Identifiable {
    let id: Int
    /// The line as printed, as "BIO EIER M 10ST".
    let label: String
    /// A short generic name, as "Eier".
    let product: String
    let quantity: Double?
    let unit: String?
    let unitPriceCents: Int?
    let amountCents: Int
    /// This printed line's price on the latest earlier receipt, when it was different.
    let previousPriceCents: Int?

    enum CodingKeys: String, CodingKey {
        case id
        case label
        case product
        case quantity
        case unit
        case unitPriceCents = "unit_price_cents"
        case amountCents = "amount_cents"
        case previousPriceCents = "previous_price_cents"
    }
}

struct AttachmentDownload: Equatable {
    let data: Data
    let filename: String
    let mimeType: String
}

struct ReimbursementTransactionCategory: Codable, Equatable {
    let id: Int
    let name: String
    let type: String
}

struct ReimbursementTransactionSummary: Codable, Equatable, Identifiable {
    let id: Int
    let date: Date
    let title: String?
    let deletedAt: Date?
    let category: ReimbursementTransactionCategory?

    enum CodingKeys: String, CodingKey {
        case id
        case date
        case title
        case deletedAt = "deleted_at"
        case category
    }
}

struct ReimbursementAllocationOut: Codable, Equatable, Identifiable {
    var id: Int { allocationID }
    let allocationID: Int
    let amountCents: Int
    let expenseTransaction: ReimbursementTransactionSummary

    enum CodingKeys: String, CodingKey {
        case allocationID = "allocation_id"
        case amountCents = "amount_cents"
        case expenseTransaction = "expense_transaction"
    }
}

struct ReimbursementAllocationInRow: Codable, Equatable, Identifiable {
    var id: Int { allocationID }
    let allocationID: Int
    let amountCents: Int
    let reimbursementTransaction: ReimbursementTransactionSummary

    enum CodingKeys: String, CodingKey {
        case allocationID = "allocation_id"
        case amountCents = "amount_cents"
        case reimbursementTransaction = "reimbursement_transaction"
    }
}

struct TransactionReimbursementsResponse: Codable, Equatable {
    let mode: String
    let isReimbursement: Bool?
    let allocatedTotalCents: Int?
    let remainingToAllocateCents: Int?
    let allocationsOut: [ReimbursementAllocationOut]?
    let reimbursedTotalCents: Int?
    let netCostCents: Int?
    let allocationsIn: [ReimbursementAllocationInRow]?

    enum CodingKeys: String, CodingKey {
        case mode
        case isReimbursement = "is_reimbursement"
        case allocatedTotalCents = "allocated_total_cents"
        case remainingToAllocateCents = "remaining_to_allocate_cents"
        case allocationsOut = "allocations_out"
        case reimbursedTotalCents = "reimbursed_total_cents"
        case netCostCents = "net_cost_cents"
        case allocationsIn = "allocations_in"
    }
}

struct ReimbursementExpenseSummary: Codable, Equatable, Identifiable {
    let id: Int
    let date: Date
    let amountCents: Int
    let title: String?
    let category: ReimbursementTransactionCategory?

    enum CodingKeys: String, CodingKey {
        case id
        case date
        case amountCents = "amount_cents"
        case title
        case category
    }
}

struct ReimbursementExpenseSearchItem: Codable, Equatable, Identifiable {
    var id: Int { expense.id }
    let expense: ReimbursementExpenseSummary
    let reimbursedTotalCents: Int
    let remainingUnreimbursedCents: Int
    let allocatedToThisCents: Int
    let suggestedAmountCents: Int

    enum CodingKeys: String, CodingKey {
        case expense
        case reimbursedTotalCents = "reimbursed_total_cents"
        case remainingUnreimbursedCents = "remaining_unreimbursed_cents"
        case allocatedToThisCents = "allocated_to_this_cents"
        case suggestedAmountCents = "suggested_amount_cents"
    }
}

struct ReimbursementExpenseSearchResponse: Codable, Equatable {
    let results: [ReimbursementExpenseSearchItem]
}

/// A reimbursement with money left that the expense can draw from.
struct OpenReimbursement: Codable, Equatable, Identifiable {
    var id: Int { reimbursement.id }
    let reimbursement: ReimbursementExpenseSummary
    let remainingToAllocateCents: Int
    let allocatedToThisCents: Int
    let suggestedAmountCents: Int

    enum CodingKeys: String, CodingKey {
        case reimbursement
        case remainingToAllocateCents = "remaining_to_allocate_cents"
        case allocatedToThisCents = "allocated_to_this_cents"
        case suggestedAmountCents = "suggested_amount_cents"
    }
}

struct OpenReimbursementsResponse: Codable, Equatable {
    let remainingUnreimbursedCents: Int
    let results: [OpenReimbursement]

    enum CodingKeys: String, CodingKey {
        case remainingUnreimbursedCents = "remaining_unreimbursed_cents"
        case results
    }
}

struct ReimbursementAllocationRequest: Codable, Equatable {
    let expenseTransactionID: Int
    let amountCents: Int

    enum CodingKeys: String, CodingKey {
        case expenseTransactionID = "expense_transaction_id"
        case amountCents = "amount_cents"
    }
}

struct AllocationIDResponse: Codable, Equatable {
    let allocationID: Int

    enum CodingKeys: String, CodingKey {
        case allocationID = "allocation_id"
    }
}

struct TransactionsResponse: Codable, Equatable {
    var items: [TransactionListItem]
    let page: Int
    let limit: Int
    let hasMore: Bool
    let total: Int
    let period: Period
    let filters: TransactionFilters
    let categories: [CategorySummary]
    let tags: [TransactionTag]

    enum CodingKeys: String, CodingKey {
        case items
        case page
        case limit
        case hasMore = "has_more"
        case total
        case period
        case filters
        case categories
        case tags
    }
}

struct UncategorizedDefinition: Codable, Equatable {
    let categoryName: String
    let matchedCategoryIDs: [Int]

    enum CodingKeys: String, CodingKey {
        case categoryName = "category_name"
        case matchedCategoryIDs = "matched_category_ids"
    }
}

/// A category the local model suggests for an uncategorized transaction.
struct CategorySuggestion: Codable, Equatable {
    let categoryID: Int
    let confidence: Double

    enum CodingKeys: String, CodingKey {
        case categoryID = "category_id"
        case confidence
    }
}

/// An Uncategorized row: the transaction, and the suggestion for it while automatic
/// categorization is on.
struct UncategorizedTransaction: Decodable, Equatable, Identifiable {
    let transaction: TransactionListItem
    let suggestion: CategorySuggestion?

    var id: Int { transaction.id }

    private enum CodingKeys: String, CodingKey {
        case suggestion
    }

    init(from decoder: Decoder) throws {
        transaction = try TransactionListItem(from: decoder)
        suggestion = try decoder.container(keyedBy: CodingKeys.self).decodeIfPresent(CategorySuggestion.self, forKey: .suggestion)
    }
}

struct UncategorizedTransactionsResponse: Decodable, Equatable {
    var items: [UncategorizedTransaction]
    let page: Int
    let limit: Int
    let hasMore: Bool
    var total: Int
    let definition: UncategorizedDefinition
    let period: Period
    let filters: TransactionFilters
    let categories: [CategorySummary]
    let tags: [TransactionTag]

    enum CodingKeys: String, CodingKey {
        case items
        case page
        case limit
        case hasMore = "has_more"
        case total
        case definition
        case period
        case filters
        case categories
        case tags
    }
}

struct DeletedTransaction: Codable, Equatable, Identifiable {
    let id: Int
    let date: Date
    let type: String
    let amountCents: Int
    let category: CategorySummary?
    let title: String?
    let description: String?
    let deletedAt: Date?

    enum CodingKeys: String, CodingKey {
        case id
        case date
        case type
        case amountCents = "amount_cents"
        case category
        case title
        case description
        case deletedAt = "deleted_at"
    }
}

struct DeletedTransactionsResponse: Codable, Equatable {
    var transactions: [DeletedTransaction]
    let total: Int
}

struct TransactionIDsRequest: Codable, Equatable {
    let ids: [Int]
}

struct TransactionsRestoredResponse: Codable, Equatable {
    let restored: Int
}

struct TransactionsPurgedResponse: Codable, Equatable {
    let deleted: Int
}

struct CategorySuggestionDismissRequest: Codable, Equatable {
    let categoryID: Int

    enum CodingKeys: String, CodingKey {
        case categoryID = "category_id"
    }
}

enum TransactionKind: String, Hashable, Codable {
    case expense
    case income
}

enum TagFilterMode: Hashable {
    case include
    case exclude
}

/// A transaction list's period, search and filters. The server takes included or
/// excluded tags, never both.
struct TransactionQuery: Equatable {
    var period: PeriodSelection = .all
    var search = ""
    var type: TransactionKind?
    var categoryID: Int?
    var tagMode: TagFilterMode = .include
    var tagIDs: Set<Int> = []

    var hasFilters: Bool {
        type != nil || categoryID != nil || !tagIDs.isEmpty
    }

    var trimmedSearch: String {
        search.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// "Only Travel" or "Excluding 2 tags", or nil without a tag filter.
    /// "only Work" or "excluding 2 tags", for a subtitle after the period.
    func tagSummary(_ tags: [TransactionTag]) -> String? {
        if tagIDs.isEmpty {
            return nil
        }
        let names = tagIDs.count == 1 ? tags.first { tagIDs.contains($0.id) }?.name ?? AppLanguage.text("1 tag") : AppLanguage.text("\(tagIDs.count) tags")
        return tagMode == .include ? AppLanguage.text("only \(names)") : AppLanguage.text("excluding \(names)")
    }

    var queryItems: [URLQueryItem] {
        var items = period.queryItems
        if !trimmedSearch.isEmpty {
            items.append(URLQueryItem(name: "q", value: trimmedSearch))
        }
        if let type {
            items.append(URLQueryItem(name: "type", value: type.rawValue))
        }
        if let categoryID {
            items.append(URLQueryItem(name: "category", value: String(categoryID)))
        }
        if !tagIDs.isEmpty {
            let ids = tagIDs.sorted().map(String.init).joined(separator: ",")
            items.append(URLQueryItem(name: tagMode == .include ? "tags" : "exclude_tags", value: ids))
        }
        return items
    }

    /// Every transaction the query matches, for a bulk edit. `matchedCategoryIDs`
    /// narrows it to Uncategorized.
    func bulkSelection(matchedCategoryIDs: [Int]? = nil) -> BulkSelectionQueryRequest {
        BulkSelectionQueryRequest(
            period: period.slug,
            start: period.range?.start,
            end: period.range?.end,
            type: type?.rawValue,
            category: categoryID,
            matchedCategoryIDs: matchedCategoryIDs,
            tags: tagMode == .include ? tagIDs.sorted() : [],
            excludeTags: tagMode == .exclude ? tagIDs.sorted() : [],
            q: trimmedSearch.isEmpty ? nil : trimmedSearch
        )
    }
}

struct TransactionFilters: Codable, Equatable {
    let type: String?
    let categoryID: Int?
    let tagID: Int?
    let excludedTagIDs: [Int]
    let query: String?

    enum CodingKeys: String, CodingKey {
        case type
        case categoryID = "category_id"
        case tagID = "tag_id"
        case excludedTagIDs = "excluded_tag_ids"
        case query
    }
}

/// The full body that creates or replaces a transaction.
struct TransactionMutationRequest: Encodable, Equatable {
    var occurredAt: Date
    // The zone a changed `occurredAt` is written in. The server stores the wall-clock time
    // without one. Nil while the server's zone is unknown, which a changed time must wait for.
    var timeZone: TimeZone?
    var type: TransactionKind
    var isReimbursement: Bool
    var amountCents: Int
    var categoryID: Int?
    var title: String
    var description: String?
    var location: LocationUpdate = .keep
    var tags: [String]
    // The stored day and time as the server sent them, sent back as they are while
    // `occurredAt` is unchanged.
    var stored: StoredTime?
    // The stored record's `updated_at`; the server refuses the save when it changed since.
    var expectedUpdatedAt: String?

    struct StoredTime: Equatable {
        let date: String
        let occurredAt: String
        // `occurredAt` as the body first showed it.
        let shown: Date
    }

    /// The time differs from the stored one, so it is written in `timeZone`.
    var changesTime: Bool {
        stored?.shown != occurredAt
    }

    /// Omitted coordinates keep the stored ones; clearing needs explicit nulls.
    enum LocationUpdate: Equatable {
        case keep
        case clear
        case set(latitude: Double, longitude: Double)
    }

    enum CodingKeys: String, CodingKey {
        case date
        case occurredAt = "occurred_at"
        case type
        case isReimbursement = "is_reimbursement"
        case amountCents = "amount_cents"
        case categoryID = "category_id"
        case title
        case description
        case latitude
        case longitude
        case tags
        case expectedUpdatedAt = "expected_updated_at"
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        if let stored, !changesTime {
            try container.encode(stored.date, forKey: .date)
            try container.encode(stored.occurredAt, forKey: .occurredAt)
        } else if let timeZone {
            try container.encode(AppFormatters.isoDay(occurredAt, in: timeZone), forKey: .date)
            try container.encode(AppFormatters.isoDateTime(occurredAt, in: timeZone), forKey: .occurredAt)
        } else {
            throw EncodingError.invalidValue(occurredAt, EncodingError.Context(codingPath: [CodingKeys.occurredAt], debugDescription: AppLanguage.text("A changed time needs the server's time zone.")))
        }
        try container.encode(type.rawValue, forKey: .type)
        try container.encode(type == .income && isReimbursement, forKey: .isReimbursement)
        try container.encode(amountCents, forKey: .amountCents)
        try container.encode(categoryID, forKey: .categoryID)
        try container.encode(title, forKey: .title)
        try container.encode(description, forKey: .description)
        switch location {
        case .keep:
            break
        case .clear:
            try container.encodeNil(forKey: .latitude)
            try container.encodeNil(forKey: .longitude)
        case let .set(latitude, longitude):
            try container.encode(latitude, forKey: .latitude)
            try container.encode(longitude, forKey: .longitude)
        }
        try container.encode(tags, forKey: .tags)
        // Older servers refuse unknown fields, so it is left out when there is none.
        try container.encodeIfPresent(expectedUpdatedAt, forKey: .expectedUpdatedAt)
    }
}

extension TransactionMutationRequest {
    /// The stored transaction as a body, to change one field at a time. Its day and time
    /// save back as the server sent them; a changed time is written in the server's zone,
    /// nil until it is known, and shows in the device's meanwhile.
    init(_ transaction: TransactionDetail, serverTimeZone: TimeZone?) {
        let date = AppFormatters.isoDay(transaction.date, in: .gmt)
        let shown = transaction.occurredAt?.date ?? AppFormatters.localDay(transaction.date, in: serverTimeZone ?? .current)
        self.init(
            occurredAt: shown,
            timeZone: serverTimeZone,
            type: TransactionKind(rawValue: transaction.type) ?? .expense,
            isReimbursement: transaction.isReimbursement,
            amountCents: transaction.amountCents,
            categoryID: transaction.categoryID,
            title: transaction.title,
            description: transaction.description,
            tags: transaction.tags,
            // A transaction without a time saves at noon of its day, as the web does.
            stored: StoredTime(date: date, occurredAt: transaction.occurredAt?.wallClock ?? "\(date)T12:00:00", shown: shown),
            expectedUpdatedAt: transaction.updatedAt
        )
    }
}

struct BulkSelectionQueryRequest: Codable, Equatable {
    let period: String
    let start: String?
    let end: String?
    let type: String?
    let category: Int?
    let matchedCategoryIDs: [Int]?
    let tags: [Int]
    let excludeTags: [Int]
    let q: String?

    enum CodingKeys: String, CodingKey {
        case period
        case start
        case end
        case type
        case category
        case matchedCategoryIDs = "matched_category_ids"
        case tags
        case excludeTags = "exclude_tags"
        case q
    }
}

struct BulkSelectionRequest: Codable, Equatable {
    let mode: String
    let transactionIDs: [Int]
    let query: BulkSelectionQueryRequest?

    enum CodingKeys: String, CodingKey {
        case mode
        case transactionIDs = "transaction_ids"
        case query
    }
}

struct BulkTagPatchRequest: Codable, Equatable {
    let mode: String
    let tags: [String]
}

struct BulkOperationRequest: Codable, Equatable {
    let setCategoryID: Int?
    let tagPatch: BulkTagPatchRequest?
    let lifecycle: String

    enum CodingKeys: String, CodingKey {
        case setCategoryID = "set_category_id"
        case tagPatch = "tag_patch"
        case lifecycle
    }
}

struct BulkEditRequest: Codable, Equatable {
    let selection: BulkSelectionRequest
    let operation: BulkOperationRequest
}

struct BulkEditChanges: Codable, Equatable {
    let categoryChanged: Int
    let tagsAdded: Int
    let tagsRemoved: Int
    let tagsReplaced: Int
    let deleted: Int
    let restored: Int

    enum CodingKeys: String, CodingKey {
        case categoryChanged = "category_changed"
        case tagsAdded = "tags_added"
        case tagsRemoved = "tags_removed"
        case tagsReplaced = "tags_replaced"
        case deleted
        case restored
    }
}

struct BulkEditResponse: Codable, Equatable {
    let resolvedCount: Int
    let eligibleCount: Int
    let skippedCount: Int
    let sampleIDs: [Int]
    let changes: BulkEditChanges

    enum CodingKeys: String, CodingKey {
        case resolvedCount = "resolved_count"
        case eligibleCount = "eligible_count"
        case skippedCount = "skipped_count"
        case sampleIDs = "sample_ids"
        case changes
    }
}

struct IDResponse: Codable, Equatable {
    let id: Int
}

/// The answer to a transaction save.
struct TransactionSavedResponse: Codable, Equatable {
    let id: Int
    // The saved version, as the server's text; older servers leave it out.
    let updatedAt: String?

    enum CodingKeys: String, CodingKey {
        case id
        case updatedAt = "updated_at"
    }
}

struct DashboardResponse: Codable, Equatable {
    let period: Period
    let kpis: DashboardKPIs
    let deltas: DashboardKPIs?
    /// The days `deltas` compare with, as many as the period has had so far.
    let comparisonPeriod: DateRange?
    let donut: DashboardDonut
    let recent: [TransactionListItem]
    let categories: [CategorySummary]
    let tags: [TransactionTag]
    let durablePurchases: [DashboardDurablePurchase]?
    let budgetPace: DashboardBudgetPace?
    let categoryBudgetPulse: [DashboardCategoryBudgetPulse]?

    enum CodingKeys: String, CodingKey {
        case period
        case kpis
        case deltas
        case comparisonPeriod = "comparison_period"
        case donut
        case recent
        case categories
        case tags
        case durablePurchases = "durable_purchases"
        case budgetPace = "budget_pace"
        case categoryBudgetPulse = "category_budget_pulse"
    }
}

struct DashboardKPIs: Codable, Equatable {
    let income: Int
    let expenses: Int
    let balance: Int
}

struct DashboardDonut: Codable, Equatable {
    let hasAnyTransactions: Bool
    let mode: String?
    let expenseBreakdown: [BreakdownItem]?
    let incomeBreakdown: [BreakdownItem]?

    enum CodingKeys: String, CodingKey {
        case hasAnyTransactions = "has_any_transactions"
        case mode
        case expenseBreakdown = "expense_breakdown"
        case incomeBreakdown = "income_breakdown"
    }
}

struct BreakdownItem: Codable, Equatable, Identifiable {
    var id: String { name }
    let categoryID: Int?
    let name: String
    let amountCents: Int
    let percent: Double

    enum CodingKeys: String, CodingKey {
        case categoryID = "category_id"
        case name
        case amountCents = "amount_cents"
        case percent
    }
}

struct BalanceHistoryPoint: Codable, Equatable, Identifiable {
    var id: String { month }
    let month: String
    let balanceCents: Int

    enum CodingKeys: String, CodingKey {
        case month
        case balanceCents = "balance_cents"
    }
}

struct BalanceHistoryResponse: Codable, Equatable {
    let months: [BalanceHistoryPoint]
}

struct CategoryBandSegment: Codable, Equatable {
    let categoryID: Int?
    let name: String
    let icon: String?
    let amountCents: Int

    enum CodingKeys: String, CodingKey {
        case categoryID = "category_id"
        case name
        case icon
        case amountCents = "amount_cents"
    }
}

struct CategoryBandMonth: Codable, Equatable, Identifiable {
    var id: String { month }
    let month: String
    let totalCents: Int
    let segments: [CategoryBandSegment]

    enum CodingKeys: String, CodingKey {
        case month
        case totalCents = "total_cents"
        case segments
    }
}

struct CategoryBandsResponse: Codable, Equatable {
    let months: [CategoryBandMonth]
}

struct DashboardDurablePurchase: Codable, Equatable, Identifiable {
    let id: Int
    let transactionID: Int
    let expectedLifespanDays: Int
    let acquiredOn: Date
    let daysOwned: Int
    let costPerDayCents: Double
    let amortizedCents: Int
    let remainingCents: Int
    let percentAmortized: Double
    let fullyAmortized: Bool
    let paidForItselfOn: Date
    let originalAmountCents: Int
    let title: String?
    let category: CategorySummary?

    enum CodingKeys: String, CodingKey {
        case id
        case transactionID = "transaction_id"
        case expectedLifespanDays = "expected_lifespan_days"
        case acquiredOn = "acquired_on"
        case daysOwned = "days_owned"
        case costPerDayCents = "cost_per_day_cents"
        case amortizedCents = "amortized_cents"
        case remainingCents = "remaining_cents"
        case percentAmortized = "percent_amortized"
        case fullyAmortized = "fully_amortized"
        case paidForItselfOn = "paid_for_itself_on"
        case originalAmountCents = "original_amount_cents"
        case title
        case category
    }
}

/// Totals for a period and tag filter, and income and expenses for its whole months,
/// at most 12.
struct InsightsResponse: Codable, Equatable {
    let tags: [TransactionTag]
    let series: [InsightsMonthlySeriesPoint]
    let incomeCents: Int
    let expenseCents: Int
    let recurringCents: Int
    let monthCount: Int
    /// Spending per month over the period's months that are over, or nil when none is.
    let averageMonthlyExpenseCents: Int?
    let fullMonthCount: Int

    enum CodingKeys: String, CodingKey {
        case tags
        case series
        case incomeCents = "income_cents"
        case expenseCents = "expense_cents"
        case recurringCents = "recurring_cents"
        case monthCount = "month_count"
        case averageMonthlyExpenseCents = "average_monthly_expense_cents"
        case fullMonthCount = "full_month_count"
    }
}

struct InsightsMonthlySeriesPoint: Codable, Equatable {
    let year: Int
    let month: Int
    let incomeCents: Int
    let expenseCents: Int

    enum CodingKeys: String, CodingKey {
        case year
        case month
        case incomeCents = "income_cents"
        case expenseCents = "expense_cents"
    }
}

/// Amounts by category or tag for the last 12 full months and the current one.
struct InsightsMonthGridResponse: Codable, Equatable {
    let months: [String]
    let rows: [InsightsMonthGridRow]
}

struct InsightsMonthGridRow: Codable, Equatable, Identifiable, Hashable {
    let id: Int
    let name: String
    let icon: String?
    let valuesCents: [Int]

    enum CodingKeys: String, CodingKey {
        case id
        case name
        case icon
        case valuesCents = "values_cents"
    }
}

/// Spending posted by recurring rules and other spending, for the last 12 full months
/// and the current one.
struct InsightsRecurringSplitResponse: Codable, Equatable {
    let rows: [InsightsRecurringSplitRow]
}

struct InsightsRecurringSplitRow: Codable, Equatable {
    let month: String
    let recurringCents: Int
    let otherCents: Int

    enum CodingKeys: String, CodingKey {
        case month
        case recurringCents = "recurring_cents"
        case otherCents = "other_cents"
    }
}

/// Spending by booking day without recurring transactions, over 53 weeks up to today.
/// Days are "2026-10-14"; days without spending are left out.
struct InsightsDayCalendarResponse: Codable, Equatable {
    let start: String
    let end: String
    let days: [InsightsDayAmount]
    // Monday first.
    let weekdayAvgCents: [Int]
    let weekendShare: Double

    enum CodingKeys: String, CodingKey {
        case start
        case end
        case days
        case weekdayAvgCents = "weekday_avg_cents"
        case weekendShare = "weekend_share"
    }
}

struct InsightsDayAmount: Codable, Equatable {
    let date: String
    let amountCents: Int

    enum CodingKeys: String, CodingKey {
        case date
        case amountCents = "amount_cents"
    }
}

/// Spent against each month's budget, for the last 12 full months and the current one.
struct InsightsBudgetHistoryResponse: Codable, Equatable {
    let months: [String]
    let rows: [InsightsBudgetHistoryRow]
}

struct InsightsBudgetHistoryRow: Codable, Equatable {
    let categoryID: Int?
    let name: String
    let icon: String?
    let cells: [InsightsBudgetHistoryCell]

    enum CodingKeys: String, CodingKey {
        case categoryID = "category_id"
        case name
        case icon
        case cells
    }
}

struct InsightsBudgetHistoryCell: Codable, Equatable {
    let month: String
    // Nil for a month without a budget.
    let budgetCents: Int?
    let spentCents: Int

    enum CodingKeys: String, CodingKey {
        case month
        case budgetCents = "budget_cents"
        case spentCents = "spent_cents"
    }
}

struct ReportOptionsRequest: Codable, Equatable {
    let start: String
    let end: String
    let sections: [String]
    let includeCents: Bool
    let notes: String?
    let transactionType: String?
    let categoryIDs: [Int]?
    let tagIDs: [Int]
    let excludedTagIDs: [Int]
    let transactionsSort: String
    let showRunningBalance: Bool
    let includeCategorySubtotals: Bool

    enum CodingKeys: String, CodingKey {
        case start
        case end
        case sections
        case includeCents = "include_cents"
        case notes
        case transactionType = "transaction_type"
        case categoryIDs = "category_ids"
        case tagIDs = "tag_ids"
        case excludedTagIDs = "excluded_tag_ids"
        case transactionsSort = "transactions_sort"
        case showRunningBalance = "show_running_balance"
        case includeCategorySubtotals = "include_category_subtotals"
    }
}

struct BankStatementPreviewRow: Codable, Equatable, Identifiable {
    var id: String { "\(bookingDate.timeIntervalSince1970)-\(amountCents)-\(rawDescription)" }
    let bookingDate: Date
    let valueDate: Date?
    let amountCents: Int
    let currency: String
    let payee: String?
    let bookingText: String?
    let purpose: String?
    let rawDescription: String
    let duplicate: Bool

    enum CodingKeys: String, CodingKey {
        case bookingDate = "booking_date"
        case valueDate = "value_date"
        case amountCents = "amount_cents"
        case currency
        case payee
        case bookingText = "booking_text"
        case purpose
        case rawDescription = "raw_description"
        case duplicate
    }
}

struct BankStatementPreviewResponse: Codable, Equatable {
    let accountLabel: String
    let rows: [BankStatementPreviewRow]
    let errors: [String]
    let newCount: Int
    let duplicateCount: Int

    enum CodingKeys: String, CodingKey {
        case accountLabel = "account_label"
        case rows
        case errors
        case newCount = "new_count"
        case duplicateCount = "duplicate_count"
    }
}

struct BankStatementImportResponse: Codable, Equatable {
    let importedCount: Int
    let duplicateCount: Int

    enum CodingKeys: String, CodingKey {
        case importedCount = "imported_count"
        case duplicateCount = "duplicate_count"
    }
}

enum BankRowStatus: String, Codable {
    case matched
    case suggested
    case ambiguous
    case missing
    case reviewed
}

enum BankRowResolution: String, Codable, CaseIterable, Identifiable {
    case matched
    case created
    case ignored

    var id: Self { self }
}

struct BankReconciliationTransaction: Codable, Equatable, Identifiable {
    let id: Int
    let date: Date
    let type: TransactionKind
    let amountCents: Int
    let title: String?
    let category: String?
    let categoryID: Int?
    let categoryIcon: String?
    let dateDeltaDays: Int

    enum CodingKeys: String, CodingKey {
        case id
        case date
        case type
        case amountCents = "amount_cents"
        case title
        case category
        case categoryID = "category_id"
        case categoryIcon = "category_icon"
        case dateDeltaDays = "date_delta_days"
    }
}

struct BankStatementRow: Codable, Equatable, Identifiable {
    let id: Int
    let accountLabel: String
    let bookingDate: Date
    let valueDate: Date?
    let amountCents: Int
    let currency: String
    let payee: String?
    let bookingText: String?
    let purpose: String?
    let rawDescription: String
    let resolution: BankRowResolution?
    let resolvedAt: Date?
    let ignoreReason: String?
    let status: BankRowStatus
    let candidates: [BankReconciliationTransaction]
    let candidateCount: Int
    let suggestedTransaction: BankReconciliationTransaction?

    enum CodingKeys: String, CodingKey {
        case id
        case accountLabel = "account_label"
        case bookingDate = "booking_date"
        case valueDate = "value_date"
        case amountCents = "amount_cents"
        case currency
        case payee
        case bookingText = "booking_text"
        case purpose
        case rawDescription = "raw_description"
        case resolution
        case resolvedAt = "resolved_at"
        case ignoreReason = "ignore_reason"
        case status
        case candidates
        case candidateCount = "candidate_count"
        case suggestedTransaction = "suggested_transaction"
    }
}

struct BankRowsPage: Codable, Equatable {
    let items: [BankStatementRow]
    let total: Int
}

struct BankAccount: Codable, Equatable, Identifiable {
    var id: String { label }
    let label: String
    let rowCount: Int
    let lastImportAt: Date?

    enum CodingKeys: String, CodingKey {
        case label
        case rowCount = "row_count"
        case lastImportAt = "last_import_at"
    }
}

struct BankAccountsResponse: Codable, Equatable {
    let accounts: [BankAccount]
}

struct BankRowCandidatesResponse: Codable, Equatable {
    let items: [BankReconciliationTransaction]
}

struct BankRowIDsRequest: Codable, Equatable {
    let rowIDs: [Int]

    enum CodingKeys: String, CodingKey {
        case rowIDs = "row_ids"
    }
}

/// Without an account, every row to review is ignored.
struct BankIgnoreOpenRequest: Encodable {
    let account: String?
}

struct BankAcceptSuggestionsResponse: Codable, Equatable {
    struct Match: Codable, Equatable {
        let rowID: Int
        let transactionID: Int

        enum CodingKeys: String, CodingKey {
            case rowID = "row_id"
            case transactionID = "transaction_id"
        }
    }

    let matches: [Match]
}

struct BankRowIgnoreRequest: Codable, Equatable {
    let reason: String
}

struct BankRowReopenRequest: Codable, Equatable {
    let trashCreatedTransaction: Bool
    // The shown outcome, so the server leaves a row changed elsewhere since as it is.
    let expectedResolution: BankRowResolution?
    let expectedTransactionID: Int?

    enum CodingKeys: String, CodingKey {
        case trashCreatedTransaction = "trash_created_transaction"
        case expectedResolution = "expected_resolution"
        case expectedTransactionID = "expected_transaction_id"
    }
}

struct BankRowMatchRequest: Codable, Equatable {
    let transactionID: Int
    let updateAmountToBank: Bool

    enum CodingKeys: String, CodingKey {
        case transactionID = "transaction_id"
        case updateAmountToBank = "update_amount_to_bank"
    }
}

struct BankTransactionCreateRequest: Codable, Equatable {
    /// yyyy-MM-dd
    let date: String
    let categoryID: Int?
    let title: String
    let description: String?
    let tagIDs: [Int]

    enum CodingKeys: String, CodingKey {
        case date
        case categoryID = "category_id"
        case title
        case description
        case tagIDs = "tag_ids"
    }
}

struct BankRowActionResponse: Codable, Equatable {
    let transactionID: Int?

    enum CodingKeys: String, CodingKey {
        case transactionID = "transaction_id"
    }
}

struct DashboardBudgetPace: Codable, Equatable {
    let budgetCents: Int
    let spentCents: Int

    enum CodingKeys: String, CodingKey {
        case budgetCents = "budget_cents"
        case spentCents = "spent_cents"
    }
}

struct DashboardCategoryBudgetPulse: Codable, Equatable, Identifiable {
    var id: Int { scopeCategoryID }
    let scopeCategoryID: Int
    let scopeLabel: String
    let amountCents: Int
    let spentCents: Int

    enum CodingKeys: String, CodingKey {
        case scopeCategoryID = "scope_category_id"
        case scopeLabel = "scope_label"
        case amountCents = "amount_cents"
        case spentCents = "spent_cents"
    }
}

struct AdminInfo: Codable, Equatable {
    let appVersion: String
    let environment: String
    let dbPath: String
    let dbSizeMB: Double
    let dbModified: Date?
    let logPath: String
    let logSizeMB: Double
    let logModified: Date?
    let logRetainedFiles: Int

    enum CodingKeys: String, CodingKey {
        case appVersion = "app_version"
        case environment
        case dbPath = "db_path"
        case dbSizeMB = "db_size_mb"
        case dbModified = "db_modified"
        case logPath = "log_path"
        case logSizeMB = "log_size_mb"
        case logModified = "log_modified"
        case logRetainedFiles = "log_retained_files"
    }
}

struct AdminSystemHealth: Codable, Equatable {
    enum Status: String, Codable {
        case healthy, warm, critical
    }

    let cpuTempCelsius: Double?
    let cpuLoadPercent: Double
    let ramUsedBytes: Int
    let ramTotalBytes: Int
    let diskUsedBytes: Int
    let diskTotalBytes: Int
    let diskFreeBytes: Int
    let dbSizeBytes: Int
    let receiptsSizeBytes: Int
    let status: Status
    let statusReason: String?

    enum CodingKeys: String, CodingKey {
        case cpuTempCelsius = "cpu_temp_celsius"
        case cpuLoadPercent = "cpu_load_percent"
        case ramUsedBytes = "ram_used_bytes"
        case ramTotalBytes = "ram_total_bytes"
        case diskUsedBytes = "disk_used_bytes"
        case diskTotalBytes = "disk_total_bytes"
        case diskFreeBytes = "disk_free_bytes"
        case dbSizeBytes = "db_size_bytes"
        case receiptsSizeBytes = "receipts_size_bytes"
        case status
        case statusReason = "status_reason"
    }
}

struct AdminLogsResponse: Decodable, Equatable {
    let entries: [AdminLogEntry]
    let nextCursor: String?

    enum CodingKeys: String, CodingKey {
        case entries
        case nextCursor = "next_cursor"
    }
}

enum AdminLogFilter: String, CaseIterable, Equatable, Identifiable {
    case errors
    case ingest
    case imports
    case scheduler
    case all

    var id: String { rawValue }

    var label: String {
        switch self {
        case .errors:
            AppLanguage.text("Errors")
        case .ingest:
            AppLanguage.text("Ingest")
        case .imports:
            AppLanguage.text("Imports")
        case .scheduler:
            AppLanguage.text("Scheduler")
        case .all:
            AppLanguage.text("All")
        }
    }
}

struct AdminLogEntry: Decodable, Equatable, Identifiable {
    var id: String { "\(timestamp?.timeIntervalSince1970 ?? 0)-\(event)-\(requestID ?? "")" }

    let timestamp: Date?
    let level: String
    let logger: String?
    let event: String
    let requestID: String?
    let method: String?
    let path: String?
    let route: String?
    let statusCode: Int?
    let durationMS: Double?
    let rawBody: String?
    let payload: [String: JSONValue]

    enum KnownKeys: String, CodingKey {
        case timestamp
        case level
        case logger
        case event
        case requestID = "request_id"
        case method
        case path
        case route
        case statusCode = "status_code"
        case durationMS = "duration_ms"
        case rawBody = "raw_body"
    }

    init(from decoder: Decoder) throws {
        let known = try decoder.container(keyedBy: KnownKeys.self)
        timestamp = try known.decodeIfPresent(Date.self, forKey: .timestamp)
        level = try known.decodeIfPresent(String.self, forKey: .level) ?? "INFO"
        logger = try known.decodeIfPresent(String.self, forKey: .logger)
        event = try known.decodeIfPresent(String.self, forKey: .event) ?? "log_entry"
        requestID = try known.decodeIfPresent(String.self, forKey: .requestID)
        method = try known.decodeIfPresent(String.self, forKey: .method)
        path = try known.decodeIfPresent(String.self, forKey: .path)
        route = try known.decodeIfPresent(String.self, forKey: .route)
        statusCode = try known.decodeIfPresent(Int.self, forKey: .statusCode)
        durationMS = try known.decodeIfPresent(Double.self, forKey: .durationMS)
        rawBody = try known.decodeIfPresent(String.self, forKey: .rawBody)

        let dynamic = try decoder.container(keyedBy: DynamicCodingKey.self)
        var values: [String: JSONValue] = [:]
        for key in dynamic.allKeys {
            values[key.stringValue] = try dynamic.decode(JSONValue.self, forKey: key)
        }
        payload = values
    }

    func prettyPayload() -> String {
        JSONValue.object(payload).prettyDescription()
    }
}

struct AdminPurgeDeletedRequest: Codable, Equatable {
    let days: Int
}

struct AdminPurgeDeletedPreview: Decodable, Equatable {
    let count: Int
}

struct AdminPurgeDeletedResponse: Codable, Equatable {
    let status: String
    let count: Int
    let attachmentsCount: Int

    enum CodingKeys: String, CodingKey {
        case status
        case count
        case attachmentsCount = "attachments_count"
    }
}

struct AdminRebuildRollupsResponse: Codable, Equatable {
    let status: String
    let rebuiltUsers: Int

    enum CodingKeys: String, CodingKey {
        case status
        case rebuiltUsers = "rebuilt_users"
    }
}

struct AdminRecurringCatchUpResponse: Codable, Equatable {
    let status: String
    let advancedRules: Int
    let overdueRules: Int
    let updated: Bool

    enum CodingKeys: String, CodingKey {
        case status
        case advancedRules = "advanced_rules"
        case overdueRules = "overdue_rules"
        case updated
    }
}

/// The server's AI usage in a period, split by feature and model, with Assistant chats.
/// Costs are US dollars as decimal strings, summed over the runs a backend priced.
struct AIUsage: Decodable, Equatable {
    enum Period: String, CaseIterable, Identifiable {
        case week, month, all

        var id: Self { self }

        var title: String {
            switch self {
            case .week:
                AppLanguage.text("Week")
            case .month:
                AppLanguage.text("Month")
            case .all:
                AppLanguage.text("All Time")
            }
        }
    }

    enum Bucket: String, Decodable {
        case day, week, month
    }

    struct Totals: Decodable, Equatable {
        let runs: Int
        let failedRuns: Int
        let pricedRuns: Int
        let cachedInputTokens: Int
        let totalTokens: Int
        let costUSD: String
        let chats: Int
        let turns: Int
        let p95DurationMS: Int?

        enum CodingKeys: String, CodingKey {
            case runs
            case failedRuns = "failed_runs"
            case pricedRuns = "priced_runs"
            case cachedInputTokens = "cached_input_tokens"
            case totalTokens = "total_tokens"
            case costUSD = "cost_usd"
            case chats
            case turns
            case p95DurationMS = "p95_duration_ms"
        }
    }

    /// One model serving one feature.
    struct Slice: Decodable, Equatable, Hashable {
        let feature: String
        let backend: String?
        let model: String
        let runs: Int
        let pricedRuns: Int
        let totalTokens: Int
        let costUSD: String
        // One value per bucket, in the order of `buckets`.
        let bucketTokens: [Int]
        let bucketCostUSD: [String]

        enum CodingKeys: String, CodingKey {
            case feature
            case backend
            case model
            case runs
            case pricedRuns = "priced_runs"
            case totalTokens = "total_tokens"
            case costUSD = "cost_usd"
            case bucketTokens = "bucket_tokens"
            case bucketCostUSD = "bucket_cost_usd"
        }

        var scope: AIUsageScope {
            AIUsageScope(feature: feature, backend: backend, model: model)
        }
    }

    let bucket: Bucket
    // The first day of each bucket, decoded as UTC midnight.
    let buckets: [Date]
    let totals: Totals
    // Costliest first.
    let slices: [Slice]
    let chatCount: Int
    // Costliest first, then most tokens.
    let chats: [AIUsageChat]

    enum CodingKeys: String, CodingKey {
        case bucket
        case buckets
        case totals
        case slices
        case chatCount = "chat_count"
        case chats
    }

    static func featureName(_ feature: String) -> String {
        switch feature {
        case "spending_chat":
            AppLanguage.text("Assistant")
        case "transaction_triage":
            AppLanguage.text("Categorization suggestions")
        case "rule_mining":
            AppLanguage.text("Rule suggestions")
        case "receipt_items":
            AppLanguage.text("Receipt items")
        default:
            feature
        }
    }
}

/// One model serving one feature, as the usage screen narrows to it.
struct AIUsageScope: Hashable {
    let feature: String
    let backend: String?
    let model: String
}

/// An Assistant chat's usage. Other users' chats show no title, and a deleted chat's
/// usage stays.
struct AIUsageChat: Decodable, Equatable, Identifiable {
    enum Access: String, Decodable {
        case own
        case `private`
        case deleted
    }

    let id: String
    let access: Access
    let title: String?
    let username: String?
    let startedAt: Date
    let lastRunAt: Date
    let turns: Int
    let pricedRuns: Int
    let totalTokens: Int
    let costUSD: String

    enum CodingKeys: String, CodingKey {
        case id
        case access
        case title
        case username
        case startedAt = "started_at"
        case lastRunAt = "last_run_at"
        case turns
        case pricedRuns = "priced_runs"
        case totalTokens = "total_tokens"
        case costUSD = "cost_usd"
    }

    var name: String {
        switch access {
        case .own:
            title ?? AppLanguage.text("Deleted chat")
        case .private:
            username.map { AppLanguage.text("Chat by \($0)") } ?? AppLanguage.text("Chat by a removed user")
        case .deleted:
            AppLanguage.text("Deleted chat")
        }
    }
}

/// An Assistant chat's usage, turn by turn.
struct AIUsageChatDetail: Decodable, Equatable {
    struct Run: Decodable, Equatable {
        enum Status: String, Decodable {
            case running, completed, failed, stopped
        }

        let createdAt: Date
        let status: Status
        let backend: String?
        let model: String
        let totalTokens: Int
        let toolCalls: Int
        let costUSD: String?

        enum CodingKeys: String, CodingKey {
            case createdAt = "created_at"
            case status
            case backend
            case model
            case totalTokens = "total_tokens"
            case toolCalls = "tool_calls"
            case costUSD = "cost_usd"
        }
    }

    struct UsedModel: Decodable, Equatable {
        let backend: String?
        let model: String
    }

    let chat: AIUsageChat
    let toolCalls: Int
    /// In the order the chat first used them.
    let models: [UsedModel]
    /// The latest 100 turns, oldest first; `chat.turns` counts them all.
    let runs: [Run]

    enum CodingKeys: String, CodingKey {
        case toolCalls = "tool_calls"
        case models
        case runs
    }

    init(from decoder: Decoder) throws {
        chat = try AIUsageChat(from: decoder)
        let container = try decoder.container(keyedBy: CodingKeys.self)
        toolCalls = try container.decode(Int.self, forKey: .toolCalls)
        models = try container.decode([UsedModel].self, forKey: .models)
        runs = try container.decode([Run].self, forKey: .runs)
    }
}

struct LegacySQLitePreviewResponse: Codable, Equatable {
    let token: String
    let preview: LegacySQLitePreview
    let categories: [LegacySQLiteCategory]
}

struct LegacySQLitePreview: Codable, Equatable {
    let transactionsCount: Int
    let recurringCount: Int
    let minTransactionDate: Date?
    let maxTransactionDate: Date?
    let nonMidnightTransactionTimes: Int
    let warnings: [String]
    let mappingRows: [LegacySQLiteMappingRow]
    let recurringRows: [LegacySQLiteRecurringRow]

    enum CodingKeys: String, CodingKey {
        case transactionsCount = "transactions_count"
        case recurringCount = "recurring_count"
        case minTransactionDate = "min_transaction_date"
        case maxTransactionDate = "max_transaction_date"
        case nonMidnightTransactionTimes = "non_midnight_transaction_times"
        case warnings
        case mappingRows = "mapping_rows"
        case recurringRows = "recurring_rows"
    }
}

struct LegacySQLiteMappingRow: Codable, Equatable, Identifiable {
    var id: Int { idx }

    let idx: Int
    let legacyType: String
    let legacyCategory: String
    let transactionCount: Int
    let suggestedCategoryID: Int?
    let suggestedCategoryName: String?

    enum CodingKeys: String, CodingKey {
        case idx
        case legacyType = "legacy_type"
        case legacyCategory = "legacy_category"
        case transactionCount = "transaction_count"
        case suggestedCategoryID = "suggested_category_id"
        case suggestedCategoryName = "suggested_category_name"
    }
}

struct LegacySQLiteRecurringRow: Codable, Equatable, Identifiable {
    var id: String { "\(description)-\(legacyType)-\(legacyCategory)-\(startDate)" }

    let description: String
    let legacyType: String
    let legacyCategory: String
    let amountCents: Int
    let startDate: Date
    let recurrenceType: String
    let interval: Int
    let lastProcessedDate: Date?
    let computedNextOccurrence: Date?

    enum CodingKeys: String, CodingKey {
        case description
        case legacyType = "legacy_type"
        case legacyCategory = "legacy_category"
        case amountCents = "amount_cents"
        case startDate = "start_date"
        case recurrenceType = "recurrence_type"
        case interval
        case lastProcessedDate = "last_processed_date"
        case computedNextOccurrence = "computed_next_occurrence"
    }
}

struct LegacySQLiteCategory: Codable, Equatable, Identifiable {
    let id: Int
    let name: String
    let type: String
    let icon: String?
}

struct LegacySQLiteCommitRequest: Codable, Equatable {
    let token: String
    let options: LegacySQLiteImportOptions
    let mappingTargets: [LegacySQLiteMappingTarget]

    enum CodingKeys: String, CodingKey {
        case token
        case options
        case mappingTargets = "mapping_targets"
    }
}

struct LegacySQLiteImportOptions: Codable, Equatable {
    let importRecurringRules: Bool
    let recurringAutoPost: Bool
    let linkRecurringTransactions: Bool
    let preserveTimeInTitle: Bool

    enum CodingKeys: String, CodingKey {
        case importRecurringRules = "import_recurring_rules"
        case recurringAutoPost = "recurring_auto_post"
        case linkRecurringTransactions = "link_recurring_transactions"
        case preserveTimeInTitle = "preserve_time_in_title"
    }
}

struct LegacySQLiteMappingTarget: Codable, Equatable {
    let legacyType: String
    let legacyCategory: String
    let target: String
    let existingCategoryID: Int?

    enum CodingKeys: String, CodingKey {
        case legacyType = "legacy_type"
        case legacyCategory = "legacy_category"
        case target
        case existingCategoryID = "existing_category_id"
    }
}

struct LegacySQLiteCommitResponse: Codable, Equatable {
    let result: [String: Int]
}

struct MobileSessionsResponse: Codable, Equatable {
    let sessions: [MobileSession]
}

struct BalanceAnchor: Codable, Equatable, Identifiable {
    let id: Int
    let asOfAt: Date
    let balanceCents: Int
    let note: String?

    enum CodingKeys: String, CodingKey {
        case id
        case asOfAt = "as_of_at"
        case balanceCents = "balance_cents"
        case note
    }
}

struct IngestTokenMetadata: Codable, Equatable {
    let tokenHint: String
    let createdAt: Date
    let updatedAt: Date
    let lastUsedAt: Date?

    enum CodingKeys: String, CodingKey {
        case tokenHint = "token_hint"
        case createdAt = "created_at"
        case updatedAt = "updated_at"
        case lastUsedAt = "last_used_at"
    }
}

struct AutoCategorizationSettings: Codable, Equatable {
    enum TrainingStatus: String, Codable {
        case untrained
        case training
        case ready
        case insufficientData = "insufficient_data"
        case failed
    }

    let enabled: Bool
    let threshold: Double
    let trainingStatus: TrainingStatus
    let trainedAt: Date?
    let minHistory: Int

    enum CodingKeys: String, CodingKey {
        case enabled, threshold
        case trainingStatus = "training_status"
        case trainedAt = "trained_at"
        case minHistory = "min_history"
    }
}

struct AutoCategorizationUpdate: Encodable {
    let enabled: Bool
    let threshold: Double
}

struct SettingsResponse: Codable, Equatable {
    let currentBalance: Int
    let balanceAnchors: [BalanceAnchor]
    let ingestToken: IngestTokenMetadata?
    let autoCategorization: AutoCategorizationSettings

    enum CodingKeys: String, CodingKey {
        case currentBalance = "current_balance"
        case balanceAnchors = "balance_anchors"
        case ingestToken = "ingest_token"
        case autoCategorization = "auto_categorization"
    }
}

struct IngestTokenCreateResponse: Codable, Equatable {
    let token: String
    let ingestToken: IngestTokenMetadata

    enum CodingKeys: String, CodingKey {
        case token
        case ingestToken = "ingest_token"
    }
}

struct BalanceAnchorRequest: Codable, Equatable {
    let asOfAt: String
    let balanceCents: Int
    let note: String?

    enum CodingKeys: String, CodingKey {
        case asOfAt = "as_of_at"
        case balanceCents = "balance_cents"
        case note
    }
}

struct CSVPreviewRow: Codable, Equatable, Identifiable {
    var id: String { "\(date)-\(type)-\(title)-\(amountCents)" }

    let date: Date
    let type: String
    let isReimbursement: Bool
    let amountCents: Int
    let category: String?
    let title: String
    let description: String?
    let categoryID: Int?

    enum CodingKeys: String, CodingKey {
        case date
        case type
        case isReimbursement = "is_reimbursement"
        case amountCents = "amount_cents"
        case category
        case title
        case description
        case categoryID = "category_id"
    }
}

struct CSVPreviewResponse: Codable, Equatable {
    let rows: [CSVPreviewRow]
    let errors: [String]
}

struct CSVCommitResponse: Codable, Equatable {
    let importedCount: Int

    enum CodingKeys: String, CodingKey {
        case importedCount = "imported_count"
    }
}

enum JSONValue: Codable, Equatable {
    case string(String)
    case number(Double)
    case bool(Bool)
    case object([String: JSONValue])
    case array([JSONValue])
    case null

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if container.decodeNil() {
            self = .null
        } else if let value = try? container.decode(Bool.self) {
            self = .bool(value)
        } else if let value = try? container.decode(Double.self) {
            self = .number(value)
        } else if let value = try? container.decode(String.self) {
            self = .string(value)
        } else if let value = try? container.decode([JSONValue].self) {
            self = .array(value)
        } else {
            self = .object(try container.decode([String: JSONValue].self))
        }
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        switch self {
        case let .string(value):
            try container.encode(value)
        case let .number(value):
            try container.encode(value)
        case let .bool(value):
            try container.encode(value)
        case let .object(value):
            try container.encode(value)
        case let .array(value):
            try container.encode(value)
        case .null:
            try container.encodeNil()
        }
    }

    func prettyDescription() -> String {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        guard let data = try? encoder.encode(self), let string = String(data: data, encoding: .utf8) else {
            return String(describing: self)
        }
        return string
    }
}

struct DynamicCodingKey: CodingKey {
    let stringValue: String
    let intValue: Int?

    init?(stringValue: String) {
        self.stringValue = stringValue
        intValue = nil
    }

    init?(intValue: Int) {
        stringValue = String(intValue)
        self.intValue = intValue
    }
}
