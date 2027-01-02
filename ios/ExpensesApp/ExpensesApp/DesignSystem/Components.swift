import Charts
import SwiftUI

struct CategoryShare: Identifiable {
    let id: String
    let categoryID: Int?
    let name: String
    let color: Int?
    let cents: Int
    let share: String
}

let chartCategoryLimit = 7

private let otherShareID = "\u{0}other"

struct CategoryShareDonut<Center: View>: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    @Environment(\.dynamicTypeSize) private var typeSize
    @ScaledMetric(relativeTo: .footnote) private var diameter = 112.0

    let slices: [CategoryShare]
    @ViewBuilder let center: Center

    var body: some View {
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

    private func accessibilityValue(_ slice: CategoryShare) -> String {
        guard slice.id == otherShareID else {
            return model.amountString(slice.cents)
        }
        let folded = sorted.dropFirst(chartCategoryLimit).map { "\($0.name) \(model.amountString($0.cents))" }
        return ([model.amountString(slice.cents)] + folded).joined(separator: ", ")
    }
}

struct AmountText: View {
    @Environment(AppModel.self) private var model

    private let text: String
    private let fitsWidth: Bool
    private let decimals: Bool
    private let currencyCode: String?

    init(_ cents: Int, decimals: Bool = true, signed: Bool = false, fitsWidth: Bool = false) {
        self.fitsWidth = fitsWidth
        text = signed ? AppFormatters.signedEuros(cents, decimals: decimals) : AppFormatters.euros(cents, decimals: decimals)
        self.decimals = decimals
        currencyCode = nil
    }

    init(_ cents: Int, currencyCode: String, signed: Bool = false) {
        fitsWidth = false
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
        .lineLimit(1)
        .minimumScaleFactor(0.3)
        .fixedSize(horizontal: !fitsWidth, vertical: true)
        .transition(.blurReplace)
    }
}

extension AppModel {
    func amountString(_ cents: Int, decimals: Bool = true) -> String {
        amountsHidden ? AppLanguage.text("Hidden amount") : AppFormatters.euros(cents, decimals: decimals)
    }
}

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

struct AdaptiveRow<Leading: View, Trailing: View>: View {
    var alignment = VerticalAlignment.center
    @ViewBuilder let leading: Leading
    @ViewBuilder let trailing: Trailing

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(alignment: alignment, spacing: Spacing.s) {
                leading
                Spacer(minLength: 0)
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

private struct GlyphColumn: ViewModifier {
    @ScaledMetric private var width: CGFloat

    init(width: CGFloat, relativeTo style: Font.TextStyle) {
        _width = ScaledMetric(wrappedValue: width, relativeTo: style)
    }

    func body(content: Content) -> some View {
        content.frame(width: width)
    }
}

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
    func centeredOnFirstLine(_ style: UIFont.TextStyle) -> some View {
        modifier(FirstLineCentered(style: style))
    }

    func glyphColumn(_ width: CGFloat = 26, relativeTo style: Font.TextStyle = .callout) -> some View {
        modifier(GlyphColumn(width: width, relativeTo: style))
    }

    func expandedTouchArea(_ amount: CGFloat = 12) -> some View {
        padding(amount)
            .contentShape(.rect)
            .padding(-amount)
    }
}

struct BusyLabel: View {
    let title: String
    let busy: Bool

    init(_ title: String, busy: Bool) {
        self.title = title
        self.busy = busy
    }

    var body: some View {
        Text(title)
            .opacity(busy ? 0 : 1)
            .overlay {
                if busy {
                    ProgressView()
                }
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(title)
            .accessibilityValue(busy ? AppLanguage.text("In progress") : "")
    }
}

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
        .buttonStyle(.borderless)
        .accessibilityLabel(accessibilityLabel)
        .popover(isPresented: $showing, arrowEdge: .top) {
            Text(text)
                .font(.subheadline)
                .foregroundStyle(Color.primary)
                .dynamicTypeSize(...DynamicTypeSize.accessibility1)
                .padding()
                .fixedSize(horizontal: false, vertical: true)
                .popoverWidth()
        }
    }
}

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
            .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .accessibilityHint("Opens \(destination)")
    }
}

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

struct LedgerRow: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme

    enum Reimbursement {
        case reimbursed(chargedCents: Int)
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
            amountCents: transaction.netAmountCents,
            income: transaction.type == "income",
            reimbursement: Reimbursement(transaction)
        )
    }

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
            AmountText(amountCents, signed: income, fitsWidth: true)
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

struct ChartMessage: View {
    let text: String
    var minHeight: CGFloat = 120

    var body: some View {
        Text(text)
            .foregroundStyle(.secondary)
            .frame(maxWidth: .infinity, minHeight: minHeight)
    }
}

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
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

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
    func chartTooltip<X: Plottable, Tip: View>(at x: X?, @ViewBuilder tip: @escaping () -> Tip) -> some View {
        chartOverlay(alignment: .topLeading) { proxy in
            GeometryReader { geometry in
                if let x, let plot = proxy.plotFrame, let position = proxy.position(forX: x) {
                    TooltipPlacement(x: position, plot: geometry[plot]) {
                        tip()
                            .dynamicTypeSize(...DynamicTypeSize.xxLarge)
                    }
                }
            }
            .allowsHitTesting(false)
        }
    }
}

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

private struct AmountYAxis: ViewModifier {
    @Environment(AppModel.self) private var model

    func body(content: Content) -> some View {
        let hidden = model.amountsHidden
        content.chartYAxis {
            AxisMarks(values: .automatic(desiredCount: 3)) { value in
                AxisGridLine()
                if let cents = value.as(Int.self) {
                    AxisValueLabel {
                        Text(AppFormatters.euros(cents, decimals: false))
                            .opacity(hidden ? 0 : 1)
                            .accessibilityHidden(hidden)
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
    func authRow() -> some View {
        padding(.horizontal, 16)
            .padding(.vertical, Spacing.m)
            .frame(minHeight: 52)
    }

    func authFieldRow<Field: Hashable>(_ field: Field, focus: FocusState<Field?>.Binding) -> some View {
        focused(focus, equals: field)
            .authRow()
            .contentShape(.rect)
            .onTapGesture { focus.wrappedValue = field }
    }
}
