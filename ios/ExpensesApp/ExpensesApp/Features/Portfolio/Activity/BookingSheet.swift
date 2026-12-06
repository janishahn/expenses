// Owner: C
import SwiftUI

/// Adds a booking from a draft, or edits a stored one with Delete.
struct BookingSheet: View {
    let request: BookingRequest

    init(request: BookingRequest) {
        self.request = request
    }

    var body: some View {
        NavigationStack {
            Form {}
                .navigationTitle("Add Booking")
                .navigationBarTitleDisplayMode(.inline)
        }
    }
}
