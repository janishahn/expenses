// Owner: C
import SwiftUI

/// Activity's Period, Type, Depot and Security filters. Changes apply as they are made.
struct ActivityFilterSheet: View {
    @Binding var filter: PortfolioActivityFilter
    let years: [Int]
    let depots: [PortfolioAccount]
    let instruments: [PortfolioInstrument]

    var body: some View {
        FilterSheet(canClear: filter.hasFilters) {
            filter = PortfolioActivityFilter(query: filter.query)
        } content: {
            Section {
                Picker("Period", selection: $filter.year) {
                    Text("All time").tag(Int?.none)
                    ForEach(years, id: \.self) { year in
                        Text(String(year)).tag(Optional(year))
                    }
                }
                Picker("Type", selection: $filter.kind) {
                    Text("All types").tag(PortfolioTransactionKind?.none)
                    ForEach(PortfolioTransactionKind.allCases) { kind in
                        Text(kind.label).tag(Optional(kind))
                    }
                }
                Picker("Depot", selection: $filter.depotID) {
                    Text("All depots").tag(Int?.none)
                    ForEach(depots.archivedLast) { depot in
                        Text(depots.depotName(depot.id)).tag(Optional(depot.id))
                    }
                }
                Picker("Security", selection: $filter.instrumentID) {
                    Text("All securities").tag(Int?.none)
                    ForEach(instruments) { instrument in
                        Label {
                            Text(instrument.displayName)
                        } icon: {
                            SecurityGlyph(instrument: instrument)
                        }
                        .tag(Optional(instrument.id))
                    }
                }
                .pickerStyle(.navigationLink)
            }
            .expensesRowBackground()
        }
    }
}

extension PortfolioActivityFilter {
    /// Any filter set, search aside.
    var hasFilters: Bool {
        year != nil || kind != nil || depotID != nil || instrumentID != nil
    }
}

/// A bank's holdings file: its depot and day, the positions as the bank listed them, and
/// Remove.
struct ActivitySnapshotSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss

    let snapshot: PortfolioSnapshot
    let depots: [PortfolioAccount]

    @State private var confirming = false
    @State private var removing = false
    @State private var removed = 0
    @State private var failure: String?

    var body: some View {
        NavigationStack {
            List {
                Section {
                    LabeledContent("Depot", value: depots.depotName(snapshot.accountID))
                    LabeledContent("Holdings on", value: AppFormatters.portfolioDate(snapshot.takenOn))
                }
                .expensesRowBackground()

                Section {
                    ForEach(snapshot.positions, id: \.instrument.id) { position in
                        TrailingRow {
                            SecurityGlyph(instrument: position.instrument)
                        } content: {
                            VStack(alignment: .leading, spacing: Spacing.xxs) {
                                Text(position.instrument.displayName)
                                Text(activityShares(position.quantityE8))
                                    .font(.subheadline)
                                    .foregroundStyle(.secondary)
                                    .monospacedDigit()
                            }
                        } trailing: {
                            AmountText(position.costCents)
                        }
                        .accessibilityElement(children: .combine)
                    }
                } header: {
                    HStack {
                        Text("Positions")
                        Spacer()
                        Text("Cost")
                    }
                }
                .expensesRowBackground()

                Section {
                    Button("Remove Holdings", role: .destructive) {
                        confirming = true
                    }
                    .disabled(removing)
                }
                .expensesRowBackground()
            }
            .navigationTitle(activitySnapshotTitle)
            .navigationBarTitleDisplayMode(.inline)
            .expensesScreenStyle()
            .toolbar {
                // The close button leaves room for the long title to stay centred, where Done
                // pushed it to the leading edge.
                ToolbarItem(placement: .cancellationAction) {
                    Button(role: .close) {
                        dismiss()
                    }
                }
            }
            .activitySnapshotRemoval(isPresented: $confirming) {
                await remove()
            }
            .failureAlert(AppLanguage.text("Couldn't remove the holdings"), message: $failure)
            .sensoryFeedback(.success, trigger: removed)
        }
    }

    private func remove() async {
        removing = true
        defer { removing = false }
        switch await model.portfolioWrite({ try await $0.deletePortfolioSnapshot(id: snapshot.id, token: $1) }) {
        case .success:
            removed += 1
            dismiss()
        case .failure(let error):
            failure = error.message
        }
    }
}

extension View {
    /// Asks before removing a holdings file: later sales may then miss shares.
    func activitySnapshotRemoval(isPresented: Binding<Bool>, remove: @escaping () async -> Void) -> some View {
        alert(AppLanguage.text("Remove these holdings?"), isPresented: isPresented) {
            Button("Cancel", role: .cancel) {}
            Button("Remove", role: .destructive) {
                Task { await remove() }
            }
        } message: {
            Text("Sales that only this file explains will then have missing shares.")
        }
    }
}
