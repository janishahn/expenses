import SwiftUI

struct ActivityLedger {
    var bookings: [PortfolioTransaction]
    var depots: [PortfolioAccount]
    var snapshots: [PortfolioSnapshot]
    var entries: [PortfolioDerivedEntry]

    var isEmpty: Bool {
        bookings.isEmpty && snapshots.isEmpty
    }

    var transfersOut: Set<Int> {
        Set(bookings.filter { $0.kind == .transferOut }.map(\.id))
    }

    var years: [Int] {
        let days = bookings.map(\.occurredOn) + snapshots.map(\.takenOn)
        return Set(days.map(PortfolioDay.year)).sorted(by: >)
    }

    var instruments: [PortfolioInstrument] {
        var byID: [Int: PortfolioInstrument] = [:]
        for booking in bookings {
            if let instrument = booking.instrument {
                byID[instrument.id] = instrument
            }
        }
        for snapshot in snapshots {
            for position in snapshot.positions {
                byID[position.instrument.id] = position.instrument
            }
        }
        return byID.values.sorted { $0.displayName.localizedStandardCompare($1.displayName) == .orderedAscending }
    }

    func shown(_ filter: PortfolioActivityFilter) -> (bookings: [PortfolioTransaction], items: [ActivityItem]) {
        var filter = filter
        filter.query = filter.query.trimmingCharacters(in: .whitespaces)
        let shownBookings = bookings.filter { matches($0, filter) }
        let shownEntries = entries.filter { matches($0, filter) }
        let bySnapshot = Dictionary(grouping: shownEntries, by: \.snapshotID)
        let shownSnapshots = snapshots.filter { snapshot in
            bySnapshot[snapshot.id] != nil
                || (matches(snapshot, filter)
                    && (filter.instrumentID == nil || snapshot.positions.contains { $0.instrument.id == filter.instrumentID }))
        }
        return (shownBookings, activityItems(shownBookings, entries: shownEntries, snapshots: shownSnapshots, bySnapshot: bySnapshot))
    }

    func missing(_ filter: PortfolioActivityFilter) -> [PortfolioDerivedEntry] {
        let paper = Set(depots.filter(\.isPaper).map(\.id))
        let query = filter.query.trimmingCharacters(in: .whitespaces)
        return missingBookings(entries)
            .filter { entry in filter.depotID.map { entry.accountID == $0 } ?? !paper.contains(entry.accountID) }
            .filter { filter.instrumentID == nil || $0.instrument.id == filter.instrumentID }
            .filter { Self.contains(query, in: [$0.instrument.displayName, $0.instrument.isin]) }
            .sorted { $0.occurredOn < $1.occurredOn }
    }

    private func matches(_ booking: PortfolioTransaction, _ filter: PortfolioActivityFilter) -> Bool {
        if let year = filter.year, PortfolioDay.year(booking.occurredOn) != year { return false }
        if let kind = filter.kind, booking.kind != kind { return false }
        if let depot = filter.depotID, booking.accountID != depot { return false }
        if let security = filter.instrumentID, booking.instrument?.id != security { return false }
        return Self.contains(filter.query, in: [
            booking.instrument?.displayName ?? "",
            booking.instrument?.isin ?? "",
            depots.depotName(booking.accountID),
            booking.kind.label,
            booking.note ?? "",
        ])
    }

    private func matches(_ entry: PortfolioDerivedEntry, _ filter: PortfolioActivityFilter) -> Bool {
        if let year = filter.year, PortfolioDay.year(entry.occurredOn) != year { return false }
        if let kind = filter.kind, entry.kind != kind { return false }
        if let depot = filter.depotID, entry.accountID != depot { return false }
        if let security = filter.instrumentID, entry.instrument.id != security { return false }
        return Self.contains(filter.query, in: [
            entry.instrument.displayName,
            entry.instrument.isin,
            depots.depotName(entry.accountID),
            entry.reason.label,
        ])
    }

    private func matches(_ snapshot: PortfolioSnapshot, _ filter: PortfolioActivityFilter) -> Bool {
        if let year = filter.year, PortfolioDay.year(snapshot.takenOn) != year { return false }
        if filter.kind != nil { return false }
        if let depot = filter.depotID, snapshot.accountID != depot { return false }
        return Self.contains(filter.query, in: [activitySnapshotTitle, depots.depotName(snapshot.accountID)]
            + snapshot.positions.flatMap { [$0.instrument.displayName, $0.instrument.isin] })
    }

    private static func contains(_ query: String, in texts: @autoclosure () -> [String]) -> Bool {
        query.isEmpty || texts().contains { $0.localizedCaseInsensitiveContains(query) }
    }

    private func activityItems(
        _ bookings: [PortfolioTransaction],
        entries: [PortfolioDerivedEntry],
        snapshots: [PortfolioSnapshot],
        bySnapshot: [Int?: [PortfolioDerivedEntry]]
    ) -> [ActivityItem] {
        let transfersOut = transfersOut
        func derived(_ entry: PortfolioDerivedEntry) -> ActivityItem {
            .derived(entry, transfer: entry.saleID.map(transfersOut.contains) ?? false, alone: false)
        }
        let shownSales = Set(bookings.map(\.id))
        let shownSnapshots = Set(snapshots.map(\.id))
        var afterSale: [Int: [PortfolioDerivedEntry]] = [:]
        var dayTops: [[ActivityItem]] = snapshots.map { snapshot in
            [.snapshot(snapshot)] + (bySnapshot[snapshot.id] ?? []).map(derived)
        }
        for entry in entries {
            if let sale = entry.saleID, shownSales.contains(sale) {
                afterSale[sale, default: []].append(entry)
            } else if entry.snapshotID.map({ !shownSnapshots.contains($0) }) ?? true {
                dayTops.append([.derived(entry, transfer: entry.saleID.map(transfersOut.contains) ?? false, alone: true)])
            }
        }
        func order(_ item: ActivityItem) -> Int {
            if case .snapshot(let snapshot) = item { snapshot.id } else { 0 }
        }
        let tops = dayTops.enumerated().sorted { a, b in
            let (first, second) = (a.element[0], b.element[0])
            if first.day != second.day { return first.day > second.day }
            if order(first) != order(second) { return order(first) > order(second) }
            return a.offset < b.offset
        }.map(\.element)
        var items: [ActivityItem] = []
        var next = 0
        for booking in bookings {
            while next < tops.count && tops[next][0].day >= booking.occurredOn {
                items += tops[next]
                next += 1
            }
            items.append(.booking(booking))
            items += (afterSale[booking.id] ?? []).map(derived)
        }
        while next < tops.count {
            items += tops[next]
            next += 1
        }
        return items
    }
}

enum ActivityItem: Identifiable {
    case booking(PortfolioTransaction)
    case derived(PortfolioDerivedEntry, transfer: Bool, alone: Bool)
    case snapshot(PortfolioSnapshot)

    var id: String {
        switch self {
        case .booking(let booking): "b\(booking.id)"
        case .derived(let entry, _, _): "d\(entry.accountID).\(entry.id)"
        case .snapshot(let snapshot): "s\(snapshot.id)"
        }
    }

    var day: Date {
        switch self {
        case .booking(let booking): booking.occurredOn
        case .derived(let entry, _, _): entry.occurredOn
        case .snapshot(let snapshot): snapshot.takenOn
        }
    }
}

struct ActivityMonth: Identifiable {
    let month: CalendarMonth
    var rows: [ActivityItem]

    var id: String { rows[0].id }

    static func pages(_ items: [ActivityItem], size: Int = 100) -> [[ActivityMonth]] {
        var pages: [[ActivityMonth]] = []
        var count = size
        for item in items {
            let parts = CalendarMonth.calendar.dateComponents([.year, .month], from: item.day)
            let month = CalendarMonth(year: parts.year!, month: parts.month!)
            if pages.last?.last?.month == month {
                pages[pages.count - 1][pages[pages.count - 1].count - 1].rows.append(item)
            } else {
                if count >= size {
                    pages.append([])
                    count = 0
                }
                pages[pages.count - 1].append(ActivityMonth(month: month, rows: [item]))
            }
            count += 1
        }
        return pages
    }

    var title: String {
        if month.year != Calendar.gregorianDays.component(.year, from: .now) {
            return month.title
        }
        return month.start.formatted(Date.FormatStyle(locale: AppFormatters.displayLocale, timeZone: .gmt).month(.wide))
    }
}

var activitySnapshotTitle: String { AppLanguage.text("Holdings from the bank file") }

func activityDay(_ day: Date) -> String {
    day.formatted(Date.FormatStyle(locale: AppFormatters.displayLocale, timeZone: .gmt).day().month(.abbreviated))
}

func bookingDeleteTitle(_ booking: PortfolioTransaction) -> String {
    AppLanguage.text("Delete the \(booking.kind.label.lowercased()) on \(AppFormatters.portfolioShortDate(booking.occurredOn))?")
}

private func activityLine(_ what: String, depot: String?, on day: Date) -> String {
    depot.map { AppLanguage.text("\(what) in \($0) on \(activityDay(day))") } ?? AppLanguage.text("\(what) on \(activityDay(day))")
}

func activityShares(_ quantityE8: Int) -> String {
    "\(AppFormatters.shares(quantityE8)) \(quantityE8 == 100_000_000 ? "share" : "shares")"
}

struct BookingAmountText: View {
    @Environment(\.colorScheme) private var scheme

    let kind: PortfolioTransactionKind
    let netCents: Int
    let quantityE8: Int?
    var splitNumerator: Int?
    var splitDenominator: Int?

    var body: some View {
        if netCents < 0 {
            AmountText(-netCents)
        } else if netCents > 0 {
            AmountText(netCents, signed: true)
                .foregroundStyle(ExpensesTheme.income(for: scheme))
        } else if kind == .split, let splitNumerator, let splitDenominator {
            Text(AppFormatters.splitRatio(numerator: splitNumerator, denominator: splitDenominator))
                .monospacedDigit()
                .fixedSize()
        } else if let quantityE8 {
            Text((kind == .transferOut ? "\u{2212}" : "+") + activityShares(quantityE8))
                .monospacedDigit()
                .fixedSize()
        }
    }
}

struct ActivityBookingRow: View {
    let booking: PortfolioTransaction
    let depots: [PortfolioAccount]
    let showsDepot: Bool

    var body: some View {
        let depot = showsDepot && booking.instrument != nil ? depots.depotName(booking.accountID) : nil
        TrailingRow {
            if let instrument = booking.instrument {
                SecurityGlyph(instrument: instrument)
            } else {
                ActivitySymbolGlyph(systemImage: "building.columns")
            }
        } content: {
            VStack(alignment: .leading, spacing: Spacing.xxs) {
                Text(booking.title(depots: depots))
                Text(activityLine(booking.kind.label, depot: depot, on: booking.occurredOn))
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .lineLimit(nil)
            }
        } trailing: {
            HStack(spacing: Spacing.s) {
                if let mark {
                    Image(systemName: mark.systemImage)
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                        .accessibilityLabel(mark.label)
                }
                BookingAmountText(
                    kind: booking.kind,
                    netCents: booking.netCents,
                    quantityE8: booking.quantityE8,
                    splitNumerator: booking.splitNumerator,
                    splitDenominator: booking.splitDenominator
                )
            }
        }
        .contentShape(Rectangle())
    }

    private var mark: (systemImage: String, label: String)? {
        switch booking.source {
        case .manual: nil
        case .csv: ("arrow.down.doc", AppLanguage.text("Imported from a CSV file"))
        case .consorsbankPDF, .ingPDF: ("arrow.down.doc", AppLanguage.text("Imported from a PDF"))
        }
    }
}

struct ActivityDerivedRow: View {
    let entry: PortfolioDerivedEntry
    let transfer: Bool
    let alone: Bool
    let depot: String?

    var body: some View {
        TrailingRow {
            if !alone && entry.saleID != nil {
                Color.clear
                    .frame(height: 0)
                    .glyphColumn()
            } else {
                SecurityGlyph(instrument: entry.instrument)
                    .opacity(0.5)
            }
        } content: {
            VStack(alignment: .leading, spacing: Spacing.xxs) {
                Text(entry.instrument.displayName)
                    .foregroundStyle(.secondary)
                let kind = transfer ? AppLanguage.text("Shares missing before this transfer") : entry.reason.label
                Text(alone ? activityLine(kind, depot: depot, on: entry.occurredOn) : kind)
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .lineLimit(nil)
            }
        } trailing: {
            BookingAmountText(kind: entry.kind, netCents: 0, quantityE8: entry.quantityE8)
                .font(.subheadline)
                .foregroundStyle(.secondary)
        }
        .contentShape(Rectangle())
    }
}

struct ActivitySnapshotRow: View {
    let snapshot: PortfolioSnapshot
    let depot: String?

    var body: some View {
        let count = snapshot.positions.count
        TrailingRow {
            ActivitySymbolGlyph(systemImage: "tablecells")
        } content: {
            VStack(alignment: .leading, spacing: Spacing.xxs) {
                Text(activitySnapshotTitle)
                Text(activityLine(count == 1 ? AppLanguage.text("1 security") : AppLanguage.text("\(count.formatted(.number.locale(AppLanguage.locale))) securities"), depot: depot, on: snapshot.takenOn))
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .lineLimit(nil)
            }
        } trailing: {
            EmptyView()
        }
        .contentShape(Rectangle())
    }
}

private struct ActivitySymbolGlyph: View {
    let systemImage: String

    var body: some View {
        Image(systemName: systemImage)
            .font(.callout)
            .foregroundStyle(.secondary)
            .glyphColumn()
            .accessibilityHidden(true)
    }
}

struct ActivityMissingSection: View {
    @Environment(\.portfolioNavigator) private var navigator
    @State private var expanded = false

    let entries: [PortfolioDerivedEntry]
    let transfersOut: Set<Int>
    let splits: [Int: PortfolioSplit]
    let depotID: Int?

    var body: some View {
        let shown = expanded ? entries : Array(entries.prefix(1))
        Section {
            ForEach(shown) { entry in
                let missing = missingBooking(entry)
                TrailingRow {
                    Image(systemName: "exclamationmark.triangle")
                        .font(.callout)
                        .foregroundStyle(.secondary)
                        .glyphColumn()
                        .accessibilityHidden(true)
                } content: {
                    Text(entry.instrument.displayName)
                } trailing: {
                    EmptyView()
                } below: {
                    VStack(alignment: .leading, spacing: Spacing.s) {
                        Text(missing.text)
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                        Button {
                            navigator.addBooking(missing.draft, preferredDepotID: depotID)
                        } label: {
                            Text(missing.action)
                                .multilineTextAlignment(.leading)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .buttonStyle(.bordered)
                        .controlSize(.small)
                    }
                }
            }
        } header: {
            HStack {
                Text("Missing bookings")
                Spacer()
                if shown.count < entries.count {
                    Button {
                        expanded = true
                    } label: {
                        HStack(spacing: Spacing.xs) {
                            Text(entries.count.formatted(.number.locale(AppLanguage.locale)))
                                .monospacedDigit()
                            Image(systemName: "chevron.down")
                                .font(.subheadline.weight(.semibold))
                                .foregroundStyle(.secondary)
                        }
                        .expandedTouchArea()
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Show all \(entries.count.formatted(.number.locale(AppLanguage.locale))) missing bookings")
                } else {
                    Text(entries.count.formatted(.number.locale(AppLanguage.locale)))
                        .monospacedDigit()
                }
            }
        }
        .expensesRowBackground()
    }

    private func missingBooking(_ entry: PortfolioDerivedEntry) -> (text: String, action: String, draft: BookingDraft) {
        let shares = AppFormatters.shares(entry.quantityE8)
        let day = AppFormatters.portfolioShortDate(entry.occurredOn)
        var draft = BookingDraft(
            depot: .id(entry.accountID),
            isin: entry.instrument.isin,
            occurredOn: entry.occurredOn,
            quantityE8: entry.quantityE8
        )
        if entry.reason == .missingShares {
            let moved = entry.saleID.map(transfersOut.contains) == true ? AppLanguage.text("Transferred out") : AppLanguage.text("Sold")
            draft.kind = .transferIn
            return (AppLanguage.text("\(moved) \(shares) more shares than booked on \(day)"), AppLanguage.text("Add the Purchase"), draft)
        }
        if entry.reason == .notInHistory, let split = splits[entry.instrument.id], split.on <= entry.occurredOn,
           split.accountIDs.contains(entry.accountID) {
            let text = AppLanguage.text("The bank file of \(day) shows \(shares) more shares than booked, as the \(split.ratio) split on \(AppFormatters.portfolioShortDate(split.on)) is not booked")
            let splitDraft = BookingDraft(
                kind: .split,
                depot: .id(entry.accountID),
                isin: entry.instrument.isin,
                occurredOn: split.on,
                splitNumerator: split.parts?.numerator,
                splitDenominator: split.parts?.denominator
            )
            return (text, AppLanguage.text("Book the Split"), splitDraft)
        }
        if entry.kind == .transferIn {
            draft.kind = .transferIn
            return (AppLanguage.text("The bank file of \(day) shows \(shares) more shares than booked"), AppLanguage.text("Add the Purchase"), draft)
        }
        draft.kind = .sell
        return (AppLanguage.text("The bank file of \(day) shows \(shares) fewer shares than booked"), AppLanguage.text("Add the Sale"), draft)
    }
}
