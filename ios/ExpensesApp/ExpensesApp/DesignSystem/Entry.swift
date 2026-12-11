import SwiftUI

struct ChipFlow: Layout {
    var spacing: CGFloat = 8

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let rows = rows(for: subviews, width: proposal.width ?? .infinity)
        let height = rows.map(\.height).reduce(0, +) + spacing * CGFloat(max(rows.count - 1, 0))
        return CGSize(width: proposal.width ?? rows.map(\.width).max() ?? 0, height: height)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var y = bounds.minY
        for row in rows(for: subviews, width: bounds.width) {
            var x = bounds.minX
            for index in row.indices {
                let size = subviews[index].sizeThatFits(ProposedViewSize(width: bounds.width, height: nil))
                subviews[index].place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(size))
                x += size.width + spacing
            }
            y += row.height + spacing
        }
    }

    private func rows(for subviews: Subviews, width: CGFloat) -> [(indices: [Int], width: CGFloat, height: CGFloat)] {
        var rows: [(indices: [Int], width: CGFloat, height: CGFloat)] = []
        for index in subviews.indices {
            let size = subviews[index].sizeThatFits(ProposedViewSize(width: width, height: nil))
            if let last = rows.last, last.width + spacing + size.width <= width {
                rows[rows.count - 1].indices.append(index)
                rows[rows.count - 1].width += spacing + size.width
                rows[rows.count - 1].height = max(last.height, size.height)
            } else {
                rows.append(([index], size.width, size.height))
            }
        }
        return rows
    }
}

struct EntryChip<Leading: View, Title: View>: View {
    @Environment(\.colorSchemeContrast) private var contrast

    let isSet: Bool
    let leading: Leading
    let title: Title

    init(isSet: Bool, @ViewBuilder leading: () -> Leading, @ViewBuilder title: () -> Title) {
        self.isSet = isSet
        self.leading = leading()
        self.title = title()
    }

    var body: some View {
        HStack(spacing: Spacing.s) {
            leading
                .foregroundStyle(.secondary)
            title
                .lineLimit(1)
        }
        .font(.subheadline)
        .foregroundStyle(.primary)
        .padding(.horizontal, Spacing.m)
        .frame(minHeight: 34)
        .background(Color.primary.opacity(isSet ? 0.12 : 0.05), in: .capsule)
        .overlay {
            if !isSet && contrast == .increased {
                Capsule()
                    .strokeBorder(Color.primary.opacity(0.45), lineWidth: 1)
            }
        }
        .contentShape(Rectangle().inset(by: -5))
    }
}

extension EntryChip where Title == Text {
    init(_ title: String, isSet: Bool, @ViewBuilder leading: () -> Leading) {
        self.init(isSet: isSet, leading: leading) {
            Text(title)
        }
    }
}

extension EntryChip where Leading == Image, Title == Text {
    init(_ title: String, systemImage: String, isSet: Bool) {
        self.init(title, isSet: isSet) {
            Image(systemName: systemImage)
        }
    }
}

struct EntryAmountField: View {
    @Environment(\.colorScheme) private var scheme

    @Binding var text: String
    let income: Bool
    var prompt = AppFormatters.euros(0)
    var keyboard = UIKeyboardType.decimalPad

    var body: some View {
        TextField("Amount", text: $text, prompt: Text(prompt))
            .font(.largeTitle.weight(.semibold))
            .monospacedDigit()
            .keyboardType(keyboard)
            .foregroundStyle(income ? ExpensesTheme.income(for: scheme) : .primary)
    }
}

struct FieldError: View {
    @Environment(\.colorScheme) private var scheme

    let message: String

    init(_ message: String) {
        self.message = message
    }

    var body: some View {
        Text(message)
            .font(.footnote)
            .foregroundStyle(ExpensesTheme.expense(for: scheme))
            .fixedSize(horizontal: false, vertical: true)
            .task(id: message) {
                AccessibilityNotification.Announcement(message).post()
            }
    }
}

extension View {
    func fieldError(_ message: String?) -> some View {
        VStack(alignment: .leading, spacing: Spacing.xs) {
            self
            if let message {
                FieldError(message)
            }
        }
    }
}

struct DiscardButton: View {
    @Environment(\.dismiss) private var dismiss
    @State private var confirming = false

    let hasChanges: Bool

    var body: some View {
        Button("Cancel", role: .cancel) {
            if hasChanges {
                confirming = true
            } else {
                dismiss()
            }
        }
        .confirmationDialog("Discard Changes?", isPresented: $confirming) {
            Button("Discard Changes", role: .destructive) {
                dismiss()
            }
            Button("Keep Editing", role: .cancel) {}
        }
    }
}
