import SwiftUI

private enum TagSort: String, ListSortKey {
    case spent
    case usage
    case name
    case created

    var id: Self { self }

    var title: String {
        switch self {
        case .spent:
            AppLanguage.text("Spent")
        case .usage:
            AppLanguage.text("Usage")
        case .name:
            AppLanguage.text("Name")
        case .created:
            AppLanguage.text("Date Created")
        }
    }

    var ascendingTitle: String {
        switch self {
        case .spent:
            AppLanguage.text("Lowest First")
        case .usage:
            AppLanguage.text("Least Used First")
        case .name:
            AppLanguage.text("A to Z")
        case .created:
            AppLanguage.text("Oldest First")
        }
    }

    var descendingTitle: String {
        switch self {
        case .spent:
            AppLanguage.text("Highest First")
        case .usage:
            AppLanguage.text("Most Used First")
        case .name:
            AppLanguage.text("Z to A")
        case .created:
            AppLanguage.text("Newest First")
        }
    }

    var startsAscending: Bool {
        self == .name || self == .created
    }
}

/// "1 Nov – 30 Nov 2026" for a tag's auto-add days.
func autoAddRange(_ period: TagAutoAttachPeriod) -> String {
    (ruleDay(period.start)..<ruleDay(period.end)).formatted(Date.IntervalFormatStyle(timeZone: .gmt).day().month(.abbreviated).year())
}

/// The auto-add days, worded by whether today is before, inside or after them: "Until 12 Dec",
/// "From 28 Nov to 12 Dec", "10 – 24 Jul 2026".
func autoAddPhrase(_ period: TagAutoAttachPeriod) -> String {
    let today = AppFormatters.isoDay(.now)
    let start = AppFormatters.shortDay(AppFormatters.localDay(ruleDay(period.start)))
    let end = AppFormatters.shortDay(AppFormatters.localDay(ruleDay(period.end)))
    if today < period.start {
        return AppLanguage.text("From \(start) to \(end)")
    }
    if today > period.end {
        // "10 – 24 Jul 2026"; the first day drops its month when both share it.
        let first = ruleDay(period.start), last = ruleDay(period.end)
        let style = Date.FormatStyle(locale: AppFormatters.displayLocale, timeZone: .gmt)
        let sameMonth = period.start.prefix(7) == period.end.prefix(7)
        let sameYear = period.start.prefix(4) == period.end.prefix(4)
        let from = first.formatted(sameMonth ? style.day() : sameYear ? style.day().month(.abbreviated) : style.day().month(.abbreviated).year())
        return "\(from) – \(last.formatted(style.day().month(.abbreviated).year()))"
    }
    return AppLanguage.text("Until \(end)")
}

/// Tags with their spending and use in the period; archived ones last.
struct TagsView: View {
    @Environment(AppModel.self) private var model
    @State private var sort = ListSort(key: TagSort.spent, ascending: false)
    @State private var adding = false
    @State private var loadFailed = false

    let openTransactions: (TransactionQuery) -> Void

    var body: some View {
        @Bindable var model = model
        List {
            if let tags = model.tags?.tags {
                if tags.isEmpty {
                    ContentUnavailableView {
                        Label("No tags yet", systemImage: "tag")
                    } actions: {
                        Button("Add Tag") {
                            adding = true
                        }
                    }
                    .listRowBackground(Color.clear)
                } else {
                    band(AppLanguage.text("Active"), sorted(tags.filter { $0.archivedAt == nil }, by: sort))
                    band(AppLanguage.text("Archived"), sorted(tags.filter { $0.archivedAt != nil }, by: ListSort(key: .name, ascending: true)))
                }
            } else if loadFailed {
                UnavailableStateSection(title: AppLanguage.text("Couldn't load tags"), systemImage: "exclamationmark.triangle", message: model.lastError?.message) {
                    loadFailed = !(await model.loadTags())
                }
            } else {
                LoadingStateSection(title: AppLanguage.text("Loading tags"))
            }
        }
        .refreshable {
            loadFailed = !(await model.loadTags())
        }
        .navigationTitle("Tags")
        .navigationSubtitle(model.tagsPeriod.title)
        .expensesScreenStyle()
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                PeriodMenu(period: $model.tagsPeriod)
                SortMenu(sort: $sort)
                Button("Add Tag", systemImage: "plus") {
                    adding = true
                }
            }
        }
        .sheet(isPresented: $adding) {
            AddTagSheet()
        }
        .task(id: model.tagsPeriod) {
            loadFailed = !(await model.loadTags())
        }
    }

    @ViewBuilder
    private func band(_ title: String, _ rows: [TagRow]) -> some View {
        if !rows.isEmpty {
            Section {
                ForEach(rows) { tag in
                    NavigationLink {
                        TagDetailView(tagID: tag.id, openTransactions: openTransactions)
                    } label: {
                        TagListRow(tag: tag)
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

    private func sorted(_ rows: [TagRow], by sort: ListSort<TagSort>) -> [TagRow] {
        rows.sorted { a, b in
            let order: ComparisonResult = switch sort.key {
            case .spent:
                a.expenseCents == b.expenseCents ? .orderedSame : a.expenseCents < b.expenseCents ? .orderedAscending : .orderedDescending
            case .usage:
                a.usageCount == b.usageCount ? .orderedSame : a.usageCount < b.usageCount ? .orderedAscending : .orderedDescending
            case .created:
                a.createdAt == b.createdAt ? .orderedSame : a.createdAt < b.createdAt ? .orderedAscending : .orderedDescending
            case .name:
                a.name.localizedCaseInsensitiveCompare(b.name)
            }
            if order == .orderedSame {
                return a.name.localizedCaseInsensitiveCompare(b.name) == .orderedAscending
            }
            return sort.ascending ? order == .orderedAscending : order == .orderedDescending
        }
    }
}

/// A tag in the list: its name and state, its use, and what it spent or earned.
private struct TagListRow: View {
    @Environment(\.colorScheme) private var scheme
    @Environment(\.dynamicTypeSize) private var typeSize

    let tag: TagRow

    /// Auto-add now or later; an ended window or an archived tag shows no marker.
    private var autoAdd: TagAutoAttachPeriod? {
        guard tag.archivedAt == nil, let period = tag.autoAttachPeriod, AppFormatters.isoDay(.now) <= period.end else { return nil }
        return period
    }

    var body: some View {
        TrailingRow {
            Image(systemName: "tag")
                .font(.callout)
                .foregroundStyle(.secondary)
                .overlay(alignment: .bottomTrailing) {
                    if autoAdd != nil {
                        // A small clock on the tag's corner marks a tag that adds itself.
                        Image(systemName: "clock.fill")
                            .font(.caption2.weight(.bold))
                            .imageScale(.small)
                            .foregroundStyle(.secondary)
                            .background(Circle().fill(ExpensesTheme.surface(for: scheme)))
                            .offset(x: 5, y: 4)
                            .accessibilityHidden(true)
                    }
                }
                .glyphColumn()
                // One element, so VoiceOver reads the auto-add phrase once.
                .accessibilityElement(children: .ignore)
                .accessibilityHidden(autoAdd == nil)
                .accessibilityLabel(autoAdd.map { period in
                    let phrase = autoAddPhrase(period)
                    return "Auto-add \(phrase.prefix(1).lowercased())\(phrase.dropFirst())"
                } ?? "")
        } content: {
            VStack(alignment: .leading, spacing: Spacing.xxs) {
                HStack(spacing: Spacing.s) {
                    Text(tag.name)
                        .foregroundStyle(tag.archivedAt == nil ? .primary : .secondary)
                    if tag.isHiddenFromBudget {
                        Image(systemName: "nosign")
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                            .accessibilityLabel("Excluded from budgets")
                    }
                }
                Text(usesText(tag.usageCount))
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            }
        } trailing: {
            VStack(alignment: typeSize.isAccessibilitySize ? .leading : .trailing, spacing: Spacing.xxs) {
                if tag.expenseCents == 0 && tag.incomeCents > 0 {
                    AmountText(tag.incomeCents, signed: true)
                        .foregroundStyle(ExpensesTheme.income(for: scheme))
                } else {
                    AmountText(tag.expenseCents)
                    if tag.incomeCents > 0 {
                        AmountText(tag.incomeCents, signed: true)
                            .font(.subheadline)
                            .foregroundStyle(ExpensesTheme.income(for: scheme))
                    }
                }
            }
        }
        .contentShape(Rectangle())
    }
}

/// The days a tag joins new transactions on its own. Days are local, as the pickers
/// show them.
struct AutoAddPopover: View {
    @Environment(\.dismiss) private var dismiss
    @State private var start: Date
    @State private var end: Date
    @State private var error: String?

    let confirm: String
    let onTurnOff: (() -> Void)?
    let onDone: (TagAutoAttachPeriod) -> Void

    init(period: TagAutoAttachPeriod?, confirm: String, onTurnOff: (() -> Void)?, onDone: @escaping (TagAutoAttachPeriod) -> Void) {
        _start = State(initialValue: period.map { AppFormatters.localDay(ruleDay($0.start)) } ?? .now)
        _end = State(initialValue: period.map { AppFormatters.localDay(ruleDay($0.end)) } ?? .now)
        self.confirm = confirm
        self.onTurnOff = onTurnOff
        self.onDone = onDone
    }

    var body: some View {
        PopoverForm(title: nil, confirm: confirm, action: save) {
            DatePicker("From", selection: $start, displayedComponents: .date)
            DatePicker("Until", selection: $end, displayedComponents: .date)
            if let error {
                FieldError(error)
            }
        } secondary: {
            if let onTurnOff {
                Button("Turn Off") {
                    onTurnOff()
                    dismiss()
                }
            }
        }
    }

    private func save() {
        let period = TagAutoAttachPeriod(start: AppFormatters.isoDay(start), end: AppFormatters.isoDay(end))
        guard period.end >= period.start else {
            error = AppLanguage.text("The end must not be before the start.")
            return
        }
        onDone(period)
        dismiss()
    }
}

/// Adds a tag: its name, whether it counts in budgets and filter menus, and days it
/// joins new transactions.
private struct AddTagSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @Environment(\.colorScheme) private var scheme

    @State private var name = ""
    @State private var excluded = false
    @State private var hiddenFromFilters = false
    @State private var autoAdd: TagAutoAttachPeriod?
    @State private var choosingAutoAdd = false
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
                            excluded.toggle()
                        } label: {
                            EntryChip(AppLanguage.text("Exclude from budgets"), systemImage: "nosign", isSet: excluded)
                        }
                        .accessibilityAddTraits(excluded ? .isSelected : [])

                        Button {
                            hiddenFromFilters.toggle()
                        } label: {
                            EntryChip(AppLanguage.text("Hide from filters"), systemImage: "line.3.horizontal.decrease", isSet: hiddenFromFilters)
                        }
                        .accessibilityAddTraits(hiddenFromFilters ? .isSelected : [])

                        Button {
                            choosingAutoAdd = true
                        } label: {
                            EntryChip(autoAdd.map { "Auto-add \(autoAddRange($0))" } ?? "Auto-add", systemImage: "calendar", isSet: autoAdd != nil)
                        }
                        .popover(isPresented: $choosingAutoAdd) {
                            AutoAddPopover(period: autoAdd, confirm: AppLanguage.text("Done"), onTurnOff: autoAdd == nil ? nil : { autoAdd = nil }) {
                                autoAdd = $0
                            }
                        }
                    }
                    .buttonStyle(.plain)

                    if let formError {
                        FieldError(formError)
                    }
                }
                .padding(Spacing.xl)
            }
            .scrollDismissesKeyboard(.interactively)
            .background(ExpensesTheme.surface(for: scheme))
            .navigationTitle("New Tag")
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
        }
        .interactiveDismissDisabled(hasInput || saving)
        .task {
            nameFocused = true
        }
    }

    private var hasInput: Bool {
        !name.isEmpty || excluded || hiddenFromFilters || autoAdd != nil
    }

    private func submit() async {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        nameError = trimmed.isEmpty ? AppLanguage.text("Enter a tag name.") : nil
        formError = nil
        guard !trimmed.isEmpty else {
            return
        }
        saving = true
        defer { saving = false }
        let body = TagMutationRequest(
            name: trimmed,
            color: nil,
            isHiddenFromBudget: excluded,
            isHiddenFromFilters: hiddenFromFilters,
            autoAttachPeriod: autoAdd
        )
        if await model.saveTag(id: nil, body: body) {
            dismiss()
        } else {
            formError = model.lastError?.message ?? AppLanguage.text("Unable to create tag.")
        }
    }
}
