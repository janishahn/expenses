import Foundation
import Observation

enum ExpensesAppStorage {
    static let baseURLKey = "expenses.baseURL"
    static let mobileKeychainService = "expenses.mobile"
    static let tokenKey = "mobileSessionToken"
    static let sessionUsernameKey = "expenses.sessionUsername"
    static let sessionUserKey = "expenses.sessionUser"
    static let pendingModulesKey = "expenses.pendingModules"
    static let defaultLocalBackendURL = "http://localhost:8000"
}

@MainActor
@Observable
final class AppModel {
    var baseURLString: String {
        didSet {
            UserDefaults.standard.set(baseURLString, forKey: ExpensesAppStorage.baseURLKey)
            rebuildClient()
            if baseURLString != oldValue {
                clearStoredSession()
                clearUserScopedState()
                status = nil
            }
        }
    }
    var appearancePreference: String {
        didSet {
            UserDefaults.standard.set(appearancePreference, forKey: Self.appearancePreferenceKey)
        }
    }
    var amountsHidden: Bool {
        didSet {
            UserDefaults.standard.set(amountsHidden, forKey: Self.amountsHiddenKey)
        }
    }
    var status: MobileStatus?
    var aiFeatures: [String] { status?.aiFeatures ?? [] }
    var serverTimeZone: TimeZone? { status.flatMap { TimeZone(identifier: $0.timezone) } }
    private(set) var hasSession = false
    var identity: MobileAuthIdentity? {
        didSet {
            if let user = identity?.user, user != storedUser {
                storedUser = user
                UserDefaults.standard.set(try? JSONEncoder().encode(user), forKey: ExpensesAppStorage.sessionUserKey)
            }
        }
    }
    var portfolio = PortfolioState()
    var dashboard: DashboardResponse?
    var dashboardPeriod = PeriodSelection.thisMonth
    var dashboardExcludedTagIDs: [Int] = []
    var dashboardBalanceHistory: Result<BalanceHistoryResponse, APIErrorInfo>?
    var dashboardForecast: Result<ForecastResponse, APIErrorInfo>?
    var dashboardSpendingBands: Result<CategoryBandsResponse, APIErrorInfo>?
    private(set) var ledgerRevision = 0
    var transactionQuery = TransactionQuery()
    var transactions: TransactionsResponse?
    var uncategorizedQuery = TransactionQuery()
    var uncategorizedTransactions: UncategorizedTransactionsResponse?
    var uncategorizedCount = 0
    var deletedTransactions: DeletedTransactionsResponse?
    var categoriesPeriod = PeriodSelection.all
    var categories: CategoriesResponse? {
        didSet {
            categoryOptions = categories?.categories.map {
                CategorySummary(id: $0.id, name: $0.name, type: $0.type.rawValue, icon: $0.icon, color: $0.color, archivedAt: $0.archivedAt)
            }
        }
    }
    private var categoryOptions: [CategorySummary]? {
        didSet {
            categoryColors = categoryOptions.map { Dictionary(uniqueKeysWithValues: $0.map { ($0.id, $0.color) }) }
        }
    }
    private var categoryColors: [Int: Int]?
    var tagsPeriod = PeriodSelection.all
    var tags: TagsResponse? {
        didSet {
            tagOptions = tags?.tags.map {
                TagOption(id: $0.id, name: $0.name, autoAttachPeriod: $0.autoAttachPeriod, archivedAt: $0.archivedAt)
            }
        }
    }
    private(set) var tagOptions: [TagOption]?
    var templates: TemplatesResponse?
    var rules: RulesResponse?
    var ruleSuggestions: [RuleSuggestion] = []
    var budgets: BudgetsResponse?
    var mobileSessions: MobileSessionsResponse?
    var settings: SettingsResponse?
    var recurring: RecurringResponse?
    var selectedTransaction: TransactionDetail?
    var transactionReimbursements: TransactionReimbursementsResponse?
    var openReimbursements: OpenReimbursementsResponse?
    var reimbursementExpenseSearch: ReimbursementExpenseSearchResponse?
    var lastError: APIErrorInfo?
    var isLoading = false
    var isMiningRuleSuggestions = false
    var assistantChatID: String?
    var assistantTurns: [AssistantTurn] = []
    var assistantChatState: AssistantChatState = .ready
    var assistantChats: [AssistantChatSummary] = []
    var assistantSettings: AssistantSettings?
    var assistantAcceptsImages: Bool?
    var isAssistantStreaming = false
    private var assistantStreamTask: Task<Void, Never>?
    private var assistantStopRequested = false
    private var assistantStreamReceived = false
    private var assistantResumePending = false
    private var assistantStreamSeq = 0
    private var assistantTurnSeq = 0
    private var dashboardLoadState: PrimaryLoadState = .idle
    private var transactionsLoadState: PrimaryLoadState = .idle
    private(set) var loadedTransactionQuery: TransactionQuery?
    private(set) var loadedUncategorizedQuery: TransactionQuery?
    private var budgetsLoadState: PrimaryLoadState = .idle
    private var recurringLoadState: PrimaryLoadState = .idle
    private var dashboardLoadID = 0
    private var transactionsLoadID = 0

    private var apiClient: ExpensesAPIClient
    private var storedUser: AuthUser?
    private let keychain = KeychainStore(service: ExpensesAppStorage.mobileKeychainService)

    private static let appearancePreferenceKey = "expenses.appearancePreference"
    private static let amountsHiddenKey = "expenses.amountsHidden"
    private static let receiptDownloads = FileManager.default.temporaryDirectory
        .appendingPathComponent("receipts", isDirectory: true)

    init() {
        let storedURL = UserDefaults.standard.string(forKey: ExpensesAppStorage.baseURLKey)
        let initialBaseURLString = storedURL ?? ExpensesAppStorage.defaultLocalBackendURL
        baseURLString = initialBaseURLString
        appearancePreference = UserDefaults.standard.string(forKey: Self.appearancePreferenceKey) ?? "system"
        amountsHidden = UserDefaults.standard.bool(forKey: Self.amountsHiddenKey)
        apiClient = ExpensesAPIClient(baseURL: URL(string: initialBaseURLString))
        hasSession = token != nil
        storedUser = UserDefaults.standard.data(forKey: ExpensesAppStorage.sessionUserKey).flatMap {
            try? JSONDecoder().decode(AuthUser.self, from: $0)
        }
        try? FileManager.default.removeItem(at: Self.receiptDownloads)
    }

    var token: String? {
        try? keychain.readString(account: ExpensesAppStorage.tokenKey)
    }

    var sessionUsername: String? {
        UserDefaults.standard.string(forKey: ExpensesAppStorage.sessionUsernameKey)
    }

    var currentUser: AuthUser? {
        identity?.user ?? storedUser
    }

    var modules: AppModules {
        AppModules(expenses: currentUser?.expensesEnabled ?? true, portfolio: currentUser?.portfolioEnabled ?? false)
    }

    var knownCategories: [CategorySummary] {
        categoryOptions ?? transactions?.categories ?? dashboard?.categories ?? []
    }

    var activeKnownCategories: [CategorySummary] {
        knownCategories.filter { $0.archivedAt == nil }
    }

    func categoryColor(_ id: Int?) -> Int? {
        guard let id else {
            return nil
        }
        return categoryColors?[id] ?? knownCategories.first { $0.id == id }?.color
    }

    func loadCategoryOptions() async {
        guard let token else {
            return
        }
        if let options = try? await apiClient.categoryOptions(token: token), categoryColors == nil, self.token == token {
            categoryColors = Dictionary(uniqueKeysWithValues: options.categories.map { ($0.id, $0.color) })
        }
    }

    var activeTags: [TagOption] {
        tagOptions?.filter { $0.archivedAt == nil } ?? []
    }

    var showsDashboardInitialLoading: Bool {
        dashboard == nil && dashboardLoadState.showsInitialPlaceholder
    }

    var showsDashboardLoadFailed: Bool { dashboard == nil && dashboardLoadState == .failed }
    var showsTransactionsLoadFailed: Bool { transactions == nil && transactionsLoadState == .failed }
    var showsBudgetsLoadFailed: Bool { budgetsLoadState == .failed }
    var showsRecurringLoadFailed: Bool { recurring == nil && recurringLoadState == .failed }

    func testConnection() async {
        await runRequest {
            status = try await apiClient.mobileStatus()
        }
    }

    func refreshStatus() async {
        if let status = try? await apiClient.mobileStatus() {
            self.status = status
        }
    }

    func loadServerTimeZone() async -> TimeZone? {
        if serverTimeZone == nil {
            await refreshStatus()
        }
        return serverTimeZone
    }

    func loadCurrentSession() async {
        guard let token else {
            identity = nil
            clearUserScopedState()
            return
        }
        await runRequest {
            do {
                identity = try await apiClient.mobileMe(token: token)
            } catch let error as APIErrorInfo where error.statusCode == 401 {
                // The sign-in screen checks a missing status itself, which would clear this error.
                if status == nil { await refreshStatus() }
                clearStoredSession()
                clearUserScopedState()
                throw error
            }
        }
        if identity?.authenticated == true {
            await savePendingModules()
            Task { await prewarmPrimaryTabs() }
        }
    }

    private func savePendingModules() async {
        guard let token,
              let data = UserDefaults.standard.data(forKey: ExpensesAppStorage.pendingModulesKey),
              let pending = try? JSONDecoder().decode(PendingModules.self, from: data),
              pending.server == baseURLString, pending.userID == identity?.user?.id,
              let saved = try? await apiClient.savePortfolioPreferences(PortfolioPreferencesUpdate(expensesEnabled: pending.modules.expenses, portfolioEnabled: pending.modules.portfolio), token: token) else {
            return
        }
        UserDefaults.standard.removeObject(forKey: ExpensesAppStorage.pendingModulesKey)
        identity?.user?.expensesEnabled = saved.expensesEnabled
        identity?.user?.portfolioEnabled = saved.portfolioEnabled
        identity?.user?.phoneTabs = saved.phoneTabs
    }

    func setup(
        username: String,
        password: String,
        deviceName: String,
        setupToken: String? = nil,
        modules: AppModules? = nil
    ) async {
        await authenticate(
            request: .init(
                username: username,
                password: password,
                deviceID: DeviceIdentity.currentID,
                deviceName: deviceName
            ),
            mode: .setup,
            setupToken: setupToken,
            modules: modules
        )
    }

    func login(username: String, password: String, deviceName: String) async {
        await authenticate(
            request: .init(
                username: username,
                password: password,
                deviceID: DeviceIdentity.currentID,
                deviceName: deviceName
            ),
            mode: .login
        )
    }

    func signup(username: String, password: String, deviceName: String, modules: AppModules? = nil) async {
        await authenticate(
            request: .init(
                username: username,
                password: password,
                deviceID: DeviceIdentity.currentID,
                deviceName: deviceName
            ),
            mode: .signup,
            modules: modules
        )
    }

    func logout() async {
        guard let token else {
            identity = nil
            clearUserScopedState()
            return
        }
        await runRequest {
            do {
                try await apiClient.mobileLogout(token: token)
            } catch let error as APIErrorInfo {
                if error.statusCode != 401 {
                    throw error
                }
            } catch {
                throw error
            }
            clearStoredSession()
            clearUserScopedState()
        }
    }

    func loadAccountSettings() async {
        guard let token else {
            return
        }
        await runRequest {
            settings = try await apiClient.settings(token: token)
            mobileSessions = try await apiClient.mobileSessions(token: token)
        }
    }

    func saveAutoCategorization(enabled: Bool, threshold: Double) async -> Bool {
        guard let token else { return false }
        isLoading = true
        lastError = nil
        defer {
            if self.token == token { isLoading = false }
        }
        do {
            _ = try await apiClient.saveAutoCategorization(
                AutoCategorizationUpdate(enabled: enabled, threshold: threshold), token: token
            )
            guard self.token == token else { return false }
            let response = try await apiClient.settings(token: token)
            guard self.token == token else { return false }
            settings = response
            return true
        } catch let error as APIErrorInfo {
            guard self.token == token else { return false }
            isLoading = false
            handleAPIError(error)
        } catch {
            guard self.token == token else { return false }
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
        return false
    }

    func revokeMobileSession(_ session: MobileSession) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            try await apiClient.revokeMobileSession(id: session.id, token: token)
            if identity?.session?.id == session.id {
                clearStoredSession()
                clearUserScopedState()
            } else {
                mobileSessions = try await apiClient.mobileSessions(token: token)
            }
        }
    }

    func createOrRotateIngestToken() async -> IngestTokenCreateResponse? {
        guard let token else {
            return nil
        }
        isLoading = true
        lastError = nil
        defer { isLoading = false }
        do {
            let response = try await apiClient.createOrRotateIngestToken(token: token)
            settings = (try? await apiClient.settings(token: token)) ?? settings
            return response
        } catch let error as APIErrorInfo {
            handleAPIError(error)
        } catch {
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
        return nil
    }

    func revokeIngestToken() async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            try await apiClient.revokeIngestToken(token: token)
            settings = try await apiClient.settings(token: token)
        }
    }

    func saveBalanceAnchor(id: Int?, body: BalanceAnchorRequest) async -> Bool {
        guard let token else {
            return false
        }
        var created = false
        let saved = await runRequestReturningSuccess {
            _ = try await apiClient.saveBalanceAnchor(id: id, body: body, token: token)
            created = id == nil
            settings = try await apiClient.settings(token: token)
        }
        return saved || created
    }

    func deleteBalanceAnchor(_ anchor: BalanceAnchor) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            try await apiClient.deleteBalanceAnchor(id: anchor.id, token: token)
            settings = try await apiClient.settings(token: token)
        }
    }

    func previewCSV(fileURL: URL) async -> CSVPreviewResponse? {
        guard let token else {
            return nil
        }
        isLoading = true
        lastError = nil
        defer { isLoading = false }
        do {
            let data = try readSecurityScopedData(from: fileURL)
            return try await apiClient.previewCSV(
                filename: fileURL.lastPathComponent,
                data: data,
                token: token
            )
        } catch let error as APIErrorInfo {
            handleAPIError(error)
        } catch {
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
        return nil
    }

    func commitCSV(fileURL: URL) async -> CSVCommitResponse? {
        guard let token else {
            return nil
        }
        var committed: CSVCommitResponse?
        _ = await runRequestReturningSuccess {
            let data = try readSecurityScopedData(from: fileURL)
            committed = try await apiClient.commitCSV(
                filename: fileURL.lastPathComponent,
                data: data,
                token: token
            )
            try await reloadPrimaryData()
            settings = try await apiClient.settings(token: token)
        }
        return committed
    }

    func elevateAdmin(password: String) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess(clearsSessionOnUnauthorized: false) {
            _ = try await apiClient.mobileAdminElevation(password: password, token: token)
            identity = try await apiClient.mobileMe(token: token)
        }
    }

    func loadDashboard(period: PeriodSelection? = nil, excludedTagIDs: [Int]? = nil) async {
        guard let token else {
            return
        }
        if let period {
            dashboardPeriod = period
        }
        if let excludedTagIDs {
            dashboardExcludedTagIDs = Array(Set(excludedTagIDs)).sorted()
        }
        dashboardLoadID += 1
        let loadID = dashboardLoadID
        let requestPeriod = dashboardPeriod
        let requestExcludedTagIDs = dashboardExcludedTagIDs
        let hadContent = dashboard != nil
        let started = ContinuousClock.now
        if !hadContent {
            dashboardLoadState = .loading
        }
        isLoading = true
        lastError = nil
        defer {
            if loadID == dashboardLoadID {
                isLoading = false
            }
        }
        do {
            let response = try await apiClient.dashboard(
                period: requestPeriod,
                excludedTagIDs: requestExcludedTagIDs,
                token: token
            )
            guard loadID == dashboardLoadID else {
                return
            }
            await waitForInitialLoadTransitionIfNeeded(hadContent: hadContent, since: started)
            guard loadID == dashboardLoadID else {
                return
            }
            dashboard = response
            dashboardLoadState = .loaded
        } catch let error as APIErrorInfo {
            guard loadID == dashboardLoadID else {
                return
            }
            if !hadContent {
                dashboardLoadState = .failed
            }
            handleAPIError(error)
        } catch {
            guard loadID == dashboardLoadID else {
                return
            }
            if !hadContent {
                dashboardLoadState = .failed
            }
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
    }

    func loadDashboardBalance() async {
        guard let token else {
            return
        }
        let client = apiClient
        async let history = Self.chartResult { try await client.balanceHistory(months: 6, token: token) }
        async let forecast = Self.chartResult { try await client.forecast(horizon: 6, mode: "full", token: token) }
        let (historyResult, forecastResult) = await (history, forecast)
        guard !Task.isCancelled else {
            return
        }
        dashboardBalanceHistory = historyResult
        dashboardForecast = forecastResult
    }

    func loadDashboardSpendingBands(period: PeriodSelection, excludedTagIDs: [Int]) async {
        guard let token else {
            return
        }
        let client = apiClient
        let result = await Self.chartResult {
            try await client.categorySpendingBands(period: period, excludedTagIDs: excludedTagIDs, months: 6, token: token)
        }
        guard !Task.isCancelled else {
            return
        }
        dashboardSpendingBands = result
    }

    private nonisolated static func chartResult<Response>(
        _ load: () async throws -> Response
    ) async -> Result<Response, APIErrorInfo> {
        do {
            return .success(try await load())
        } catch let error as APIErrorInfo {
            return .failure(error)
        } catch {
            return .failure(APIErrorInfo(message: error.localizedDescription))
        }
    }

    func loadTransactions(nextPage: Bool = false) async {
        guard let token else {
            return
        }
        let query = transactionQuery
        if nextPage && (loadedTransactionQuery != query || transactions?.hasMore != true) {
            return
        }
        transactionsLoadID += 1
        let loadID = transactionsLoadID
        let page = nextPage ? (transactions?.page ?? 0) + 1 : 1
        let hadContent = transactions != nil
        let started = ContinuousClock.now
        let replacesRows = !nextPage && loadedTransactionQuery != query
        if !hadContent {
            transactionsLoadState = .loading
        }
        isLoading = true
        lastError = nil
        defer {
            if loadID == transactionsLoadID {
                isLoading = false
            }
        }
        do {
            var response = try await apiClient.transactions(query, page: page, token: token)
            guard loadID == transactionsLoadID else {
                return
            }
            await waitForInitialLoadTransitionIfNeeded(hadContent: hadContent, since: started)
            guard loadID == transactionsLoadID else {
                return
            }
            if nextPage, let transactions {
                response.items = transactions.items + response.items
            }
            transactions = response
            loadedTransactionQuery = query
            transactionsLoadState = .loaded
        } catch let error as APIErrorInfo {
            guard loadID == transactionsLoadID else {
                return
            }
            if !hadContent || (replacesRows && !Task.isCancelled) {
                transactions = nil
                transactionsLoadState = .failed
            }
            handleAPIError(error)
        } catch {
            guard loadID == transactionsLoadID else {
                return
            }
            if !hadContent || (replacesRows && !Task.isCancelled) {
                transactions = nil
                transactionsLoadState = .failed
            }
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
    }

    @discardableResult
    func loadUncategorizedTransactions(nextPage: Bool = false) async -> Bool {
        guard let token else {
            return false
        }
        let query = uncategorizedQuery
        if nextPage && (loadedUncategorizedQuery != query || uncategorizedTransactions?.hasMore != true) {
            return true
        }
        let page = nextPage ? (uncategorizedTransactions?.page ?? 0) + 1 : 1
        let loaded = await runRequestReturningSuccess {
            var response = try await apiClient.uncategorizedTransactions(query, page: page, token: token)
            guard query == uncategorizedQuery else {
                return
            }
            if nextPage, let uncategorizedTransactions {
                response.items = uncategorizedTransactions.items + response.items
            }
            uncategorizedTransactions = response
            loadedUncategorizedQuery = query
        }
        if !loaded && !nextPage && loadedUncategorizedQuery != query && query == uncategorizedQuery && !Task.isCancelled {
            uncategorizedTransactions = nil
        }
        return loaded
    }

    func loadUncategorizedCount() async {
        guard let token else {
            return
        }
        await runRequest {
            uncategorizedCount = try await apiClient.uncategorizedTransactions(TransactionQuery(), page: 1, limit: 1, token: token).total
        }
    }

    func categorize(_ transactionIDs: [Int], categoryID: Int) async -> Bool {
        guard let token else {
            return false
        }
        let request = BulkEditRequest(
            selection: BulkSelectionRequest(mode: "ids", transactionIDs: transactionIDs, query: nil),
            operation: BulkOperationRequest(setCategoryID: categoryID, tagPatch: nil, lifecycle: "none")
        )
        return await runRequestReturningSuccess {
            _ = try await apiClient.applyBulkEdit(request, token: token)
            if var uncategorizedTransactions {
                uncategorizedTransactions.items.removeAll { transactionIDs.contains($0.id) }
                uncategorizedTransactions.total -= transactionIDs.count
                self.uncategorizedTransactions = uncategorizedTransactions
            }
            await loadUncategorizedTransactions()
            try await reloadPrimaryData()
        }
    }

    func dismissCategorySuggestion(_ row: UncategorizedTransaction) async -> Bool {
        guard let token, let suggestion = row.suggestion else {
            return false
        }
        return await runRequestReturningSuccess {
            try await apiClient.dismissCategorySuggestion(
                transactionID: row.id,
                categoryID: suggestion.categoryID,
                token: token
            )
            await loadUncategorizedTransactions()
        }
    }

    func exportTransactionsCSV() async -> AttachmentDownload? {
        guard let token else {
            return nil
        }
        isLoading = true
        lastError = nil
        defer { isLoading = false }
        do {
            return try await apiClient.exportTransactionsCSV(transactionQuery, token: token)
        } catch let error as APIErrorInfo {
            handleAPIError(error)
        } catch {
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
        return nil
    }

    func loadAssistantChats() async {
        guard let token else {
            return
        }
        do {
            assistantChats = try await apiClient.assistantChats(token: token)
        } catch let error as APIErrorInfo {
            handleAPIError(error)
        } catch {
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
    }

    func loadAssistantCapabilities() async {
        guard let token else {
            return
        }
        if let capabilities = try? await apiClient.assistantCapabilities(token: token) {
            assistantAcceptsImages = capabilities.images
        }
    }

    func assistantImage(_ id: Int) async -> Data? {
        guard let token else {
            return nil
        }
        return try? await apiClient.assistantImage(id: id, token: token)
    }

    func loadAssistantSettings() async {
        guard let token else {
            return
        }
        do {
            assistantSettings = try await apiClient.assistantSettings(token: token)
        } catch let error as APIErrorInfo {
            handleAPIError(error)
        } catch {
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
    }

    func saveAssistantChatDays(_ days: Int) async -> Bool {
        guard let token else {
            return false
        }
        lastError = nil
        do {
            assistantSettings = try await apiClient.saveAssistantSettings(AssistantSettings(chatDays: days), token: token)
            return true
        } catch let error as APIErrorInfo {
            handleAPIError(error)
        } catch {
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
        return false
    }

    func openAssistantChat(_ id: String) async {
        guard let token else {
            return
        }
        stopAssistantStream()
        assistantChatID = id
        assistantTurns = []
        assistantChatState = .loading
        do {
            let chat = try await apiClient.assistantChat(id: id, token: token)
            guard assistantChatID == id else {
                return
            }
            assistantTurns = Self.savedAssistantTurns(chat)
            assistantChatState = .ready
            if chat.running != nil {
                followAssistantTurn(chatID: id)
            }
        } catch let error as APIErrorInfo {
            if error.statusCode == 401 {
                handleAPIError(error)
            }
            assistantChatState = .failed(error.message)
        } catch {
            assistantChatState = .failed(error.localizedDescription)
        }
    }

    func newAssistantChat() {
        stopAssistantStream()
        assistantChatID = nil
        assistantTurns = []
        assistantChatState = .ready
    }

    func sendAssistantMessage(_ text: String, images: [Data] = []) {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, !isAssistantStreaming, let token else {
            return
        }
        assistantTurnSeq += 1
        let turnID = "live-\(assistantTurnSeq)"
        for turnIndex in assistantTurns.indices {
            for itemIndex in assistantTurns[turnIndex].items.indices
            where assistantTurns[turnIndex].items[itemIndex].state == .pending {
                assistantTurns[turnIndex].items[itemIndex].state = .dismissed
            }
        }
        assistantTurns.append(
            AssistantTurn(
                id: turnID,
                userText: trimmed,
                images: images.map(AssistantImage.attached),
                items: [],
                status: .streaming,
                live: true,
                received: false
            )
        )
        let body = AssistantMessageRequest(chatID: assistantChatID, message: trimmed, images: images)
        streamAssistantTurn(turnID) { $0.assistantMessageStream(body, token: token) }
    }

    func retryLastAssistantTurn() {
        guard !isAssistantStreaming, let token, let last = assistantTurns.last else {
            return
        }
        guard let chatID = assistantChatID, last.received else {
            assistantTurns.removeLast()
            let images = last.images.compactMap { image -> Data? in
                if case let .attached(data) = image { data } else { nil }
            }
            sendAssistantMessage(last.userText, images: images)
            return
        }
        if case let .failed(message) = last.status, message == Self.assistantLostConnection {
            Task { await reloadAssistantChat(chatID) }
            return
        }
        assistantTurns[assistantTurns.count - 1].items = []
        assistantTurns[assistantTurns.count - 1].status = .streaming
        assistantTurns[assistantTurns.count - 1].live = true
        streamAssistantTurn(last.id) { $0.assistantRetryStream(chatID: chatID, token: token) }
    }

    func decideAssistantApproval(itemID: String, approve: Bool) {
        guard !isAssistantStreaming, let token, let chatID = assistantChatID, let last = assistantTurns.last else {
            return
        }
        assistantTurns[assistantTurns.count - 1].status = .streaming
        assistantTurns[assistantTurns.count - 1].live = true
        let body = AssistantDecisionRequest(itemID: itemID, approve: approve)
        streamAssistantTurn(last.id, decision: body) { $0.assistantDecisionStream(chatID: chatID, body, token: token) }
    }

    func cancelAssistantMessage() {
        assistantStopRequested = true
        if let chatID = assistantChatID {
            sendAssistantStop(chatID: chatID)
        }
    }

    private func sendAssistantStop(chatID: String) {
        guard let token else {
            return
        }
        let client = apiClient
        Task {
            try? await client.stopAssistantTurn(chatID: chatID, token: token)
        }
    }

    private func stopAssistantStream() {
        assistantStreamTask?.cancel()
        assistantStreamTask = nil
        assistantStreamSeq += 1
        isAssistantStreaming = false
        assistantResumePending = false
    }

    func assistantSceneChanged(active: Bool, background: Bool) {
        if background, isAssistantStreaming, assistantStreamReceived {
            stopAssistantStream()
            assistantResumePending = true
        } else if active, assistantResumePending, let chatID = assistantChatID, !isAssistantStreaming {
            assistantResumePending = false
            Task { await reloadAssistantChat(chatID) }
        }
    }

    private func reloadAssistantChat(_ chatID: String) async {
        guard let token else {
            return
        }
        isAssistantStreaming = true
        let streamID = assistantStreamSeq
        let chat = try? await apiClient.assistantChat(id: chatID, token: token)
        guard streamID == assistantStreamSeq, assistantChatID == chatID else {
            return
        }
        isAssistantStreaming = false
        guard let chat else {
            assistantResumePending = true
            if let last = assistantTurns.last, last.status == .streaming {
                finishAssistantTurn(last.id, status: .failed(Self.assistantLostConnection))
            }
            return
        }
        assistantTurns = Self.savedAssistantTurns(chat)
        let applied = assistantTurns.last?.items.contains(where: { $0.state == .applied }) == true
        if chat.running != nil {
            followAssistantTurn(chatID: chatID)
        }
        await loadAssistantChats()
        if applied {
            await runRequest {
                try await reloadPrimaryData()
                try await reloadBudgetViews(token: token)
            }
        }
    }

    private func followAssistantTurn(chatID: String) {
        guard let token, let last = assistantTurns.last else {
            return
        }
        streamAssistantTurn(last.id, following: true) { $0.assistantFollowStream(chatID: chatID, token: token) }
    }

    private static var assistantSavedFailure: String { AppLanguage.text("This answer didn't finish.") }
    private static var assistantLostConnection: String { AppLanguage.text("The connection to the server was lost. Try again.") }

    private static func savedAssistantTurns(_ chat: AssistantChat) -> [AssistantTurn] {
        var turns = chat.turns.map { turn in
            AssistantTurn(
                id: "turn-\(turn.id)",
                userText: turn.userText,
                images: turn.images.map(AssistantImage.saved),
                items: turn.items,
                status: assistantStatus(turn.status, message: turn.error),
                live: false,
                received: true
            )
        }
        if let running = chat.running {
            turns.append(
                AssistantTurn(
                    id: "running-\(chat.id)",
                    userText: running.userText,
                    images: running.images.map(AssistantImage.saved),
                    items: running.items,
                    status: .streaming,
                    live: true,
                    received: true
                )
            )
        }
        return turns
    }

    private static func assistantStatus(_ status: AssistantTurnStatus, message: String?) -> AssistantTurn.Status {
        switch status {
        case .completed:
            .completed
        case .stopped:
            .stopped
        case .failed:
            .failed(message ?? assistantSavedFailure)
        }
    }

    private func streamAssistantTurn(
        _ turnID: String,
        decision: AssistantDecisionRequest? = nil,
        following: Bool = false,
        open: @escaping (ExpensesAPIClient) -> AsyncThrowingStream<AssistantStreamEvent, Error>
    ) {
        isAssistantStreaming = true
        assistantStreamSeq += 1
        assistantStopRequested = false
        assistantStreamReceived = following
        assistantResumePending = false
        let streamID = assistantStreamSeq
        let client = apiClient
        assistantStreamTask = Task {
            var ended: AssistantTurn.Status?
            var failure: String?
            var received = following
            var eventCount = 0
            var connectionLost = false
            var decidedCardArrived = false
            var pending: (id: String, text: String)?
            var lastFlush = ContinuousClock.now
            @MainActor func flushText() {
                guard let held = pending else { return }
                applyAssistantEvent(.delta(id: held.id, text: held.text), turnID: turnID)
                pending = nil
                lastFlush = .now
            }
            do {
                for try await event in open(client) {
                    guard streamID == assistantStreamSeq else {
                        return
                    }
                    eventCount += 1
                    if case let .start(chatID) = event {
                        received = true
                        assistantStreamReceived = true
                        if !following {
                            Task { await loadAssistantChats() }
                        }
                        if assistantStopRequested {
                            sendAssistantStop(chatID: chatID)
                        }
                    }
                    if case let .delta(id, text) = event {
                        if let held = pending, held.id != id {
                            flushText()
                        }
                        pending = (id, (pending?.text ?? "") + text)
                        if ContinuousClock.now - lastFlush >= .milliseconds(50) {
                            flushText()
                        }
                        continue
                    }
                    flushText()
                    if case let .end(status, message) = event {
                        ended = Self.assistantStatus(status, message: message)
                    }
                    if case let .item(item) = event, item.id == decision?.itemID {
                        decidedCardArrived = true
                    }
                    applyAssistantEvent(event, turnID: turnID)
                }
            } catch let error as APIErrorInfo {
                if error.statusCode == 401 {
                    handleAPIError(error)
                }
                failure = error.message
            } catch {
                if !Task.isCancelled, (error as? URLError)?.code != .cancelled {
                    failure = error.localizedDescription
                    connectionLost = true
                }
            }
            guard streamID == assistantStreamSeq else {
                return
            }
            flushText()
            if ended == nil, received, failure == nil || connectionLost, eventCount > 0 || following, let chatID = assistantChatID {
                isAssistantStreaming = false
                assistantStreamTask = nil
                await reloadAssistantChat(chatID)
                return
            }
            let status: AssistantTurn.Status = if let ended {
                ended
            } else if let failure {
                .failed(failure)
            } else {
                .failed(Self.assistantLostConnection)
            }
            finishAssistantTurn(turnID, status: status)
            isAssistantStreaming = false
            assistantStreamTask = nil
            let reloadChat = decision != nil && !decidedCardArrived
            let applied = assistantTurns.first { $0.id == turnID }?.items.contains { $0.state == .applied } == true
                || (reloadChat && decision?.approve == true)
            let chatID = assistantChatID
            Task {
                await loadAssistantChats()
                if reloadChat, let chatID, assistantChatID == chatID, !isAssistantStreaming {
                    await reloadAssistantChat(chatID)
                }
                if applied, let token {
                    await runRequest {
                        try await reloadPrimaryData()
                        try await reloadBudgetViews(token: token)
                    }
                }
            }
        }
    }

    private func applyAssistantEvent(_ event: AssistantStreamEvent, turnID: String) {
        guard let index = assistantTurns.firstIndex(where: { $0.id == turnID }) else {
            return
        }
        switch event {
        case let .start(chatID):
            assistantChatID = chatID
            assistantTurns[index].received = true
        case let .item(item):
            if let itemIndex = assistantTurns[index].items.firstIndex(where: { $0.id == item.id }) {
                assistantTurns[index].items[itemIndex] = item
            } else {
                assistantTurns[index].items.append(item)
            }
        case let .delta(id, text):
            if let itemIndex = assistantTurns[index].items.firstIndex(where: { $0.id == id }) {
                assistantTurns[index].items[itemIndex].text += text
            }
        case .end, .unknown:
            break
        }
    }

    private func finishAssistantTurn(_ turnID: String, status: AssistantTurn.Status) {
        guard let index = assistantTurns.firstIndex(where: { $0.id == turnID }) else {
            return
        }
        assistantTurns[index].status = status
        for itemIndex in assistantTurns[index].items.indices where assistantTurns[index].items[itemIndex].isOpen {
            let item = assistantTurns[index].items[itemIndex]
            assistantTurns[index].items[itemIndex].state = item.kind == .tool ? (status == .stopped ? .stopped : .failed) : .done
        }
        if status != .completed {
            for itemIndex in assistantTurns[index].items.indices where assistantTurns[index].items[itemIndex].state == .pending {
                assistantTurns[index].items[itemIndex].state = .dismissed
            }
        }
    }

    @discardableResult
    func loadDeletedTransactions(nextPage: Bool = false) async -> Bool {
        guard let token else {
            return false
        }
        let loaded = nextPage ? deletedTransactions?.transactions ?? [] : []
        if nextPage && loaded.count >= deletedTransactions?.total ?? 0 {
            return true
        }
        return await runRequestReturningSuccess {
            var response = try await apiClient.deletedTransactions(page: loaded.count / 50 + 1, token: token)
            response.transactions = loaded + response.transactions
            deletedTransactions = response
        }
    }

    func restoreDeletedTransactions(_ ids: [Int]) async -> Int? {
        guard let token else {
            return nil
        }
        var restored: Int?
        _ = await runRequestReturningSuccess {
            restored = try await apiClient.restoreDeletedTransactions(ids: ids, token: token).restored
            try await reloadPrimaryData()
            await loadDeletedTransactions()
        }
        return restored
    }

    func purgeDeletedTransactions(_ ids: [Int]) async -> Int? {
        guard let token else {
            return nil
        }
        var deleted: Int?
        _ = await runRequestReturningSuccess {
            deleted = try await apiClient.purgeDeletedTransactions(ids: ids, token: token).deleted
            await loadDeletedTransactions()
        }
        return deleted
    }

    func loadTransactionDetail(id: Int) async {
        guard let token else {
            return
        }
        await runRequest {
            try await refreshTransactionDetail(id: id, token: token, replacingShown: true)
            reimbursementExpenseSearch = nil
        }
    }

    private func refreshTransactionDetail(id: Int, token: String, replacingShown: Bool = false) async throws {
        let client = apiClient
        async let reimbursementsRequest = client.transactionReimbursements(id: id, token: token)
        let detail = try await client.transactionDetail(id: id, token: token)
        let open = detail.type == "expense" ? try await client.openReimbursements(expenseID: id, token: token) : nil
        let reimbursements = try await reimbursementsRequest
        guard replacingShown || selectedTransaction?.id == id else {
            return
        }
        selectedTransaction = detail
        transactionReimbursements = reimbursements
        openReimbursements = open
    }

    func searchReimbursementExpenses(reimbursementID: Int, query: String) async {
        guard let token else {
            return
        }
        await runRequest {
            reimbursementExpenseSearch = try await apiClient.searchReimbursementExpenses(
                reimbursementID: reimbursementID,
                query: query,
                token: token
            )
        }
    }

    @discardableResult
    func loadTransactionOptions(includingTemplates: Bool = false) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            let client = apiClient
            async let loadedTags = client.tagOptions(token: token)
            async let loadedTemplates = includingTemplates ? client.templates(token: token) : nil
            let options = try await client.categoryOptions(token: token)
            guard self.token == token else { throw CancellationError() }
            categoryOptions = options.categories
            let tags = try await loadedTags
            guard self.token == token else { throw CancellationError() }
            tagOptions = tags.tags
            if let presets = try await loadedTemplates {
                guard self.token == token else { throw CancellationError() }
                templates = presets
            }
        }
    }

    func loadCategories() async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            categories = try await apiClient.categories(period: categoriesPeriod, token: token)
        }
    }

    func loadTags() async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            tags = try await apiClient.tags(period: tagsPeriod, token: token)
        }
    }

    func loadTemplates() async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            let client = apiClient
            async let loadedCategories = categoryOptions == nil ? client.categoryOptions(token: token) : nil
            async let loadedTags = tagOptions == nil ? client.tagOptions(token: token) : nil
            let presets = try await client.templates(token: token)
            guard self.token == token else { throw CancellationError() }
            templates = presets
            let options = try await loadedCategories
            guard self.token == token else { throw CancellationError() }
            if let options, categoryOptions == nil { categoryOptions = options.categories }
            let tags = try await loadedTags
            guard self.token == token else { throw CancellationError() }
            if let tags, tagOptions == nil { tagOptions = tags.tags }
        }
    }

    func loadRules() async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            rules = try await apiClient.rules(token: token)
            if aiFeatures.contains("rule_mining") {
                ruleSuggestions = try await apiClient.ruleSuggestions(token: token)
            }
        }
    }

    func saveRule(id: Int?, body: RuleMutationRequest) async -> Bool {
        guard let token else {
            return false
        }
        var created = false
        let saved = await runRequestReturningSuccess {
            if let id {
                _ = try await apiClient.updateRule(id: id, body: body, token: token)
            } else {
                _ = try await apiClient.createRule(body, token: token)
                created = true
            }
            rules = try await apiClient.rules(token: token)
            try await reloadTransactions(token: token)
        }
        return saved || created
    }

    func mineRuleSuggestions() async -> Bool {
        guard let token else {
            return false
        }
        guard !isMiningRuleSuggestions else {
            return false
        }
        isMiningRuleSuggestions = true
        defer { isMiningRuleSuggestions = false }
        return await runRequestReturningSuccess {
            ruleSuggestions = try await apiClient.mineRuleSuggestions(token: token)
        }
    }

    func acceptRuleSuggestion(_ suggestion: RuleSuggestion) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            _ = try await apiClient.acceptRuleSuggestion(id: suggestion.id, token: token)
            rules = try await apiClient.rules(token: token)
            ruleSuggestions = try await apiClient.ruleSuggestions(token: token)
        }
    }

    func rejectRuleSuggestion(_ suggestion: RuleSuggestion) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            _ = try await apiClient.rejectRuleSuggestion(id: suggestion.id, token: token)
            ruleSuggestions = try await apiClient.ruleSuggestions(token: token)
        }
    }

    func deleteRule(id: Int) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            try await apiClient.deleteRule(id: id, token: token)
            rules = try await apiClient.rules(token: token)
        }
    }

    func loadBudgets(month: String) async {
        guard let token else {
            return
        }
        let loaded = await runRequestReturningSuccess {
            budgets = try await apiClient.budgets(month: month, token: token)
        }
        if !Task.isCancelled {
            budgetsLoadState = loaded ? .loaded : .failed
        }
    }

    func chart<Response>(_ load: (ExpensesAPIClient, String) async throws -> Response) async -> Result<Response, APIErrorInfo> {
        guard let token else {
            return .failure(APIErrorInfo(message: AppLanguage.text("Sign in to Expenses first.")))
        }
        let client = apiClient
        return await Self.chartResult { try await load(client, token) }
    }

    func perform<Response>(_ operation: (ExpensesAPIClient, String) async throws -> Response) async -> Result<Response, APIErrorInfo> {
        guard let token else {
            return .failure(APIErrorInfo(message: AppLanguage.text("Sign in to Expenses first.")))
        }
        let client = apiClient
        var response: Response?
        let succeeded = await runRequestReturningSuccess {
            response = try await operation(client, token)
        }
        if succeeded, let response {
            return .success(response)
        }
        return .failure(lastError ?? APIErrorInfo(message: AppLanguage.text("The request was cancelled.")))
    }

    func generateReportPDF(_ body: ReportOptionsRequest) async -> AttachmentDownload? {
        guard let token else {
            return nil
        }
        isLoading = true
        lastError = nil
        defer { isLoading = false }
        do {
            return try await apiClient.generateReportPDF(body, token: token)
        } catch let error as APIErrorInfo {
            handleAPIError(error)
        } catch {
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
        return nil
    }

    func exportUserCSV() async -> AttachmentDownload? {
        guard let token else {
            return nil
        }
        isLoading = true
        lastError = nil
        defer { isLoading = false }
        do {
            return try await apiClient.exportUserCSV(token: token)
        } catch let error as APIErrorInfo {
            handleAPIError(error)
        } catch {
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
        return nil
    }

    func downloadPortableArchive() async -> URL? {
        guard let token else {
            return nil
        }
        isLoading = true
        lastError = nil
        defer { isLoading = false }
        do {
            return try await apiClient.downloadPortableArchive(token: token)
        } catch let error as APIErrorInfo {
            handleAPIError(error)
        } catch {
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
        return nil
    }

    func previewCommerzbankCSV(fileURL: URL, accountLabel: String) async -> BankStatementPreviewResponse? {
        guard let token else {
            return nil
        }
        isLoading = true
        lastError = nil
        defer { isLoading = false }
        do {
            let data = try readSecurityScopedData(from: fileURL)
            return try await apiClient.previewCommerzbankCSV(
                accountLabel: accountLabel,
                filename: fileURL.lastPathComponent,
                data: data,
                token: token
            )
        } catch let error as APIErrorInfo {
            handleAPIError(error)
        } catch {
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
        return nil
    }

    func commitCommerzbankCSV(fileURL: URL, accountLabel: String) async -> BankStatementImportResponse? {
        guard let token else {
            return nil
        }
        isLoading = true
        lastError = nil
        defer { isLoading = false }
        do {
            let data = try readSecurityScopedData(from: fileURL)
            return try await apiClient.commitCommerzbankCSV(
                accountLabel: accountLabel,
                filename: fileURL.lastPathComponent,
                data: data,
                token: token
            )
        } catch let error as APIErrorInfo {
            handleAPIError(error)
        } catch {
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
        return nil
    }

    func acceptBankRowSuggestion(_ row: BankStatementRow) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            _ = try await apiClient.acceptBankRowSuggestion(rowID: row.id, token: token)
        }
    }

    func acceptBankRowSuggestions(_ rows: [BankStatementRow]) async -> Int? {
        guard let token else {
            return nil
        }
        var matched: Int?
        _ = await runRequestReturningSuccess {
            matched = try await apiClient.acceptBankRowSuggestions(rowIDs: rows.map(\.id), token: token).matches.count
        }
        return matched
    }

    func ignoreOpenBankRows(account: String?) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            try await apiClient.ignoreOpenBankRows(account: account, token: token)
        }
    }

    func ignoreBankRow(_ row: BankStatementRow, reason: String) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            _ = try await apiClient.ignoreBankRow(rowID: row.id, reason: reason, token: token)
        }
    }

    func reopenBankRow(_ row: BankStatementRow, trashCreatedTransaction: Bool) async -> Bool {
        guard let token else {
            return false
        }
        let body = BankRowReopenRequest(
            trashCreatedTransaction: trashCreatedTransaction,
            expectedResolution: row.resolution,
            expectedTransactionID: row.suggestedTransaction?.id
        )
        return await runRequestReturningSuccess {
            _ = try await apiClient.reopenBankRow(rowID: row.id, body: body, token: token)
            if trashCreatedTransaction {
                try await reloadLedger(token: token)
            }
        }
    }

    func matchBankRow(_ row: BankStatementRow, transactionID: Int, updateAmountToBank: Bool) async -> Bool {
        guard let token else {
            return false
        }
        let body = BankRowMatchRequest(transactionID: transactionID, updateAmountToBank: updateAmountToBank)
        return await runRequestReturningSuccess {
            _ = try await apiClient.matchBankRow(rowID: row.id, body: body, token: token)
            if updateAmountToBank {
                try await reloadLedger(token: token)
            }
        }
    }

    func createTransactionFromBankRow(_ row: BankStatementRow, body: BankTransactionCreateRequest) async -> Int? {
        guard let token else {
            return nil
        }
        var created: Int?
        _ = await runRequestReturningSuccess {
            created = try await apiClient.createTransactionFromBankRow(rowID: row.id, body: body, token: token).transactionID
            try await reloadLedger(token: token)
        }
        return created
    }

    func downloadAdminDatabase() async -> AttachmentDownload? {
        guard let token else {
            return nil
        }
        isLoading = true
        lastError = nil
        defer { isLoading = false }
        do {
            return try await apiClient.downloadAdminDatabase(token: token)
        } catch let error as APIErrorInfo {
            handleAPIError(error)
        } catch {
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
        return nil
    }

    func exportAdminCSV() async -> AttachmentDownload? {
        guard let token else {
            return nil
        }
        isLoading = true
        lastError = nil
        defer { isLoading = false }
        do {
            return try await apiClient.exportAdminCSV(token: token)
        } catch let error as APIErrorInfo {
            handleAPIError(error)
        } catch {
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
        return nil
    }

    func purgeDeleted(days: Int) async -> AdminPurgeDeletedResponse? {
        guard let token else {
            return nil
        }
        isLoading = true
        lastError = nil
        defer { isLoading = false }
        do {
            return try await apiClient.purgeDeleted(days: days, token: token)
        } catch let error as APIErrorInfo {
            handleAPIError(error)
        } catch {
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
        return nil
    }

    func rebuildRollups() async -> AdminRebuildRollupsResponse? {
        guard let token else {
            return nil
        }
        isLoading = true
        lastError = nil
        defer { isLoading = false }
        do {
            let response = try await apiClient.rebuildRollups(token: token)
            try? await reloadLedger(token: token)
            return response
        } catch let error as APIErrorInfo {
            handleAPIError(error)
        } catch {
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
        return nil
    }

    func recurringCatchUp() async -> AdminRecurringCatchUpResponse? {
        guard let token else {
            return nil
        }
        isLoading = true
        lastError = nil
        defer { isLoading = false }
        do {
            let response = try await apiClient.recurringCatchUp(token: token)
            try? await reloadLedger(token: token)
            if let rules = try? await apiClient.recurring(token: token) {
                recurring = rules
            }
            return response
        } catch let error as APIErrorInfo {
            handleAPIError(error)
        } catch {
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
        return nil
    }

    func previewLegacySQLite(fileURL: URL) async -> LegacySQLitePreviewResponse? {
        guard let token else {
            return nil
        }
        isLoading = true
        lastError = nil
        defer { isLoading = false }
        do {
            let data = try readSecurityScopedData(from: fileURL)
            return try await apiClient.previewLegacySQLite(
                filename: fileURL.lastPathComponent,
                data: data,
                token: token
            )
        } catch let error as APIErrorInfo {
            handleAPIError(error)
        } catch {
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
        return nil
    }

    func commitLegacySQLite(_ request: LegacySQLiteCommitRequest) async -> LegacySQLiteCommitResponse? {
        guard let token else {
            return nil
        }
        var committed: LegacySQLiteCommitResponse?
        _ = await runRequestReturningSuccess {
            committed = try await apiClient.commitLegacySQLite(request, token: token)
            try await reloadPrimaryData()
        }
        return committed
    }

    func loadRecurring() async {
        guard let token else {
            return
        }
        await runRequest {
            recurring = try await apiClient.recurring(token: token)
        }
        recurringLoadState = recurring != nil ? .loaded : .failed
    }

    func saveRecurringRule(id: Int?, body: RecurringRuleRequest) async -> Bool {
        guard let token else {
            return false
        }
        var created = false
        let saved = await runRequestReturningSuccess {
            if let id {
                _ = try await apiClient.updateRecurringRule(id: id, body: body, token: token)
            } else {
                _ = try await apiClient.createRecurringRule(body, token: token)
                created = true
            }
            ledgerRevision += 1
            recurring = try await apiClient.recurring(token: token)
        }
        return saved || created
    }

    func deleteRecurringRule(id: Int) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            try await apiClient.deleteRecurringRule(id: id, token: token)
            ledgerRevision += 1
            recurring = try await apiClient.recurring(token: token)
        }
    }

    func saveBudgetOverride(_ body: BudgetOverrideRequest) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            try await apiClient.saveBudgetOverride(body, token: token)
            try await reloadBudgetViews(token: token)
        }
    }

    func deleteBudgetOverride(id: Int) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            try await apiClient.deleteBudgetOverride(id: id, token: token)
            try await reloadBudgetViews(token: token)
        }
    }

    func saveBudgetTemplate(_ body: BudgetTemplateRequest) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            try await apiClient.saveBudgetTemplate(body, token: token)
            try await reloadBudgetViews(token: token)
        }
    }

    func applyBudgetTemplateFrom(_ body: BudgetTemplateRequest) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            try await apiClient.applyBudgetTemplateFrom(body, token: token)
            try await reloadBudgetViews(token: token)
        }
    }

    func deleteBudgetTemplate(id: Int) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            try await apiClient.deleteBudgetTemplate(id: id, token: token)
            try await reloadBudgetViews(token: token)
        }
    }

    func createCategory(_ body: CategoryCreateRequest) async -> Bool {
        guard let token else {
            return false
        }
        var created = false
        let saved = await runRequestReturningSuccess {
            try await apiClient.createCategory(body, token: token)
            created = true
            categories = try await apiClient.categories(period: categoriesPeriod, token: token)
        }
        return saved || created
    }

    func updateCategory(id: Int, body: CategoryUpdateRequest) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            try await apiClient.updateCategory(id: id, body: body, token: token)
            try await reloadPrimaryData()
        }
    }

    func setCategoryArchived(id: Int, archived: Bool) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            if archived {
                try await apiClient.archiveCategory(id: id, token: token)
            } else {
                try await apiClient.restoreCategory(id: id, token: token)
            }
            categories = try await apiClient.categories(period: categoriesPeriod, token: token)
        }
    }

    func mergeCategories(sourceID: Int, targetID: Int) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            _ = try await apiClient.mergeCategories(
                CategoryMergeRequest(sourceCategoryID: sourceID, targetCategoryID: targetID),
                token: token
            )
            try await reloadPrimaryData()
            if let month = budgets?.monthValue {
                budgets = try await apiClient.budgets(month: month, token: token)
            }
        }
    }

    func saveTag(id: Int?, body: TagMutationRequest) async -> Bool {
        guard let token else {
            return false
        }
        var created = false
        let saved = await runRequestReturningSuccess {
            if let id {
                try await apiClient.updateTag(id: id, body: body, token: token)
            } else {
                try await apiClient.createTag(body, token: token)
                created = true
            }
            try await reloadPrimaryData()
        }
        return saved || created
    }

    func setTagArchived(id: Int, archived: Bool) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            if archived {
                try await apiClient.archiveTag(id: id, token: token)
            } else {
                try await apiClient.restoreTag(id: id, token: token)
            }
            tags = try await apiClient.tags(period: tagsPeriod, token: token)
        }
    }

    func mergeTags(sourceID: Int, targetID: Int) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            _ = try await apiClient.mergeTags(
                TagMergeRequest(sourceTagID: sourceID, targetTagID: targetID),
                token: token
            )
            try await reloadPrimaryData()
        }
    }

    func deleteTag(id: Int) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            try await apiClient.deleteTag(id: id, token: token)
            try await reloadPrimaryData()
        }
    }

    func saveTemplate(id: Int?, body: TemplateMutationRequest) async -> Bool {
        guard let token else {
            return false
        }
        var created = false
        let saved = await runRequestReturningSuccess {
            if let id {
                try await apiClient.updateTemplate(id: id, body: body, token: token)
            } else {
                try await apiClient.createTemplate(body, token: token)
                created = true
            }
            templates = try await apiClient.templates(token: token)
        }
        return saved || created
    }

    func deleteTemplate(id: Int) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            try await apiClient.deleteTemplate(id: id, token: token)
            templates = try await apiClient.templates(token: token)
        }
    }

    func moveTemplate(from source: IndexSet, to destination: Int) async -> Bool {
        guard let token, let previous = templates?.templates else {
            return false
        }
        var rows = previous
        rows.move(fromOffsets: source, toOffset: destination)
        templates = TemplatesResponse(templates: rows)
        let saved = await runRequestReturningSuccess {
            try await apiClient.reorderTemplates(
                TemplateReorderRequest(templateIDs: rows.map(\.id)),
                token: token
            )
        }
        if !saved {
            templates = TemplatesResponse(templates: previous)
        }
        return saved
    }

    func createTransaction(_ body: TransactionMutationRequest) async -> Int? {
        guard let token else {
            return nil
        }
        var createdID: Int?
        _ = await runRequestReturningSuccess {
            createdID = try await apiClient.createTransaction(body, token: token).id
            try await reloadPrimaryData()
        }
        return createdID
    }

    func updateTransaction(id: Int, body: TransactionMutationRequest) async -> TransactionSavedResponse? {
        guard let token else {
            return nil
        }
        var body = body
        if body.changesTime, body.timeZone == nil {
            guard let timeZone = await loadServerTimeZone() else {
                lastError = APIErrorInfo(message: AppLanguage.text("Couldn't read the server's time zone, so the date can't change yet. Check the connection and try again."))
                return nil
            }
            body.timeZone = timeZone
        }
        var response: TransactionSavedResponse?
        let refreshed = await runRequestReturningSuccess {
            do {
                let saved = try await apiClient.updateTransaction(id: id, body: body, token: token)
                response = saved
                if selectedTransaction?.id == id {
                    selectedTransaction?.updatedAt = saved.updatedAt
                }
            } catch let error as APIErrorInfo where error.statusCode == 409 {
                try? await refreshTransactionDetail(id: id, token: token)
                throw error
            }
            async let ledger: Void = reloadLedger(token: token)
            try await refreshTransactionDetail(id: id, token: token)
            try await ledger
        }
        return refreshed ? response : nil
    }

    func saveDurablePurchase(transactionID: Int, _ body: DurablePurchaseRequest?) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            if let body {
                try await apiClient.saveDurablePurchase(transactionID: transactionID, body: body, token: token)
            } else {
                try await apiClient.deleteDurablePurchase(transactionID: transactionID, token: token)
            }
            ledgerRevision += 1
            let detail = try await apiClient.transactionDetail(id: transactionID, token: token)
            if selectedTransaction?.id == transactionID {
                selectedTransaction = detail
            }
        }
    }

    func attachmentThumbnail(_ attachment: ReceiptAttachment) async -> Data? {
        guard let token else {
            return nil
        }
        return try? await apiClient.attachmentThumbnail(id: attachment.id, token: token)
    }

    func saveReimbursementAllocation(
        reimbursementID: Int,
        expenseID: Int,
        amountCents: Int
    ) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            _ = try await apiClient.saveReimbursementAllocation(
                reimbursementID: reimbursementID,
                body: ReimbursementAllocationRequest(
                    expenseTransactionID: expenseID,
                    amountCents: amountCents
                ),
                token: token
            )
            if let shownID = selectedTransaction?.id {
                try await refreshTransactionDetail(id: shownID, token: token)
            }
            reimbursementExpenseSearch = nil
            try await reloadPrimaryData()
        }
    }

    func deleteReimbursementAllocation(_ allocationID: Int, transactionID: Int) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            try await apiClient.deleteReimbursementAllocation(id: allocationID, token: token)
            try await refreshTransactionDetail(id: transactionID, token: token)
            try await reloadPrimaryData()
        }
    }

    func uploadAttachment(transactionID: Int, fileURL: URL, replacing: Int? = nil) async -> Bool {
        guard let token else {
            return false
        }
        var uploaded = false
        let saved = await runRequestReturningSuccess {
            let didStartAccess = fileURL.startAccessingSecurityScopedResource()
            defer {
                if didStartAccess {
                    fileURL.stopAccessingSecurityScopedResource()
                }
            }
            let data = try Data(contentsOf: fileURL)
            _ = try await apiClient.uploadAttachment(
                transactionID: transactionID,
                filename: fileURL.lastPathComponent,
                mimeType: mimeType(for: fileURL),
                data: data,
                replacing: replacing,
                token: token
            )
            uploaded = true
            let detail = try await apiClient.transactionDetail(id: transactionID, token: token)
            if selectedTransaction?.id == transactionID {
                selectedTransaction = detail
            }
            try await reloadTransactions(token: token)
        }
        return saved || uploaded
    }

    func uploadAttachmentData(
        transactionID: Int,
        filename: String,
        mimeType: String,
        data: Data,
        replacing: Int? = nil
    ) async -> Bool {
        guard let token else {
            return false
        }
        var uploaded = false
        let saved = await runRequestReturningSuccess {
            _ = try await apiClient.uploadAttachment(
                transactionID: transactionID,
                filename: filename,
                mimeType: mimeType,
                data: data,
                replacing: replacing,
                token: token
            )
            uploaded = true
            let detail = try await apiClient.transactionDetail(id: transactionID, token: token)
            if selectedTransaction?.id == transactionID {
                selectedTransaction = detail
            }
            try await reloadTransactions(token: token)
        }
        return saved || uploaded
    }

    func readReceiptItems(_ attachment: ReceiptAttachment, transactionID: Int) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            _ = try await apiClient.readReceiptItems(attachmentID: attachment.id, token: token)
            let detail = try await apiClient.transactionDetail(id: transactionID, token: token)
            if selectedTransaction?.id == transactionID {
                selectedTransaction = detail
            }
        }
    }

    func renameReceiptItem(_ item: ReceiptItem, attachmentID: Int, product: String, transactionID: Int) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            _ = try await apiClient.renameReceiptItem(
                attachmentID: attachmentID,
                itemID: item.id,
                product: product,
                token: token
            )
            let detail = try await apiClient.transactionDetail(id: transactionID, token: token)
            if selectedTransaction?.id == transactionID {
                selectedTransaction = detail
            }
        }
    }

    func refreshReceiptItems(transactionID: Int) async {
        guard let token,
              let detail = try? await apiClient.transactionDetail(id: transactionID, token: token),
              selectedTransaction?.id == transactionID
        else {
            return
        }
        selectedTransaction = detail
    }

    func deleteAttachment(_ attachment: ReceiptAttachment, transactionID: Int) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            try await apiClient.deleteAttachment(id: attachment.id, token: token)
            let detail = try await apiClient.transactionDetail(id: transactionID, token: token)
            if selectedTransaction?.id == transactionID {
                selectedTransaction = detail
            }
            try await reloadTransactions(token: token)
        }
    }

    func downloadAttachment(_ attachment: ReceiptAttachment) async -> URL? {
        guard let token else {
            return nil
        }
        let folder = Self.receiptDownloads.appendingPathComponent(attachment.sha256Hex, isDirectory: true)
        let target = folder.appendingPathComponent(
            attachment.originalFilename.replacingOccurrences(of: "/", with: "_")
        )
        if FileManager.default.fileExists(atPath: target.path) {
            return target
        }
        isLoading = true
        lastError = nil
        defer { isLoading = false }
        do {
            let download = try await apiClient.downloadAttachment(attachment, token: token)
            guard self.token == token else {
                return nil
            }
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try download.data.write(to: target, options: .atomic)
            return target
        } catch let error as APIErrorInfo {
            handleAPIError(error)
        } catch {
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
        return nil
    }

    func deleteTransaction(id: Int) async -> Bool {
        guard let token else {
            return false
        }
        return await runRequestReturningSuccess {
            try await apiClient.deleteTransaction(id: id, token: token)
            if selectedTransaction?.id == id {
                selectedTransaction = nil
            }
            try await reloadPrimaryData()
        }
    }

    func previewBulkEdit(_ body: BulkEditRequest) async -> BulkEditResponse? {
        guard let token else {
            return nil
        }
        isLoading = true
        lastError = nil
        defer { isLoading = false }
        do {
            return try await apiClient.previewBulkEdit(body, token: token)
        } catch let error as APIErrorInfo {
            handleAPIError(error)
        } catch {
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
        return nil
    }

    func applyBulkEdit(_ body: BulkEditRequest) async -> BulkEditResponse? {
        guard let token else {
            return nil
        }
        isLoading = true
        lastError = nil
        defer { isLoading = false }
        do {
            let result = try await apiClient.applyBulkEdit(body, token: token)
            try await reloadPrimaryData()
            return result
        } catch let error as APIErrorInfo {
            handleAPIError(error)
        } catch {
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
        return nil
    }

    private func authenticate(
        request: MobileAuthRequest,
        mode: AuthMode,
        setupToken: String? = nil,
        modules: AppModules? = nil
    ) async {
        await runRequest(clearsSessionOnUnauthorized: false) {
            let response: MobileAuthIdentity
            switch mode {
            case .setup:
                do {
                    response = try await apiClient.mobileSetup(request, setupToken: setupToken)
                } catch let error as APIErrorInfo where error.statusCode == 409 {
                    status = (try? await apiClient.mobileStatus()) ?? status
                    throw error
                }
            case .signup:
                response = try await apiClient.mobileSignup(request)
            case .login:
                response = try await apiClient.mobileLogin(request)
            }
            guard let token = response.token else {
                clearUserScopedState()
                identity = response.withoutToken()
                return
            }
            try keychain.save(token, account: ExpensesAppStorage.tokenKey)
            UserDefaults.standard.set(response.user?.username, forKey: ExpensesAppStorage.sessionUsernameKey)
            if let modules, let userID = response.user?.id {
                let pending = PendingModules(server: baseURLString, userID: userID, modules: modules)
                UserDefaults.standard.set(try JSONEncoder().encode(pending), forKey: ExpensesAppStorage.pendingModulesKey)
            }
            clearUserScopedState()
            identity = response.withoutToken()
            await savePendingModules()
            hasSession = true
        }
        if identity?.authenticated == true {
            Task { await prewarmPrimaryTabs() }
        }
    }

    private func handleAPIError(
        _ error: APIErrorInfo,
        clearsSessionOnUnauthorized: Bool = true
    ) {
        if clearsSessionOnUnauthorized, error.statusCode == 401 {
            clearStoredSession()
            clearUserScopedState()
        }
        lastError = error
    }

    private func runRequest(
        clearsSessionOnUnauthorized: Bool = true,
        _ operation: () async throws -> Void
    ) async {
        isLoading = true
        lastError = nil
        defer { isLoading = false }
        do {
            try await operation()
        } catch let error as APIErrorInfo {
            handleAPIError(
                error,
                clearsSessionOnUnauthorized: clearsSessionOnUnauthorized
            )
        } catch is CancellationError {
        } catch let error as URLError where error.code == .cancelled {
        } catch {
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
    }

    private func runRequestReturningSuccess(
        clearsSessionOnUnauthorized: Bool = true,
        _ operation: () async throws -> Void
    ) async -> Bool {
        isLoading = true
        lastError = nil
        defer { isLoading = false }
        do {
            try await operation()
            return true
        } catch let error as APIErrorInfo {
            handleAPIError(
                error,
                clearsSessionOnUnauthorized: clearsSessionOnUnauthorized
            )
        } catch is CancellationError {
        } catch let error as URLError where error.code == .cancelled {
        } catch {
            lastError = APIErrorInfo(message: error.localizedDescription)
        }
        return false
    }

    private func prewarmPrimaryTabs() async {
        guard identity?.authenticated == true, modules.expenses else {
            return
        }
        if categoryColors == nil {
            await loadCategoryOptions()
        }
        if dashboard == nil, dashboardLoadState != .loading {
            await loadDashboard(period: dashboardPeriod)
        }
        if transactions == nil, transactionsLoadState != .loading {
            await loadTransactions()
        }
    }

    private func waitForInitialLoadTransitionIfNeeded(hadContent: Bool, since started: ContinuousClock.Instant) async {
        guard !hadContent else {
            return
        }
        try? await Task.sleep(until: started + .milliseconds(180))
    }

    private func reloadPrimaryData() async throws {
        guard let token else {
            return
        }
        async let ledger: Void = reloadLedger(token: token)
        async let organize: Void = reloadOrganizeData(token: token)
        _ = try await (ledger, organize)
    }

    private func reloadLedger(token: String) async throws {
        ledgerRevision += 1
        let client = apiClient
        async let uncategorized = client.uncategorizedTransactions(TransactionQuery(), page: 1, limit: 1, token: token)
        try await reloadTransactions(token: token)
        uncategorizedCount = try await uncategorized.total
    }

    private func reloadTransactions(token: String) async throws {
        let query = transactionQuery
        transactionsLoadID += 1
        let loadID = transactionsLoadID
        let pages = loadedTransactionQuery == query ? transactions?.page ?? 1 : 1
        let client = apiClient
        let responses: [TransactionsResponse] = try await withThrowingTaskGroup(of: TransactionsResponse.self) { group in
            var responses: [TransactionsResponse] = []
            for page in 1...pages {
                if page > 4, let response = try await group.next() {
                    responses.append(response)
                }
                guard loadID == transactionsLoadID else {
                    group.cancelAll()
                    return []
                }
                group.addTask { try await client.transactions(query, page: page, token: token) }
            }
            for try await response in group {
                responses.append(response)
            }
            return responses.sorted { $0.page < $1.page }
        }
        guard loadID == transactionsLoadID else {
            return
        }
        var response = responses[0]
        var items = response.items
        for page in responses.dropFirst() where response.hasMore {
            items.append(contentsOf: page.items)
            response = page
        }
        response.items = items
        transactions = response
        loadedTransactionQuery = query
        transactionsLoadState = .loaded
    }

    private func reloadOrganizeData(token: String) async throws {
        let client = apiClient
        let categoriesPeriod = categoriesPeriod
        let tagsPeriod = tagsPeriod
        let ruleMining = aiFeatures.contains("rule_mining")
        async let loadedCategories = client.categories(period: categoriesPeriod, token: token)
        async let loadedTags = client.tags(period: tagsPeriod, token: token)
        async let loadedTemplates = client.templates(token: token)
        async let loadedRules = client.rules(token: token)
        async let loadedSuggestions = ruleMining ? client.ruleSuggestions(token: token) : []
        categories = try await loadedCategories
        tags = try await loadedTags
        templates = try await loadedTemplates
        rules = try await loadedRules
        if ruleMining {
            ruleSuggestions = try await loadedSuggestions
        }
    }

    private func reloadBudgetViews(token: String) async throws {
        ledgerRevision += 1
        if let month = budgets?.monthValue {
            budgets = try await apiClient.budgets(month: month, token: token)
        }
    }

    private func readSecurityScopedData(from fileURL: URL) throws -> Data {
        let didStartAccess = fileURL.startAccessingSecurityScopedResource()
        defer {
            if didStartAccess {
                fileURL.stopAccessingSecurityScopedResource()
            }
        }
        return try Data(contentsOf: fileURL)
    }

    private func rebuildClient() {
        apiClient = ExpensesAPIClient(baseURL: URL(string: baseURLString))
    }

    private func clearStoredSession() {
        try? keychain.delete(account: ExpensesAppStorage.tokenKey)
        UserDefaults.standard.removeObject(forKey: ExpensesAppStorage.sessionUsernameKey)
        UserDefaults.standard.removeObject(forKey: ExpensesAppStorage.sessionUserKey)
        UserDefaults.standard.removeObject(forKey: ExpensesAppStorage.pendingModulesKey)
        storedUser = nil
        identity = nil
        hasSession = false
    }

    private func clearUserScopedState() {
        try? FileManager.default.removeItem(at: Self.receiptDownloads)
        dashboardLoadID += 1
        transactionsLoadID += 1
        isLoading = false
        dashboard = nil
        dashboardExcludedTagIDs = []
        dashboardBalanceHistory = nil
        dashboardForecast = nil
        dashboardSpendingBands = nil
        transactionQuery = TransactionQuery()
        transactions = nil
        loadedTransactionQuery = nil
        dashboardLoadState = .idle
        transactionsLoadState = .idle
        uncategorizedQuery = TransactionQuery()
        uncategorizedTransactions = nil
        loadedUncategorizedQuery = nil
        uncategorizedCount = 0
        deletedTransactions = nil
        categoriesPeriod = .all
        categories = nil
        tagsPeriod = .all
        tags = nil
        templates = nil
        rules = nil
        ruleSuggestions = []
        stopAssistantStream()
        assistantChatID = nil
        assistantTurns = []
        assistantChatState = .ready
        assistantChats = []
        assistantSettings = nil
        budgets = nil
        budgetsLoadState = .idle
        mobileSessions = nil
        settings = nil
        recurring = nil
        recurringLoadState = .idle
        selectedTransaction = nil
        transactionReimbursements = nil
        openReimbursements = nil
        reimbursementExpenseSearch = nil
        portfolio = PortfolioState(after: portfolio)
    }

    private func mimeType(for fileURL: URL) -> String {
        switch fileURL.pathExtension.lowercased() {
        case "pdf":
            "application/pdf"
        case "jpg", "jpeg":
            "image/jpeg"
        case "png":
            "image/png"
        case "webp":
            "image/webp"
        default:
            "application/octet-stream"
        }
    }
}

struct AppModules: Codable, Equatable {
    var expenses: Bool
    var portfolio: Bool
}

private struct PendingModules: Codable {
    let server: String
    let userID: Int
    let modules: AppModules
}

private enum AuthMode {
    case setup
    case signup
    case login
}

private enum PrimaryLoadState: Equatable {
    case idle
    case loading
    case loaded
    case failed

    var showsInitialPlaceholder: Bool {
        switch self {
        case .idle, .loading:
            true
        case .loaded, .failed:
            false
        }
    }
}

enum DeviceIdentity {
    static var currentID: String {
        if let existing = UserDefaults.standard.string(forKey: "expenses.deviceID") {
            return existing
        }
        let created = UUID().uuidString
        UserDefaults.standard.set(created, forKey: "expenses.deviceID")
        return created
    }
}
