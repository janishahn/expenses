import SwiftUI

private enum CategorySort: String, ListSortKey {
    case usage
    case name

    var id: Self { self }

    var title: String {
        self == .usage ? AppLanguage.text("Usage") : AppLanguage.text("Name")
    }

    var ascendingTitle: String {
        self == .usage ? AppLanguage.text("Least Used First") : AppLanguage.text("A to Z")
    }

    var descendingTitle: String {
        self == .usage ? AppLanguage.text("Most Used First") : AppLanguage.text("Z to A")
    }

    var startsAscending: Bool {
        self == .name
    }
}

/// Categories by type with their use in the period; archived ones last.
struct CategoriesView: View {
    @Environment(AppModel.self) private var model
    @State private var sort = ListSort(key: CategorySort.usage, ascending: false)
    @State private var adding = false
    @State private var loadFailed = false

    let openTransactions: (TransactionQuery) -> Void

    var body: some View {
        @Bindable var model = model
        List {
            if let categories = model.categories?.categories {
                if categories.isEmpty {
                    ContentUnavailableView {
                        Label("No categories yet", systemImage: "square.on.circle")
                    } actions: {
                        Button("Add Category") {
                            adding = true
                        }
                    }
                    .listRowBackground(Color.clear)
                } else {
                    let active = categories.filter { $0.archivedAt == nil }
                    band("Expenses", sorted(active.filter { $0.type == .expense }, by: sort))
                    band(AppLanguage.text("Income"), sorted(active.filter { $0.type == .income }, by: sort))
                    band(AppLanguage.text("Archived"), sorted(categories.filter { $0.archivedAt != nil }, by: ListSort(key: .name, ascending: true)))
                }
            } else if loadFailed {
                UnavailableStateSection(title: AppLanguage.text("Couldn't load categories"), systemImage: "exclamationmark.triangle", message: model.lastError?.message) {
                    loadFailed = !(await model.loadCategories())
                }
            } else {
                LoadingStateSection(title: AppLanguage.text("Loading categories"))
            }
        }
        .refreshable {
            loadFailed = !(await model.loadCategories())
        }
        .navigationTitle("Categories")
        .navigationSubtitle(model.categoriesPeriod.title)
        .expensesScreenStyle()
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                PeriodMenu(period: $model.categoriesPeriod)
                SortMenu(sort: $sort)
                Button("Add Category", systemImage: "plus") {
                    adding = true
                }
            }
        }
        .sheet(isPresented: $adding) {
            AddCategorySheet()
        }
        .task(id: model.categoriesPeriod) {
            loadFailed = !(await model.loadCategories())
        }
    }

    @ViewBuilder
    private func band(_ title: String, _ rows: [CategoryListItem]) -> some View {
        if !rows.isEmpty {
            Section {
                ForEach(rows) { category in
                    NavigationLink {
                        CategoryDetailView(categoryID: category.id, openTransactions: openTransactions)
                    } label: {
                        TrailingRow {
                            CategoryGlyph(categoryID: category.id, iconKey: category.icon, name: category.name, color: category.color)
                        } content: {
                            Text(category.name.categoryDisplayName)
                                .foregroundStyle(category.archivedAt == nil ? .primary : .secondary)
                        } trailing: {
                            Text(category.archivedAt.map { AppLanguage.text("Archived \(AppFormatters.shortDay($0))") } ?? usesText(category.usageCount))
                                .font(.subheadline)
                                .foregroundStyle(.secondary)
                        }
                    }
                    .navigationLinkIndicatorVisibility(.hidden)
                }
            } header: {
                HStack {
                    Text(title)
                    Spacer()
                    Text("\(rows.count)")
                        .monospacedDigit()
                }
            }
            .expensesRowBackground()
        }
    }

    private func sorted(_ rows: [CategoryListItem], by sort: ListSort<CategorySort>) -> [CategoryListItem] {
        rows.sorted { a, b in
            if sort.key == .usage, a.usageCount != b.usageCount {
                return sort.ascending ? a.usageCount < b.usageCount : a.usageCount > b.usageCount
            }
            let order = a.name.localizedCaseInsensitiveCompare(b.name)
            return sort.key == .name && !sort.ascending ? order == .orderedDescending : order == .orderedAscending
        }
    }
}

/// Adds a category: its type, name, icon and place in the order.
private struct AddCategorySheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @Environment(\.colorScheme) private var scheme

    @State private var type = TransactionKind.expense
    @State private var name = ""
    @State private var icon = defaultCategoryIconKey
    // Nil until chosen, so the server picks the color its categories of this type use least.
    @State private var color: Int?
    @State private var order = 0
    @State private var choosingIcon = false
    @State private var choosingOrder = false
    @State private var nameError: String?
    @State private var formError: String?
    @State private var saving = false
    @FocusState private var nameFocused: Bool

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: Spacing.xl) {
                    TextField("Name", text: $name)
                        .font(.title3)
                        .focused($nameFocused)
                        .submitLabel(.done)
                        .fieldError(nameError)

                    ChipFlow {
                        Button {
                            choosingIcon = true
                        } label: {
                            EntryChip(icon == defaultCategoryIconKey ? AppLanguage.text("Icon") : categoryIconLabel(icon), isSet: icon != defaultCategoryIconKey) {
                                Image(systemName: categorySymbolName(for: icon))
                            }
                        }
                        .accessibilityLabel("Icon")
                        .accessibilityValue(icon == defaultCategoryIconKey ? "" : categoryIconLabel(icon))

                        Button {
                            choosingOrder = true
                        } label: {
                            EntryChip(AppLanguage.text("Order \(order)"), systemImage: "list.number", isSet: order != 0)
                        }
                        .popover(isPresented: $choosingOrder) {
                            ValuePopover(title: AppLanguage.text("Order"), text: String(order), keyboard: .numbersAndPunctuation, confirm: AppLanguage.text("Done")) { raw in
                                guard let value = Int(raw.trimmingCharacters(in: .whitespaces)) else {
                                    return AppLanguage.text("Enter a whole number.")
                                }
                                order = value
                                return nil
                            }
                        }
                    }
                    .buttonStyle(.plain)

                    CategoryColorPicker(selection: $color)
                        .accessibilityElement(children: .contain)
                        .accessibilityLabel("Color")

                    if let formError {
                        FieldError(formError)
                    }
                }
                .padding(Spacing.xl)
            }
            .scrollDismissesKeyboard(.interactively)
            .background(ExpensesTheme.surface(for: scheme))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    DiscardButton(hasChanges: hasInput)
                }
                ToolbarItem(placement: .principal) {
                    Picker("Type", selection: $type) {
                        Text("Expense").tag(TransactionKind.expense)
                        Text("Income").tag(TransactionKind.income)
                    }
                    .pickerStyle(.segmented)
                    .fixedSize()
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Add", role: .confirm) {
                        Task { await submit() }
                    }
                    .disabled(saving)
                }
            }
            .sheet(isPresented: $choosingIcon) {
                IconPickerSheet(selected: icon) { icon = $0 }
            }
        }
        .interactiveDismissDisabled(hasInput || saving)
        .task {
            nameFocused = true
        }
    }

    private var hasInput: Bool {
        !name.isEmpty || icon != defaultCategoryIconKey || color != nil || order != 0
    }

    private func submit() async {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        nameError = trimmed.isEmpty ? AppLanguage.text("Enter a category name.") : nil
        formError = nil
        guard !trimmed.isEmpty else {
            return
        }
        saving = true
        defer { saving = false }
        if await model.createCategory(CategoryCreateRequest(name: trimmed, type: type, icon: icon, color: color, order: order)) {
            dismiss()
        } else {
            formError = model.lastError?.message ?? AppLanguage.text("Unable to create category.")
        }
    }
}
