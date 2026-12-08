// Owner: D
import SwiftUI

/// A calendar year of the real depots: gains, dividends, taxes, fees, closed positions and the
/// Vorabpauschale estimate.
struct YearSummaryView: View {
    @Environment(AppModel.self) private var model

    @State private var year = PortfolioDay.year(PortfolioDay.today)
    // Each result keeps its year, so another year's figures never stand in while these load.
    @State private var summary: (year: Int, result: Result<PortfolioYearSummary, APIErrorInfo>)?
    @State private var estimate: (year: Int, result: Result<PortfolioVorabpauschale, APIErrorInfo>)?
    @State private var returns: Result<PortfolioReturns, APIErrorInfo>?
    // The years with a booking, from the last summary loaded, so the stepper works while
    // another year loads.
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
            switch summary.flatMap({ $0.year == year ? $0.result : nil }) {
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
                YearByKindSection(summary: data)
                YearClosedSection(summary: data)
                YearTaxesSection(summary: data)
                YearFeesSection(summary: data)
                VorabpauschaleSections(year: data.year, estimate: estimate.flatMap { $0.year == year ? $0.result : nil }) {
                    await loadEstimate()
                }
            }
        }
        .refreshable {
            async let year: Void = loadYear()
            async let returns: Void = loadReturns()
            _ = await (year, returns)
        }
        .navigationTitle("Year Summary")
        .navigationSubtitle(String(year))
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
            case .funds:
                if case .success(let data) = estimate?.result {
                    VorabpauschaleFundList(data: data)
                }
            }
        }
        .task(id: LoadKey(year: year, revision: model.portfolio.revision)) {
            await loadYear()
        }
        .task(id: model.portfolio.revision) {
            await loadReturns()
        }
        .portfolioCSVExporter($export)
        .failureAlert(AppLanguage.text("Couldn't export the CSV"), message: $failure)
    }

    private func loadYear() async {
        async let summary: Void = loadSummary()
        async let estimate: Void = loadEstimate()
        _ = await (summary, estimate)
    }

    private func loadSummary() async {
        let year = year
        let result = await model.chart { try await $0.portfolioYearSummary(year: year, token: $1) }
        // A refresh that ends after the year changed is dropped.
        guard !Task.isCancelled, year == self.year else {
            return
        }
        summary = (year, result)
        if case .success(let data) = result {
            years = data.years
        }
    }

    private func loadEstimate() async {
        let year = year
        let result = await model.chart { try await $0.portfolioVorabpauschale(year: year, token: $1) }
        if !Task.isCancelled, year == self.year {
            estimate = (year, result)
        }
    }

    // The year's gain comes from the same per-year returns as the Portfolio page's Returns.
    private func loadReturns() async {
        let result = await model.chart { try await $0.portfolioReturns(depotID: nil, token: $1) }
        if !Task.isCancelled {
            returns = result
        }
    }

    private func exportCSV(_ table: YearSummaryTable) async {
        let year = year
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
