// Owner: D
import SwiftUI

/// Dividends by year: summary, chart by security, dividend income and payments by month.
struct DividendsView: View {
    @Environment(AppModel.self) private var model

    @State private var year = PortfolioDay.year(PortfolioDay.today)
    @State private var grouping = DividendGrouping.month
    @State private var dividends: Result<PortfolioDividends, APIErrorInfo>?
    @State private var feesTaxes: Result<PortfolioFeesTaxes, APIErrorInfo>?
    @State private var income: Result<PortfolioDividendIncome, APIErrorInfo>?
    @State private var bookings: Result<[PortfolioTransaction], APIErrorInfo>?

    var body: some View {
        List {
            switch loaded {
            case nil:
                LoadingStateSection(title: AppLanguage.text("Loading dividends"))
            case .failure(let error):
                UnavailableStateSection(title: AppLanguage.text("Couldn't load dividends"), systemImage: "exclamationmark.triangle", message: error.message) {
                    await load()
                }
            case .success(let page):
                DividendsSummaryCard(page: page, year: year, income: income)
                DividendChartSection(grouping: $grouping, year: year, page: page)
                if case .success(let data) = income {
                    DividendIncomeSection(data: data)
                }
                DividendPaymentsSection(year: year, payments: page.payments(in: year), depots: page.depots, chartSaysNone: grouping == .month || page.dividends.isEmpty)
            }
        }
        .refreshable {
            await load()
        }
        .navigationTitle("Dividends")
        .navigationSubtitle(String(year))
        .expensesScreenStyle()
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                PortfolioYearMenu(year: $year, years: pageYears)
                Menu {
                    HideAmountsButton()
                } label: {
                    Label("More", systemImage: "ellipsis")
                }
            }
        }
        .navigationDestination(for: DividendIncomeRoute.self) { _ in
            if case .success(let data) = income {
                DividendIncomeList(data: data)
            }
        }
        .task(id: model.portfolio.revision) {
            await load()
        }
        // Deleting a year's last booking can take the year out of reach.
        .onChange(of: pageYears) { _, years in
            // A failed refresh keeps the chosen year.
            if case .success = loaded {
                year = min(max(year, years.lowerBound), years.upperBound)
            }
        }
    }

    /// The page's data once every part it needs has loaded; the estimate may fail on its own.
    private var loaded: Result<DividendsPage, APIErrorInfo>? {
        guard let dividends, let feesTaxes, let bookings, let depots = model.portfolio.depots else {
            return nil
        }
        do {
            return .success(DividendsPage(dividends: try dividends.get(), feesTaxes: try feesTaxes.get(), bookings: try bookings.get(), depots: try depots.get()))
        } catch {
            return .failure(error)
        }
    }

    private var pageYears: ClosedRange<Int> {
        if case .success(let page) = loaded {
            return page.years
        }
        let thisYear = PortfolioDay.year(PortfolioDay.today)
        return thisYear...thisYear
    }

    private func load() async {
        async let dividends = model.chart { try await $0.portfolioDividends(depotID: nil, token: $1) }
        async let feesTaxes = model.chart { try await $0.portfolioFeesAndTaxes(depotID: nil, token: $1) }
        async let income = model.chart { try await $0.portfolioDividendIncome(depotID: nil, token: $1) }
        async let bookings = model.chart { try await $0.portfolioTransactions(token: $1) }
        async let depots: Void = model.loadDepots()
        let results = await (dividends, feesTaxes, income, bookings, depots)
        guard !Task.isCancelled else {
            return
        }
        (self.dividends, self.feesTaxes, self.income, self.bookings) = (results.0, results.1, results.2, results.3)
    }
}
