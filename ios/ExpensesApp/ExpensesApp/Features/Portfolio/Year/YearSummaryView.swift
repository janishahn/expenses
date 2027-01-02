import SwiftUI

struct YearSummaryView: View {
    @Environment(AppModel.self) private var model

    @State private var year = PortfolioDay.year(PortfolioDay.today)
    @State private var summary: (year: Int, result: Result<PortfolioYearSummary, APIErrorInfo>)?
    @State private var returns: Result<PortfolioReturns, APIErrorInfo>?
    @State private var years: [Int] = []
    @State private var exporting: YearSummaryTable?
    @State private var export: PortfolioCSVDocument?
    @State private var failure: String?

    private struct LoadKey: Equatable {
        let year: Int
        let revision: Int
    }

    var body: some View {
        List {
            switch shown?.result {
            case nil:
                LoadingStateSection(title: AppLanguage.text("Loading the year"))
            case .failure(let error):
                UnavailableStateSection(title: AppLanguage.text("Couldn't load the year summary"), systemImage: "exclamationmark.triangle", message: error.message) {
                    await loadYear()
                }
            case .success(let data):
                YearSummaryCard(summary: data, returns: returns)
                if let value = data.value {
                    YearValueSection(value: value)
                }
                Group {
                    YearByKindSection(summary: data)
                    YearClosedSection(summary: data)
                }
                .disabled(shown?.year != year)
                YearTaxesSection(summary: data)
                YearFeesSection(summary: data)
            }
        }
        .refreshable {
            async let year: Void = loadYear()
            async let returns: Void = loadReturns()
            _ = await (year, returns)
        }
        .navigationTitle("Year Summary")
        .navigationSubtitle(subtitle)
        .expensesScreenStyle()
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                let thisYear = PortfolioDay.year(PortfolioDay.today)
                PortfolioYearMenu(year: $year, years: (years + [thisYear]).min()!...(years + [thisYear]).max()!)
                Menu {
                    Button("Export Bookings CSV…", systemImage: "square.and.arrow.up") {
                        Task { await exportCSV(.bookings) }
                    }
                    Button("Export Closed Positions CSV…", systemImage: "square.and.arrow.up") {
                        Task { await exportCSV(.closed) }
                    }
                    Divider()
                    HideAmountsButton()
                } label: {
                    Label("More", systemImage: "ellipsis")
                }
                .disabled(exporting != nil)
            }
        }
        .navigationDestination(for: YearSummaryRoute.self) { route in
            switch route {
            case .byKind:
                if case .success(let data) = summary?.result {
                    YearByKindList(summary: data)
                }
            case .closed:
                if case .success(let data) = summary?.result {
                    YearClosedList(summary: data)
                }
            }
        }
        .task(id: LoadKey(year: year, revision: model.portfolio.revision)) {
            await loadYear()
        }
        .task(id: model.portfolio.revision) {
            await loadReturns()
        }
        .task(id: model.portfolio.revision) {
            await model.loadDepots()
        }
        .portfolioCSVExporter($export)
        .failureAlert(AppLanguage.text("Couldn't export the CSV"), message: $failure)
    }

    private var shown: (year: Int, result: Result<PortfolioYearSummary, APIErrorInfo>)? {
        if let summary, summary.year != year, case .failure = summary.result {
            return nil
        }
        return summary
    }

    private var subtitle: String {
        let year = String(shown?.year ?? year)
        return DepotScopeMenu.offers(model.depotList) ? "\(year), \(AppLanguage.text("All real depots"))" : year
    }

    private func loadYear() async {
        let year = year
        let result = await model.chart { try await $0.portfolioYearSummary(year: year, token: $1) }
        guard !Task.isCancelled, year == self.year else {
            return
        }
        summary = (year, result)
        if case .success(let data) = result {
            years = data.years
        }
    }

    private func loadReturns() async {
        let result = await model.chart { try await $0.portfolioReturns(depotID: nil, token: $1) }
        if !Task.isCancelled {
            returns = result
        }
    }

    private func exportCSV(_ table: YearSummaryTable) async {
        exporting = table
        defer { exporting = nil }
        switch await model.chart({ try await $0.portfolioYearSummaryCSV(year: year, table: table, token: $1) }) {
        case .success(let download):
            export = PortfolioCSVDocument(download)
        case .failure(let error):
            failure = error.message
        }
    }
}
