// Owner: A
import SwiftUI

/// The portfolio overview: summary, value chart, allocation, holdings, tags, period and returns.
/// A tab root or a More page; the scope is `model.depotScope`.
struct PortfolioOverviewView: View {
    var body: some View {
        List {}
            .navigationTitle("Portfolio")
            .expensesScreenStyle()
    }
}
