// Owner: A
import SwiftUI

/// Sets the ETF the return compares with by its ISIN, for one the Compare With menu doesn't
/// offer. The server fetches its prices back to the first booking after it answers.
struct OverviewCompareSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss

    @State private var current: Result<PortfolioPreferences, APIErrorInfo>?
    @State private var isin = ""
    @State private var isinError: String?
    @State private var formError: String?
    @State private var working = false
    @State private var committed = 0

    var body: some View {
        NavigationStack {
            Form {
                switch current {
                case nil:
                    LoadingStateSection(title: AppLanguage.text("Loading the comparison"))
                case .failure(let error):
                    UnavailableStateSection(title: AppLanguage.text("Couldn't load the comparison"), systemImage: "exclamationmark.triangle", message: error.message) {
                        await load()
                    }
                case .success:
                    Section {
                        TextField("IE00B4L5Y983", text: $isin)
                            .textInputAutocapitalization(.characters)
                            .autocorrectionDisabled()
                            .accessibilityLabel("ISIN")
                            .onChange(of: isin) {
                                isinError = nil
                            }
                            .fieldError(isinError)
                    } header: {
                        HStack(spacing: Spacing.s) {
                            Text("ISIN")
                            InfoButton(AppLanguage.text("About the comparison"), text: Glossary.comparison)
                        }
                    }
                    .expensesRowBackground()

                    if let formError {
                        FieldError(formError)
                            .listRowBackground(Color.clear)
                    }
                }
            }
            .expensesScreenStyle()
            .navigationTitle("Compare With")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel", role: .cancel) {
                        dismiss()
                    }
                    .disabled(working)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save", role: .confirm) {
                        Task { await save() }
                    }
                    .disabled(working || (try? current?.get()) == nil)
                }
            }
        }
        .interactiveDismissDisabled(working)
        .sensoryFeedback(.success, trigger: committed)
        .task {
            await load()
        }
    }

    private func load() async {
        let result = await model.chart { try await $0.portfolioPreferences(token: $1) }
        guard !Task.isCancelled else {
            return
        }
        current = result
        // A comparison set by its ISIN starts the field; a preset's is in the menu.
        if case .success(let preferences) = result, let benchmark = preferences.benchmark,
           !BenchmarkPreset.all.contains(where: { $0.isin == benchmark.isin }) {
            isin = benchmark.isin
        }
    }

    private func save() async {
        let benchmark = isin.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        guard !benchmark.isEmpty else {
            isinError = AppLanguage.text("Enter an ISIN.")
            return
        }
        formError = nil
        working = true
        defer { working = false }
        switch await model.savePreferences(PortfolioPreferencesUpdate(benchmarkISIN: .set(benchmark))) {
        case .success:
            committed += 1
            dismiss()
        case .failure(let error):
            formError = error.message
        }
    }
}

/// One target share per tag, together at most 100 %.
struct OverviewTargetsSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss

    let tags: [String]
    let targets: [PortfolioTagTarget]

    // Edited fields; the others show the saved target.
    @State private var drafts: [String: String] = [:]
    @State private var formError: String?
    @State private var working = false
    @State private var committed = 0

    var body: some View {
        let parsed = tags.map { tag in (tag: tag, bp: parse(draft(tag))) }
        let total = parsed.reduce(0) { $0 + ($1.bp ?? 0) }
        let invalid = parsed.contains { $0.bp == nil || $0.bp! > 10_000 }
        NavigationStack {
            Form {
                Section {
                    ForEach(tags, id: \.self) { tag in
                        let bp = parse(draft(tag))
                        HStack(spacing: Spacing.s) {
                            Text(tag)
                                .lineLimit(2)
                            Spacer(minLength: Spacing.m)
                            TextField("0", text: Binding(get: { draft(tag) }, set: { drafts[tag] = $0 }))
                                .keyboardType(.decimalPad)
                                .multilineTextAlignment(.trailing)
                                .monospacedDigit()
                                .fixedSize()
                                .accessibilityLabel("\(tag) target")
                            Text("%")
                                .foregroundStyle(.secondary)
                                .accessibilityHidden(true)
                        }
                        .fieldError(bp == nil || bp! > 10_000 ? AppLanguage.text("Enter a share from 0 to 100") : nil)
                    }
                    LabeledContent("Total") {
                        Text(AppFormatters.percent(Double(total) / 10_000))
                            .monospacedDigit()
                    }
                } footer: {
                    if total > 10_000 {
                        FieldError(AppLanguage.text("Targets add up to more than 100 %"))
                    }
                }
                .expensesRowBackground()

                if let formError {
                    FieldError(formError)
                        .listRowBackground(Color.clear)
                }
            }
            .expensesScreenStyle()
            .scrollDismissesKeyboard(.interactively)
            .navigationTitle("Targets")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    DiscardButton(hasChanges: !drafts.isEmpty)
                        .disabled(working)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save", role: .confirm) {
                        Task { await save(parsed) }
                    }
                    .disabled(working || drafts.isEmpty || invalid || total > 10_000)
                }
            }
        }
        .interactiveDismissDisabled(!drafts.isEmpty || working)
        .sensoryFeedback(.success, trigger: committed)
    }

    private func draft(_ tag: String) -> String {
        drafts[tag] ?? AppFormatters.scaledInput(targets.first { $0.tag == tag }?.targetBP ?? 0, places: 2)
    }

    // A percent with up to two decimals as basis points; an empty field is no target.
    private func parse(_ text: String) -> Int? {
        text.trimmingCharacters(in: .whitespaces).isEmpty ? 0 : AppFormatters.parseScaled(text, places: 2)
    }

    private func save(_ parsed: [(tag: String, bp: Int?)]) async {
        formError = nil
        working = true
        defer { working = false }
        let targets = parsed.compactMap { entry in entry.bp.flatMap { $0 > 0 ? PortfolioTagTarget(tag: entry.tag, targetBP: $0) : nil } }
        switch await model.portfolioWrite({ try await $0.replacePortfolioTagTargets(targets, token: $1) }) {
        case .success:
            committed += 1
            dismiss()
        case .failure(let error):
            formError = error.message
        }
    }
}

/// Every month's or year's gain and time-weighted return, newest first.
struct OverviewReturnsList: View {
    let route: OverviewReturnsRoute

    var body: some View {
        List {
            Section {
                ForEach(Array(route.periods.enumerated().reversed()), id: \.offset) { index, period in
                    // The latest period is in progress.
                    let title = index == route.periods.count - 1 ? AppLanguage.text("\(overviewPeriodTitle(period)) so far") : overviewPeriodTitle(period)
                    TrailingRow {
                        EmptyView()
                    } content: {
                        Text(title)
                    } trailing: {
                        GainText(period.gainCents)
                    } below: {
                        Group {
                            if let ttwror = period.ttwror {
                                PercentChangeText(ttwror)
                            } else {
                                Text("–")
                            }
                        }
                        .font(.subheadline)
                    }
                    .accessibilityElement(children: .combine)
                }
            }
            .expensesRowBackground()
        }
        .navigationTitle(route.by == .month ? AppLanguage.text("Returns by Month") : AppLanguage.text("Returns by Year"))
        .navigationBarTitleDisplayMode(.inline)
        .expensesScreenStyle()
    }
}

// MARK: - CFDs

enum CfdSheetMode: Identifiable, Hashable {
    case add
    case edit(PortfolioCfd)

    var id: Int {
        switch self {
        case .add: 0
        case .edit(let cfd): cfd.id
        }
    }
}

enum CfdFeeSheetMode: Identifiable, Hashable {
    case add
    case view(PortfolioCfdFee)

    var id: Int {
        switch self {
        case .add: 0
        case .view(let fee): fee.id
        }
    }
}

/// Adds a CFD with the figures the broker shows, or changes, closes, or deletes one.
struct CfdSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss

    let depotID: Int
    let mode: CfdSheetMode

    // Currencies a margin can be kept in; each needs a rate to euros on Yahoo.
    private static let marginCurrencies = ["USD", "EUR", "GBP", "CHF"]

    private struct Fields: Equatable {
        var symbol = ""
        var direction = CfdDirection.long
        var units = ""
        var openPrice = ""
        // Days are local noon, as the date pickers show them.
        var openedOn = PortfolioDay.toLocal(PortfolioDay.today)
        var margin = ""
        var marginCurrency = "USD"
        var closed = false
        var closedOn = PortfolioDay.toLocal(PortfolioDay.today)
        var closePrice = ""
    }

    private enum Field {
        case symbol
        case units
        case openPrice
        case margin
        case closePrice
    }

    private let initial: Fields
    @State private var fields: Fields
    // The symbol the underlying was looked up for, once a new one is entered; an edited CFD's
    // own symbol needs no lookup.
    @State private var checked = ""
    @State private var lookup: Result<PortfolioMarketSeriesLookup, APIErrorInfo>?
    @State private var errors: [Field: String] = [:]
    @State private var formError: String?
    @State private var saving = false
    @State private var confirmingDelete = false
    @State private var committed = 0
    @FocusState private var symbolFocused: Bool

    init(depotID: Int, mode: CfdSheetMode) {
        self.depotID = depotID
        self.mode = mode
        var fields = Fields()
        if case .edit(let cfd) = mode {
            fields.symbol = cfd.series.symbol
            fields.direction = cfd.direction
            fields.units = AppFormatters.scaledInput(cfd.unitsE8, places: 8)
            fields.openPrice = AppFormatters.scaledInput(cfd.openPriceMicros, places: 6)
            fields.openedOn = PortfolioDay.toLocal(cfd.openedOn)
            fields.margin = AppFormatters.amountInput(cfd.marginCents)
            fields.marginCurrency = cfd.marginCurrency
            if let closedOn = cfd.closedOn, let closePrice = cfd.closePriceMicros {
                fields.closed = true
                fields.closedOn = PortfolioDay.toLocal(closedOn)
                fields.closePrice = AppFormatters.scaledInput(closePrice, places: 6)
            }
        }
        initial = fields
        _fields = State(initialValue: fields)
    }

    private var cfd: PortfolioCfd? {
        if case .edit(let cfd) = mode {
            return cfd
        }
        return nil
    }

    private var hasChanges: Bool {
        fields != initial
    }

    // The underlying's currency, which its prices are in.
    private var currency: String? {
        (try? lookup?.get())?.currency ?? cfd?.series.currency
    }

    private var today: Date {
        PortfolioDay.toLocal(PortfolioDay.today)
    }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    LabeledContent("Yahoo symbol") {
                        TextField("Yahoo symbol", text: $fields.symbol, prompt: Text(verbatim: "BTC-USD"))
                            .textInputAutocapitalization(.characters)
                            .autocorrectionDisabled()
                            .multilineTextAlignment(.trailing)
                            .submitLabel(.done)
                            .focused($symbolFocused)
                            .onSubmit(check)
                            .onChange(of: fields.symbol) {
                                errors[.symbol] = nil
                                if fields.symbol.count > 32 {
                                    fields.symbol = String(fields.symbol.prefix(32))
                                }
                            }
                    }
                    .fieldError(errors[.symbol] ?? lookupError)
                    LabeledContent("Underlying") {
                        underlying
                    }
                    if let price = shownPrice {
                        LabeledContent("Price") {
                            PriceText(price.micros, currency: price.currency)
                        }
                    }
                }
                .expensesRowBackground()

                Section {
                    LabeledContent("Position") {
                        Picker("Position", selection: $fields.direction) {
                            ForEach(CfdDirection.allCases, id: \.self) { direction in
                                Text(direction.label).tag(direction)
                            }
                        }
                        .pickerStyle(.segmented)
                        .fixedSize()
                    }
                    numberField("Units", text: $fields.units, prompt: "9,72167", unit: nil, field: .units)
                    numberField("Opening price", text: $fields.openPrice, prompt: "411,45", unit: currency.map(AppFormatters.currencySymbol), field: .openPrice)
                    DatePicker("Opened on", selection: $fields.openedOn, in: ...today, displayedComponents: .date)
                        .environment(\.locale, AppFormatters.displayLocale)
                    numberField("Margin", text: $fields.margin, prompt: "1 999,98", unit: AppFormatters.currencySymbol(fields.marginCurrency), field: .margin)
                    Picker("Margin currency", selection: $fields.marginCurrency) {
                        ForEach(Self.marginCurrencies, id: \.self) { code in
                            Text(code).tag(code)
                        }
                    }
                }
                .expensesRowBackground()

                Section {
                    Toggle("Closed", isOn: $fields.closed.animation())
                    if fields.closed {
                        DatePicker("Closed on", selection: $fields.closedOn, in: fields.openedOn...max(fields.openedOn, today), displayedComponents: .date)
                            .environment(\.locale, AppFormatters.displayLocale)
                        numberField("Close price", text: $fields.closePrice, prompt: "444,98", unit: currency.map(AppFormatters.currencySymbol), field: .closePrice)
                    }
                }
                .expensesRowBackground()

                if cfd != nil {
                    Section {
                        Button("Delete CFD", role: .destructive) {
                            confirmingDelete = true
                        }
                        .disabled(saving)
                    }
                    .expensesRowBackground()
                }

                if let formError {
                    FieldError(formError)
                        .listRowBackground(Color.clear)
                }
            }
            .scrollDismissesKeyboard(.interactively)
            .expensesScreenStyle()
            .navigationTitle(cfd == nil ? AppLanguage.text("Add CFD") : AppLanguage.text("Edit CFD"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    DiscardButton(hasChanges: hasChanges)
                        .disabled(saving)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(saving ? AppLanguage.text("Checking…") : AppLanguage.text("Save"), role: .confirm) {
                        Task { await save() }
                    }
                    .disabled(saving)
                }
            }
            .alert("Delete this CFD?", isPresented: $confirmingDelete) {
                Button("Cancel", role: .cancel) {}
                Button("Delete", role: .destructive) {
                    Task { await delete() }
                }
            } message: {
                Text("This cannot be undone.")
            }
        }
        .interactiveDismissDisabled(hasChanges || saving)
        .sensoryFeedback(.success, trigger: committed)
        .onChange(of: symbolFocused) {
            if !symbolFocused {
                check()
            }
        }
        .task(id: checked) {
            await lookUp()
        }
    }

    @ViewBuilder
    private var underlying: some View {
        switch lookup {
        case .success(let found):
            Text(found.name ?? found.symbol)
                .multilineTextAlignment(.trailing)
        case nil where !checked.isEmpty:
            Text("Looking up")
                .foregroundStyle(.secondary)
        case nil where cfd != nil:
            Text(cfd?.series.displayName ?? "")
                .multilineTextAlignment(.trailing)
        default:
            Text("–")
                .foregroundStyle(.secondary)
        }
    }

    // The looked-up underlying's latest close, or an edited CFD's own price.
    private var shownPrice: (micros: Int, currency: String)? {
        if case .success(let found) = lookup {
            return (found.priceMicros, found.currency)
        }
        if checked.isEmpty, let cfd, let micros = cfd.priceMicros {
            return (micros, cfd.series.currency)
        }
        return nil
    }

    private var lookupError: String? {
        if case .failure(let error) = lookup {
            return error.message
        }
        return nil
    }

    private func numberField(_ title: LocalizedStringKey, text: Binding<String>, prompt: String, unit: String?, field: Field) -> some View {
        LabeledContent(title) {
            HStack(spacing: Spacing.xs) {
                TextField(title, text: text, prompt: Text(verbatim: prompt))
                    .keyboardType(.decimalPad)
                    .multilineTextAlignment(.trailing)
                    .monospacedDigit()
                    .onChange(of: text.wrappedValue) {
                        errors[field] = nil
                    }
                if let unit {
                    Text(verbatim: unit)
                        .foregroundStyle(.secondary)
                        .accessibilityHidden(true)
                }
            }
        }
        .fieldError(errors[field])
    }

    private func check() {
        let symbol = fields.symbol.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        checked = symbol == cfd?.series.symbol ? "" : symbol
    }

    private func lookUp() async {
        let symbol = checked
        lookup = nil
        guard !symbol.isEmpty else {
            return
        }
        let result = await model.chart { try await $0.lookupCfdUnderlying(symbol: symbol, token: $1) }
        if !Task.isCancelled, symbol == checked {
            lookup = result
        }
    }

    private func save() async {
        let symbol = fields.symbol.trimmingCharacters(in: .whitespacesAndNewlines)
        let units = AppFormatters.parseScaled(fields.units, places: 8)
        let openPrice = AppFormatters.parseScaled(fields.openPrice, places: 6)
        let margin = AppFormatters.parseScaled(fields.margin, places: 2)
        let closePrice = fields.closed ? AppFormatters.parseScaled(fields.closePrice, places: 6) : nil
        var errors: [Field: String] = [:]
        if symbol.isEmpty {
            errors[.symbol] = AppLanguage.text("Enter a Yahoo symbol, such as BTC-USD.")
        }
        if (units ?? 0) <= 0 {
            errors[.units] = AppLanguage.text("Enter the units above 0, such as 9,72167.")
        }
        if (openPrice ?? 0) <= 0 {
            errors[.openPrice] = AppLanguage.text("Enter a price above 0, such as 238,15.")
        }
        if (margin ?? 0) <= 0 {
            errors[.margin] = AppLanguage.text("Enter the margin above 0, such as 1 000,00.")
        }
        if fields.closed, (closePrice ?? 0) <= 0 {
            errors[.closePrice] = AppLanguage.text("Enter a price above 0, such as 238,15.")
        }
        self.errors = errors
        guard errors.isEmpty, let units, let openPrice, let margin else {
            return
        }
        let body = PortfolioCfdRequest(
            accountID: depotID,
            symbol: symbol,
            direction: fields.direction,
            unitsE8: units,
            openPriceMicros: openPrice,
            openedOn: PortfolioDay.iso(PortfolioDay.fromLocal(fields.openedOn)),
            marginCents: margin,
            marginCurrency: fields.marginCurrency,
            closedOn: fields.closed ? PortfolioDay.iso(PortfolioDay.fromLocal(fields.closedOn)) : nil,
            closePriceMicros: closePrice,
            note: cfd?.note
        )
        formError = nil
        saving = true
        defer { saving = false }
        let id = cfd?.id
        let result = await model.portfolioWrite { client, token in
            if let id {
                try await client.updatePortfolioCfd(id: id, body: body, token: token)
            } else {
                try await client.addPortfolioCfd(body, token: token)
            }
        }
        switch result {
        case .success:
            committed += 1
            dismiss()
        case .failure(let error):
            formError = error.message
        }
    }

    private func delete() async {
        guard let id = cfd?.id else {
            return
        }
        formError = nil
        saving = true
        defer { saving = false }
        switch await model.portfolioWrite({ try await $0.deletePortfolioCfd(id: id, token: $1) }) {
        case .success:
            committed += 1
            dismiss()
        case .failure(let error):
            formError = error.message
        }
    }
}

/// A charge on the depot's CFDs of one underlying, such as overnight financing, as the broker
/// reports it. A booked fee can only be deleted.
struct CfdFeeSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss

    let depotID: Int
    let cfds: [PortfolioCfd]
    let fee: PortfolioCfdFee?

    @State private var symbol = ""
    @State private var day = PortfolioDay.toLocal(PortfolioDay.today)
    @State private var amount = ""
    @State private var amountError: String?
    @State private var formError: String?
    @State private var saving = false
    @State private var confirmingDelete = false
    @State private var committed = 0
    @FocusState private var amountFocused: Bool

    // Each underlying once, by its symbol.
    private var underlyings: [PortfolioMarketSeries] {
        var seen = Set<String>()
        return cfds.map(\.series).filter { seen.insert($0.symbol).inserted }
    }

    var body: some View {
        NavigationStack {
            Form {
                if let fee {
                    Section {
                        LabeledContent("Underlying", value: fee.series.displayName)
                        LabeledContent("Date", value: AppFormatters.portfolioShortDate(fee.chargedOn))
                        LabeledContent("Amount") {
                            AmountText(-fee.amountCents)
                        }
                    }
                    .expensesRowBackground()
                    Section {
                        Button("Delete Fee", role: .destructive) {
                            confirmingDelete = true
                        }
                        .disabled(saving)
                    }
                    .expensesRowBackground()
                } else {
                    Section {
                        Picker("Underlying", selection: $symbol) {
                            ForEach(underlyings, id: \.symbol) { series in
                                Text(series.displayName).tag(series.symbol)
                            }
                        }
                        DatePicker("Date", selection: $day, in: ...PortfolioDay.toLocal(PortfolioDay.today), displayedComponents: .date)
                            .environment(\.locale, AppFormatters.displayLocale)
                        LabeledContent("Amount") {
                            HStack(spacing: Spacing.xs) {
                                TextField("Amount", text: $amount, prompt: Text(verbatim: "27,78"))
                                    .keyboardType(.decimalPad)
                                    .multilineTextAlignment(.trailing)
                                    .monospacedDigit()
                                    .focused($amountFocused)
                                    .onChange(of: amount) {
                                        amountError = nil
                                    }
                                Text("€")
                                    .foregroundStyle(.secondary)
                                    .accessibilityHidden(true)
                            }
                        }
                        .fieldError(amountError)
                    }
                    .expensesRowBackground()
                }

                if let formError {
                    FieldError(formError)
                        .listRowBackground(Color.clear)
                }
            }
            .scrollDismissesKeyboard(.interactively)
            .expensesScreenStyle()
            .navigationTitle(fee == nil ? AppLanguage.text("Add Fee") : AppLanguage.text("CFD Fee"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                if fee == nil {
                    ToolbarItem(placement: .cancellationAction) {
                        DiscardButton(hasChanges: !amount.isEmpty)
                            .disabled(saving)
                    }
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Add", role: .confirm) {
                            Task { await save() }
                        }
                        .disabled(saving || symbol.isEmpty)
                    }
                } else {
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Done", role: .confirm) {
                            dismiss()
                        }
                        .disabled(saving)
                    }
                }
            }
            .alert("Delete this fee?", isPresented: $confirmingDelete) {
                Button("Cancel", role: .cancel) {}
                Button("Delete", role: .destructive) {
                    Task { await delete() }
                }
            } message: {
                Text("This cannot be undone.")
            }
        }
        .presentationDetents([.medium, .large])
        .interactiveDismissDisabled(!amount.isEmpty || saving)
        .sensoryFeedback(.success, trigger: committed)
        .onAppear {
            if fee == nil {
                symbol = underlyings.first?.symbol ?? ""
                amountFocused = true
            }
        }
    }

    private func save() async {
        guard let cents = AppFormatters.parseScaled(amount, places: 2), cents > 0 else {
            amountError = AppLanguage.text("Enter the fee above 0, such as 27,78.")
            return
        }
        formError = nil
        saving = true
        defer { saving = false }
        let body = PortfolioCfdFeeRequest(accountID: depotID, symbol: symbol, chargedOn: PortfolioDay.iso(PortfolioDay.fromLocal(day)), amountCents: cents)
        switch await model.portfolioWrite({ try await $0.addPortfolioCfdFee(body, token: $1) }) {
        case .success:
            committed += 1
            dismiss()
        case .failure(let error):
            formError = error.message
        }
    }

    private func delete() async {
        guard let id = fee?.id else {
            return
        }
        formError = nil
        saving = true
        defer { saving = false }
        switch await model.portfolioWrite({ try await $0.deletePortfolioCfdFee(id: id, token: $1) }) {
        case .success:
            committed += 1
            dismiss()
        case .failure(let error):
            formError = error.message
        }
    }
}
