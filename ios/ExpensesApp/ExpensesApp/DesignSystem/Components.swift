import Charts
import SwiftUI

/// One category's part of a total, with its share already worded.
struct CategoryShare: Identifiable {
    let id: String
    let categoryID: Int?
    let name: String
    /// The category's palette slot; nil is gray.
    let color: Int?
    let cents: Int
    let share: String
}

/// At most this many categories keep their own color in a chart or legend; the rest
/// share one gray Other.
let chartCategoryLimit = 7

// Other's id; the control character keeps it apart from any category name.
private let otherShareID = "\u{0}other"

/// Category shares as a donut, the largest seven by amount and the rest as Other, each
/// named beside it.
struct CategoryShareDonut<Center: View>: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    @Environment(\.dynamicTypeSize) private var typeSize
    // The total in the middle grows with the text, so the ring does too.
    @ScaledMetric(relativeTo: .footnote) private var diameter = 112.0

    let slices: [CategoryShare]
    @ViewBuilder let center: Center

    var body: some View {
        // At accessibility sizes the names go under the ring.
        let layout = typeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: Spacing.l))
            : AnyLayout(HStackLayout(spacing: Spacing.l))
        let shown = shownSlices
        layout {
            Chart(shown) { slice in
                SectorMark(angle: .value(AppLanguage.text("Amount"), slice.cents), innerRadius: .ratio(0.64), angularInset: 1)
                    .foregroundStyle(ExpensesTheme.category(slice.color, for: scheme))
                    .accessibilityLabel(slice.name)
                    .accessibilityValue(accessibilityValue(slice))
            }
            .chartLegend(.hidden)
            .frame(width: diameter, height: diameter)
            .overlay {
                center
            }

            VStack(alignment: .leading, spacing: Spacing.xs) {
                ForEach(shown) { slice in
                    HStack(spacing: Spacing.s) {
                        Circle()
                            .fill(ExpensesTheme.category(slice.color, for: scheme))
                            .frame(width: 8, height: 8)
                        Text(slice.name)
                            .lineLimit(1)
                        Spacer()
                        Text(slice.share)
                            .monospacedDigit()
                            .foregroundStyle(.secondary)
                    }
                    .font(.subheadline)
                }
            }
        }
        .padding(.vertical, Spacing.s)
    }

    private var sorted: [CategoryShare] {
        slices.sorted { $0.cents > $1.cents }
    }

    // The seven largest keep their color; the rest fold into Other.
    private var shownSlices: [CategoryShare] {
        let sorted = sorted
        guard sorted.count > chartCategoryLimit else {
            return sorted
        }
        let total = sorted.reduce(0) { $0 + $1.cents }
        let otherCents = sorted.dropFirst(chartCategoryLimit).reduce(0) { $0 + $1.cents }
        let other = CategoryShare(id: otherShareID, categoryID: nil, name: AppLanguage.text("Other"), color: nil, cents: otherCents, share: AppFormatters.percent(otherCents, of: total))
        return Array(sorted.prefix(chartCategoryLimit)) + [other]
    }

    // Other names what it holds, with each amount.
    private func accessibilityValue(_ slice: CategoryShare) -> String {
        guard slice.id == otherShareID else {
            return model.amountString(slice.cents)
        }
        let folded = sorted.dropFirst(chartCategoryLimit).map { "\($0.name) \(model.amountString($0.cents))" }
        return ([model.amountString(slice.cents)] + folded).joined(separator: ", ")
    }
}

/// A euro amount that follows privacy mode. While amounts are hidden it shows a blurred
/// fixed placeholder, so neither the digits nor the length of the real amount show.
/// An amount never wraps, truncates or shrinks; a row that cannot fit it stacks instead.
struct AmountText: View {
    @Environment(AppModel.self) private var model

    private let text: String
    private let decimals: Bool
    private let currencyCode: String?

    /// `signed` puts + or − in front, as for changes and nets.
    init(_ cents: Int, decimals: Bool = true, signed: Bool = false) {
        text = signed ? AppFormatters.signedEuros(cents, decimals: decimals) : AppFormatters.euros(cents, decimals: decimals)
        self.decimals = decimals
        currencyCode = nil
    }

    init(_ cents: Int, currencyCode: String, signed: Bool = false) {
        text = signed
            ? AppFormatters.sign(cents) + AppFormatters.amount(abs(cents), currencyCode: currencyCode)
            : AppFormatters.amount(cents, currencyCode: currencyCode)
        decimals = true
        self.currencyCode = currencyCode
    }

    var body: some View {
        Group {
            if model.amountsHidden {
                Text(currencyCode.map { AppFormatters.amount(888_888, currencyCode: $0) } ?? AppFormatters.euros(888_888, decimals: decimals))
                    .textRenderer(BlurredText())
                    .accessibilityLabel("Hidden amount")
            } else {
                Text(text)
            }
        }
        .monospacedDigit()
        .fixedSize()
        .transition(.blurReplace)
    }
}

extension AppModel {
    /// An amount for accessibility values and other plain strings, hidden in privacy mode.
    func amountString(_ cents: Int, decimals: Bool = true) -> String {
        amountsHidden ? AppLanguage.text("Hidden amount") : AppFormatters.euros(cents, decimals: decimals)
    }
}

// Blurs by a share of the line height, so large and small amounts look equally soft.
private struct BlurredText: TextRenderer {
    var displayPadding: EdgeInsets {
        EdgeInsets(top: 12, leading: 12, bottom: 12, trailing: 12)
    }

    func draw(layout: Text.Layout, in context: inout GraphicsContext) {
        for line in layout {
            var lineContext = context
            lineContext.addFilter(.blur(radius: line.typographicBounds.rect.height * 0.26))
            lineContext.draw(line)
        }
    }
}

/// A label with its figures on one line, or stacked when the line doesn't fit, as at
/// large text sizes.
struct AdaptiveRow<Leading: View, Trailing: View>: View {
    var alignment = VerticalAlignment.center
    @ViewBuilder let leading: Leading
    @ViewBuilder let trailing: Trailing

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(alignment: alignment, spacing: Spacing.s) {
                leading
                Spacer(minLength: 0)
                // This line is only used when the figures fit whole, so a word between
                // them, as in "72 € of 800 €", must not give way to the label.
                trailing
                    .fixedSize()
            }
            VStack(alignment: .leading, spacing: Spacing.xxs) {
                leading
                trailing
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// A list row: an optional glyph, the title, a value or control at the trailing edge,
/// and optional content under the title, such as a budget's bar. The glyph and the
/// trailing value sit on the title's first line; the title takes the room up to the
/// value and truncates there. At accessibility sizes the trailing part moves under the
/// title, and the title wraps instead of truncating.
struct TrailingRow<Glyph: View, Content: View, Trailing: View, Below: View>: View {
    @Environment(\.dynamicTypeSize) private var typeSize
    private let glyph: Glyph
    private let content: Content
    private let trailing: Trailing
    private let below: Below

    init(
        @ViewBuilder glyph: () -> Glyph,
        @ViewBuilder content: () -> Content,
        @ViewBuilder trailing: () -> Trailing,
        @ViewBuilder below: () -> Below
    ) {
        self.glyph = glyph()
        self.content = content()
        self.trailing = trailing()
        self.below = below()
    }

    var body: some View {
        let stacked = typeSize.isAccessibilitySize
        HStack(alignment: .firstTextBaseline, spacing: Spacing.m) {
            glyph
            VStack(alignment: .leading, spacing: Spacing.s) {
                if stacked {
                    VStack(alignment: .leading, spacing: Spacing.xxs) {
                        content
                            .lineLimit(3)
                        trailing
                    }
                } else {
                    HStack(alignment: .firstTextBaseline, spacing: Spacing.m) {
                        content
                            .lineLimit(1)
                            .frame(maxWidth: .infinity, alignment: .leading)
                        // The value keeps its full width; the title gives way.
                        trailing
                            .layoutPriority(1)
                    }
                }
                below
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

extension TrailingRow where Below == EmptyView {
    init(@ViewBuilder glyph: () -> Glyph, @ViewBuilder content: () -> Content, @ViewBuilder trailing: () -> Trailing) {
        self.init(glyph: glyph, content: content, trailing: trailing, below: { EmptyView() })
    }
}

extension TrailingRow where Glyph == EmptyView, Below == EmptyView {
    init(@ViewBuilder content: () -> Content, @ViewBuilder trailing: () -> Trailing) {
        self.init(glyph: { EmptyView() }, content: content, trailing: trailing, below: { EmptyView() })
    }
}

/// Holds a row's leading symbol in a column that grows with the text size, so titles
/// line up and a large symbol does not run into its title.
private struct GlyphColumn: ViewModifier {
    @ScaledMetric private var width: CGFloat

    init(width: CGFloat, relativeTo style: Font.TextStyle) {
        _width = ScaledMetric(wrappedValue: width, relativeTo: style)
    }

    func body(content: Content) -> some View {
        content.frame(width: width)
    }
}

/// Gives a view without text a first baseline half a cap height below its center, so a
/// baseline-aligned row centers it on the letters of the first line at every text size.
private struct FirstLineCentered: ViewModifier {
    @Environment(\.dynamicTypeSize) private var typeSize
    let style: UIFont.TextStyle

    func body(content: Content) -> some View {
        let traits = UITraitCollection(preferredContentSizeCategory: UIContentSizeCategory(typeSize))
        let capHeight = UIFont.preferredFont(forTextStyle: style, compatibleWith: traits).capHeight
        content.alignmentGuide(.firstTextBaseline) { $0[VerticalAlignment.center] + capHeight / 2 }
    }
}

extension View {
    /// Centers a shape, bitmap, or spinner on the first line of `style` text beside it in a
    /// baseline-aligned row. Without it, the view's bottom edge sits on the baseline.
    func centeredOnFirstLine(_ style: UIFont.TextStyle) -> some View {
        modifier(FirstLineCentered(style: style))
    }

    func glyphColumn(_ width: CGFloat = 26, relativeTo style: Font.TextStyle = .callout) -> some View {
        modifier(GlyphColumn(width: width, relativeTo: style))
    }

    /// Widens a small control's touch area by `amount` on each side without moving it,
    /// toward the 44-point minimum. Apply it to a button's label.
    func expandedTouchArea(_ amount: CGFloat = 12) -> some View {
        padding(amount)
            .contentShape(.rect)
            .padding(-amount)
    }
}

/// An info button beside a label that opens an explanation in a popover, as the web's term
/// popovers do. Explanations live here, not in footers or notes on the screen.
struct InfoButton: View {
    let accessibilityLabel: String
    let text: String
    @State private var showing = false

    init(_ accessibilityLabel: String, text: String) {
        self.accessibilityLabel = accessibilityLabel
        self.text = text
    }

    var body: some View {
        Button {
            showing = true
        } label: {
            Image(systemName: "info.circle")
                .font(.body)
                .foregroundStyle(.secondary)
                .expandedTouchArea()
        }
        // Borderless, so in a form row only the icon opens it.
        .buttonStyle(.borderless)
        .accessibilityLabel(accessibilityLabel)
        // Below the icon: an icon near a sheet's top has no room above it, and beside it
        // the popover's fixed width clips the text.
        .popover(isPresented: $showing, arrowEdge: .top) {
            Text(text)
                .font(.subheadline)
                // Color.primary, not the hierarchical .primary, which resolves to the gray of
                // a section header the button sits in.
                .foregroundStyle(Color.primary)
                // The popover doesn't scroll; capped, the longest definition still fits a phone.
                .dynamicTypeSize(...DynamicTypeSize.accessibility1)
                .padding()
                .fixedSize(horizontal: false, vertical: true)
                .popoverWidth()
        }
    }
}

/// Definitions of the web's glossary terms (`ui/src/app/terms.ts`), word for word.
enum Glossary {
    static var comparison: String {
        AppLanguage.text("The chosen ETF's price change over the same range, from its first price if that comes later. An accumulating ETF's price includes its dividends; your return is after taxes and fees, the ETF's is not.")
    }
    static var paperDepot: String {
        AppLanguage.text("A depot for trying ideas or mirroring another depot. It counts only when chosen on its own, never in All depots, net worth or the year summary.")
    }
    static var yahooSymbol: String {
        AppLanguage.text("The Yahoo Finance listing the prices come from, such as EUNL.DE. It is shared by everyone who holds the security.")
    }
}

/// A section header that opens the full screen for its content.
struct SectionLink: View {
    let title: String
    let destination: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack {
                Text(title)
                Spacer()
                Image(systemName: "chevron.forward")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(.secondary)
            }
            // The space between the title and the chevron opens it too.
            .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .accessibilityHint("Opens \(destination)")
    }
}

/// Spent against a budget, with a tick at even pace through the period when it is
/// under way. The tick reaches past the bar without making it taller.
struct BudgetBar: View {
    @Environment(\.colorScheme) private var scheme

    let spentCents: Int
    let budgetCents: Int
    let pace: Double?

    private var ratio: Double {
        if budgetCents > 0 {
            return Double(spentCents) / Double(budgetCents)
        }
        return spentCents > 0 ? 1 : 0
    }

    var body: some View {
        Capsule()
            .fill(Color.primary.opacity(0.08))
            .overlay(alignment: .leading) {
                GeometryReader { geometry in
                    Capsule()
                        .fill(spentCents > budgetCents ? ExpensesTheme.expense(for: scheme) : Color.primary.opacity(0.55))
                        .frame(width: geometry.size.width * min(max(ratio, 0), 1))
                }
            }
            .overlay {
                if let pace {
                    GeometryReader { geometry in
                        Capsule()
                            .fill(Color.primary.opacity(0.4))
                            .frame(width: 2, height: 10)
                            .position(x: geometry.size.width * min(max(pace, 0), 1), y: geometry.size.height / 2)
                    }
                }
            }
            .frame(height: 6)
            .accessibilityHidden(true)
    }
}

/// A budget in a summary list: its scope, what is left or over, and the bar.
struct BudgetPulseRow: View {
    @Environment(\.colorScheme) private var scheme

    let categoryID: Int?
    let iconKey: String?
    let color: Int?
    let label: String
    let spentCents: Int
    let budgetCents: Int
    let pace: Double?

    var body: some View {
        let remaining = budgetCents - spentCents
        TrailingRow {
            ScopeGlyph(categoryID: categoryID, iconKey: iconKey, color: color, name: label)
        } content: {
            Text(label)
        } trailing: {
            HStack(spacing: Spacing.xs) {
                AmountText(abs(remaining), decimals: false)
                    .foregroundStyle(remaining < 0 ? ExpensesTheme.expense(for: scheme) : .secondary)
                Text(remaining < 0 ? "over" : "left")
            }
            .font(.subheadline)
            .foregroundStyle(.secondary)
        } below: {
            BudgetBar(spentCents: spentCents, budgetCents: budgetCents, pace: pace)
        }
        .padding(.vertical, Spacing.xs)
        .contentShape(Rectangle())
    }
}

/// A transaction as one ledger line: category glyph, title, and amount. Income is
/// green with a plus; an expense is ink with no sign. A reimbursed expense shows what it
/// cost after reimbursements. Reimbursement income is muted, since its expense already
/// counts it. Both carry the reimbursement mark.
struct LedgerRow: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme

    enum Reimbursement {
        /// An expense paid back in part or full, with what was charged.
        case reimbursed(chargedCents: Int)
        /// Income that paid back an expense.
        case reimbursement

        init?(_ transaction: TransactionListItem) {
            if transaction.type == "expense" {
                guard transaction.reimbursedTotalCents > 0 else { return nil }
                self = .reimbursed(chargedCents: transaction.amountCents)
            } else {
                guard transaction.isReimbursement else { return nil }
                self = .reimbursement
            }
        }
    }

    let title: String
    let detail: String?
    let categoryID: Int?
    let iconKey: String?
    let categoryName: String?
    let color: Int?
    let amountCents: Int
    let income: Bool
    let reimbursement: Reimbursement?

    init(transaction: TransactionListItem, category: CategorySummary?, detail: String? = nil) {
        self.init(
            title: transaction.title ?? category?.name.categoryDisplayName ?? AppLanguage.text("Untitled"),
            detail: detail,
            categoryID: category?.id,
            iconKey: category?.icon,
            categoryName: category?.name,
            color: category?.color,
            // Income's net is its amount.
            amountCents: transaction.netAmountCents,
            income: transaction.type == "income",
            reimbursement: Reimbursement(transaction)
        )
    }

    /// `detail` is a second line, such as when a deleted transaction went to Trash.
    init(
        title: String,
        detail: String? = nil,
        categoryID: Int?,
        iconKey: String?,
        categoryName: String?,
        color: Int?,
        amountCents: Int,
        income: Bool,
        reimbursement: Reimbursement? = nil
    ) {
        self.title = title
        self.detail = detail
        self.categoryID = categoryID
        self.iconKey = iconKey
        self.categoryName = categoryName
        self.color = color
        self.amountCents = amountCents
        self.income = income
        self.reimbursement = reimbursement
    }

    var body: some View {
        TrailingRow {
            CategoryGlyph(categoryID: categoryID, iconKey: iconKey, name: categoryName, color: color)
                // The glyph is the row's only sign of its category.
                .accessibilityRepresentation {
                    Text(categoryName?.categoryDisplayName ?? AppLanguage.text("Uncategorized"))
                }
        } content: {
            VStack(alignment: .leading, spacing: Spacing.xxs) {
                Text(title)
                if let detail {
                    Text(detail)
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                }
            }
        } trailing: {
            amount
        }
        .contentShape(Rectangle())
    }

    private var amount: some View {
        HStack(spacing: Spacing.s) {
            if let reimbursement {
                Image(systemName: "arrow.left.arrow.right")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .accessibilityLabel(markLabel(reimbursement))
            }
            AmountText(amountCents, signed: income)
                .foregroundStyle(amountStyle)
        }
    }

    private var amountStyle: AnyShapeStyle {
        if !income {
            AnyShapeStyle(.primary)
        } else if reimbursement != nil {
            AnyShapeStyle(.secondary)
        } else {
            AnyShapeStyle(ExpensesTheme.income(for: scheme))
        }
    }

    private func markLabel(_ reimbursement: Reimbursement) -> String {
        switch reimbursement {
        case .reimbursed(let chargedCents): AppLanguage.text("Reimbursed, \(model.amountString(chargedCents)) charged")
        case .reimbursement: AppLanguage.text("Reimbursement")
        }
    }
}

extension View {
    /// An alert for an action that failed, with the server's message.
    func failureAlert(_ title: String, message: Binding<String?>) -> some View {
        alert(
            title,
            isPresented: Binding(
                get: { message.wrappedValue != nil },
                set: { presented in
                    if !presented {
                        message.wrappedValue = nil
                    }
                }
            )
        ) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(message.wrappedValue ?? "")
        }
    }
}

/// A one-line state inside a chart or card: loading, unavailable, or empty.
struct ChartMessage: View {
    let text: String
    /// The chart's own height, so the card keeps its size when the chart arrives.
    var minHeight: CGFloat = 120

    var body: some View {
        Text(text)
            .foregroundStyle(.secondary)
            .frame(maxWidth: .infinity, minHeight: minHeight)
    }
}

/// A screen's first load. The spinner waits 250 ms, so fast loads don't flash.
struct LoadingStateSection: View {
    let title: String
    @State private var visible = false

    var body: some View {
        Section {
            ProgressView()
                .frame(maxWidth: .infinity, minHeight: 160)
                .opacity(visible ? 1 : 0)
                .accessibilityLabel(title)
                .task {
                    try? await Task.sleep(for: .milliseconds(250))
                    visible = true
                }
        }
        .listRowBackground(Color.clear)
    }
}

/// A screen that could not load, or has nothing to show. A failed load passes `retry`.
struct UnavailableStateSection: View {
    let title: String
    let systemImage: String
    var message: String?
    var retry: (() async -> Void)?

    var body: some View {
        Section {
            ContentUnavailableView {
                Label(title, systemImage: systemImage)
            } description: {
                if let message {
                    Text(message)
                }
            } actions: {
                if let retry {
                    Button("Try Again") {
                        Task { await retry() }
                    }
                }
            }
        }
        .listRowBackground(Color.clear)
    }
}

/// A screen's filters in a sheet. Changes apply as they are made: Clear resets them
/// and keeps the sheet open, and Done closes it.
struct FilterSheet<Content: View>: View {
    @Environment(\.dismiss) private var dismiss

    let canClear: Bool
    let clear: () -> Void
    @ViewBuilder let content: Content

    var body: some View {
        NavigationStack {
            Form {
                content
            }
            .navigationTitle("Filter")
            .navigationBarTitleDisplayMode(.inline)
            .expensesScreenStyle()
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("Clear", action: clear)
                        .disabled(!canClear)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done", role: .confirm) {
                        dismiss()
                    }
                }
            }
        }
        .presentationDetents([.medium, .large])
    }
}

/// Hides or shows every amount. It is the last item of each tab's More menu.
struct HideAmountsButton: View {
    @Environment(AppModel.self) private var model
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        Button {
            withAnimation(reduceMotion ? nil : .easeOut(duration: 0.2)) {
                model.amountsHidden.toggle()
            }
        } label: {
            Label(model.amountsHidden ? AppLanguage.text("Show Amounts") : AppLanguage.text("Hide Amounts"), systemImage: model.amountsHidden ? "eye" : "eye.slash")
        }
    }
}

struct TagExclusionSection: View {
    let tags: [TransactionTag]
    @Binding var selectedIDs: Set<Int>
    var includedTagID: Int?

    var body: some View {
        Section("Exclude tags") {
            if tags.isEmpty {
                Text("No tags")
                    .foregroundStyle(.secondary)
            } else {
                ForEach(tags) { tag in
                    SelectableRow(isSelected: tag.id != includedTagID && selectedIDs.contains(tag.id)) {
                        selectedIDs.formSymmetricDifference([tag.id])
                    } label: {
                        HStack {
                            Text(tag.name)
                            Spacer()
                            if tag.id == includedTagID {
                                Text("Included")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                        }
                    }
                    .disabled(tag.id == includedTagID)
                }
            }
        }
        .expensesRowBackground()
    }
}

/// A figure in a screen's summary: its label, the value, and an optional detail line.
struct Metric<Value: View, Detail: View>: View {
    let label: String
    let value: Value
    let detail: Detail

    init(_ label: String, @ViewBuilder value: () -> Value, @ViewBuilder detail: () -> Detail) {
        self.label = label
        self.value = value()
        self.detail = detail()
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Spacing.xxs) {
            Text(label)
                .font(.footnote)
                .foregroundStyle(.secondary)
            value
                .font(.title3.weight(.semibold))
            detail
                .font(.footnote)
                .foregroundStyle(.secondary)
                .lineLimit(2)
        }
        // A grid row sizes before a detail wraps; without this the detail truncates
        // and the value shrinks.
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// A head or summary amount at the reader's text size, or at a capped one when it is too wide
/// for its place, as a value in the billions is at the accessibility sizes. The amount stays
/// whole; rows keep `AmountText`'s own rule.
struct FittingAmount<Amount: View>: View {
    @ViewBuilder let amount: Amount

    var body: some View {
        ViewThatFits(in: .horizontal) {
            amount
            amount.dynamicTypeSize(...DynamicTypeSize.accessibility1)
            amount.dynamicTypeSize(...DynamicTypeSize.xxLarge)
            amount.dynamicTypeSize(...DynamicTypeSize.large)
        }
    }
}

/// Metrics in grid rows, or one under another at accessibility text sizes.
struct MetricGrid<Rows: View>: View {
    @Environment(\.dynamicTypeSize) private var typeSize
    @ViewBuilder let rows: Rows

    var body: some View {
        let layout = typeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: Spacing.l))
            : AnyLayout(GridLayout(alignment: .topLeading, horizontalSpacing: Spacing.l, verticalSpacing: Spacing.l))
        layout {
            rows
        }
    }
}

/// The values at a chart's chosen point, floating over the chart.
struct ChartTooltip<Rows: View>: View {
    let title: String
    @ViewBuilder let rows: Rows

    var body: some View {
        VStack(alignment: .leading, spacing: Spacing.xs) {
            Text(title)
                .fontWeight(.semibold)
            rows
        }
        .font(.footnote)
        .padding(.horizontal, Spacing.m)
        .padding(.vertical, Spacing.s)
        // Its ideal width, narrowed by `chartTooltip` to the plot's, where a long name
        // truncates and the amounts stay whole.
        .fixedSize(horizontal: false, vertical: true)
        .background(.regularMaterial, in: .rect(cornerRadius: 10))
    }
}

struct TooltipRow<Value: View>: View {
    @Environment(\.self) private var environment

    let label: String
    let color: Color?
    @ViewBuilder let value: Value

    var body: some View {
        HStack(spacing: Spacing.s) {
            if let color {
                // Resolved, so the material doesn't turn an ink line's dot grey.
                Circle()
                    .fill(Color(color.resolve(in: environment)))
                    .frame(width: 7, height: 7)
            }
            Text(label)
                .foregroundStyle(.secondary)
                .lineLimit(1)
            Spacer(minLength: 16)
            value
        }
    }
}

extension View {
    /// The values at a chart's chosen point, floating at the top of the plot beside it.
    func chartTooltip<X: Plottable, Tip: View>(at x: X?, @ViewBuilder tip: @escaping () -> Tip) -> some View {
        chartOverlay(alignment: .topLeading) { proxy in
            GeometryReader { geometry in
                if let x, let plot = proxy.plotFrame, let position = proxy.position(forX: x) {
                    TooltipPlacement(x: position, plot: geometry[plot]) {
                        // It stops growing where the capped charts' text does, so its
                        // amounts stay whole at the largest sizes.
                        tip()
                            .dynamicTypeSize(...DynamicTypeSize.xxLarge)
                    }
                }
            }
            .allowsHitTesting(false)
        }
    }
}

/// Puts the tooltip at the plot's top beside `x`, on the side with more room and a
/// fingertip's width away, so the finger on the point hides neither it nor the line next to
/// the point. It stays within the plot, clear of the axis labels; where it can't fit beside
/// the point, it keeps to that side's edge. One taller than the plot ends at the plot's foot
/// and rises above it, so the date axis stays readable.
private struct TooltipPlacement: Layout {
    let x: CGFloat
    let plot: CGRect

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        proposal.replacingUnspecifiedDimensions()
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        guard let tip = subviews.first else {
            return
        }
        let area = plot.offsetBy(dx: bounds.minX, dy: bounds.minY)
        let width = min(tip.sizeThatFits(.unspecified).width, area.width)
        let height = tip.sizeThatFits(ProposedViewSize(width: width, height: nil)).height
        let gap = Spacing.xxl
        let point = area.minX + x
        let left = point > area.midX ? max(area.minX, point - gap - width) : min(area.maxX - width, point + gap)
        tip.place(at: CGPoint(x: left, y: min(area.minY, area.maxY - height)), proposal: ProposedViewSize(width: width, height: nil))
    }
}

/// Whole-euro labels on three grid lines, for amount charts. While amounts
/// are hidden only the grid lines show.
private struct AmountYAxis: ViewModifier {
    @Environment(AppModel.self) private var model

    func body(content: Content) -> some View {
        // Read here, so the chart redraws its axis when Hide Amounts changes.
        let hidden = model.amountsHidden
        content.chartYAxis {
            AxisMarks(values: .automatic(desiredCount: 3)) { value in
                AxisGridLine()
                if !hidden, let cents = value.as(Int.self) {
                    AxisValueLabel {
                        Text(AppFormatters.euros(cents, decimals: false))
                    }
                }
            }
        }
    }
}

extension View {
    func amountYAxis() -> some View {
        modifier(AmountYAxis())
    }
}

struct ChartLegendItem: View {
    enum Mark {
        case line
        case dash
        case area
        /// The dashed outline around a period in progress.
        case outline
    }

    let title: String
    let color: Color
    let mark: Mark

    var body: some View {
        HStack(spacing: Spacing.s) {
            switch mark {
            case .line:
                Capsule()
                    .fill(color)
                    .frame(width: 14, height: 2)
            case .dash:
                Path { path in
                    path.move(to: CGPoint(x: 0, y: 1))
                    path.addLine(to: CGPoint(x: 14, y: 1))
                }
                .stroke(color, style: StrokeStyle(lineWidth: 1.5, dash: [4, 3]))
                .frame(width: 14, height: 2)
            case .area:
                RoundedRectangle(cornerRadius: 2)
                    .fill(color)
                    .frame(width: 10, height: 10)
            case .outline:
                RoundedRectangle(cornerRadius: 2)
                    .stroke(color, style: StrokeStyle(lineWidth: 1, dash: [2, 1.5]))
                    .frame(width: 10, height: 10)
            }
            Text(title)
        }
        .font(.footnote)
        .foregroundStyle(.secondary)
        .accessibilityHidden(true)
    }
}

/// A chart's legend items in one row, or one per line when the row doesn't fit.
struct ChartLegend<Items: View>: View {
    @ViewBuilder let items: Items

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: Spacing.l) {
                items
            }
            VStack(alignment: .leading, spacing: Spacing.s) {
                items
            }
        }
    }
}


/// A sign-in screen: the form sits mid-screen and its buttons in a bottom bar, within
/// reach of a thumb. The bar rides above the keyboard.
struct AuthScreen<Content: View, Actions: View>: View {
    @ViewBuilder let content: Content
    @ViewBuilder let actions: Actions

    var body: some View {
        GeometryReader { proxy in
            ScrollView {
                VStack(spacing: Spacing.xxl) {
                    content
                }
                .padding(Spacing.l)
                .frame(maxWidth: .infinity, minHeight: proxy.size.height)
            }
            .scrollDismissesKeyboard(.interactively)
        }
        .safeAreaBar(edge: .bottom) {
            VStack(spacing: Spacing.s) {
                actions
            }
            .padding(.horizontal, Spacing.l)
            .padding(.bottom, Spacing.s)
        }
        .background(ExpensesBackground())
    }
}

/// Form rows on one rounded card with separators between them, as in a Form section.
struct AuthCard<Rows: View>: View {
    @Environment(\.colorScheme) private var scheme
    @ViewBuilder let rows: Rows

    var body: some View {
        VStack(spacing: 0) {
            Group(subviews: rows) { subviews in
                ForEach(subviews) { row in
                    if row.id != subviews.first?.id {
                        Divider()
                            .padding(.horizontal, Spacing.l)
                    }
                    row
                }
            }
        }
        .background(ExpensesTheme.surface(for: scheme), in: .rect(cornerRadius: 26))
    }
}

/// A sign-in screen's main button. The ink tint is light in dark mode, so the label
/// takes the page color.
struct AuthPrimaryButton: View {
    @Environment(\.colorScheme) private var scheme
    let title: String
    let action: () -> Void

    init(_ title: String, action: @escaping () -> Void) {
        self.title = title
        self.action = action
    }

    var body: some View {
        Button(action: action) {
            Text(title)
                .fontWeight(.semibold)
                .foregroundStyle(ExpensesTheme.background(for: scheme))
                .frame(maxWidth: .infinity)
        }
        .buttonStyle(.borderedProminent)
        .controlSize(.large)
    }
}

/// A full-width text button below a sign-in screen's main button.
struct AuthTextButton<Label: View>: View {
    let action: () -> Void
    @ViewBuilder let label: Label

    var body: some View {
        Button(action: action) {
            label
                .frame(maxWidth: .infinity, minHeight: 44)
                .contentShape(.rect)
        }
    }
}

extension View {
    /// A Form-height row on an `AuthCard`.
    func authRow() -> some View {
        padding(.horizontal, 16)
            .padding(.vertical, Spacing.m)
            .frame(minHeight: 52)
    }

    /// A field's `AuthCard` row, which focuses the field from anywhere in the row as a
    /// Form row does.
    func authFieldRow<Field: Hashable>(_ field: Field, focus: FocusState<Field?>.Binding) -> some View {
        focused(focus, equals: field)
            .authRow()
            .contentShape(.rect)
            .onTapGesture { focus.wrappedValue = field }
    }
}
