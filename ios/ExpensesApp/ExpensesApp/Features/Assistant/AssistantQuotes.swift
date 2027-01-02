import SwiftUI

@MainActor
@Observable
final class AssistantDraft {
    struct Part: Identifiable, Equatable {
        let id: Int
        let quote: String?
        var text = ""
    }

    private(set) var parts = [Part(id: 0, quote: nil)]

    var main: Part { parts[parts.count - 1] }

    var hasText: Bool {
        parts.contains { !$0.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
    }

    var message: String {
        parts.flatMap { part in
            [
                part.quote.map { $0.split(separator: "\n").map { "> \($0)" }.joined(separator: "\n") } ?? "",
                part.text.trimmingCharacters(in: .whitespacesAndNewlines),
            ]
        }
        .filter { !$0.isEmpty }
        .joined(separator: "\n\n")
    }

    func text(of id: Int) -> Binding<String> {
        Binding {
            self.parts.first { $0.id == id }?.text ?? ""
        } set: { text in
            guard let index = self.parts.firstIndex(where: { $0.id == id }) else { return }
            self.parts[index].text = text
        }
    }

    func addQuote(_ quote: String) {
        parts.append(Part(id: main.id + 1, quote: quote))
    }

    func removeQuote(_ id: Int) {
        guard let index = parts.firstIndex(where: { $0.id == id }), index > 0 else { return }
        let text = parts.remove(at: index).text
        parts[index - 1].text = [parts[index - 1].text, text].filter { !$0.isEmpty }.joined(separator: "\n")
    }

    func removeAllQuotes() {
        while parts.count > 1 {
            removeQuote(main.id)
        }
    }

    func clear() {
        parts = [Part(id: 0, quote: nil)]
    }

    nonisolated static func quoteText(_ selected: String) -> String? {
        let lines = selected.split(whereSeparator: \.isNewline)
            .map { $0.split(whereSeparator: \.isWhitespace).joined(separator: " ") }
            .filter { !$0.isEmpty }
        let text = lines.joined(separator: "\n")
        guard !text.isEmpty else { return nil }
        return text.count > maxQuoteLength ? text.prefix(maxQuoteLength).trimmingCharacters(in: .whitespacesAndNewlines) + "…" : text
    }

    private nonisolated static let maxQuoteLength = 1000
}

struct AssistantMessagePart: Equatable {
    let quoted: Bool
    var text: String

    static func parts(of message: String) -> [AssistantMessagePart] {
        var parts: [AssistantMessagePart] = []
        for line in message.split(omittingEmptySubsequences: false, whereSeparator: \.isNewline) {
            let quoted = line.hasPrefix("> ")
            let text = String(quoted ? line.dropFirst(2) : line)
            if parts.last?.quoted == quoted {
                parts[parts.count - 1].text += "\n" + text
            } else {
                parts.append(AssistantMessagePart(quoted: quoted, text: text))
            }
        }
        guard parts.contains(where: \.quoted) else {
            return [AssistantMessagePart(quoted: false, text: message)]
        }
        return parts.compactMap { part in
            let text = part.text.trimmingCharacters(in: .newlines)
            return text.isEmpty ? nil : AssistantMessagePart(quoted: part.quoted, text: text)
        }
    }
}

struct AssistantQuote: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.subheadline)
            .foregroundStyle(.secondary)
            .lineLimit(2)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.leading, Spacing.m)
            .overlay(alignment: .leading) {
                Capsule()
                    .fill(.quaternary)
                    .frame(width: 3)
            }
    }
}

struct QuotableText: View {
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @Environment(\.displayScale) private var displayScale
    let text: AttributedString
    var style: UIFont.TextStyle = .body
    var semibold = false
    var secondary = false
    var face: ((CGFloat) -> UIFont)?

    var body: some View {
        let traits = UITraitCollection(preferredContentSizeCategory: UIContentSizeCategory(dynamicTypeSize))
        let base = UIFont.preferredFont(forTextStyle: style, compatibleWith: traits)
        let font = face?(base.pointSize) ?? (semibold ? Self.font(base, adding: .traitBold) : base)
        let onlyCode = text.runs.allSatisfy { $0.inlinePresentationIntent?.contains(.code) == true }
        let trailingLeading = onlyCode ? 0 : (max(0, font.leading) * displayScale).rounded(.down) / displayScale
        SelectableText(text: Self.attributed(text, font: font, color: secondary ? .secondaryLabel : .label))
            .alignmentGuide(.firstTextBaseline) { _ in font.ascender }
            .padding(.bottom, -trailingLeading)
    }

    private static func font(_ font: UIFont, adding traits: UIFontDescriptor.SymbolicTraits) -> UIFont {
        let descriptor = font.fontDescriptor.withSymbolicTraits(font.fontDescriptor.symbolicTraits.union(traits))
        return descriptor.map { UIFont(descriptor: $0, size: font.pointSize) } ?? font
    }

    private static func attributed(_ text: AttributedString, font: UIFont, color: UIColor) -> NSAttributedString {
        let result = NSMutableAttributedString()
        for run in text.runs {
            let intent = run.inlinePresentationIntent ?? []
            var runFont = intent.contains(.code) ? UIFont.monospacedSystemFont(ofSize: font.pointSize, weight: .regular) : font
            if intent.contains(.stronglyEmphasized) { runFont = Self.font(runFont, adding: .traitBold) }
            if intent.contains(.emphasized) { runFont = Self.font(runFont, adding: .traitItalic) }
            var attributes: [NSAttributedString.Key: Any] = [.font: runFont, .foregroundColor: color]
            if intent.contains(.strikethrough) { attributes[.strikethroughStyle] = NSUnderlineStyle.single.rawValue }
            if let link = run.link { attributes[.link] = link }
            result.append(NSAttributedString(string: String(text[run.range].characters), attributes: attributes))
        }
        return result
    }
}

private struct SelectableText: UIViewRepresentable {
    @Environment(AssistantDraft.self) private var draft
    let text: NSAttributedString

    func makeCoordinator() -> Coordinator {
        Coordinator()
    }

    func makeUIView(context: Context) -> UITextView {
        let view = UITextView()
        view.delegate = context.coordinator
        view.isEditable = false
        view.isScrollEnabled = false
        view.backgroundColor = .clear
        view.textContainerInset = .zero
        view.textContainer.lineFragmentPadding = 0
        view.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        return view
    }

    func updateUIView(_ view: UITextView, context: Context) {
        let openURL = context.environment.openURL
        context.coordinator.open = { openURL($0) }
        context.coordinator.reply = { [draft] in draft.addQuote($0) }
        view.linkTextAttributes = [
            .foregroundColor: view.tintColor ?? .label,
            .underlineStyle: NSUnderlineStyle.single.rawValue,
            .underlineColor: UIColor.tertiaryLabel,
        ]
        if context.coordinator.text != text {
            context.coordinator.text = text
            view.attributedText = text
        }
    }

    func sizeThatFits(_ proposal: ProposedViewSize, uiView: UITextView, context: Context) -> CGSize? {
        let width = proposal.width.map { max($0, 1) } ?? .greatestFiniteMagnitude
        let size = uiView.sizeThatFits(CGSize(width: width, height: .greatestFiniteMagnitude))
        let scale = context.environment.displayScale
        return CGSize(width: min(size.width.rounded(.up), width), height: (size.height * scale).rounded(.up) / scale)
    }

    final class Coordinator: NSObject, UITextViewDelegate {
        var text: NSAttributedString?
        var open: (URL) -> Void = { _ in }
        var reply: (String) -> Void = { _ in }

        func textView(_ view: UITextView, editMenuForTextInRanges ranges: [NSValue], suggestedActions: [UIMenuElement]) -> UIMenu? {
            let selected = ranges.map { (view.text as NSString).substring(with: $0.rangeValue) }.joined(separator: "\n")
            guard !selected.contains(hiddenAmount), let quote = AssistantDraft.quoteText(selected) else { return nil }
            let action = UIAction(title: AppLanguage.text("Reply"), image: UIImage(systemName: "arrowshape.turn.up.left")) { [weak self, weak view] _ in
                view?.selectedTextRange = nil
                self?.reply(quote)
            }
            return UIMenu(children: [action] + suggestedActions)
        }

        func textView(_ view: UITextView, primaryActionFor item: UITextItem, defaultAction: UIAction) -> UIAction? {
            guard case let .link(url) = item.content else { return defaultAction }
            return UIAction { [weak self] _ in self?.open(url) }
        }

        func textView(_ view: UITextView, menuConfigurationFor item: UITextItem, defaultMenu: UIMenu) -> UITextItem.MenuConfiguration? {
            nil
        }
    }
}
