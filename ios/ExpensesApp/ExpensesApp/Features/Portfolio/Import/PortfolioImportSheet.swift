// Owner: D
import SwiftUI

/// Imports statements, holdings files and a bookings csv from Files.
struct PortfolioImportSheet: View {
    let request: ImportRequest

    init(request: ImportRequest) {
        self.request = request
    }

    var body: some View {
        NavigationStack {
            Form {}
                .navigationTitle("Import")
                .navigationBarTitleDisplayMode(.inline)
        }
    }
}
