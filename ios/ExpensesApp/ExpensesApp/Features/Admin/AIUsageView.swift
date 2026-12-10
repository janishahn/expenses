import Charts
import SwiftUI

/// The server's AI usage over a period: totals, a chart and list by feature and model,
/// and Assistant chats. A model's row opens the same screen for that model alone.
struct AIUsageView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme

    let scope: AIUsageScope?
    @State private var period: AIUsage.Period
    @State private var chatLimit = Self.chatPage
    @State private var usage: Result<AIUsage, APIErrorInfo>?
    @State private var loadedPeriod: AIUsage.Period?

    private static let chatPage = 50
    // The most chats the server lists at once.
    private static let chatLimitMax = 500

    init(scope: AIUsageScope? = nil, period: AIUsage.Period = .week) {
        self.scope = scope
        _period = State(initialValue: period)
    }

    var body: some View {
        List {
            switch usage {
            case nil:
                LoadingStateSection(title: AppLanguage.text("Loading usage"))
            case .failure(let error) where error.statusCode == 403:
                AdminUnlockSection(title: AppLanguage.text("Admin access expired")) {
                    await load()
                }
            case .failure(let error):
                UnavailableStateSection(title: AppLanguage.text("Usage is unavailable"), systemImage: "exclamationmark.triangle", message: error.message) {
                    await load()
                }
            case .success(let usage) where usage.totals.runs == 0:
                UnavailableStateSection(title: AppLanguage.text("No AI usage"), systemImage: "chart.bar")
            case .success(let usage):
                summary(usage.totals)
                AIUsageChartSection(usage: usage)
                if scope == nil {
                    sliceSections(usage.slices)
                }
                if showsChats, usage.chatCount > 0 {
                    chatSection(usage)
                }
            }
        }
        .navigationTitle(scope?.model ?? AppLanguage.text("AI Usage"))
        .navigationSubtitle(scope.map { AIUsage.featureName($0.feature) } ?? period.title)
        .expensesScreenStyle()
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    Picker("Period", selection: $period) {
                        ForEach(AIUsage.Period.allCases) { period in
                            Text(period.title).tag(period)
                        }
                    }
                } label: {
                    Label("Period", systemImage: "calendar")
                }
            }
        }
        .task(id: period) {
            // Coming back from a model or chat reloads in place and keeps the scroll position.
            if loadedPeriod != period {
                usage = nil
                chatLimit = Self.chatPage
            }
            await load()
        }
        .refreshable {
            await load()
        }
    }

    // Chats are Assistant runs, so a scope on another feature has none.
    private var showsChats: Bool {
        scope.map { $0.feature == "spending_chat" } ?? true
    }

    private func summary(_ totals: AIUsage.Totals) -> some View {
        Section {
            MetricGrid {
                GridRow {
                    Metric(AppLanguage.text("Cost")) {
                        Text(cost(totals.pricedRuns, totals.costUSD))
                    } detail: {
                        if totals.pricedRuns == 0 {
                            Text("No prices reported")
                        } else if totals.pricedRuns < totals.runs {
                            Text("\(totals.pricedRuns.formatted(.number.locale(AppLanguage.locale))) of \(totals.runs.formatted(.number.locale(AppLanguage.locale))) runs priced")
                        }
                    }
                    Metric(AppLanguage.text("Tokens")) {
                        Text(totals.totalTokens.formatted(.number.locale(AppLanguage.locale)))
                    } detail: {
                        Text("\(totals.cachedInputTokens.formatted(.number.locale(AppLanguage.locale))) cached")
                    }
                }
                GridRow {
                    Metric(AppLanguage.text("Runs")) {
                        Text(totals.runs.formatted(.number.locale(AppLanguage.locale)))
                    } detail: {
                        if totals.failedRuns > 0 {
                            Text("\(totals.failedRuns.formatted(.number.locale(AppLanguage.locale))) failed")
                        }
                    }
                    if showsChats {
                        Metric(AppLanguage.text("Chats")) {
                            Text(totals.chats.formatted(.number.locale(AppLanguage.locale)))
                        } detail: {
                            Text("^[\(totals.turns) turn](inflect: true)")
                        }
                    } else {
                        responseTime(totals)
                    }
                }
                if showsChats {
                    GridRow {
                        responseTime(totals)
                    }
                }
            }
            .monospacedDigit()
            .padding(.vertical, Spacing.s)
        }
        .expensesRowBackground()
    }

    @ViewBuilder
    private func responseTime(_ totals: AIUsage.Totals) -> some View {
        if let p95 = totals.p95DurationMS {
            Metric(AppLanguage.text("Response time")) {
                Text(seconds(p95))
            } detail: {
                Text("p95")
            }
        }
    }

    private func sliceSections(_ slices: [AIUsage.Slice]) -> some View {
        let features = slices.reduce(into: [String]()) { features, slice in
            if !features.contains(slice.feature) {
                features.append(slice.feature)
            }
        }
        return ForEach(features, id: \.self) { feature in
            let group = slices.filter { $0.feature == feature }
            let priced = group.reduce(0) { $0 + $1.pricedRuns }
            Section {
                ForEach(group, id: \.self) { slice in
                    NavigationLink {
                        AIUsageView(scope: slice.scope, period: period)
                    } label: {
                        SliceRow(slice: slice, color: ExpensesTheme.series(slices.firstIndex(of: slice)!, for: scheme))
                    }
                }
            } header: {
                HStack(alignment: .firstTextBaseline) {
                    Text(AIUsage.featureName(feature))
                    Spacer()
                    Text(
                        priced > 0
                            ? usd(group.reduce(0) { $0 + (Double($1.costUSD) ?? 0) })
                            : tokenCount(group.reduce(0) { $0 + $1.totalTokens })
                    )
                    .font(.subheadline)
                    .monospacedDigit()
                }
            }
            .expensesRowBackground()
        }
    }

    private func chatSection(_ usage: AIUsage) -> some View {
        Section {
            ForEach(usage.chats) { chat in
                NavigationLink {
                    AIUsageChatView(chat: chat)
                } label: {
                    TrailingRow {
                        VStack(alignment: .leading, spacing: Spacing.xxs) {
                            Text(chat.name)
                                .foregroundStyle(chat.access == .own ? .primary : .secondary)
                            Text(AppFormatters.occurred(chat.lastRunAt))
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                        }
                    } trailing: {
                        Text(usageFigure(chat.pricedRuns, chat.costUSD, tokens: chat.totalTokens))
                            .monospacedDigit()
                    }
                }
            }
            if usage.chats.count < min(usage.chatCount, Self.chatLimitMax) {
                Button("Show More") {
                    chatLimit += Self.chatPage
                    Task { await load() }
                }
            }
        } header: {
            HStack(alignment: .firstTextBaseline) {
                Text("Chats")
                Spacer()
                Text(usage.chatCount.formatted(.number.locale(AppLanguage.locale)))
                    .font(.subheadline)
                    .monospacedDigit()
            }
        }
        .expensesRowBackground()
    }

    private func load() async {
        let period = period
        let scope = scope
        let chats = chatLimit
        let result = await model.chart { try await $0.aiUsage(period: period, scope: scope, chats: chats, token: $1) }
        // A later period or a longer chat list has its own load.
        guard !Task.isCancelled, period == self.period, chats == chatLimit else {
            return
        }
        usage = result
        loadedPeriod = period
    }
}

private struct SliceRow: View {
    let slice: AIUsage.Slice
    let color: Color

    var body: some View {
        TrailingRow {
            RoundedRectangle(cornerRadius: 2)
                .fill(color)
                .frame(width: 10, height: 10)
                .centeredOnFirstLine(.body)
                .glyphColumn(14)
        } content: {
            VStack(alignment: .leading, spacing: Spacing.xxs) {
                Text(slice.model)
                Text("^[\(slice.runs) run](inflect: true)\(slice.backend.map { " on \($0)" } ?? "")")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
        } trailing: {
            Text(usageFigure(slice.pricedRuns, slice.costUSD, tokens: slice.totalTokens))
                .monospacedDigit()
        }
        .accessibilityElement(children: .combine)
    }
}

/// Usage per bucket, stacked by feature and model, in cost or tokens.
private struct AIUsageChartSection: View {
    enum Measure: Hashable {
        case cost
        case tokens
    }

    @Environment(\.colorScheme) private var scheme
    @ScaledMetric(relativeTo: .caption2) private var edge = 14.0

    let usage: AIUsage
    @State private var chosen: Measure?
    // A bucket's index as the chart's category.
    @State private var selected: String?

    var body: some View {
        // Usage that no backend priced, such as a self-hosted model's, opens on tokens.
        let measure = chosen ?? (usage.totals.pricedRuns > 0 ? .cost : .tokens)
        Section {
            Picker("Chart measure", selection: Binding(get: { measure }, set: { chosen = $0 })) {
                Text("Cost").tag(Measure.cost)
                Text("Tokens").tag(Measure.tokens)
            }
            .pickerStyle(.segmented)
            .labelsHidden()

            if measure == .cost && usage.totals.pricedRuns == 0 {
                ChartMessage(text: AppLanguage.text("No prices reported in this period."))
            } else {
                VStack(alignment: .leading, spacing: Spacing.m) {
                    chart(measure)
                    ChartLegend {
                        ForEach(Array(usage.slices.enumerated()), id: \.element) { index, slice in
                            ChartLegendItem(title: name(slice), color: ExpensesTheme.series(index, for: scheme), mark: .area)
                        }
                    }
                }
                .padding(.vertical, Spacing.s)
            }
        } header: {
            Text(bucketTitle(usage.bucket))
        }
        .expensesRowBackground()
    }

    private func chart(_ measure: Measure) -> some View {
        let keys = usage.buckets.indices.map(String.init)
        // About six labels, so they stay apart at any period.
        let step = max(1, Int((Double(keys.count) / 6).rounded(.up)))
        return Chart {
            ForEach(Array(usage.slices.enumerated()), id: \.element) { sliceIndex, slice in
                ForEach(usage.buckets.indices, id: \.self) { index in
                    let amount = value(slice, index, measure)
                    if amount > 0 {
                        BarMark(x: .value(AppLanguage.text("Period"), keys[index]), y: .value(measure == .cost ? AppLanguage.text("Cost") : AppLanguage.text("Tokens"), amount), width: .ratio(0.7))
                            .foregroundStyle(
                                ExpensesTheme.series(sliceIndex, for: scheme).opacity(selected == nil || selected == keys[index] ? 1 : 0.4)
                            )
                            .accessibilityLabel("\(title(index)), \(name(slice))")
                            // VoiceOver reads each cost exact, where the chart and its tooltip round it.
                            .accessibilityValue(measure == .cost ? "$\(slice.bucketCostUSD[index])" : figure(slice, index, measure))
                    }
                }
            }
        }
        .chartTooltip(at: selected) {
            if let selected, let index = Int(selected), usage.buckets.indices.contains(index) {
                ChartTooltip(title: title(index)) {
                    ForEach(Array(usage.slices.enumerated()), id: \.element) { sliceIndex, slice in
                        TooltipRow(label: name(slice), color: ExpensesTheme.series(sliceIndex, for: scheme)) {
                            Text(figure(slice, index, measure))
                                .monospacedDigit()
                        }
                    }
                }
            }
        }
        .chartXScale(domain: keys, range: .plotDimension(padding: edge))
        .chartXSelection(value: $selected)
        .chartXAxis {
            AxisMarks(values: keys.enumerated().filter { $0.offset % step == 0 }.map(\.element)) { value in
                AxisValueLabel {
                    if let key = value.as(String.self), let index = Int(key) {
                        Text(label(index))
                    }
                }
            }
        }
        .chartYAxis {
            AxisMarks(values: .automatic(desiredCount: 3)) { value in
                AxisGridLine()
                if let amount = value.as(Double.self) {
                    AxisValueLabel {
                        Text(measure == .cost ? usd(amount) : amount.formatted(.number.locale(AppLanguage.locale).notation(.compactName)))
                    }
                }
            }
        }
        .frame(height: 160)
    }

    private func value(_ slice: AIUsage.Slice, _ index: Int, _ measure: Measure) -> Double {
        measure == .cost ? Double(slice.bucketCostUSD[index]) ?? 0 : Double(slice.bucketTokens[index])
    }

    private func figure(_ slice: AIUsage.Slice, _ index: Int, _ measure: Measure) -> String {
        measure == .cost ? usd(Double(slice.bucketCostUSD[index]) ?? 0) : slice.bucketTokens[index].formatted(.number.locale(AppLanguage.locale))
    }

    // "qwen3 on local"; "for receipt items" joins it when the same model serves several features.
    private func name(_ slice: AIUsage.Slice) -> String {
        let name = slice.backend.map { "\(slice.model) on \($0)" } ?? slice.model
        let shared = usage.slices.contains { $0 != slice && $0.model == slice.model && $0.backend == slice.backend }
        // The Assistant is a name; the other features are plain nouns.
        let feature = AIUsage.featureName(slice.feature)
        return shared ? "\(name) for \(slice.feature == "spending_chat" ? feature : feature.lowercased())" : name
    }

    // Buckets decode as UTC midnight, so they format in UTC.
    private func label(_ index: Int) -> String {
        let style = Date.FormatStyle(locale: AppFormatters.displayLocale, timeZone: .gmt)
        let start = usage.buckets[index]
        switch usage.bucket {
        case .day:
            return start.formatted(style.day())
        case .week:
            return start.formatted(style.day().month(.abbreviated))
        case .month:
            return start.formatted(style.month(.abbreviated))
        }
    }

    private func title(_ index: Int) -> String {
        let style = Date.FormatStyle(locale: AppFormatters.displayLocale, timeZone: .gmt)
        let start = usage.buckets[index]
        let title = switch usage.bucket {
        case .day:
            start.formatted(style.day().month(.abbreviated))
        case .week:
            AppLanguage.text("Week of \(start.formatted(style.day().month(.abbreviated)))")
        case .month:
            start.formatted(style.month(.wide).year())
        }
        return index == usage.buckets.count - 1 ? AppLanguage.text("\(title) so far") : title
    }
}

/// One Assistant chat's usage, turn by turn. A turn counts every model request and tool
/// call it made.
struct AIUsageChatView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme

    let chat: AIUsageChat
    @State private var detail: Result<AIUsageChatDetail, APIErrorInfo>?
    @State private var showsAssistant = false

    var body: some View {
        List {
            switch detail {
            case nil:
                LoadingStateSection(title: AppLanguage.text("Loading chat usage"))
            case .failure(let error) where error.statusCode == 403:
                AdminUnlockSection(title: AppLanguage.text("Admin access expired")) {
                    await load()
                }
            case .failure(let error):
                UnavailableStateSection(title: AppLanguage.text("Chat usage is unavailable"), systemImage: "exclamationmark.triangle", message: error.message) {
                    await load()
                }
            case .success(let detail):
                summary(detail)
                // A long chat lists its latest turns, as the Assistant does.
                Section(detail.runs.count < detail.chat.turns ? AppLanguage.text("Latest \(detail.runs.count) Turns") : AppLanguage.text("Turns")) {
                    ForEach(Array(detail.runs.enumerated()), id: \.offset) { _, run in
                        TrailingRow {
                            VStack(alignment: .leading, spacing: Spacing.xxs) {
                                Text(AppFormatters.occurred(run.createdAt))
                                if run.status != .completed {
                                    Text(status(run.status))
                                        .font(.subheadline)
                                        .foregroundStyle(run.status == .failed ? ExpensesTheme.expense(for: scheme) : .secondary)
                                }
                            }
                        } trailing: {
                            Text(run.costUSD.map { usd($0) } ?? tokenCount(run.totalTokens))
                                .monospacedDigit()
                        }
                        .accessibilityElement(children: .combine)
                    }
                }
                .expensesRowBackground()
            }
        }
        .navigationTitle(chat.name)
        .navigationBarTitleDisplayMode(.inline)
        .expensesScreenStyle()
        .toolbar {
            if chat.access == .own {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Open Chat", systemImage: "bubble.left") {
                        showsAssistant = true
                        Task { await model.openAssistantChat(chat.id) }
                    }
                }
            }
        }
        .navigationDestination(isPresented: $showsAssistant) {
            AssistantView()
                .toolbar(.hidden, for: .tabBar)
        }
        .task {
            await load()
        }
        .refreshable {
            await load()
        }
    }

    private func summary(_ detail: AIUsageChatDetail) -> some View {
        let chat = detail.chat
        let models = detail.models.map { used in used.backend.map { "\(used.model) on \($0)" } ?? used.model }
        return Section {
            VStack(alignment: .leading, spacing: Spacing.xxs) {
                Text(chat.pricedRuns > 0 ? usd(Double(chat.costUSD) ?? 0) : tokenCount(chat.totalTokens))
                    .font(.title2.weight(.semibold))
                if chat.pricedRuns > 0 {
                    Text(tokenCount(chat.totalTokens))
                        .foregroundStyle(.secondary)
                }
            }
            .monospacedDigit()
            .padding(.vertical, Spacing.xs)
            LabeledContent("User", value: chat.username ?? AppLanguage.text("Removed user"))
            LabeledContent("Started", value: AppFormatters.occurred(chat.startedAt))
            LabeledContent("Turns", value: chat.turns.formatted(.number.locale(AppLanguage.locale)))
            LabeledContent("Model", value: models.joined(separator: ", "))
            LabeledContent("Tool calls", value: detail.toolCalls.formatted(.number.locale(AppLanguage.locale)))
        }
        .expensesRowBackground()
    }

    private func status(_ status: AIUsageChatDetail.Run.Status) -> String {
        switch status {
        case .running:
            AppLanguage.text("Running")
        case .completed:
            AppLanguage.text("Completed")
        case .failed:
            AppLanguage.text("Failed")
        case .stopped:
            AppLanguage.text("Stopped")
        }
    }

    private func load() async {
        let id = chat.id
        let result = await model.chart { try await $0.aiUsageChat(id: id, token: $1) }
        guard !Task.isCancelled else {
            return
        }
        detail = result
    }
}

/// "$0.0123", "$1.84": costs under a dollar keep three significant digits, so a fraction
/// of a cent stays short.
private func bucketTitle(_ bucket: AIUsage.Bucket) -> String {
    switch bucket {
    case .day: AppLanguage.text("By day")
    case .week: AppLanguage.text("By week")
    case .month: AppLanguage.text("By month")
    }
}

private func usd(_ amount: Double) -> String {
    let locale = AppLanguage.locale
    let figure = abs(amount) < 1
        ? amount.formatted(.number.precision(.significantDigits(1...3)).locale(locale))
        : amount.formatted(.number.precision(.fractionLength(2)).locale(locale))
    return "$\(figure)"
}

private func usd(_ decimal: String) -> String {
    usd(Double(decimal) ?? 0)
}

private func tokenCount(_ count: Int) -> String {
    count == 1 ? AppLanguage.text("1 token") : AppLanguage.text("\(count.formatted(.number.locale(AppLanguage.locale))) tokens")
}

// The cost, or the tokens when no backend priced the runs, as for a self-hosted model.
private func usageFigure(_ pricedRuns: Int, _ costUSD: String, tokens: Int) -> String {
    pricedRuns > 0 ? usd(costUSD) : tokenCount(tokens)
}

private func cost(_ pricedRuns: Int, _ costUSD: String) -> String {
    pricedRuns > 0 ? usd(costUSD) : "–"
}

private func seconds(_ milliseconds: Int) -> String {
    "\((Double(milliseconds) / 1000).formatted(.number.locale(AppLanguage.locale).precision(.fractionLength(0...1)))) s"
}
