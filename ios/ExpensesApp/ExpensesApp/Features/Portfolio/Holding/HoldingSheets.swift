import SwiftUI

struct ManualPriceSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss

    let instrument: PortfolioInstrument
    let lastPriceMicros: Int?

    @State private var day = PortfolioDay.toLocal(PortfolioDay.today)
    @State private var price = ""
    @State private var priceError: String?
    @State private var formError: String?
    @State private var saving = false
    @State private var committed = 0
    @FocusState private var priceFocused: Bool

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    DatePicker("Date", selection: $day, in: ...PortfolioDay.toLocal(PortfolioDay.today), displayedComponents: .date)
                        .environment(\.locale, AppFormatters.displayLocale)
                    LabeledContent("Price") {
                        HStack(spacing: Spacing.xs) {
                            TextField("Price", text: $price, prompt: Text(example))
                                .keyboardType(.decimalPad)
                                .multilineTextAlignment(.trailing)
                                .monospacedDigit()
                                .focused($priceFocused)
                                .onChange(of: price) {
                                    priceError = nil
                                }
                            Text("€")
                                .foregroundStyle(.secondary)
                                .accessibilityHidden(true)
                        }
                    }
                    .fieldError(priceError)
                }
                .expensesRowBackground()

                if let formError {
                    FieldError(formError)
                        .listRowBackground(Color.clear)
                }
            }
            .expensesScreenStyle()
            .navigationTitle("Set Price")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    DiscardButton(hasChanges: !price.isEmpty)
                        .disabled(saving)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save", role: .confirm) {
                        Task { await save() }
                    }
                    .disabled(saving)
                }
            }
        }
        .presentationDetents([.medium, .large])
        .interactiveDismissDisabled(!price.isEmpty || saving)
        .sensoryFeedback(.success, trigger: committed)
        .onAppear {
            priceFocused = true
        }
    }

    private var example: String {
        guard let lastPriceMicros, !model.amountsHidden else {
            return ""
        }
        return AppFormatters.price(lastPriceMicros).replacing("\u{00A0}€", with: "")
    }

    private func save() async {
        guard let micros = AppFormatters.parseScaled(price, places: 6), micros > 0 else {
            priceError = AppLanguage.text("Enter a price above 0, such as 238,15.")
            return
        }
        formError = nil
        saving = true
        defer { saving = false }
        let body = PortfolioManualPriceRequest(priceDate: PortfolioDay.iso(PortfolioDay.fromLocal(day)), priceMicros: micros)
        let instrumentID = instrument.id
        switch await model.portfolioWrite({ try await $0.setPortfolioManualPrice(instrumentID: instrumentID, body: body, token: $1) }) {
        case .success:
            committed += 1
            dismiss()
        case .failure(let error):
            formError = error.message
        }
    }
}

struct SymbolSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss

    let instrument: PortfolioInstrument

    @State private var symbol: String
    @State private var formError: String?
    @State private var saving = false
    @State private var committed = 0
    @FocusState private var focused: Bool

    init(instrument: PortfolioInstrument) {
        self.instrument = instrument
        _symbol = State(initialValue: instrument.yahooSymbol ?? "")
    }

    var body: some View {
        let trimmed = symbol.trimmingCharacters(in: .whitespacesAndNewlines)
        NavigationStack {
            Form {
                Section {
                    TextField("Yahoo symbol", text: $symbol, prompt: Text("EXS1.DE"))
                        .textInputAutocapitalization(.characters)
                        .autocorrectionDisabled()
                        .submitLabel(.done)
                        .focused($focused)
                        .onChange(of: symbol) {
                            if symbol.count > 32 {
                                symbol = String(symbol.prefix(32))
                            }
                        }
                } header: {
                    HStack(spacing: Spacing.s) {
                        Text("Yahoo symbol")
                        InfoButton(AppLanguage.text("About Yahoo symbols"), text: Glossary.yahooSymbol)
                    }
                }
                .expensesRowBackground()

                if let formError {
                    FieldError(formError)
                        .listRowBackground(Color.clear)
                }
            }
            .expensesScreenStyle()
            .navigationTitle(instrument.yahooSymbol == nil ? AppLanguage.text("Set Symbol") : AppLanguage.text("Change Symbol"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    DiscardButton(hasChanges: trimmed != (instrument.yahooSymbol ?? ""))
                        .disabled(saving)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(role: .confirm) {
                        Task { await save(trimmed) }
                    } label: {
                        BusyLabel(AppLanguage.text("Save"), busy: saving)
                    }
                    .disabled(saving || trimmed.isEmpty)
                }
            }
        }
        .presentationDetents([.medium, .large])
        .interactiveDismissDisabled(trimmed != (instrument.yahooSymbol ?? "") || saving)
        .sensoryFeedback(.success, trigger: committed)
        .onAppear {
            focused = true
        }
    }

    private func save(_ symbol: String) async {
        formError = nil
        saving = true
        defer { saving = false }
        let body = PortfolioInstrumentRequest(isin: instrument.isin, yahooSymbol: symbol)
        switch await model.portfolioWrite({ try await $0.addPortfolioInstrument(body, token: $1) }) {
        case .success:
            committed += 1
            dismiss()
        case .failure(let error):
            formError = error.message
        }
    }
}

struct HoldingTagSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss

    let current: String?
    let save: (String?) async -> String?

    @State private var search = ""
    @State private var tags: Result<[String], APIErrorInfo>?
    @State private var error: String?
    @State private var saving = false
    @State private var committed = 0

    var body: some View {
        let trimmed = search.trimmingCharacters(in: .whitespacesAndNewlines)
        let names = (try? tags?.get()) ?? []
        let matches = names.filter { trimmed.isEmpty || $0.localizedCaseInsensitiveContains(trimmed) }
        let canCreate = !trimmed.isEmpty && !names.contains { $0.caseInsensitiveCompare(trimmed) == .orderedSame }
        NavigationStack {
            List {
                if case .success = tags {
                    if current != nil, trimmed.isEmpty {
                        Section {
                            SelectableRow(isSelected: false) {
                                pick(nil)
                            } label: {
                                Text("No tag")
                            }
                        }
                        .expensesRowBackground()
                        .disabled(saving)
                    }
                    Section {
                        ForEach(matches, id: \.self) { name in
                            SelectableRow(isSelected: name == current) {
                                pick(name)
                            } label: {
                                Text(name)
                            }
                        }
                        if canCreate {
                            Button {
                                pick(trimmed)
                            } label: {
                                Label("Create “\(trimmed)”", systemImage: "plus")
                            }
                            .fieldError(error)
                        }
                    }
                    .expensesRowBackground()
                    .disabled(saving)
                    if let error, !canCreate {
                        FieldError(error)
                            .listRowBackground(Color.clear)
                    }
                }
            }
            .overlay {
                switch tags {
                case nil:
                    ProgressView()
                case .failure(let error):
                    ContentUnavailableView {
                        Label("Couldn't load the tags", systemImage: "exclamationmark.triangle")
                    } description: {
                        Text(error.message)
                    } actions: {
                        Button("Try Again") {
                            Task { await load() }
                        }
                    }
                case .success where names.isEmpty && trimmed.isEmpty:
                    ContentUnavailableView("No tags", systemImage: "tag")
                case .success:
                    EmptyView()
                }
            }
            .searchable(text: $search, placement: .navigationBarDrawer(displayMode: .always), prompt: AppLanguage.text("Search or create"))
            .navigationTitle("Tag")
            .navigationBarTitleDisplayMode(.inline)
            .expensesScreenStyle()
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel", role: .cancel) {
                        dismiss()
                    }
                    .disabled(saving)
                }
            }
        }
        .interactiveDismissDisabled(saving)
        .sensoryFeedback(.success, trigger: committed)
        .onChange(of: search) {
            error = nil
        }
        .task {
            await load()
        }
    }

    private func pick(_ tag: String?) {
        guard !saving else {
            return
        }
        guard tag != current else {
            dismiss()
            return
        }
        if let tag, tag.count > 60 {
            error = AppLanguage.text("Use at most 60 characters.")
            return
        }
        error = nil
        saving = true
        Task {
            error = await save(tag)
            saving = false
            if error == nil {
                committed += 1
                dismiss()
            }
        }
    }

    private func load() async {
        async let settings = model.chart { try await $0.portfolioAllInstrumentSettings(token: $1) }
        async let targets = model.chart { try await $0.portfolioTagTargets(token: $1) }
        let (loadedSettings, loadedTargets) = await (settings, targets)
        tags = loadedSettings.flatMap { settings in
            loadedTargets.map { targets in
                Set(settings.compactMap(\.tag) + targets.map(\.tag)).sorted { $0.localizedStandardCompare($1) == .orderedAscending }
            }
        }
    }
}
