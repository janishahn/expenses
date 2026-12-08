// Owner: C
import SwiftUI

// MARK: - The ledger (the web's PortfolioActivityPage)

/// What Activity lists: every booking, every depot (paper ones too), and each depot's holdings
/// files and the entries the ledger derives, as their bookings are listed.
struct ActivityLedger {
    var bookings: [PortfolioTransaction]
    var depots: [PortfolioAccount]
    var snapshots: [PortfolioSnapshot]
    var entries: [PortfolioDerivedEntry]

    /// Whether there is anything to list before filters.
    var isEmpty: Bool {
        bookings.isEmpty && snapshots.isEmpty
    }

    /// The bookings that move shares out without a sale, also those the filters hide.
    var transfersOut: Set<Int> {
        Set(bookings.filter { $0.kind == .transferOut }.map(\.id))
    }

    /// The years the Period filter offers: those of the bookings and holdings files, newest first.
    var years: [Int] {
        let days = bookings.map(\.occurredOn) + snapshots.map(\.takenOn)
        return Set(days.map(PortfolioDay.year)).sorted(by: >)
    }

    /// The securities the Security filter offers: those of the bookings and holdings files.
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

    /// The bookings the filters leave, and every row of the list.
    func shown(_ filter: PortfolioActivityFilter) -> (bookings: [PortfolioTransaction], items: [ActivityItem]) {
        let shownBookings = bookings.filter { matches($0, filter) }
        let shownEntries = entries.filter { matches($0, filter) }
        // A file shows with the entries it explains, such as a security the bank no longer
        // holds, and else by its own day, depot and securities.
        let shownSnapshots = snapshots.filter { snapshot in
            shownEntries.contains { $0.snapshotID == snapshot.id }
                || (matches(snapshot, filter)
                    && (filter.instrumentID == nil || snapshot.positions.contains { $0.instrument.id == filter.instrumentID }))
        }
        return (shownBookings, activityItems(shownBookings, entries: shownEntries, snapshots: shownSnapshots))
    }

    /// The entries a missing booking would explain, for the depot and security shown and a
    /// security the search names, oldest first. All depots means the real ones, as on the
    /// overview.
    func missing(_ filter: PortfolioActivityFilter) -> [PortfolioDerivedEntry] {
        let paper = Set(depots.filter(\.isPaper).map(\.id))
        return missingBookings(entries)
            .filter { entry in filter.depotID.map { entry.accountID == $0 } ?? !paper.contains(entry.accountID) }
            .filter { filter.instrumentID == nil || $0.instrument.id == filter.instrumentID }
            .filter { Self.contains(filter.query, in: [$0.instrument.displayName, $0.instrument.isin]) }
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

    // A holdings file is not a booking type, so a Type filter hides it. The Security filter is
    // applied where its entries are known (see `shown`).
    private func matches(_ snapshot: PortfolioSnapshot, _ filter: PortfolioActivityFilter) -> Bool {
        if let year = filter.year, PortfolioDay.year(snapshot.takenOn) != year { return false }
        if filter.kind != nil { return false }
        if let depot = filter.depotID, snapshot.accountID != depot { return false }
        return Self.contains(filter.query, in: [activitySnapshotTitle, depots.depotName(snapshot.accountID)]
            + snapshot.positions.flatMap { [$0.instrument.displayName, $0.instrument.isin] })
    }

    private static func contains(_ query: String, in texts: [String]) -> Bool {
        let needle = query.trimmingCharacters(in: .whitespaces)
        return needle.isEmpty || texts.contains { $0.localizedCaseInsensitiveContains(needle) }
    }

    // Bookings newest first, with the ledger's own entries where the ledger puts them: a
    // holdings file and what it explains at the end of its day, so above that day's bookings,
    // and missing shares just before their sale, so below it.
    private func activityItems(
        _ bookings: [PortfolioTransaction],
        entries: [PortfolioDerivedEntry],
        snapshots: [PortfolioSnapshot]
    ) -> [ActivityItem] {
        let transfersOut = transfersOut
        func derived(_ entry: PortfolioDerivedEntry) -> ActivityItem {
            .derived(entry, transfer: entry.saleID.map(transfersOut.contains) ?? false, alone: false)
        }
        let shownSales = Set(bookings.map(\.id))
        let shownSnapshots = Set(snapshots.map(\.id))
        var afterSale: [Int: [PortfolioDerivedEntry]] = [:]
        // Items that open their day.
        var dayTops: [[ActivityItem]] = snapshots.map { snapshot in
            [.snapshot(snapshot)] + entries.filter { $0.snapshotID == snapshot.id }.map(derived)
        }
        for entry in entries {
            if let sale = entry.saleID, shownSales.contains(sale) {
                afterSale[sale, default: []].append(entry)
            } else if entry.snapshotID.map({ !shownSnapshots.contains($0) }) ?? true {
                dayTops.append([.derived(entry, transfer: entry.saleID.map(transfersOut.contains) ?? false, alone: true)])
            }
        }
        // Newest first; on one day, the file the ledger applies last first; else as listed.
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

/// One row of the ledger: a booking, an entry the ledger derives, or a holdings file.
enum ActivityItem: Identifiable {
    case booking(PortfolioTransaction)
    /// `transfer`: missing shares before a transfer out rather than a sale. `alone`: the
    /// filters hide the holdings file or sale it follows, which name its depot and day.
    case derived(PortfolioDerivedEntry, transfer: Bool, alone: Bool)
    case snapshot(PortfolioSnapshot)

    // Derived ids are unique within one depot's response.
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

/// A month of the ledger with its rows, newest first.
struct ActivityMonth: Identifiable {
    let month: CalendarMonth
    var rows: [ActivityItem]

    var id: String { rows[0].id }

    /// Items by month, cut into pages of about 100 rows that end on a whole month, so a
    /// month's net always sums the rows under it.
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

    /// "December", or "December 2025" outside the current year.
    var title: String {
        if month.year != Calendar.gregorianDays.component(.year, from: .now) {
            return month.title
        }
        return month.start.formatted(Date.FormatStyle(locale: AppFormatters.displayLocale, timeZone: .gmt).month(.wide))
    }
}

var activitySnapshotTitle: String { AppLanguage.text("Holdings from the bank file") }

/// "3 Dec": a row's day, under a section that names the month and year.
func activityDay(_ day: Date) -> String {
    day.formatted(Date.FormatStyle(locale: AppFormatters.displayLocale, timeZone: .gmt).day().month(.abbreviated))
}

/// "Delete the buy on 28 Oct?": the confirmation names the booking.
func bookingDeleteTitle(_ booking: PortfolioTransaction) -> String {
    AppLanguage.text("Delete the \(booking.kind.label.lowercased()) on \(AppFormatters.portfolioShortDate(booking.occurredOn))?")
}

/// "Buy on 2 Dec", or "Buy in Long-term on 2 Dec" where the list shows several depots.
private func activityLine(_ what: String, depot: String?, on day: Date) -> String {
    depot.map { AppLanguage.text("\(what) in \($0) on \(activityDay(day))") } ?? AppLanguage.text("\(what) on \(activityDay(day))")
}

/// "4 shares", "1 share".
func activityShares(_ quantityE8: Int) -> String {
    "\(AppFormatters.shares(quantityE8)) \(quantityE8 == 100_000_000 ? "share" : "shares")"
}

// MARK: - Rows

/// The amount a booking moves: what was paid in ink, what came in with "+" in the income tone.
/// Transfers show the shares they move and splits their ratio, since they move no cash.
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

/// A booking: its security (or its depot for a fee or tax without one), its type, depot and
/// day, and the amount it moves, with a mark when it was imported.
struct ActivityBookingRow: View {
    let booking: PortfolioTransaction
    let depots: [PortfolioAccount]
    /// Whether the list shows several depots, so the row names its own.
    let showsDepot: Bool

    var body: some View {
        // A booking without a security already has its depot as its title.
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
                    // Wraps, so the day is never cut off.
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
        // Unlike the holdings file's table glyph, so an imported booking never reads as one.
        case .csv: ("arrow.down.doc", AppLanguage.text("Imported from a CSV file"))
        case .consorsbankPDF, .ingPDF: ("arrow.down.doc", AppLanguage.text("Imported from a PDF"))
        }
    }
}

/// An entry the ledger derives: not editable, so it opens its security in that depot. Its
/// title, glyph and shares are muted, so it never reads as a booking. Below the holdings file
/// or sale it follows, which names its depot and day, its line names only the kind; under its
/// own sale it leaves the glyph to the sale's.
struct ActivityDerivedRow: View {
    let entry: PortfolioDerivedEntry
    let transfer: Bool
    let alone: Bool
    /// The entry's depot, where the list shows several.
    let depot: String?

    var body: some View {
        TrailingRow {
            if !alone && entry.saleID != nil {
                // No height, so the empty column keeps the row as tall as the others.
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

/// A bank's holdings file at the top of its day. It opens its positions.
struct ActivitySnapshotRow: View {
    let snapshot: PortfolioSnapshot
    /// The file's depot, where the list shows several.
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

/// A row's symbol where it has no security: a depot's fee or tax, or a holdings file.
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

// MARK: - Missing bookings

/// Above the ledger: each entry a missing booking would explain, with the booking to add.
/// One shows before All N, so the ledger stays in the first screen.
struct ActivityMissingSection: View {
    @Environment(\.portfolioNavigator) private var navigator
    @State private var expanded = false

    let entries: [PortfolioDerivedEntry]
    let transfersOut: Set<Int>
    /// The split each security's depot held into without booking it, by security.
    let splits: [Int: PortfolioSplit]
    /// The depot Activity is filtered to, where new bookings start.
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
            // The count reads the same with one entry as with several; while some are
            // folded away, it opens them.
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

    // What an entry asks for, in words, and the booking that would explain it. The user adds
    // the cost of shares bought, or the price of shares sold; the type stays switchable.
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
        // A forward split the depot has not booked leaves the file with more shares: booking
        // it explains them.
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
