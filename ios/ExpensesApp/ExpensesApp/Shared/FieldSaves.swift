import SwiftUI

@MainActor @Observable
final class FieldSaves<Field: CaseIterable & Hashable, Body> {
    var errors: [Field: String] = [:]
    private var entered: [Field: Entry] = [:]
    @ObservationIgnored private var queue: Task<Void, Never>?
    @ObservationIgnored private var base: Body?
    @ObservationIgnored private var sending: [Field: Entry] = [:]

    private struct Entry {
        let id = UUID()
        let change: (inout Body) -> Void
    }

    func shown(_ stored: Body) -> Body {
        apply(entered, to: stored)
    }

    func enter(_ field: Field, _ change: @escaping (inout Body) -> Void) {
        entered[field] = Entry(change: change)
    }

    @discardableResult
    func discardSending(_ message: String) -> Set<Field> {
        var dropped: Set<Field> = []
        for (field, entry) in sending where entered[field]?.id == entry.id {
            entered[field] = nil
            errors[field] = message
            dropped.insert(field)
        }
        return dropped
    }

    func save(
        _ field: Field,
        stored: @escaping @MainActor () -> Body?,
        commit: @escaping @MainActor (inout Body) async -> String?,
        _ change: ((inout Body) -> Void)?
    ) {
        if let change {
            enter(field, change)
        }
        errors[field] = nil
        base = stored() ?? base
        let previous = queue
        queue = Task {
            await previous?.value
            guard !entered.isEmpty, let record = stored() ?? base else {
                return
            }
            let sent = entered
            var body = apply(sent, to: record)
            sending = sent
            defer { sending = [:] }
            if let failure = await commit(&body) {
                errors[field] = failure
                return
            }
            base = body
            for (field, entry) in sent where entered[field]?.id == entry.id {
                entered[field] = nil
                errors[field] = nil
            }
        }
    }

    private func apply(_ entries: [Field: Entry], to record: Body) -> Body {
        var body = record
        for field in Field.allCases {
            entries[field]?.change(&body)
        }
        return body
    }
}

extension View {
    func detailNameField(_ text: Binding<String>, endEditing: @escaping () -> Void) -> some View {
        font(.title2.weight(.semibold))
            .submitLabel(.done)
            .returnEndsEditing(text, perform: endEditing)
    }

    func returnEndsEditing(_ text: Binding<String>, perform: @escaping () -> Void) -> some View {
        onChange(of: text.wrappedValue) { previous, draft in
            if draft.contains("\n") {
                let stripped = draft.replacingOccurrences(of: "\n", with: "")
                let replacedSelection = draft.count(where: { $0 == "\n" }) == 1 && stripped.count < previous.count
                text.wrappedValue = replacedSelection ? previous : stripped
                perform()
            }
        }
    }
}
