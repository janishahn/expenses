// Owner: B
import SwiftUI

/// One security across every real depot (`depotID` nil) or within one depot.
struct HoldingView: View {
    let instrumentID: Int
    let depotID: Int?

    init(instrumentID: Int, depotID: Int?) {
        self.instrumentID = instrumentID
        self.depotID = depotID
    }

    var body: some View {
        List {}
            .navigationTitle("Holding")
            .expensesScreenStyle()
    }
}
