import SwiftUI

extension MatchType {
    /// "contains", "starts with", "equals", "matches".
    var phrase: String {
        switch self {
        case .contains:
            "contains"
        case .startsWith:
            AppLanguage.text("starts with")
        case .equals:
            "equals"
        case .regex:
            "matches"
        }
    }
}

/// "contains “edeka”".
func titleCondition(_ matchType: MatchType, _ value: String) -> String {
    "\(matchType.phrase) “\(value)”"
}

/// A rule's amount bounds: "at least 5,00 €", "5,00 € – 30,00 €", "at most 30,00 €", or Any.
struct AmountCondition: View {
    let min: Int?
    let max: Int?

    var body: some View {
        HStack(spacing: Spacing.xs) {
            if let min, let max {
                AmountText(min)
                Text("–")
                AmountText(max)
            } else if let min {
                Text("at least")
                AmountText(min)
            } else if let max {
                Text("at most")
                AmountText(max)
            } else {
                Text("Any")
            }
        }
    }
}

/// How a rule matches the title, and the text it looks for.
struct TitlePopover: View {
    @Environment(\.dismiss) private var dismiss
    @FocusState private var focused: Bool
    @State private var error: String?

    @State var matchType: MatchType
    @State var value: String
    let confirm: String
    let onDone: (MatchType, String) -> Void

    var body: some View {
        PopoverForm(confirm: confirm, action: save) {
            Picker("Match", selection: $matchType) {
                ForEach(MatchType.allCases) { type in
                    Text(type.title).tag(type)
                }
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            TextField("Title text", text: $value)
                .font(.title3)
                .autocorrectionDisabled()
                .textInputAutocapitalization(.never)
                .focused($focused)
                .submitLabel(.done)
                .onSubmit(save)
                .fieldError(error)
        }
        .onAppear {
            focused = true
        }
    }

    private func save() {
        let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else {
            error = AppLanguage.text("Enter a match value.")
            return
        }
        onDone(matchType, trimmed)
        dismiss()
    }
}

/// The amounts a rule applies between. An empty field leaves that side open.
struct AmountRangePopover: View {
    @Environment(\.dismiss) private var dismiss
    @State private var minText: String
    @State private var maxText: String
    @State private var error: String?

    let confirm: String
    let onDone: (Int?, Int?) -> Void

    init(min: Int?, max: Int?, confirm: String, onDone: @escaping (Int?, Int?) -> Void) {
        _minText = State(initialValue: min.map(AppFormatters.amountInput) ?? "")
        _maxText = State(initialValue: max.map(AppFormatters.amountInput) ?? "")
        self.confirm = confirm
        self.onDone = onDone
    }

    var body: some View {
        PopoverForm(confirm: confirm, action: save) {
            LabeledContent("At least") {
                TextField("Any", text: $minText)
                    .keyboardType(.decimalPad)
                    .multilineTextAlignment(.trailing)
            }
            LabeledContent("At most") {
                TextField("Any", text: $maxText)
                    .keyboardType(.decimalPad)
                    .multilineTextAlignment(.trailing)
            }
            if let error {
                FieldError(error)
            }
        }
    }

    private func save() {
        let min = DefaultAmount(minText)
        let max = DefaultAmount(maxText)
        if min == .invalid {
            error = AppLanguage.text("Invalid min amount.")
        } else if max == .invalid {
            error = AppLanguage.text("Invalid max amount.")
        } else if let low = min.cents, let high = max.cents, low > high {
            error = AppLanguage.text("The min amount must not be above the max amount.")
        } else {
            onDone(min.cents, max.cents)
            dismiss()
        }
    }
}

/// A rule priority from 0 to 10000, or why the text is not one.
func parsePriority(_ raw: String) -> Result<Int, PriorityError> {
    guard let value = Int(raw.trimmingCharacters(in: .whitespaces)), (0...10_000).contains(value) else {
        return .failure(PriorityError())
    }
    return .success(value)
}

struct PriorityError: Error {
    let message = AppLanguage.text("Enter a priority from 0 to 10000.")
}

/// Rules set a category or tags on new and imported transactions, in priority order.
struct RulesView: View {
    @Environment(AppModel.self) private var model
    @State private var adding = false
    @State private var loadFailed = false
    @State private var pendingSuggestion: Int?
    @State private var acceptedSuggestion = 0
    @State private var noSuggestionsFound = false
    @State private var actionError: String?

    var body: some View {
        List {
            if let rules = model.rules {
                let suggestions = model.aiFeatures.contains("rule_mining") ? model.ruleSuggestions : []
                if rules.rules.isEmpty && suggestions.isEmpty {
                    ContentUnavailableView {
                        Label("No rules yet", systemImage: "arrow.triangle.branch")
                    } actions: {
                        Button("Add Rule") {
                            adding = true
                        }
                    }
                    .listRowBackground(Color.clear)
                } else {
                    if !suggestions.isEmpty {
                        suggestionsSection(suggestions, categories: rules.categories)
                    }
                    if !rules.rules.isEmpty {
                        Section {
                            ForEach(rules.rules) { rule in
                                NavigationLink {
                                    RuleDetailView(ruleID: rule.id)
                                } label: {
                                    RuleListRow(rule: rule)
                                }
                                .navigationLinkIndicatorVisibility(.hidden)
                            }
                        } header: {
                            if !suggestions.isEmpty {
                                Text("Rules")
                            }
                        }
                        .expensesRowBackground()
                    }
                }
            } else if loadFailed {
                UnavailableStateSection(title: AppLanguage.text("Couldn't load rules"), systemImage: "exclamationmark.triangle", message: model.lastError?.message) {
                    loadFailed = !(await model.loadRules())
                }
            } else {
                LoadingStateSection(title: AppLanguage.text("Loading rules"))
            }
        }
        .refreshable {
            loadFailed = !(await model.loadRules())
        }
        .navigationTitle("Rules")
        .expensesScreenStyle()
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                Button("Add Rule", systemImage: "plus") {
                    adding = true
                }
                .disabled(model.rules == nil)
                if model.aiFeatures.contains("rule_mining") {
                    Menu {
                        Button(model.isMiningRuleSuggestions ? AppLanguage.text("Finding Rule Suggestions…") : AppLanguage.text("Find Rule Suggestions"), systemImage: "lightbulb") {
                            Task { await mine() }
                        }
                        .disabled(model.isMiningRuleSuggestions)
                    } label: {
                        Label("More", systemImage: "ellipsis")
                    }
                }
            }
        }
        .sheet(isPresented: $adding) {
            if let rules = model.rules {
                AddRuleSheet(rules: rules)
            }
        }
        .alert("No rule suggestions found", isPresented: $noSuggestionsFound) {
            Button("OK", role: .cancel) {}
        }
        .failureAlert(AppLanguage.text("Couldn't update the suggestions"), message: $actionError)
        .sensoryFeedback(.success, trigger: acceptedSuggestion)
        .task {
            loadFailed = !(await model.loadRules())
        }
    }

    private func suggestionsSection(_ suggestions: [RuleSuggestion], categories: [CategorySummary]) -> some View {
        Section("Suggestions") {
            ForEach(suggestions) { suggestion in
                let category = categories.first {
                    $0.name == suggestion.setCategoryName && (suggestion.transactionType == nil || $0.type == suggestion.transactionType?.rawValue)
                }
                HStack(spacing: Spacing.m) {
                    Image(systemName: "lightbulb")
                        .font(.callout)
                        .foregroundStyle(.secondary)
                        .glyphColumn()
                        .accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: Spacing.xxs) {
                        Text("Title \(titleCondition(suggestion.matchType, suggestion.matchValue))")
                            .lineLimit(1)
                        HStack(spacing: Spacing.xs) {
                            if let category {
                                RuleCategoryLabel(category: category)
                            } else {
                                Text(suggestion.setCategoryName ?? AppLanguage.text("Keep category"))
                            }
                            // "Groceries (87 %)"
                            Text("(\(AppFormatters.percent(suggestion.confidence)))")
                                .monospacedDigit()
                        }
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                    }
                    Spacer(minLength: 8)
                    Button {
                        Task { await decide(suggestion, accept: true) }
                    } label: {
                        Image(systemName: "checkmark")
                            .frame(width: 32, height: 32)
                            .expandedTouchArea(6)
                    }
                    .accessibilityLabel("Accept \(suggestion.name)")
                    Button {
                        Task { await decide(suggestion, accept: false) }
                    } label: {
                        Image(systemName: "xmark")
                            .frame(width: 32, height: 32)
                            .expandedTouchArea(6)
                    }
                    .accessibilityLabel("Reject \(suggestion.name)")
                }
                .buttonStyle(.borderless)
                .disabled(pendingSuggestion != nil)
            }
        }
        .expensesRowBackground()
    }

    private func mine() async {
        if await model.mineRuleSuggestions() {
            noSuggestionsFound = model.ruleSuggestions.isEmpty
        } else {
            actionError = model.lastError?.message ?? AppLanguage.text("Unable to find rule suggestions.")
        }
    }

    private func decide(_ suggestion: RuleSuggestion, accept: Bool) async {
        pendingSuggestion = suggestion.id
        defer { pendingSuggestion = nil }
        let done = accept ? await model.acceptRuleSuggestion(suggestion) : await model.rejectRuleSuggestion(suggestion)
        if !done {
            actionError = model.lastError?.message ?? (accept ? AppLanguage.text("Unable to accept the suggestion.") : AppLanguage.text("Unable to reject the suggestion."))
        } else if accept {
            acceptedSuggestion += 1
        }
    }
}

/// A category's glyph and name, inline in a line of text.
struct RuleCategoryLabel: View {
    @Environment(\.colorScheme) private var scheme

    let category: CategorySummary

    var body: some View {
        HStack(spacing: Spacing.xs) {
            Image(systemName: categorySymbolName(for: resolvedCategoryIconKey(category.icon, name: category.name)))
                .foregroundStyle(ExpensesTheme.category(category.color, for: scheme))
                .accessibilityHidden(true)
            Text(category.name.categoryDisplayName)
        }
    }
}

/// A rule in the list: its priority, name, what it sets, and whether it is off.
private struct RuleListRow: View {
    let rule: RuleRow

    var body: some View {
        let tags = rule.addTags + (rule.budgetExcludeTag.map { [$0.name] } ?? [])
        HStack(spacing: Spacing.m) {
            Text("\(rule.priority)")
                .font(.subheadline)
                .monospacedDigit()
                .foregroundStyle(.tertiary)
                .frame(minWidth: 32, alignment: .trailing)
            VStack(alignment: .leading, spacing: Spacing.xxs) {
                Text(rule.name)
                    .lineLimit(1)
                    .foregroundStyle(rule.enabled ? .primary : .secondary)
                HStack(spacing: Spacing.xs) {
                    if let category = rule.setCategory {
                        RuleCategoryLabel(category: category)
                    } else {
                        Text("Keep category")
                    }
                    if !tags.isEmpty {
                        Text("+ \(tags.joined(separator: ", "))")
                    }
                }
                .font(.subheadline)
                .foregroundStyle(.secondary)
                .lineLimit(1)
            }
            Spacer(minLength: 8)
            if !rule.enabled {
                Text("Off")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            }
        }
        .contentShape(Rectangle())
    }
}

/// Adds a rule: what it applies to, its name and the title it looks for, chips for its
/// conditions and actions, and how many recent transactions it would match.
private struct AddRuleSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @Environment(\.colorScheme) private var scheme

    let rules: RulesResponse

    @State private var draft = RuleMutationRequest(
        name: "",
        enabled: true,
        priority: 100,
        matchType: .contains,
        matchValue: "",
        transactionType: nil,
        minAmountCents: nil,
        maxAmountCents: nil,
        setCategoryID: nil,
        addTags: [],
        budgetExcludeTagID: nil
    )
    @State private var choosingAmount = false
    @State private var choosingCategory = false
    @State private var choosingTags = false
    @State private var choosingPriority = false
    @State private var preview: Result<RulePreview, APIErrorInfo>?
    @State private var nameError: String?
    @State private var valueError: String?
    @State private var formError: String?
    @State private var saving = false
    @FocusState private var nameFocused: Bool
    @FocusState private var valueFocused: Bool

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: Spacing.xl) {
                    TextField("Name", text: $draft.name)
                        .font(.title3)
                        .focused($nameFocused)
                        .submitLabel(.next)
                        .onSubmit { valueFocused = true }
                        .fieldError(nameError)

                    TextField("Title \(draft.matchType.phrase)…", text: $draft.matchValue)
                        .focused($valueFocused)
                        .autocorrectionDisabled()
                        .textInputAutocapitalization(.never)
                        .fieldError(valueError)

                    ChipFlow {
                        Menu {
                            Picker("Match", selection: $draft.matchType) {
                                ForEach(MatchType.allCases) { type in
                                    Text(type.title).tag(type)
                                }
                            }
                        } label: {
                            EntryChip(draft.matchType.title, systemImage: "textformat", isSet: true)
                        }
                        .accessibilityLabel("Match")
                        .accessibilityValue(draft.matchType.title)

                        Menu {
                            Picker("Type", selection: appliesTo) {
                                Text("Any").tag(TransactionKind?.none)
                                Text("Expense").tag(Optional(TransactionKind.expense))
                                Text("Income").tag(Optional(TransactionKind.income))
                            }
                        } label: {
                            EntryChip(typeTitle, systemImage: "arrow.left.arrow.right", isSet: draft.transactionType != nil)
                        }
                        .accessibilityLabel("Type")
                        .accessibilityValue(typeTitle)

                        Button {
                            choosingAmount = true
                        } label: {
                            if draft.minAmountCents == nil && draft.maxAmountCents == nil {
                                EntryChip(AppLanguage.text("Any amount"), systemImage: "eurosign", isSet: false)
                            } else {
                                EntryChip(isSet: true) {
                                    Image(systemName: "eurosign")
                                } title: {
                                    AmountCondition(min: draft.minAmountCents, max: draft.maxAmountCents)
                                }
                            }
                        }
                        .popover(isPresented: $choosingAmount) {
                            AmountRangePopover(min: draft.minAmountCents, max: draft.maxAmountCents, confirm: AppLanguage.text("Done")) { min, max in
                                draft.minAmountCents = min
                                draft.maxAmountCents = max
                            }
                        }

                        Button {
                            choosingCategory = true
                        } label: {
                            if let category {
                                EntryChip(category.name.categoryDisplayName, isSet: true) {
                                    CategoryGlyph(categoryID: category.id, iconKey: category.icon, name: category.name, color: category.color)
                                        .glyphColumn(18)
                                }
                            } else {
                                EntryChip(AppLanguage.text("Keep category"), systemImage: "square.on.circle", isSet: false)
                            }
                        }
                        .accessibilityLabel("Category")
                        .accessibilityValue(category?.name.categoryDisplayName ?? AppLanguage.text("Keep category"))

                        Button {
                            choosingTags = true
                        } label: {
                            EntryChip(draft.addTags.isEmpty ? AppLanguage.text("Tags") : draft.addTags.joined(separator: ", "), systemImage: "tag", isSet: !draft.addTags.isEmpty)
                        }
                        .accessibilityLabel("Tags")
                        .accessibilityValue(draft.addTags.joined(separator: ", "))

                        if !hiddenTags.isEmpty {
                            Menu {
                                Picker("Budgets", selection: $draft.budgetExcludeTagID) {
                                    Text("Included").tag(Int?.none)
                                    ForEach(hiddenTags) { tag in
                                        Text("Excluded with \(tag.name)").tag(Optional(tag.id))
                                    }
                                }
                            } label: {
                                EntryChip(excludeTag.map { AppLanguage.text("Excluded with \($0.name)") } ?? AppLanguage.text("In budgets"), systemImage: "wallet.bifold", isSet: excludeTag != nil)
                            }
                        }

                        Button {
                            choosingPriority = true
                        } label: {
                            EntryChip(AppLanguage.text("Priority \(draft.priority)"), systemImage: "list.number", isSet: draft.priority != 100)
                        }
                        .popover(isPresented: $choosingPriority) {
                            ValuePopover(title: AppLanguage.text("Priority"), text: String(draft.priority), keyboard: .numberPad, confirm: AppLanguage.text("Done")) { raw in
                                switch parsePriority(raw) {
                                case .success(let priority):
                                    draft.priority = priority
                                    return nil
                                case .failure(let error):
                                    return error.message
                                }
                            }
                        }

                        Button {
                            draft.enabled.toggle()
                        } label: {
                            EntryChip(AppLanguage.text("Enabled"), systemImage: "checkmark", isSet: draft.enabled)
                        }
                        .accessibilityAddTraits(draft.enabled ? .isSelected : [])
                    }
                    .buttonStyle(.plain)

                    if let previewText {
                        Text(previewText)
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                    }

                    if let formError {
                        FieldError(formError)
                    }
                }
                .padding(Spacing.xl)
            }
            .scrollDismissesKeyboard(.interactively)
            .background(ExpensesTheme.surface(for: scheme))
            .navigationTitle("New Rule")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    DiscardButton(hasChanges: hasInput)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Add", role: .confirm) {
                        Task { await submit() }
                    }
                    .disabled(saving)
                }
            }
            .sheet(isPresented: $choosingCategory) {
                CategoryPickerSheet(
                    title: AppLanguage.text("Category"),
                    categories: offered,
                    selectedID: draft.setCategoryID,
                    noneTitle: AppLanguage.text("Keep category"),
                    noneSymbol: "minus",
                    onSelectNone: { draft.setCategoryID = nil }
                ) { category in
                    draft.setCategoryID = category.id
                }
            }
            .sheet(isPresented: $choosingTags) {
                TagPickerSheet(title: AppLanguage.text("Tags"), options: tagOptions, selected: draft.addTags) { draft.addTags = $0 }
            }
        }
        .interactiveDismissDisabled(hasInput || saving)
        .task {
            nameFocused = true
        }
        // The preview follows the match text after a pause in typing.
        .task(id: previewBody) {
            guard let request = previewBody else {
                preview = nil
                return
            }
            try? await Task.sleep(for: .milliseconds(250))
            guard !Task.isCancelled else {
                return
            }
            let result = await model.chart { try await $0.previewRule(request, token: $1) }
            if !Task.isCancelled {
                preview = result
            }
        }
    }

    // The match type, priority and other settings are defaults, so they alone are no input to lose.
    private var hasInput: Bool {
        !draft.name.isEmpty || !draft.matchValue.isEmpty || draft.minAmountCents != nil || draft.maxAmountCents != nil
            || draft.setCategoryID != nil || !draft.addTags.isEmpty
    }

    // A category of the other type could never apply, so a new type clears it.
    private var appliesTo: Binding<TransactionKind?> {
        Binding(
            get: { draft.transactionType },
            set: { next in
                draft.transactionType = next
                if let next, let category, category.type != next.rawValue {
                    draft.setCategoryID = nil
                }
            }
        )
    }

    private var typeTitle: String {
        switch draft.transactionType {
        case nil: AppLanguage.text("Any type")
        case .expense: AppLanguage.text("Expense")
        case .income: AppLanguage.text("Income")
        }
    }

    private var offered: [CategorySummary] {
        rules.categories.filter { category in draft.transactionType.map { category.type == $0.rawValue } ?? true }
    }

    private var category: CategorySummary? {
        rules.categories.first { $0.id == draft.setCategoryID }
    }

    private var tagOptions: [String] {
        rules.tags.filter { !$0.isHiddenFromBudget }.map(\.name)
    }

    private var hiddenTags: [RuleTag] {
        rules.tags.filter(\.isHiddenFromBudget)
    }

    private var excludeTag: RuleTag? {
        hiddenTags.first { $0.id == draft.budgetExcludeTagID }
    }

    private var previewBody: RuleMutationRequest? {
        let value = draft.matchValue.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !value.isEmpty else {
            return nil
        }
        var request = draft
        request.matchValue = value
        let name = request.name.trimmingCharacters(in: .whitespacesAndNewlines)
        request.name = name.isEmpty ? value : name
        return request
    }

    private var previewText: String? {
        switch preview {
        case nil:
            nil
        case .failure(let error):
            error.message
        case .success(let preview):
            preview.matchesCount == 0
                ? AppLanguage.text("No recent matches")
                : (preview.matchesCount == 1 ? AppLanguage.text("Matches 1 recent transaction") : AppLanguage.text("Matches \(preview.matchesCount) recent transactions"))
        }
    }

    private func submit() async {
        var request = draft
        request.name = request.name.trimmingCharacters(in: .whitespacesAndNewlines)
        request.matchValue = request.matchValue.trimmingCharacters(in: .whitespacesAndNewlines)
        nameError = request.name.isEmpty ? AppLanguage.text("Enter a rule name.") : nil
        valueError = request.matchValue.isEmpty ? AppLanguage.text("Enter a match value.") : nil
        formError = nil
        guard nameError == nil, valueError == nil else {
            return
        }
        saving = true
        defer { saving = false }
        if await model.saveRule(id: nil, body: request) {
            dismiss()
        } else {
            formError = model.lastError?.message ?? AppLanguage.text("Unable to create rule.")
        }
    }
}
