// Owner: C
import SwiftUI

/// The ledger of bookings with its filters, missing bookings and the ledger's own entries.
/// A tab root (`filter` empty) or pushed with filters set.
struct PortfolioActivityView: View {
    let filter: PortfolioActivityFilter

    init(filter: PortfolioActivityFilter = PortfolioActivityFilter()) {
        self.filter = filter
    }

    var body: some View {
        List {}
            .navigationTitle("Activity")
            .expensesScreenStyle()
    }
}
