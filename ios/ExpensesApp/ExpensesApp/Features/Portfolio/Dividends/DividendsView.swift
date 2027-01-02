import SwiftUI

struct DividendsView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dynamicTypeSize) private var typeSize

    @State private var requestedYear = PortfolioDay.year(PortfolioDay.today)
    @State private var grouping = DividendGrouping.month
    @State private var dividends: Result<PortfolioDividends, APIErrorInfo>?
    @State private var feesTaxes: Result<PortfolioFeesTaxes, APIErrorInfo>?
    @State private var income: Result<PortfolioDividendIncome, APIErrorInfo>?
    @State private var bookings: Result<[PortfolioTransaction], APIErrorInfo>?
    @State private var loadedDepotID: Int?

    private struct LoadKey: Equatable {
        let depotID: Int?
        let revision: Int
    }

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
                Group {
                    DividendsSummaryCard(page: page, year: year, income: income)
                    DividendChartSection(grouping: $grouping, year: year, page: page)
                    if case .success(let data) = income {
                        DividendIncomeSection(data: data, depotID: loadedDepotID)
                    }
                    DividendPaymentsSection(
                        year: year,
                        payments: page.payments(in: year),
                        depots: page.depots,
                        depotID: loadedDepotID,
                        chartSaysNone: grouping == .month || page.dividends.isEmpty
                    )
                }
                .disabled(loadedDepotID != model.depotScope)
            }
        }
        .refreshable {
            await load()
        }
        .navigationTitle("Dividends")
        .portfolioSubtitle(subtitle)
        .expensesScreenStyle()
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                PortfolioYearMenu(year: Binding(get: { year }, set: { requestedYear = $0 }), years: pageYears)
                if showsScope && titleLeavesRoomForDepot {
                    DepotScopeMenu(depots: model.depotList, scope: Bindable(model).depotScope)
                }
                Menu {
                    if showsScope && !titleLeavesRoomForDepot {
                        DepotScopeMenu(depots: model.depotList, scope: Bindable(model).depotScope)
                        Divider()
                    }
                    HideAmountsButton()
                } label: {
                    Label("More", systemImage: "ellipsis")
                }
            }
        }
        .navigationDestination(for: DividendIncomeRoute.self) { _ in
            if case .success(let data) = income {
                DividendIncomeList(data: data, depotID: loadedDepotID, depots: model.depotList)
            }
        }
        .task(id: LoadKey(depotID: model.depotScope, revision: model.portfolio.revision)) {
            await load()
        }
    }

    private var loaded: Result<DividendsPage, APIErrorInfo>? {
        guard let dividends, let feesTaxes, let bookings, let depots = model.portfolio.depots else {
            return nil
        }
        do {
            return .success(DividendsPage(dividends: try dividends.get(), feesTaxes: try feesTaxes.get(), bookings: try bookings.get(), depots: try depots.get(), depotID: loadedDepotID))
        } catch {
            return .failure(error)
        }
    }

    private var year: Int {
        min(max(requestedYear, pageYears.lowerBound), pageYears.upperBound)
    }

    private var showsScope: Bool {
        DepotScopeMenu.offers(model.depotList) || model.depotScope != nil
    }

    private var titleLeavesRoomForDepot: Bool {
        typeSize <= .large
    }

    private var subtitle: String {
        guard let depotID = loaded == nil ? model.depotScope : loadedDepotID else {
            return String(year)
        }
        return "\(year), \(model.depotList.depotName(depotID))"
    }

    private var pageYears: ClosedRange<Int> {
        if case .success(let page) = loaded {
            return page.years
        }
        return requestedYear...requestedYear
    }

    private func load() async {
        let depotID = model.depotScope
        async let dividends = model.chart { try await $0.portfolioDividends(depotID: depotID, token: $1) }
        async let feesTaxes = model.chart { try await $0.portfolioFeesAndTaxes(depotID: depotID, token: $1) }
        async let income = model.chart { try await $0.portfolioDividendIncome(depotID: depotID, token: $1) }
        async let bookings = model.chart { try await $0.portfolioTransactions(token: $1) }
        async let depots = model.loadDepots()
        let results = await (dividends, feesTaxes, income, bookings, depots)
        guard !Task.isCancelled, depotID == model.depotScope else {
            return
        }
        loadedDepotID = depotID
        (self.dividends, self.feesTaxes, self.income, self.bookings) = (results.0, results.1, results.2, results.3)
    }
}
