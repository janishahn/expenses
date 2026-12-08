import SwiftUI

/// One category, edited in place: its name, icon and order, with its use in the
/// Categories period and its latest transactions.
struct CategoryDetailView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @Environment(\.colorScheme) private var scheme

    let categoryID: Int
    let openTransactions: (TransactionQuery) -> Void

    @State private var saves = FieldSaves<Field, CategoryUpdateRequest>()
    @State private var nameDraft = ""
    @FocusState private var nameFocused: Bool
    @State private var choosingIcon = false
    @State private var choosingOrder = false
    @State private var merging = false
    @State private var actionError: String?
    @State private var recent: Result<TransactionsResponse, APIErrorInfo>?

    private static let uncategorized = "uncategorized"

    private enum Field: CaseIterable, Hashable {
        case name
        case icon
        case color
        case order
    }

    private var category: CategoryListItem? {
        model.categories?.categories.first { $0.id == categoryID }
    }

    private var query: TransactionQuery {
        var query = TransactionQuery(period: model.categoriesPeriod)
        query.categoryID = categoryID
        return query
    }

    var body: some View {
        List {
            if let category {
                let shown = shown(category)
                head(category)
                properties(category, shown)
                recentSection(shown)
            } else if model.categories != nil {
                ContentUnavailableView("This category no longer exists", systemImage: "square.on.circle")
                    .listRowBackground(Color.clear)
            } else {
                LoadingStateSection(title: AppLanguage.text("Loading category"))
            }
        }
        .detailTitle(nameDraft)
        .navigationBarTitleDisplayMode(.inline)
        .expensesScreenStyle()
        .toolbar {
            // The app keeps uncategorized rows in the category of this name, so it stays as it is.
            if let category, !(category.name.lowercased() == Self.uncategorized && category.archivedAt == nil) {
                ToolbarItem(placement: .topBarTrailing) {
                    Menu {
                        if category.archivedAt == nil {
                            Button("Merge Into…", systemImage: "arrow.triangle.merge") {
                                merging = true
                            }
                            Button("Archive", systemImage: "archivebox") {
                                Task { await setArchived(true) }
                            }
                        } else {
                            Button("Restore", systemImage: "arrow.uturn.backward") {
                                Task { await setArchived(false) }
                            }
                        }
                    } label: {
                        Label("More Actions", systemImage: "ellipsis")
                    }
                }
            }
        }
        .sheet(isPresented: $choosingIcon) {
            if let category {
                // A category without an icon of its own shows one from its name; that one is current.
                IconPickerSheet(selected: resolvedCategoryIconKey(shown(category).icon, name: shown(category).name)) { icon in
                    if icon != shown(category).icon || saves.errors[.icon] != nil {
                        save(.icon) { $0.icon = icon }
                    }
                }
            }
        }
        .sheet(isPresented: $merging) {
            if let category {
                MergeSheet(
                    sourceName: category.name.categoryDisplayName,
                    targetPrompt: AppLanguage.text("Choose a category"),
                    targets: (model.categories?.categories ?? [])
                        .filter { $0.id != category.id && $0.type == category.type && $0.archivedAt == nil }
                        .map { MergeTarget(id: $0.id, name: $0.name.categoryDisplayName, systemImage: categorySymbolName(for: resolvedCategoryIconKey($0.icon, name: $0.name))) },
                    preview: { target in
                        await model.chart { try await $0.previewCategoryMerge(CategoryMergeRequest(sourceCategoryID: categoryID, targetCategoryID: target), token: $1) }
                    },
                    countRows: { counts in
                        let count = { (key: String) in counts[key] ?? 0 }
                        let plans = count("budget_templates")
                        let adjustments = count("budget_overrides")
                        let planLabel = plans == 1 ? AppLanguage.text("1 plan") : AppLanguage.text("\(plans) plans")
                        let adjustmentLabel = adjustments == 1 ? AppLanguage.text("1 adjustment") : AppLanguage.text("\(adjustments) adjustments")
                        return [
                            (AppLanguage.text("Transactions"), "\(count("transactions"))"),
                            (AppLanguage.text("Recurring rules"), "\(count("recurring_rules"))"),
                            (AppLanguage.text("Rule actions"), "\(count("rules_set_category"))"),
                            (AppLanguage.text("Budgets"), AppFormatters.list([planLabel, adjustmentLabel])),
                        ]
                    },
                    merge: { target in
                        await model.mergeCategories(sourceID: categoryID, targetID: target) ? nil : model.lastError?.message ?? AppLanguage.text("Unable to merge categories.")
                    },
                    onMerged: { dismiss() }
                )
            }
        }
        .failureAlert(AppLanguage.text("Couldn't change the category"), message: $actionError)
        .onChange(of: nameFocused) { _, focused in
            if !focused {
                commitName()
            }
        }
        // Back can close the screen before the field reports losing focus.
        .onDisappear {
            commitName()
        }
        .task {
            if model.categories == nil {
                _ = await model.loadCategories()
            }
        }
        .onChange(of: category == nil, initial: true) {
            nameDraft = category?.name ?? ""
        }
        .task(id: query) {
            let query = query
            let result = await model.chart { try await $0.transactions(query, page: 1, limit: 5, token: $1) }
            if !Task.isCancelled {
                recent = result
            }
        }
    }

    // MARK: Sections

    private func head(_ category: CategoryListItem) -> some View {
        let reserved = category.name.lowercased() == Self.uncategorized
        let name = reserved ? Binding.constant(category.name.categoryDisplayName) : $nameDraft
        return Section {
            TextField("Name", text: name, axis: .vertical)
                .focused($nameFocused)
                .detailNameField(name) { nameFocused = false }
                .disabled(reserved)
                .fieldError(saves.errors[.name])
        }
        .detailHeadSection()
    }

    private func properties(_ category: CategoryListItem, _ shown: CategoryUpdateRequest) -> some View {
        let sum = category.type == .income ? category.incomeCents : category.expenseCents
        return Section {
            LabeledContent("Type", value: category.type == .income ? AppLanguage.text("Income") : AppLanguage.text("Expense"))

            Button {
                choosingIcon = true
            } label: {
                LabeledContent("Icon") {
                    HStack(spacing: Spacing.xs) {
                        CategoryGlyph(categoryID: category.id, iconKey: shown.icon, name: shown.name, color: shown.color)
                        Text(categoryIconLabel(resolvedCategoryIconKey(shown.icon, name: shown.name)))
                            .foregroundStyle(.primary)
                    }
                }
            }
            .tint(.primary)
            .fieldError(saves.errors[.icon])

            VStack(alignment: .leading, spacing: Spacing.s) {
                Text("Color")
                CategoryColorPicker(selection: Binding(get: { shown.color }, set: { color in
                    if let color, color != shown.color || saves.errors[.color] != nil {
                        save(.color) { $0.color = color }
                    }
                }))
            }
            .fieldError(saves.errors[.color])

            Button {
                choosingOrder = true
            } label: {
                LabeledContent("Order") {
                    Text("\(shown.order)")
                        .monospacedDigit()
                        .foregroundStyle(.primary)
                }
            }
            .tint(.primary)
            .popover(isPresented: $choosingOrder) {
                ValuePopover(title: AppLanguage.text("Order"), text: String(shown.order), keyboard: .numbersAndPunctuation, confirm: AppLanguage.text("Save")) { raw in
                    guard let order = Int(raw.trimmingCharacters(in: .whitespaces)) else {
                        return AppLanguage.text("Enter a whole number.")
                    }
                    if order != shown.order || saves.errors[.order] != nil {
                        save(.order) { $0.order = order }
                    }
                    return nil
                }
            }
            .fieldError(saves.errors[.order])

            // Uses count reimbursements too, so the amount and the count are separate facts.
            LabeledContent(model.categoriesPeriod.title) {
                AmountText(sum)
                    .foregroundStyle(category.type == .income ? ExpensesTheme.income(for: scheme) : .secondary)
            }
            LabeledContent("Uses", value: category.usageCount.formatted(.number.locale(AppLanguage.locale)))

            if let archivedAt = category.archivedAt {
                LabeledContent("Archived", value: AppFormatters.shortDay(archivedAt))
            }
        }
        .expensesRowBackground()
    }

    // Every row is in this category, so rows draw its current icon and name.
    private func recentSection(_ shown: CategoryUpdateRequest) -> some View {
        Section {
            switch recent {
            case nil:
                Text("Loading…")
                    .foregroundStyle(.secondary)
            case .failure:
                Text("Unable to load transactions.")
                    .foregroundStyle(.secondary)
            case .success(let data) where data.items.isEmpty:
                Text("None")
                    .foregroundStyle(.secondary)
            case .success(let data):
                ForEach(data.items) { item in
                    NavigationLink {
                        TransactionDetailView(transactionID: item.id)
                    } label: {
                        LedgerRow(
                            title: item.title ?? AppLanguage.text("Untitled"),
                            detail: AppFormatters.bookingDay(item.date),
                            categoryID: categoryID,
                            iconKey: shown.icon,
                            categoryName: shown.name,
                            color: shown.color,
                            amountCents: item.netAmountCents,
                            income: item.type == "income",
                            reimbursement: LedgerRow.Reimbursement(item)
                        )
                    }
                    .navigationLinkIndicatorVisibility(.hidden)
                }
            }
        } header: {
            if case .success(let data) = recent, data.total > data.items.count {
                SectionLink(title: AppLanguage.text("Recent"), destination: AppLanguage.text("all \(data.total) transactions")) {
                    openTransactions(query)
                }
            } else {
                Text("Recent")
            }
        }
        .expensesRowBackground()
    }

    // MARK: Saving

    private func shown(_ category: CategoryListItem) -> CategoryUpdateRequest {
        saves.shown(CategoryUpdateRequest(category))
    }

    private func save(_ field: Field, _ change: @escaping (inout CategoryUpdateRequest) -> Void) {
        saves.save(field, stored: { category.map { CategoryUpdateRequest($0) } }, commit: { body in
            await model.updateCategory(id: categoryID, body: body) ? nil : model.lastError?.message ?? AppLanguage.text("Unable to save the change.")
        }, change)
    }

    private func commitName() {
        guard let category, category.name.lowercased() != Self.uncategorized else {
            return
        }
        let name = nameDraft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else {
            saves.errors[.name] = AppLanguage.text("Enter a category name.")
            return
        }
        nameDraft = name
        if name != shown(category).name || saves.errors[.name] != nil {
            save(.name) { $0.name = name }
        }
    }

    private func setArchived(_ archived: Bool) async {
        if !(await model.setCategoryArchived(id: categoryID, archived: archived)) {
            actionError = model.lastError?.message ?? (archived ? AppLanguage.text("Unable to archive the category.") : AppLanguage.text("Unable to restore the category."))
        }
    }
}
