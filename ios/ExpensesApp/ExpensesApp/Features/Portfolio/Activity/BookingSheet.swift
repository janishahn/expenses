// Owner: C
import SwiftUI

/// Adds a booking from a draft, or edits a stored one with Delete. The type comes first, then
/// only the fields it holds. Net follows gross, fee and tax until the broker's figure is typed,
/// as Gross follows shares × price; the type signs it, and a refund is a negative tax.
struct BookingSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @Environment(\.colorScheme) private var scheme

    let request: BookingRequest

    @State private var fields: BookingFields
    private let initial: BookingFields
    @State private var priceTyped: Bool
    /// The security's stored close or own price on the day, for a new buy or sell.
    @State private var prefilledPrice: String?
    @State private var bookings: Result<[PortfolioTransaction], APIErrorInfo>?
    @State private var errors: [BookingField: String] = [:]
    @State private var formError: String?
    @State private var pending = false
    @State private var committed = 0
    @State private var addingDepot = false
    @State private var confirmingDelete = false
    @FocusState private var focus: BookingField?

    init(request: BookingRequest) {
        self.request = request
        let start = BookingFields(request)
        _fields = State(initialValue: start)
        initial = start
        switch request.mode {
        case .edit:
            _priceTyped = State(initialValue: true)
        case .new(let draft):
            _priceTyped = State(initialValue: draft.priceMicros != nil)
        }
    }

    var body: some View {
        NavigationStack {
            ScrollViewReader { proxy in
                Form {
                    switch bookings {
                    case nil:
                        LoadingStateSection(title: AppLanguage.text("Loading bookings"))
                    case .failure(let error):
                        UnavailableStateSection(title: AppLanguage.text("Couldn't load bookings"), systemImage: "exclamationmark.triangle", message: error.message) {
                            await loadBookings()
                        }
                    case .success(let bookings):
                        form(bookedInstruments(bookings))
                    }
                }
                .scrollDismissesKeyboard(.interactively)
                // What is typed while saving would be lost when the sheet closes.
                .disabled(pending)
                .onChange(of: errors) {
                    if let first = BookingField.allCases.first(where: { errors[$0] != nil }) {
                        withAnimation {
                            proxy.scrollTo(first, anchor: .center)
                        }
                    }
                }
                .onChange(of: formError) {
                    if formError != nil {
                        withAnimation {
                            proxy.scrollTo(BookingField.form, anchor: .top)
                        }
                    }
                }
            }
            .expensesScreenStyle()
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    DiscardButton(hasChanges: hasChanges)
                        .disabled(pending)
                }
                ToolbarItem(placement: .confirmationAction) {
                    if pending {
                        ProgressView()
                            .accessibilityLabel("Saving")
                    } else {
                        Button(confirmTitle, role: .confirm) {
                            Task { await submit() }
                        }
                        .disabled(bookingList == nil)
                    }
                }
            }
            .sheet(isPresented: $addingDepot) {
                DepotEditSheet(depot: nil) { saved in
                    fields.depot = .id(saved.id)
                    errors[.depot] = nil
                }
            }
            .alert(deleteTitle, isPresented: $confirmingDelete) {
                Button("Cancel", role: .cancel) {}
                Button("Delete", role: .destructive) {
                    Task { await delete() }
                }
            } message: {
                Text("This cannot be undone.")
            }
            .sensoryFeedback(.success, trigger: committed)
        }
        .interactiveDismissDisabled(hasChanges || pending)
        .task {
            // Depots added elsewhere since the list last loaded show too.
            async let depots: Void = model.loadDepots()
            await loadBookings()
            await depots
        }
        .task(id: PriceKey(kind: fields.kind, day: fields.day, isin: priceISIN, depotID: accountID, typed: priceTyped)) {
            await prefillPrice()
        }
    }

    @ViewBuilder
    private func form(_ instruments: [PortfolioInstrument]) -> some View {
        let shape = fields.kind.shape
        let security = securityChoice(instruments)
        let gross = grossText
        let net = netText(gross: gross)

        if let formError {
            Section {
                FieldError(formError)
            }
            .id(BookingField.form)
            .expensesRowBackground()
        }

        Section {
            // A split the holding or a missing booking asks for stays a split.
            if case .new(let draft) = request.mode, draft.kind == .split {
                LabeledContent("Type", value: PortfolioTransactionKind.split.label)
            } else {
                Picker("Type", selection: Binding(get: { fields.kind }, set: { kind in
                    fields.kind = kind
                    errors = [:]
                })) {
                    ForEach(PortfolioTransactionKind.allCases) { kind in
                        Text(kind.label).tag(kind)
                    }
                }
                // Values in ink, as the filter sheet's menus show them.
                .tint(.primary)
            }

            depotPicker
                .tint(.primary)
                .id(BookingField.depot)
            if let error = errors[.depot] {
                FieldError(error)
            }

            LabeledContent("Date") {
                BookingDayButton(title: AppLanguage.text("Date"), day: $fields.day)
            }
            .id(BookingField.date)

            if !instruments.isEmpty {
                Picker("Security", selection: Binding(get: { security }, set: { choice in
                    fields.security = choice
                    errors[.security] = nil
                })) {
                    // Blank for types that need a security, so it never reads as a value.
                    if BookingFields.securityOptional.contains(fields.kind) {
                        Text("No security").tag(BookingSecurity.none)
                    }
                    ForEach(instruments) { instrument in
                        Label {
                            Text(instrument.displayName)
                        } icon: {
                            SecurityGlyph(instrument: instrument)
                        }
                        .tag(BookingSecurity.instrument(instrument.id))
                    }
                    Text("Other ISIN…").tag(BookingSecurity.other)
                }
                .pickerStyle(.navigationLink)
                .id(BookingField.security)
                if security != .other, let error = errors[.security] {
                    FieldError(error)
                }
            }
            if security == .other {
                LabeledContent("ISIN") {
                    TextField("ISIN", text: binding(\.isin, field: .security), prompt: Text("IE00B4L5Y983"))
                        .multilineTextAlignment(.trailing)
                        .textInputAutocapitalization(.characters)
                        .autocorrectionDisabled()
                        .onChange(of: fields.isin) {
                            // A typed ISIN stays the choice once the booked securities are known.
                            fields.security = .other
                        }
                }
                .fieldError(errors[.security])
                .id(instruments.isEmpty ? BookingField.security : BookingField.isin)
            }
        }
        .expensesRowBackground()

        Section {
            if shape.quantity != .forbidden {
                numberField(AppLanguage.text("Shares"), text: binding(\.shares, field: .shares), field: .shares, form: .shares)
            }
            if shape.price != .forbidden {
                numberField(fields.kind == .dividend ? AppLanguage.text("Per share") : AppLanguage.text("Price"), text: priceBinding, field: .price, form: .price)
            }
            if BookingFields.tradeAmounts.contains(fields.kind) {
                numberField(AppLanguage.text("Gross"), text: Binding(get: { gross }, set: { value in
                    if value != gross {
                        fields.gross = value
                    }
                    errors[.gross] = nil
                }), field: .gross, form: .amount)
            }
            if BookingFields.cash.contains(fields.kind) && fields.kind != .tax {
                numberField(AppLanguage.text("Fee"), text: binding(\.fee, field: .fee), field: .fee, form: .amount)
            }
            if BookingFields.cash.contains(fields.kind) {
                // A refund is a negative tax, and the decimal pad has no minus key.
                numberField(AppLanguage.text("Tax"), text: binding(\.tax, field: .tax), field: .tax, form: .signedAmount, keyboard: .numbersAndPunctuation)
            }
            // A tax booking's net is its tax.
            if BookingFields.cash.contains(fields.kind) && fields.kind != .tax {
                numberField(AppLanguage.text("Net"), text: Binding(get: { net }, set: { value in
                    if value != net {
                        fields.net = value
                    }
                    errors[.net] = nil
                }), field: .net, form: .amount)
                .onChange(of: focus) { previous, _ in
                    // Emptied, it follows gross, fee and tax again once the field is left.
                    if previous == .net && net.trimmingCharacters(in: .whitespaces).isEmpty {
                        fields.net = nil
                    }
                }
            }
            if fields.kind == .tax, let tax = bookingSignedCents(fields.tax), tax != 0 {
                // Which way the booking moves money: a tax takes it, a refund returns it.
                if tax > 0 {
                    LabeledContent("Tax paid") {
                        AmountText(tax)
                    }
                } else {
                    LabeledContent("Tax refund") {
                        AmountText(-tax, signed: true)
                            .foregroundStyle(ExpensesTheme.income(for: scheme))
                    }
                }
            }
            if shape.split {
                numberField(AppLanguage.text("Ratio"), text: binding(\.ratio, field: .ratio), field: .ratio, keyboard: .numbersAndPunctuation, prompt: "4:1")
            }
            if shape.carried {
                numberField(AppLanguage.text("Original cost"), text: binding(\.carriedCost, field: .carriedCost), field: .carriedCost, form: .amount)
                acquiredField
            }
        }
        .expensesRowBackground()

        Section {
            TextField("Note", text: $fields.note, axis: .vertical)
                .lineLimit(2...)
                .onChange(of: fields.note) {
                    if fields.note.count > 2000 {
                        fields.note = String(fields.note.prefix(2000))
                    }
                }
            if case .edit(let booking) = request.mode, let source = booking.source.importedFrom {
                LabeledContent("Imported from", value: source)
            }
        }
        .expensesRowBackground()

        if case .edit = request.mode {
            Section {
                Button("Delete Booking", role: .destructive) {
                    confirmingDelete = true
                }
                .disabled(pending)
            }
            .expensesRowBackground()
        }
    }

    // Active depots, the chosen one even when archived, and New Depot…, which adds one.
    private var depotPicker: some View {
        let depots = model.depotList
        let chosen = accountID
        let shown = depots.filter { !$0.isArchived || $0.id == chosen }
        return Picker("Depot", selection: Binding(get: { chosen }, set: { id in
            if id == Self.newDepotTag {
                addingDepot = true
            } else if let id {
                fields.depot = .id(id)
                errors[.depot] = nil
            }
        })) {
            if chosen == nil {
                Text("No depot").tag(Int?.none)
            }
            ForEach(shown) { depot in
                Text(shown.depotName(depot.id)).tag(Optional(depot.id))
            }
            Divider()
            Text("New Depot…").tag(Optional(Self.newDepotTag))
        }
    }

    // Unset until a day is chosen, as nothing tells when shares moved in were first bought.
    private var acquiredField: some View {
        LabeledContent("Originally bought") {
            if let acquired = fields.acquired {
                BookingDayButton(title: AppLanguage.text("Originally bought"), day: Binding(get: { acquired }, set: { fields.acquired = $0 }))
            } else {
                Button("Set Date") {
                    fields.acquired = fields.day
                    errors[.acquired] = nil
                }
            }
        }
        .fieldError(errors[.acquired])
        .id(BookingField.acquired)
    }

    private func numberField(
        _ label: String,
        text: Binding<String>,
        field: BookingField,
        form: BookingNumberForm? = nil,
        keyboard: UIKeyboardType = .decimalPad,
        prompt: String? = nil
    ) -> some View {
        let euro = form?.euro ?? false
        // Outside editing a value reads in the app's number form; editing shows it as typed.
        // Only typing writes, so a formatted value is never taken for a typed one.
        let shown = Binding(get: {
            focus == field ? text.wrappedValue : form?.display(text.wrappedValue) ?? text.wrappedValue
        }, set: { value in
            if focus == field {
                text.wrappedValue = value
            }
        })
        return LabeledContent(label) {
            HStack(spacing: Spacing.xs) {
                // The row names the field, so the placeholder is an example, or empty.
                TextField(label, text: shown, prompt: Text(prompt ?? (euro ? "0,00" : "")))
                    .multilineTextAlignment(.trailing)
                    .keyboardType(keyboard)
                    .monospacedDigit()
                    .focused($focus, equals: field)
                if euro {
                    Text("€")
                        .foregroundStyle(.secondary)
                        .accessibilityHidden(true)
                }
            }
        }
        .fieldError(errors[field])
        .id(field)
    }

    private func binding(_ keyPath: WritableKeyPath<BookingFields, String>, field: BookingField) -> Binding<String> {
        Binding(get: { fields[keyPath: keyPath] }, set: { value in
            fields[keyPath: keyPath] = value
            errors[field] = nil
        })
    }

    // MARK: Derived values

    private var bookingList: [PortfolioTransaction]? {
        if case .success(let bookings) = bookings {
            return bookings
        }
        return nil
    }

    private var title: String {
        if case .edit = request.mode {
            return AppLanguage.text("Edit Booking")
        }
        return fields.kind == .split ? AppLanguage.text("Book Split") : AppLanguage.text("Add Booking")
    }

    private var confirmTitle: String {
        if case .edit = request.mode {
            return AppLanguage.text("Save")
        }
        return fields.kind == .split ? AppLanguage.text("Book") : AppLanguage.text("Add")
    }

    private var deleteTitle: String {
        if case .edit(let booking) = request.mode {
            return bookingDeleteTitle(booking)
        }
        return ""
    }

    private var hasChanges: Bool {
        fields != initial
    }

    /// The likely depot until one is chosen: the one Activity is filtered to while active,
    /// else the latest booking's.
    private var accountID: Int? {
        switch fields.depot {
        case .likely:
            model.depotList.likelyDepot(bookings: bookingList ?? [], preferred: request.preferredDepotID)
        case .none:
            nil
        case .id(let id):
            id
        }
    }

    /// A known security, No security, or Other ISIN… with the ISIN typed. With nothing booked
    /// there is nothing to choose: the ISIN field stands alone.
    private func securityChoice(_ instruments: [PortfolioInstrument]) -> BookingSecurity {
        if instruments.isEmpty {
            return .other
        }
        if let chosen = fields.security {
            return chosen
        }
        if let known = instruments.first(where: { $0.isin == initial.isin }) {
            return .instrument(known.id)
        }
        return initial.isin.isEmpty ? .none : .other
    }

    private var instruments: [PortfolioInstrument] {
        bookedInstruments(bookingList ?? [])
    }

    /// The ISIN the price is looked up for.
    private var priceISIN: String {
        switch securityChoice(instruments) {
        case .instrument(let id): instruments.first { $0.id == id }?.isin ?? ""
        case .other: fields.isin.trimmingCharacters(in: .whitespaces).uppercased()
        case .none: ""
        }
    }

    // A new trade's price starts as the security's own price or stored close on its day,
    // until a price is typed.
    private var shownPrice: String {
        priceTyped || !(fields.kind == .buy || fields.kind == .sell) ? fields.price : prefilledPrice ?? ""
    }

    private var priceBinding: Binding<String> {
        Binding(get: { shownPrice }, set: { value in
            guard value != shownPrice else {
                return
            }
            fields.price = value
            priceTyped = true
            errors[.price] = nil
        })
    }

    // Gross follows shares × price until it is typed in. A dividend without a per-share amount
    // follows a typed net + tax + fee, also when its gross is cleared, so it never saves as a
    // known zero.
    private var grossText: String {
        if let gross = fields.gross, !gross.trimmingCharacters(in: .whitespaces).isEmpty || fields.kind != .dividend {
            return gross
        }
        if let shares = AppFormatters.parseScaled(fields.shares, places: 8), shares > 0,
           let price = AppFormatters.parseScaled(shownPrice, places: 6), price > 0 {
            // Shares × price in cents, rounded half up, taken in 128 bits; cents past Int are no
            // booking to follow.
            let cents = (Int128(shares) * Int128(price) + 500_000_000_000) / 1_000_000_000_000
            return Int(exactly: cents).map(AppFormatters.amountInput) ?? ""
        }
        guard fields.kind == .dividend, let net = bookingCents(fields.net ?? ""), net > 0 else {
            return ""
        }
        return AppFormatters.amountInput(net + (bookingSignedCents(fields.tax) ?? 0) + (bookingCents(fields.fee) ?? 0))
    }

    // Net follows gross, fee and tax until it is typed in: a buy or fee pays all three, a sale
    // or dividend receives the gross less them. Empty when that is not a positive amount, so
    // the save asks for it.
    private func netText(gross: String, typed: String?? = .none) -> String {
        if let net = typed ?? fields.net {
            return net
        }
        let grossCents = BookingFields.tradeAmounts.contains(fields.kind) ? bookingCents(gross) : 0
        let fee = fields.fee.trimmingCharacters(in: .whitespaces).isEmpty ? 0 : bookingCents(fields.fee)
        let tax = fields.tax.trimmingCharacters(in: .whitespaces).isEmpty ? 0 : bookingSignedCents(fields.tax)
        guard let grossCents, let fee, let tax else {
            return ""
        }
        let net = fields.kind == .buy || fields.kind == .fee ? grossCents + fee + tax : grossCents - fee - tax
        return net > 0 ? AppFormatters.amountInput(net) : ""
    }

    // MARK: Actions

    private func loadBookings() async {
        bookings = await model.chart { try await $0.portfolioTransactions(token: $1) }
    }

    private func prefillPrice() async {
        prefilledPrice = nil
        let isin = priceISIN
        guard !priceTyped, fields.kind == .buy || fields.kind == .sell, isin.wholeMatch(of: /[A-Z]{2}[A-Z0-9]{9}\d/) != nil else {
            return
        }
        let day = fields.day
        let depotID = accountID
        let result = await model.chart { try await $0.portfolioPriceOn(isin: isin, on: day, depotID: depotID, token: $1) }
        if !Task.isCancelled, case .success(let point) = result {
            prefilledPrice = point.map { AppFormatters.scaledInput($0.priceMicros, places: 6) }
        }
    }

    private func submit() async {
        guard !pending, let bookings = bookingList else {
            return
        }
        let gross = grossText
        var net = netText(gross: gross)
        // An emptied Net still being edited follows gross, fee and tax.
        if net.trimmingCharacters(in: .whitespaces).isEmpty {
            net = netText(gross: gross, typed: .some(nil))
        }
        let read = fields.read(
            accountID: accountID,
            security: securityChoice(bookedInstruments(bookings)),
            instruments: bookedInstruments(bookings),
            price: shownPrice,
            gross: gross,
            net: net
        )
        errors = read.errors
        guard let payload = read.payload else {
            return
        }
        focus = nil
        formError = nil
        pending = true
        defer { pending = false }
        let result: Result<PortfolioTransaction, APIErrorInfo>
        switch request.mode {
        case .new:
            // The server looks up a new security, and fetches the prices a booking needs.
            result = await model.portfolioWrite(lookingUp: payload.isin != nil) {
                try await $0.createPortfolioTransaction(payload, token: $1)
            }
        case .edit(let booking):
            // Only a new day or security can need prices from before the stored ones.
            let lookingUp = payload.isin != nil
                && (payload.occurredOn != PortfolioDay.iso(booking.occurredOn) || payload.isin != booking.instrument?.isin
                    || booking.instrument?.symbolStatus == .pending)
            result = await model.portfolioWrite(lookingUp: lookingUp) {
                try await $0.updatePortfolioTransaction(id: booking.id, body: payload, token: $1)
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
        guard case .edit(let booking) = request.mode else {
            return
        }
        formError = nil
        pending = true
        defer { pending = false }
        switch await model.portfolioWrite({ try await $0.deletePortfolioTransaction(id: booking.id, token: $1) }) {
        case .success:
            committed += 1
            dismiss()
        case .failure(let error):
            formError = error.message
        }
    }

    private static let newDepotTag = -1

    private struct PriceKey: Hashable {
        let kind: PortfolioTransactionKind
        let day: Date
        let isin: String
        let depotID: Int?
        let typed: Bool
    }
}

// MARK: - The form's values and rules (the web's BookingDialog)

/// A field that can show an error, in the form's order. `form` is the save's own error.
private enum BookingField: Hashable, CaseIterable {
    case form, depot, date, security, isin, shares, price, gross, fee, tax, net, ratio, carriedCost, acquired
}

/// How a number field reads outside editing.
private enum BookingNumberForm {
    case shares, price, amount, signedAmount

    var euro: Bool {
        self != .shares
    }

    /// The typed value in the app's number form; nil when it doesn't read as a number.
    func display(_ raw: String) -> String? {
        switch self {
        case .shares:
            AppFormatters.parseScaled(raw, places: 8).map(AppFormatters.shares)
        case .price:
            AppFormatters.parseScaled(raw, places: 6).map { Self.withoutEuro(AppFormatters.price($0)) }
        case .amount:
            bookingCents(raw).map { Self.withoutEuro(AppFormatters.euros($0)) }
        case .signedAmount:
            bookingSignedCents(raw).map { Self.withoutEuro(AppFormatters.euros($0)) }
        }
    }

    // The row shows the euro sign beside the field.
    private static func withoutEuro(_ text: String) -> String {
        text.replacing("\u{00A0}€", with: "")
    }
}

/// An API day as the app writes it, "20 Nov 2026", in a pill that opens the calendar. The
/// system's compact picker writes some days as "20/11/2026" in this sheet, depending on when
/// it is laid out, so only its calendar is used.
private struct BookingDayButton: View {
    let title: String
    @Binding var day: Date
    @State private var choosing = false

    var body: some View {
        Button {
            choosing = true
        } label: {
            Text(AppFormatters.portfolioDate(day))
                .monospacedDigit()
                .foregroundStyle(.primary)
                .padding(.horizontal, Spacing.m)
                // Optical: the height of the system's date pill.
                // ast-grep-ignore: ios-spacing-scale
                .padding(.vertical, 6)
                .background(Color(.tertiarySystemFill), in: .capsule)
        }
        .buttonStyle(.plain)
        .popover(isPresented: $choosing) {
            DatePicker(
                title,
                selection: Binding(get: { PortfolioDay.toLocal(day) }, set: { day = PortfolioDay.fromLocal($0) }),
                displayedComponents: .date
            )
            .datePickerStyle(.graphical)
            .labelsHidden()
            // Weeks start on Monday.
            .environment(\.locale, AppFormatters.displayLocale)
            // A popover offers no width of its own; the system's calendar is this wide.
            .frame(width: 320)
            .padding(Spacing.s)
            .presentationCompactAdaptation(.popover)
        }
    }
}

private extension PortfolioTransactionSource {
    /// Where an imported booking came from; nil for one entered by hand.
    var importedFrom: String? {
        switch self {
        case .manual: nil
        case .csv: AppLanguage.text("CSV file")
        case .consorsbankPDF: AppLanguage.text("Consorsbank statement")
        case .ingPDF: AppLanguage.text("ING statement")
        }
    }
}

/// A booking's choice of security.
private enum BookingSecurity: Hashable {
    case none
    case instrument(Int)
    case other
}

private enum BookingRule {
    case required, optional, forbidden
}

/// What a type holds, as the ledger checks it (services/portfolio/ledger.py `_SHAPES`).
private struct BookingShape {
    let quantity: BookingRule
    let price: BookingRule
    let split: Bool
    let carried: Bool
}

private extension PortfolioTransactionKind {
    var shape: BookingShape {
        switch self {
        case .buy, .sell: BookingShape(quantity: .required, price: .required, split: false, carried: false)
        case .dividend: BookingShape(quantity: .optional, price: .optional, split: false, carried: false)
        case .fee, .tax: BookingShape(quantity: .forbidden, price: .forbidden, split: false, carried: false)
        case .transferIn: BookingShape(quantity: .required, price: .forbidden, split: false, carried: true)
        case .transferOut: BookingShape(quantity: .required, price: .forbidden, split: false, carried: false)
        case .split: BookingShape(quantity: .forbidden, price: .forbidden, split: true, carried: false)
        }
    }
}

/// The typed values, kept as entered so a refused save loses nothing.
private struct BookingFields: Equatable {
    var kind: PortfolioTransactionKind
    var depot: BookingDraft.Depot
    /// An API day.
    var day: Date
    /// Nil follows the ISIN the sheet opened with.
    var security: BookingSecurity?
    var isin: String
    var shares: String
    var price: String
    /// Nil while gross follows shares × price.
    var gross: String?
    var fee: String
    var tax: String
    /// Nil while net follows gross, fee and tax.
    var net: String?
    var ratio: String
    var carriedCost: String
    /// An API day; nil until chosen.
    var acquired: Date?
    var note: String

    /// Trades and dividends carry gross, fee and tax; a fee or tax booking only its own amount.
    static let tradeAmounts: Set<PortfolioTransactionKind> = [.buy, .sell, .dividend]
    static let cash: Set<PortfolioTransactionKind> = [.buy, .sell, .dividend, .fee, .tax]
    static let securityOptional: Set<PortfolioTransactionKind> = [.fee, .tax]
    private static var amountError: String { AppLanguage.text("Enter an amount, such as 12,50.") }

    init(_ request: BookingRequest) {
        switch request.mode {
        case .edit(let booking):
            kind = booking.kind
            depot = .id(booking.accountID)
            day = booking.occurredOn
            isin = booking.instrument?.isin ?? ""
            shares = booking.quantityE8.map { AppFormatters.scaledInput($0, places: 8) } ?? ""
            price = booking.priceMicros.map { AppFormatters.scaledInput($0, places: 6) } ?? ""
            // A stored booking keeps its gross, zero included, and the broker's net.
            gross = AppFormatters.amountInput(booking.grossCents)
            fee = Self.centsText(booking.feeCents)
            tax = Self.centsText(booking.taxCents)
            net = booking.netCents == 0 ? nil : AppFormatters.amountInput(abs(booking.netCents))
            ratio = Self.ratioText(booking.splitNumerator, booking.splitDenominator)
            carriedCost = booking.carriedCostCents.map(AppFormatters.amountInput) ?? ""
            acquired = booking.carriedAcquiredOn
            note = booking.note ?? ""
        case .new(let draft):
            kind = draft.kind ?? .buy
            depot = draft.depot
            day = draft.occurredOn ?? PortfolioDay.today
            isin = draft.isin ?? ""
            shares = draft.quantityE8.map { AppFormatters.scaledInput($0, places: 8) } ?? ""
            price = draft.priceMicros.map { AppFormatters.scaledInput($0, places: 6) } ?? ""
            gross = nil
            fee = ""
            tax = ""
            net = nil
            ratio = Self.ratioText(draft.splitNumerator, draft.splitDenominator)
            carriedCost = ""
            acquired = nil
            note = ""
        }
        security = nil
    }

    private static func centsText(_ cents: Int) -> String {
        cents == 0 ? "" : AppFormatters.amountInput(cents)
    }

    private static func ratioText(_ numerator: Int?, _ denominator: Int?) -> String {
        guard let numerator, let denominator, numerator > 0, denominator > 0 else {
            return ""
        }
        return "\(numerator):\(denominator)"
    }

    /// The booking as the API takes it, built from the type's shape: fields the type forbids
    /// go out empty, so switching types never sends a stale value the ledger refuses.
    func read(
        accountID: Int?,
        security: BookingSecurity,
        instruments: [PortfolioInstrument],
        price: String,
        gross: String,
        net: String
    ) -> (payload: PortfolioTransactionRequest?, errors: [BookingField: String]) {
        let shape = kind.shape
        let quantity = Self.readDecimal(shares, places: 8, rule: shape.quantity, missing: AppLanguage.text("Enter the shares."))
        let priceMicros = Self.readDecimal(price, places: 6, rule: shape.price, missing: AppLanguage.text("Enter the price."))
        let isin = readSecurity(security, instruments: instruments)
        let cash = readCash(gross: gross, net: net)
        let split = shape.split ? Self.readSplit(ratio) : (nil, nil)
        let carried = shape.carried ? Self.readAmount(carriedCost, missing: AppLanguage.text("Enter the original cost.")) : (0, nil)
        var errors: [BookingField: String] = cash.errors
        errors[.depot] = accountID == nil ? AppLanguage.text("Choose a depot.") : nil
        errors[.security] = isin.error
        errors[.shares] = quantity.error
        errors[.price] = priceMicros.error
        errors[.ratio] = split.1
        errors[.carriedCost] = carried.1
        errors[.acquired] = shape.carried && acquired == nil ? AppLanguage.text("Enter the date it was bought.") : nil
        guard let accountID, errors.isEmpty else {
            return (nil, errors)
        }
        let trimmedNote = note.trimmingCharacters(in: .whitespacesAndNewlines)
        return (
            PortfolioTransactionRequest(
                accountID: accountID,
                kind: kind,
                occurredOn: PortfolioDay.iso(day),
                isin: isin.value,
                quantityE8: quantity.value,
                priceMicros: priceMicros.value,
                grossCents: cash.gross,
                feeCents: cash.fee,
                taxCents: cash.tax,
                netCents: cash.net,
                splitNumerator: split.0?.0,
                splitDenominator: split.0?.1,
                carriedCostCents: shape.carried ? carried.0 : nil,
                carriedAcquiredOn: shape.carried ? acquired.map(PortfolioDay.iso) : nil,
                note: trimmedNote.isEmpty ? nil : trimmedNote
            ),
            errors
        )
    }

    private static func readDecimal(_ raw: String, places: Int, rule: BookingRule, missing: String) -> (value: Int?, error: String?) {
        let text = raw.trimmingCharacters(in: .whitespaces)
        if rule == .forbidden || (rule == .optional && text.isEmpty) {
            return (nil, nil)
        }
        if text.isEmpty {
            return (nil, missing)
        }
        guard let parsed = AppFormatters.parseScaled(text, places: places), parsed > 0 else {
            return (nil, AppLanguage.text("Enter a number above 0 with at most \(places) decimals, such as 1,5."))
        }
        return (parsed, nil)
    }

    private static func readAmount(_ raw: String, missing: String?) -> (Int, String?) {
        if raw.trimmingCharacters(in: .whitespaces).isEmpty {
            return (0, missing)
        }
        guard let cents = bookingCents(raw) else {
            return (0, amountError)
        }
        return (cents, nil)
    }

    // A tax is signed on every type: a refund is a negative tax.
    private static func readTax(_ raw: String, required: Bool) -> (Int, String?) {
        if raw.trimmingCharacters(in: .whitespaces).isEmpty {
            return (0, required ? AppLanguage.text("Enter the tax.") : nil)
        }
        guard let cents = bookingSignedCents(raw) else {
            return (0, amountError)
        }
        return required && cents == 0 ? (0, AppLanguage.text("Enter the tax.")) : (cents, nil)
    }

    private static func readSplit(_ ratio: String) -> ((Int, Int)?, String?) {
        guard let match = ratio.wholeMatch(of: /\s*(\d+)\s*[:\/]\s*(\d+)\s*/),
              let numerator = Int(match.output.1), let denominator = Int(match.output.2), numerator > 0, denominator > 0 else {
            return (nil, AppLanguage.text("Enter a ratio such as 4:1."))
        }
        if numerator == denominator {
            return (nil, AppLanguage.text("A split needs a ratio other than 1:1."))
        }
        return ((numerator, denominator), nil)
    }

    private func readSecurity(_ choice: BookingSecurity, instruments: [PortfolioInstrument]) -> (value: String?, error: String?) {
        switch choice {
        case .other:
            let typed = isin.trimmingCharacters(in: .whitespaces)
            if !typed.isEmpty {
                return (typed.uppercased(), nil)
            }
            // With nothing booked the ISIN field stands alone; a fee or tax may leave it empty.
            return instruments.isEmpty && Self.securityOptional.contains(kind) ? (nil, nil) : (nil, AppLanguage.text("Enter an ISIN."))
        case .instrument(let id):
            return (instruments.first { $0.id == id }?.isin, nil)
        case .none:
            return Self.securityOptional.contains(kind) ? (nil, nil) : (nil, AppLanguage.text("Choose a security."))
        }
    }

    // The cash fields; types without cash send zeros. The net is signed by the type: money
    // leaves for a buy and a fee, and comes in for a sale and a dividend. A tax booking moves
    // exactly its tax: paid, or returned as a refund.
    private func readCash(gross: String, net: String) -> (gross: Int, fee: Int, tax: Int, net: Int, errors: [BookingField: String]) {
        guard Self.cash.contains(kind) else {
            return (0, 0, 0, 0, [:])
        }
        let grossCents = Self.tradeAmounts.contains(kind) ? Self.readAmount(gross, missing: nil) : (0, nil)
        let feeCents = kind == .tax ? (0, nil) : Self.readAmount(fee, missing: kind == .fee ? AppLanguage.text("Enter the fee.") : nil)
        // A fee may carry tax, as brokers' fee rows do; only a tax booking requires it.
        let taxCents = Self.readTax(tax, required: kind == .tax)
        let netCents = kind == .tax ? (-taxCents.0, nil) : Self.readAmount(net, missing: AppLanguage.text("Enter the net amount."))
        let outgoing = kind == .buy || kind == .fee
        var errors: [BookingField: String] = [:]
        errors[.gross] = grossCents.1
        errors[.fee] = feeCents.1
        errors[.tax] = taxCents.1
        errors[.net] = netCents.1
        return (grossCents.0, feeCents.0, taxCents.0, outgoing ? -netCents.0 : netCents.0, errors)
    }
}

/// An amount typed or pasted in euros, as the web reads one: "12,34", "12.34", ",5",
/// "1.234,56 €", "1,234.56" or "1.234.567". A lone separator before three digits, as in
/// "1.234", could be either, so it is refused; so are malformed groups such as "12.34,56".
private func bookingCents(_ raw: String) -> Int? {
    var token = raw.filter { !$0.isWhitespace }
    if token.hasSuffix("€") {
        token.removeLast()
    } else if token.hasPrefix("€") {
        token.removeFirst()
    }
    func pieces(_ text: String, _ separator: Character) -> [String] {
        text.split(separator: separator, omittingEmptySubsequences: false).map(String.init)
    }
    var decimal: Character?
    var grouping: Character?
    let lastDot = token.lastIndex(of: ".")
    let lastComma = token.lastIndex(of: ",")
    if let lastDot, let lastComma {
        decimal = lastDot > lastComma ? "." : ","
        grouping = lastDot > lastComma ? "," : "."
    } else if let separator: Character = lastDot != nil ? "." : lastComma != nil ? "," : nil {
        // One separator marks decimals; several can only group thousands.
        if pieces(token, separator).count == 2 {
            decimal = separator
        } else {
            grouping = separator
        }
    }
    let parts = decimal.map { pieces(token, $0) } ?? [token]
    guard parts.count <= 2 else {
        return nil
    }
    let fraction = parts.count == 2 ? parts[1] : ""
    let groups = grouping.map { pieces(parts[0], $0) } ?? [parts[0]]
    if groups.count > 1 && !((1...3).contains(groups[0].count) && groups.dropFirst().allSatisfy { $0.count == 3 }) {
        return nil
    }
    let digits = groups.joined()
    let isDigits = { (text: String) in text.allSatisfy { $0.isASCII && $0.isNumber } }
    // Thirteen digits, up to 100 billion euros, keep sums of amounts far from overflow.
    guard fraction.count <= 2, isDigits(fraction), isDigits(digits), !(digits.isEmpty && fraction.isEmpty), digits.count <= 13 else {
        return nil
    }
    // ",5" is 50 cents.
    let cents = (Int(fraction) ?? 0) * (fraction.count == 1 ? 10 : 1)
    return (Int(digits) ?? 0) * 100 + cents
}

/// Like `bookingCents`, also reading a leading minus, as a tax refund is typed.
private func bookingSignedCents(_ raw: String) -> Int? {
    let trimmed = raw.trimmingCharacters(in: .whitespaces)
    if let first = trimmed.first, first == "-" || first == "\u{2212}" {
        return bookingCents(String(trimmed.dropFirst())).map { -$0 }
    }
    return bookingCents(trimmed)
}
