import ImageIO
import SwiftUI

struct OpenAppPage {
    let open: (String) -> Bool

    func callAsFunction(_ name: String) -> Bool {
        open(name)
    }
}

extension EnvironmentValues {
    @Entry var openAppPage = OpenAppPage { _ in false }
}

struct AssistantScrollVisibility: Equatable {
    let atEnd: Bool
    let showsJumpButton: Bool

    init(geometry: ScrollGeometry, answerEnd: CGFloat) {
        let visibleBottom = geometry.visibleRect.maxY - geometry.contentInsets.bottom
        atEnd = geometry.contentSize.height - visibleBottom <= questionGap
        showsJumpButton = answerEnd - visibleBottom > 48
    }
}

struct AssistantView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.openAppPage) private var openAppPage
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var draft = AssistantDraft()
    @State private var attachments: [AssistantAttachment] = []
    @State private var sendTick = 0
    @State private var pendingQuestionID: String?
    @State private var pinnedQuestionID: String?
    @State private var followsDecision = false
    @State private var scrollPosition = ScrollPosition(edge: .bottom)
    @State private var viewportHeight: CGFloat = 0
    @State private var keyboardShown = false
    @State private var showsEnd = true
    @State private var latestEnd: CGFloat = 0
    @State private var latestBelow = false
    @State private var itemsBeforeStream: Set<String> = []
    @State private var linkedTransactionID: Int?

    var body: some View {
        Group {
            if model.aiFeatures.contains("spending_chat") {
                conversation
            } else {
                List {
                    UnavailableStateSection(
                        title: AppLanguage.text("Assistant unavailable"),
                        systemImage: "bubble.left",
                        message: AppLanguage.text("The Assistant is turned off on this server.")
                    )
                }
                .expensesScreenStyle()
            }
        }
        .navigationTitle("Assistant")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if model.aiFeatures.contains("spending_chat") {
                ToolbarItemGroup(placement: .topBarTrailing) {
                    recentMenu
                    Button("New Chat", systemImage: "square.and.pencil") {
                        model.newAssistantChat()
                    }
                    .accessibilityIdentifier("assistant.newChat")
                }
            }
        }
        .task {
            await model.loadAssistantChats()
        }
        .task {
            await model.loadAssistantCapabilities()
        }
        .sensoryFeedback(.error, trigger: liveFailureID) { _, failed in failed != nil }
        .onChange(of: model.isAssistantStreaming) { _, streaming in
            announce(streaming: streaming)
        }
    }

    private func announce(streaming: Bool) {
        guard let turn = model.assistantTurns.last else { return }
        if streaming {
            itemsBeforeStream = Set(turn.items.map(\.id))
            AccessibilityNotification.Announcement(AppLanguage.text("Thinking")).post()
            return
        }
        let message: String
        switch turn.status {
        case .streaming:
            return
        case .stopped:
            message = AppLanguage.text("Stopped")
        case let .failed(error):
            message = error
        case .completed:
            let added = turn.items.filter { !itemsBeforeStream.contains($0.id) }
            let answer = added.filter { $0.kind == .text }.map { MarkdownBlock.plainText($0.text) }
            let changes = added.filter { $0.state == .pending }.compactMap { $0.card?.title }
            message = (answer + changes).joined(separator: "\n")
        }
        AccessibilityNotification.Announcement(shown(message, amountsHidden: model.amountsHidden)).post()
    }

    private var recentMenu: some View {
        Menu {
            if model.assistantChats.isEmpty {
                Text("No chats yet")
            }
            ForEach(model.assistantChats) { chat in
                Button {
                    open(chat.id)
                } label: {
                    Text(shown(chat.title, amountsHidden: model.amountsHidden))
                    Text(chatWhen(chat.updatedAt))
                }
            }
        } label: {
            Label("Recent Chats", systemImage: "clock.arrow.circlepath")
        }
        .accessibilityIdentifier("assistant.recent")
    }

    private var conversation: some View {
        transcript
            .overlay(alignment: .bottom) {
                ZStack {
                    if latestBelow && model.assistantChatState == .ready && !model.assistantTurns.isEmpty {
                        Button("Scroll to Latest", systemImage: "arrow.down") {
                            withAnimation(reduceMotion ? nil : .easeOut(duration: 0.25)) {
                                scrollPosition.scrollTo(edge: .bottom)
                            }
                        }
                        .labelStyle(.iconOnly)
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(.secondary)
                        .buttonStyle(.glass)
                        .buttonBorderShape(.circle)
                        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
                        .padding(.bottom, Spacing.s)
                        .transition(.opacity)
                    }
                }
                .animation(.easeOut(duration: 0.15), value: latestBelow)
            }
            .safeAreaBar(edge: .bottom) {
                AssistantComposer(draft: draft, attachments: $attachments, send: send)
                    .sensoryFeedback(.impact(flexibility: .soft), trigger: sendTick)
            }
            .background(ExpensesBackground())
            .environment(draft)
            .onChange(of: model.assistantChatID) {
                draft.removeAllQuotes()
            }
            .environment(\.openURL, OpenURLAction { url in
                if url.scheme == "page" {
                    return openAppPage(String(url.absoluteString.dropFirst("page:".count))) ? .handled : .discarded
                }
                guard url.scheme == "transaction",
                      let id = Int(url.absoluteString.dropFirst("transaction:".count))
                else { return .discarded }
                linkedTransactionID = id
                return .handled
            })
            .navigationDestination(item: $linkedTransactionID) { id in
                TransactionDetailView(transactionID: id)
            }
    }

    private var transcript: some View {
        ScrollViewReader { proxy in
            ScrollView {
                Group {
                    switch model.assistantChatState {
                    case .loading:
                        LoadingStateSection(title: AppLanguage.text("Loading chat"))
                            .containerRelativeFrame(.vertical)
                    case let .failed(message):
                        UnavailableStateSection(
                            title: AppLanguage.text("Couldn't load the chat"),
                            systemImage: "exclamationmark.triangle",
                            message: message,
                            retry: model.assistantChatID.map { id in { await model.openAssistantChat(id) } }
                        )
                        .containerRelativeFrame(.vertical)
                    case .ready:
                        if model.assistantTurns.isEmpty {
                            recentList
                        } else {
                            VStack(alignment: .leading, spacing: Spacing.xxl) {
                                turns
                            }
                            .padding(.horizontal, Spacing.xl)
                            .padding(.bottom, Spacing.l)
                            .transition(rise)
                        }
                    }
                }
                .coordinateSpace(.named("transcript"))
            }
            .scrollPosition($scrollPosition)
            .contentMargins(.top, model.assistantTurns.isEmpty ? 0 : questionGap, for: .scrollContent)
            .defaultScrollAnchor(showsEnd && (!model.isAssistantStreaming || followsDecision) ? .bottom : nil, for: .sizeChanges)
            .onScrollGeometryChange(for: AssistantScrollVisibility.self) { geometry in
                AssistantScrollVisibility(geometry: geometry, answerEnd: latestEnd)
            } action: { _, visibility in
                showsEnd = visibility.atEnd
                latestBelow = visibility.showsJumpButton
            }
            .scrollDismissesKeyboard(.interactively)
            .onScrollGeometryChange(for: CGFloat.self) { geometry in
                geometry.visibleRect.height - geometry.contentInsets.top - geometry.contentInsets.bottom
            } action: { _, height in
                viewportHeight = height
            }
            .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillShowNotification)) { _ in
                keyboardShown = true
                pendingQuestionID = nil
                pinnedQuestionID = nil
            }
            .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardDidHideNotification)) { _ in
                keyboardShown = false
            }
            .onScrollGeometryChange(for: EdgeInsets.self) { $0.contentInsets } action: { _, _ in
                if showsEnd, model.assistantTurns.last?.live == false, !scrollPosition.isPositionedByUser {
                    scrollPosition.scrollTo(edge: .bottom)
                }
            }
            .onScrollPhaseChange { _, phase in
                if phase == .interacting, pendingQuestionID != nil {
                    pendingQuestionID = nil
                    pinnedQuestionID = nil
                }
            }
            .onChange(of: keyboardShown ? nil : pendingQuestionID) { _, id in
                guard let id, id == model.assistantTurns.last?.id else { return }
                pendingQuestionID = nil
                withAnimation(reduceMotion ? nil : .easeOut(duration: 0.25)) {
                    proxy.scrollTo("\(id)-q", anchor: .top)
                }
            }
            .onChange(of: model.assistantTurns.isEmpty) { _, empty in
                if empty {
                    pinnedQuestionID = nil
                    pendingQuestionID = nil
                    scrollPosition.scrollTo(edge: .top)
                }
            }
            .onChange(of: model.assistantChatState) { _, state in
                if state == .ready, !model.assistantTurns.isEmpty {
                    scrollPosition.scrollTo(edge: .bottom)
                }
            }
        }
    }

    @ViewBuilder
    private var turns: some View {
        ForEach(model.assistantTurns) { turn in
            let isLast = turn.id == model.assistantTurns.last?.id
            VStack(alignment: .leading, spacing: Spacing.xxl) {
                AssistantQuestion(text: turn.userText, images: turn.images)
                    .id("\(turn.id)-q")
                AssistantAnswer(turn: turn, isLast: isLast) {
                    UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
                    model.retryLastAssistantTurn()
                    pinQuestion()
                } decide: { itemID, approve in
                    followsDecision = true
                    model.decideAssistantApproval(itemID: itemID, approve: approve)
                }
                .id(turn.id)
                .onGeometryChange(for: CGFloat.self) { $0.frame(in: .named("transcript")).maxY } action: { end in
                    if isLast {
                        latestEnd = end
                    }
                }
            }
            .frame(minHeight: isLast && turn.id == pinnedQuestionID ? max(0, viewportHeight - Spacing.l) : nil, alignment: .top)
            .transition(rise)
        }
    }

    private var rise: AnyTransition {
        reduceMotion ? .opacity : .opacity.combined(with: .offset(y: 6))
    }

    private var recentList: some View {
        VStack(alignment: .leading, spacing: 0) {
            if !model.assistantChats.isEmpty {
                Text("Recent chats")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .padding(.horizontal, Spacing.l)
                    .padding(.bottom, Spacing.xs)
                    .accessibilityAddTraits(.isHeader)
                ForEach(model.assistantChats.prefix(5)) { chat in
                    Button {
                        open(chat.id)
                    } label: {
                        TrailingRow {
                            Text(shown(chat.title, amountsHidden: model.amountsHidden))
                        } trailing: {
                            Text(chatWhen(chat.updatedAt))
                                .font(.subheadline)
                                .monospacedDigit()
                                .foregroundStyle(.secondary)
                        }
                        .padding(.leading, Spacing.l)
                        .padding(.trailing, Spacing.s)
                        .frame(minHeight: 44)
                        .contentShape(.rect)
                    }
                    .buttonStyle(.plain)
                }
            }
        }
        .padding(.horizontal, Spacing.l)
        .frame(maxWidth: .infinity)
        .containerRelativeFrame(.vertical)
        .transition(.identity)
    }

    private var liveFailureID: String? {
        guard let last = model.assistantTurns.last, last.live, case .failed = last.status else { return nil }
        return last.id
    }

    private func send() {
        guard draft.hasText, !model.isAssistantStreaming else { return }
        sendTick += 1
        withAnimation(.easeOut(duration: 0.2)) {
            model.sendAssistantMessage(draft.message, images: attachments.map(\.data))
        }
        draft.clear()
        attachments = []
        pinQuestion()
    }

    private func pinQuestion() {
        followsDecision = false
        pinnedQuestionID = model.assistantTurns.last?.id
        pendingQuestionID = pinnedQuestionID
    }

    private func open(_ id: String) {
        Task { await model.openAssistantChat(id) }
    }
}

private struct AssistantAttachment: Identifiable {
    let id = UUID()
    let data: Data
    let preview: UIImage
}

private let maxAttachments = 4

private struct AssistantComposer: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    @ScaledMetric(relativeTo: .body) private var sendSize = 34.0
    @ScaledMetric(relativeTo: .body) private var fieldInset = 5.5
    let draft: AssistantDraft
    @Binding var attachments: [AssistantAttachment]
    let send: () -> Void
    @State private var stopTick = 0
    @State private var source: ReceiptSource?
    @State private var pickError: String?
    @State private var preparing = 0
    @State private var quotesHeight: CGFloat = 0
    @State private var openPart: Int?
    @FocusState private var focus: Field?

    private enum Field: Hashable {
        case main
        case part(Int)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Spacing.s) {
            if !attachments.isEmpty || preparing > 0 {
                attachedImages
            }
            if let pickError {
                FieldError(pickError)
                    .padding(.horizontal, Spacing.s)
            }
            if draft.parts.count > 1 {
                quotes
            }
            field
        }
        .onChange(of: draft.parts.count) { before, count in
            if count > before {
                focus = .main
            }
        }
        .sensoryFeedback(.impact(weight: .light), trigger: stopTick)
        .padding(.leading, model.assistantAcceptsImages != false ? Spacing.s : Spacing.l)
        .padding(.trailing, Spacing.s)
        .padding(.vertical, Spacing.s)
        .glassEffect(.regular, in: .rect(cornerRadius: sendSize / 2 + Spacing.s))
        .padding(.horizontal, Spacing.l)
        .padding(.bottom, Spacing.s)
        .receiptPicker($source) {
            preparing += 1
        } onPick: { upload in
            preparing -= 1
            guard case let .photo(data) = upload, attachments.count < maxAttachments,
                  let preview = UIImage(data: data)?.preparingThumbnail(of: CGSize(width: 160, height: 160))
            else { return }
            pickError = nil
            attachments.append(AssistantAttachment(data: data, preview: preview))
        } onFailure: { message in
            preparing -= 1
            pickError = message
        }
    }

    private var attachedImages: some View {
        ScrollView(.horizontal) {
            HStack(spacing: Spacing.m) {
                ForEach(attachments) { attachment in
                    Image(uiImage: attachment.preview)
                        .resizable()
                        .scaledToFill()
                        .frame(width: 52, height: 52)
                        .clipShape(.rect(cornerRadius: 12))
                        .overlay(alignment: .topTrailing) {
                            Button("Remove Attachment", systemImage: "xmark.circle.fill") {
                                attachments.removeAll { $0.id == attachment.id }
                            }
                            .labelStyle(.iconOnly)
                            .symbolRenderingMode(.palette)
                            .foregroundStyle(.white, .black.opacity(0.6))
                            .font(.body)
                            .offset(x: 6, y: -6)
                        }
                        .accessibilityElement(children: .contain)
                        .accessibilityLabel("Attachment")
                }
                ForEach(0..<preparing, id: \.self) { _ in
                    ProgressView()
                        .frame(width: 52, height: 52)
                        .background(.quaternary, in: .rect(cornerRadius: 12))
                        .accessibilityLabel("Preparing Photo")
                }
            }
            .padding(.top, Spacing.s)
            .padding(.horizontal, Spacing.s)
        }
        .scrollIndicators(.hidden)
    }

    private var quotes: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Spacing.s) {
                ForEach(draft.parts) { part in
                    if let quote = part.quote {
                        quoteRow(quote, of: part)
                            .padding(.top, followsBareQuote(part) ? Spacing.m : 0)
                    }
                    if part.id != draft.main.id, !part.text.isEmpty || focus == .part(part.id) || openPart == part.id {
                        TextField(part.quote == nil ? "Start of the message" : "Reply to quote", text: draft.text(of: part.id), axis: .vertical)
                            .lineLimit(1...6)
                            .focused($focus, equals: .part(part.id))
                            .padding(.bottom, Spacing.xs)
                    }
                }
            }
            .padding(.horizontal, Spacing.s)
            .padding(.top, Spacing.xs)
            .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { height in
                quotesHeight = height
            }
        }
        .defaultScrollAnchor(.bottom)
        .scrollBounceBehavior(.basedOnSize)
        .frame(height: min(quotesHeight, 200))
        .onChange(of: focus) { _, focus in
            if focus == .main {
                openPart = nil
            }
        }
    }

    private func followsBareQuote(_ part: AssistantDraft.Part) -> Bool {
        draft.parts.last { $0.id < part.id }.map { $0.quote != nil && $0.text.isEmpty } ?? false
    }

    private func quoteRow(_ quote: String, of part: AssistantDraft.Part) -> some View {
        HStack(alignment: .top, spacing: Spacing.s) {
            Button {
                if part.id == draft.main.id {
                    focus = .main
                } else {
                    openPart = part.id
                    Task { focus = .part(part.id) }
                }
            } label: {
                AssistantQuote(text: shown(quote, amountsHidden: model.amountsHidden))
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(.rect)
            }
            Button("Remove Quote", systemImage: "xmark") {
                if focus == .part(part.id) {
                    focus = .main
                }
                draft.removeQuote(part.id)
            }
            .labelStyle(.iconOnly)
            .font(.footnote.weight(.semibold))
            .foregroundStyle(.secondary)
            .expandedTouchArea(12)
        }
        .buttonStyle(.plain)
    }

    private var field: some View {
        HStack(alignment: .bottom, spacing: Spacing.s) {
            if model.assistantAcceptsImages != false {
                Menu {
                    Button("Photo Library", systemImage: "photo.on.rectangle") {
                        source = .photos
                    }
                    if UIImagePickerController.isSourceTypeAvailable(.camera) {
                        Button("Take Photo", systemImage: "camera") {
                            source = .camera
                        }
                    }
                } label: {
                    Image(systemName: "plus")
                        .font(.body)
                        .foregroundStyle(.secondary)
                        .frame(width: sendSize, height: sendSize)
                        .contentShape(.circle)
                }
                .disabled(model.assistantAcceptsImages != true || attachments.count + preparing >= maxAttachments || model.assistantChatState != .ready)
                .accessibilityLabel("Attach Photo")
                .accessibilityIdentifier("assistant.attach")
            }
            TextField("Ask anything", text: draft.text(of: draft.main.id), axis: .vertical)
                .focused($focus, equals: .main)
                .lineLimit(1...6)
                .padding(.vertical, fieldInset)
                .frame(minHeight: sendSize)
                .accessibilityLabel("Message the Assistant")
                .accessibilityIdentifier("assistant.input")

            Button {
                if model.isAssistantStreaming {
                    stopTick += 1
                    model.cancelAssistantMessage()
                } else {
                    UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
                    pickError = nil
                    send()
                }
            } label: {
                Image(systemName: model.isAssistantStreaming ? "stop.fill" : "arrow.up")
                    .font(.body.weight(.semibold))
                    .contentTransition(.opacity)
                    .foregroundStyle(ExpensesTheme.surface(for: scheme))
                    .frame(width: sendSize, height: sendSize)
                    .background(ExpensesTheme.accent(for: scheme), in: .circle)
                    .expandedTouchArea(5)
            }
            .buttonStyle(.plain)
            .opacity(model.isAssistantStreaming || canSend ? 1 : 0.45)
            .animation(.easeOut(duration: 0.15), value: model.isAssistantStreaming)
            .disabled(!model.isAssistantStreaming && !canSend)
            .accessibilityLabel(model.isAssistantStreaming ? AppLanguage.text("Stop") : AppLanguage.text("Send"))
            .accessibilityIdentifier(model.isAssistantStreaming ? "assistant.stop" : "assistant.send")
        }
    }

    private var canSend: Bool {
        draft.hasText && !model.isAssistantStreaming
            && model.assistantChatState == .ready && preparing == 0
    }
}

private let questionGap: CGFloat = 18

private func chatWhen(_ date: Date, now: Date = .now) -> String {
    let calendar = Calendar.current
    if calendar.isDateInToday(date) { return AppLanguage.text("Today") }
    if calendar.isDateInYesterday(date) { return AppLanguage.text("Yesterday") }
    let days = calendar.dateComponents([.day], from: calendar.startOfDay(for: date), to: calendar.startOfDay(for: now)).day ?? 0
    if days < 7 { return date.formatted(Date.FormatStyle(locale: AppFormatters.displayLocale).weekday(.abbreviated)) }
    if calendar.isDate(date, equalTo: now, toGranularity: .year) {
        return date.formatted(Date.FormatStyle(locale: AppFormatters.displayLocale).day().month(.abbreviated))
    }
    return date.formatted(Date.FormatStyle(locale: AppFormatters.displayLocale).day().month(.abbreviated).year())
}

private let textAmount = #/(?:€|\$|\bEUR|\bUSD)\s?[-−]?\d(?:[\d.,\x{00A0}\x{202F} ]*\d)?|[-−]?\d(?:[\d.,\x{00A0}\x{202F} ]*\d)?\s?(?:€|\$|EUR\b|USD\b)/#

let hiddenAmount = "••••"

private func shown(_ text: String, amountsHidden: Bool) -> String {
    amountsHidden ? text.replacing(textAmount, with: hiddenAmount) : text
}

private struct AssistantQuestion: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    let text: String
    let images: [AssistantImage]

    var body: some View {
        VStack(alignment: .trailing, spacing: Spacing.s) {
            if !images.isEmpty {
                HStack(spacing: Spacing.s) {
                    Spacer(minLength: 0)
                    ForEach(Array(images.enumerated()), id: \.offset) { _, image in
                        AssistantQuestionImage(image: image, size: images.count > 3 ? 72 : 96)
                    }
                }
            }
            bubble
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("You")
    }

    private var bubble: some View {
        HStack {
            Spacer(minLength: 48)
            message
                .padding(.horizontal, Spacing.l)
                .padding(.vertical, Spacing.s)
                .background(Color.primary.opacity(scheme == .dark ? 0.08 : 0.07), in: .rect(cornerRadius: 20))
                .contextMenu {
                    Button("Copy", systemImage: "doc.on.doc") {
                        UIPasteboard.general.string = text
                    }
                }
        }
    }

    private var message: some View {
        VStack(alignment: .leading, spacing: Spacing.xs) {
            let parts = AssistantMessagePart.parts(of: text)
            ForEach(parts.indices, id: \.self) { index in
                let content = shown(parts[index].text, amountsHidden: model.amountsHidden)
                if parts[index].quoted {
                    AssistantQuote(text: content)
                        .padding(.top, index > 0 && !parts[index - 1].quoted ? Spacing.s : 0)
                } else {
                    Text(content)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }
}

private struct AssistantQuestionImage: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    @Namespace private var zoom
    let image: AssistantImage
    let size: CGFloat
    @State private var loaded: (data: Data, preview: UIImage)?
    @State private var viewing = false

    var body: some View {
        Button {
            viewing = true
        } label: {
            Group {
                if let loaded {
                    Image(uiImage: loaded.preview)
                        .resizable()
                        .scaledToFill()
                } else {
                    Color.primary.opacity(scheme == .dark ? 0.08 : 0.07)
                }
            }
            .frame(width: size, height: size)
            .clipShape(.rect(cornerRadius: 16))
            .matchedTransitionSource(id: "image", in: zoom)
        }
        .buttonStyle(.plain)
        .disabled(loaded == nil)
        .accessibilityLabel("Attachment")
        .accessibilityAddTraits(.isImage)
        .fullScreenCover(isPresented: $viewing) {
            if let loaded {
                AssistantPhotoView(data: loaded.data, preview: loaded.preview)
                    .navigationTransition(.zoom(sourceID: "image", in: zoom))
            }
        }
        .task {
            let data: Data? = switch image {
            case let .attached(data): data
            case let .saved(id): await model.assistantImage(id)
            }
            guard let data, let preview = await previewImage(data) else { return }
            loaded = (data, preview)
        }
    }

    private func previewImage(_ data: Data) async -> UIImage? {
        await Task.detached(priority: .userInitiated) {
            guard let source = CGImageSourceCreateWithData(data as CFData, nil) else {
                return nil
            }
            let options: [CFString: Any] = [
                kCGImageSourceCreateThumbnailFromImageAlways: true,
                kCGImageSourceCreateThumbnailWithTransform: true,
                kCGImageSourceShouldCacheImmediately: true,
                kCGImageSourceThumbnailMaxPixelSize: 480,
            ]
            return CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary).map(UIImage.init(cgImage:))
        }.value
    }
}

private struct AssistantPhotoView: View {
    @Environment(\.dismiss) private var dismiss
    let data: Data
    let preview: UIImage
    @State private var full: UIImage?

    var body: some View {
        NavigationStack {
            ZoomableImage(image: full ?? preview)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(.black)
                .ignoresSafeArea()
                .accessibilityElement()
                .accessibilityLabel("Attachment")
                .accessibilityAddTraits(.isImage)
                .toolbar {
                    ToolbarItem(placement: .topBarLeading) {
                        Button(role: .close) {
                            dismiss()
                        }
                    }
                }
        }
        .preferredColorScheme(.dark)
        .task {
            let data = data
            full = await Task.detached(priority: .userInitiated) { UIImage(data: data)?.preparingForDisplay() }.value
        }
    }
}

private enum AnswerPart: Identifiable {
    case activity([AssistantItem])
    case text(AssistantItem)
    case approval(AssistantItem)

    var id: String {
        switch self {
        case let .activity(items): items[0].id
        case let .text(item), let .approval(item): item.id
        }
    }

    static func parts(of items: [AssistantItem]) -> [AnswerPart] {
        var parts: [AnswerPart] = []
        for item in items {
            if item.kind == .text {
                parts.append(.text(item))
            } else if item.kind == .approval {
                parts.append(.approval(item))
            } else if case let .activity(steps) = parts.last {
                parts[parts.count - 1] = .activity(steps + [item])
            } else {
                parts.append(.activity([item]))
            }
        }
        return parts
    }
}

private struct AssistantAnswer: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let turn: AssistantTurn
    let isLast: Bool
    let retry: () -> Void
    let decide: (_ itemID: String, _ approve: Bool) -> Void
    @State private var copied = false
    @State private var leadGlyphWidth: CGFloat = 44

    var body: some View {
        let streaming = turn.status == .streaming
        let parts = AnswerPart.parts(of: turn.items)
        VStack(alignment: .leading, spacing: Spacing.m) {
            if streaming && parts.isEmpty {
                AssistantActivity(items: [], working: true)
            }
            ForEach(parts) { part in
                switch part {
                case let .activity(items):
                    AssistantActivity(items: items, working: streaming && part.id == parts.last?.id)
                case let .text(item):
                    AssistantMarkdownText(
                        content: shown(item.text, amountsHidden: model.amountsHidden),
                        partial: item.state == .streaming,
                        fadesIn: turn.live && !reduceMotion
                    )
                    .equatable()
                case let .approval(item):
                    if let card = item.card {
                        AssistantApprovalCardView(item: item, card: card, enters: turn.live) { approve in
                            decide(item.id, approve)
                        }
                    }
                }
            }
            switch turn.status {
            case .stopped:
                Label("Stopped", systemImage: "minus.circle")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            case let .failed(message):
                Label(message, systemImage: "exclamationmark.circle")
                    .font(.subheadline)
                    .foregroundStyle(ExpensesTheme.expense(for: scheme))
            case .streaming, .completed:
                EmptyView()
            }
            if !streaming && (!turn.answer.isEmpty || canRetry) {
                actions
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Assistant")
    }

    private var canRetry: Bool {
        isLast && !turn.changedData && (turn.images.isEmpty || model.assistantAcceptsImages != false)
    }

    private var leadsWithLabeledRetry: Bool {
        guard turn.answer.isEmpty, case .failed = turn.status else { return false }
        return true
    }

    private var actions: some View {
        HStack(spacing: Spacing.xs) {
            if !turn.answer.isEmpty {
                Button(copied ? AppLanguage.text("Copied") : AppLanguage.text("Copy Response"), systemImage: copied ? "checkmark" : "doc.on.doc") {
                    UIPasteboard.general.string = turn.answer
                    copied = true
                }
                .labelStyle(.iconOnly)
                .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width in
                    if !copied { leadGlyphWidth = width }
                }
                .frame(minWidth: 44, minHeight: 44)
            }
            if canRetry {
                Group {
                    if case .failed = turn.status {
                        Button("Retry", systemImage: "arrow.clockwise", action: retry)
                        .frame(minHeight: 44)
                    } else {
                        Button("Retry", systemImage: "arrow.clockwise", action: retry)
                        .labelStyle(.iconOnly)
                        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width in
                            if turn.answer.isEmpty { leadGlyphWidth = width }
                        }
                        .frame(minWidth: 44, minHeight: 44)
                    }
                }
                .disabled(model.isAssistantStreaming)
            }
        }
        .font(.subheadline)
        .foregroundStyle(.secondary)
        .buttonStyle(.plain)
        .padding(.leading, leadsWithLabeledRetry ? 0 : -max(0, 44 - leadGlyphWidth) / 2)
        .sensoryFeedback(.success, trigger: copied) { _, copied in copied }
        .task(id: copied) {
            guard copied else { return }
            try? await Task.sleep(for: .seconds(2))
            copied = false
        }
    }
}

private struct AssistantTagPill: View {
    @Environment(\.colorSchemeContrast) private var contrast
    let name: String

    var body: some View {
        Text(name)
            .font(.footnote)
            .foregroundStyle(.primary)
            .lineLimit(1)
            .padding(.horizontal, Spacing.s)
            .padding(.vertical, Spacing.xxs)
            .background(Color.primary.opacity(0.06), in: .capsule)
            .overlay {
                if contrast == .increased {
                    Capsule()
                        .strokeBorder(Color.primary.opacity(0.45), lineWidth: 1)
                }
            }
    }
}

private struct AssistantApprovalCardView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.dynamicTypeSize) private var typeSize
    @ScaledMetric(relativeTo: .body) private var titleMinWidth = 120.0
    let item: AssistantItem
    let card: AssistantApprovalCard
    let enters: Bool
    let decide: (Bool) -> Void
    @State private var appeared = false
    @State private var showsAllRows = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: Spacing.xxs) {
                Text(shown(card.title, amountsHidden: model.amountsHidden))
                    .font(.body.weight(.semibold))
                if let meta = card.meta {
                    Text(shown(meta, amountsHidden: model.amountsHidden))
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }
            }
            .padding(.horizontal, Spacing.l)
            .padding(.top, Spacing.l)
            .padding(.bottom, Spacing.xs)

            VStack(alignment: .leading, spacing: 0) {
                let rows = showsAllRows ? card.rows : Array(card.rows.prefix(8))
                if typeSize.isAccessibilitySize {
                    rowList(rows, stacked: true)
                } else {
                    ViewThatFits(in: .horizontal) {
                        rowList(rows, stacked: false)
                        rowList(rows, stacked: true)
                    }
                }
                if rows.count < card.rows.count {
                    HStack(spacing: Spacing.m) {
                        Color.clear.glyphColumn()
                        Button {
                            showsAllRows = true
                        } label: {
                            Text("Show \(card.rows.count - rows.count) More")
                                .padding(.vertical, Spacing.xs)
                                .expandedTouchArea(8)
                        }
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                    }
                    .padding(.horizontal, Spacing.l)
                }
            }
            .animation(.easeOut(duration: 0.2)) {
                $0.opacity(item.state == .dismissed || item.state == .failed ? 0.55 : 1)
            }

            ViewThatFits(in: .horizontal) {
                HStack(spacing: Spacing.s) {
                    total
                        .fixedSize()
                    Spacer(minLength: 0)
                    decision
                        .fixedSize()
                }
                VStack(alignment: .leading, spacing: Spacing.s) {
                    total
                    decision
                        .frame(maxWidth: .infinity, alignment: .trailing)
                }
            }
            .font(.subheadline)
            .padding(.leading, Spacing.l)
            .padding(.trailing, Spacing.m)
            .padding(.vertical, Spacing.s)
            .frame(minHeight: 58)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(ExpensesTheme.surface(for: scheme), in: .rect(cornerRadius: 20))
        .sensoryFeedback(.success, trigger: item.state) { _, state in state == .applied }
        .sensoryFeedback(.error, trigger: item.state) { _, state in state == .failed }
        .opacity(appeared || !enters ? 1 : 0)
        .offset(y: appeared || !enters || reduceMotion ? 0 : 6)
        .scaleEffect(appeared || !enters || reduceMotion ? 1 : 0.985, anchor: .top)
        .onAppear {
            withAnimation(.easeOut(duration: 0.26)) {
                appeared = true
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(shown(card.title, amountsHidden: model.amountsHidden))
    }

    private func rowList(_ rows: [AssistantApprovalCard.Row], stacked: Bool) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                rowView(row, stacked: stacked)
            }
        }
    }

    private func rowView(_ row: AssistantApprovalCard.Row, stacked: Bool) -> some View {
        let wraps = typeSize.isAccessibilitySize
        let day = row.date.map { AppFormatters.bookingDay($0).replacing(" ", with: "\u{00A0}") }
        let label = VStack(alignment: .leading, spacing: Spacing.xxs) {
            Text(shown(row.title, amountsHidden: model.amountsHidden))
                .fontWeight(.medium)
                .lineLimit(wraps ? 3 : 1)
            Group {
                if let detail = row.detail {
                    Text(shown(detail, amountsHidden: model.amountsHidden))
                }
                if !row.tags.isEmpty {
                    ChipFlow(spacing: Spacing.xs) {
                        ForEach(row.tags, id: \.self) { tag in
                            AssistantTagPill(name: tag)
                        }
                    }
                }
                ForEach(Array(row.lines.enumerated()), id: \.offset) { _, line in
                    Text(shown(line.replacing(" → ", with: "\u{00A0}→\u{00A0}"), amountsHidden: model.amountsHidden))
                }
                if let day {
                    Text(day)
                }
            }
            .font(.subheadline)
            .foregroundStyle(.secondary)
        }
        return HStack(alignment: .firstTextBaseline, spacing: Spacing.m) {
            if row.category != nil || row.date != nil {
                CategoryGlyph(categoryID: row.category?.id, iconKey: row.category?.icon, name: row.category?.name, color: model.categoryColor(row.category?.id))
            } else {
                Color.clear.glyphColumn()
            }
            if stacked {
                VStack(alignment: .leading, spacing: Spacing.xxs) {
                    label
                    amounts(row.amountCents, of: row.ofCents, income: row.income)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            } else {
                label
                    .frame(idealWidth: titleMinWidth, maxWidth: .infinity, alignment: .leading)
                amounts(row.amountCents, of: row.ofCents, income: row.income)
                    .fixedSize()
            }
        }
        .padding(.horizontal, Spacing.l)
        .padding(.vertical, Spacing.s)
        .frame(minHeight: 50)
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private func amounts(_ cents: Int?, of ofCents: Int?, income: Bool = false) -> some View {
        let amount = cents.map {
            AmountText($0, signed: income)
                .fontWeight(.medium)
                .foregroundStyle(income ? ExpensesTheme.income(for: scheme) : .primary)
        }
        if let ofCents {
            let of = HStack(spacing: 0) {
                Text("of ")
                AmountText(ofCents)
            }
            .foregroundStyle(.secondary)
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 0) {
                    amount
                    Text(" ")
                    of
                }
                VStack(alignment: .leading, spacing: 0) {
                    amount
                    of
                }
            }
            .accessibilityElement(children: .combine)
        } else {
            amount
        }
    }

    @ViewBuilder
    private var total: some View {
        if let total = card.totalCents, let totalOf = card.totalOfCents {
            amounts(total, of: totalOf)
        }
    }

    private var decision: some View {
        ZStack {
            if item.state == .pending {
                choices
                    .transition(.opacity)
            } else {
                outcome
                    .transition(.opacity)
            }
        }
        .animation(.easeOut(duration: 0.2), value: item.state)
    }

    private var choices: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: Spacing.xs) {
                dismissButton
                approveButton
            }
            VStack(alignment: .trailing, spacing: 0) {
                dismissButton
                approveButton
            }
        }
        .fontWeight(.medium)
        .buttonStyle(.plain)
        .disabled(model.isAssistantStreaming)
        .opacity(model.isAssistantStreaming ? 0.45 : 1)
    }

    private var dismissButton: some View {
        Button {
            decide(false)
        } label: {
            Text("Dismiss")
                .foregroundStyle(.secondary)
                .padding(.horizontal, Spacing.l)
                .frame(minHeight: 44)
                .contentShape(.rect)
        }
        .accessibilityIdentifier("assistant.dismiss")
    }

    private var approveButton: some View {
        Button {
            decide(true)
        } label: {
            Text(card.verb)
                .foregroundStyle(ExpensesTheme.surface(for: scheme))
                .padding(.horizontal, Spacing.l)
                .frame(minHeight: 38)
                .background(ExpensesTheme.accent(for: scheme), in: .capsule)
                .frame(minHeight: 44)
                .contentShape(.rect)
        }
        .accessibilityIdentifier("assistant.approve")
    }

    @ViewBuilder
    private var outcome: some View {
        switch item.state {
        case .applied:
            Label {
                Text(card.done)
            } icon: {
                Image(systemName: "checkmark.circle")
                    .foregroundStyle(ExpensesTheme.income(for: scheme))
            }
            .foregroundStyle(.secondary)
        case .failed:
            Label {
                Text(shown(item.message ?? AppLanguage.text("Not applied"), amountsHidden: model.amountsHidden))
                    .fixedSize(horizontal: false, vertical: true)
            } icon: {
                Image(systemName: "exclamationmark.circle")
            }
            .foregroundStyle(ExpensesTheme.expense(for: scheme))
        default:
            Label("Dismissed", systemImage: "minus.circle")
                .foregroundStyle(.secondary)
        }
    }
}

private struct AssistantActivity: View {
    @Environment(AppModel.self) private var model
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let items: [AssistantItem]
    let working: Bool
    @State private var expanded = false

    private var labelKey: String {
        working ? items.last?.id ?? "start" : "done"
    }

    private var label: String {
        let text: String
        if working {
            text = items.last.map(Self.liveLabel) ?? AppLanguage.text("Thinking")
        } else {
            let reads = items.filter { $0.kind == .tool && $0.state == .done }
            let seconds = items.reduce(0) { $0 + ($1.kind == .thinking ? $1.seconds ?? 0 : 0) }
            if reads.count > 1 {
                text = AppLanguage.text("Reviewed \(reads.count) ledger views")
            } else if let read = reads.first {
                text = read.label
            } else if seconds > 0 {
                text = AppLanguage.text("Thought for \(seconds)s")
            } else if let last = items.last, last.kind != .thinking {
                text = Self.liveLabel(last)
            } else {
                text = AppLanguage.text("Thought")
            }
        }
        return shown(text, amountsHidden: model.amountsHidden)
    }

    private var expandable: Bool {
        guard let last = items.last else { return false }
        return items.count > 1 || last.kind == .tool || (last.kind == .thinking && !last.text.isEmpty)
    }

    static func liveLabel(_ item: AssistantItem) -> String {
        switch item.kind {
        case .thinking: AppLanguage.text("Thinking")
        case .note, .text: item.text
        case .tool: item.label
        case .approval: item.card?.title ?? ""
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Spacing.s) {
            if expandable {
                Button {
                    withAnimation(reduceMotion ? nil : .easeOut(duration: 0.2)) {
                        expanded.toggle()
                    }
                } label: {
                    head
                        .expandedTouchArea(8)
                }
                .buttonStyle(.plain)
                .accessibilityValue(expanded ? AppLanguage.text("Expanded") : AppLanguage.text("Collapsed"))
            } else {
                head
            }
            if expanded && expandable {
                VStack(alignment: .leading, spacing: Spacing.s) {
                    ForEach(items) { item in
                        AssistantStep(item: item, working: working)
                            .transition(.asymmetric(insertion: insertion, removal: .identity))
                    }
                }
                .animation(.easeOut(duration: 0.2), value: items.count)
                .padding(.vertical, Spacing.xxs)
                .transition(.opacity)
            }
        }
        .font(.subheadline)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var head: some View {
        HStack(spacing: Spacing.s) {
            ZStack(alignment: .leading) {
                WorkingLabel(text: label, working: working)
                    .id(labelKey)
                    .transition(labelTransition)
            }
            .animation(.easeOut(duration: 0.22), value: labelKey)
            Image(systemName: "chevron.right")
                .font(.caption2.weight(.semibold))
                .foregroundStyle(.tertiary)
                .rotationEffect(.degrees(expanded ? 90 : 0))
                .opacity(expandable ? 1 : 0)
                .accessibilityHidden(true)
        }
        .frame(minHeight: 28)
        .contentShape(.rect)
    }

    private var insertion: AnyTransition {
        reduceMotion ? .opacity : .opacity.combined(with: .offset(y: 6))
    }

    private var labelTransition: AnyTransition {
        let removal: AnyTransition = reduceMotion ? .opacity : .opacity.combined(with: .offset(y: -6))
        return .asymmetric(insertion: insertion, removal: removal.animation(.easeOut(duration: 0.15)))
    }
}

private struct WorkingLabel: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let text: String
    let working: Bool

    var body: some View {
        if working && !reduceMotion {
            TimelineView(.animation(minimumInterval: 1.0 / 30)) { context in
                let phase = context.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 1.8) / 1.8
                let start = -1.5 * phase
                Text(text)
                    .lineLimit(1)
                    .foregroundStyle(
                        LinearGradient(
                            stops: [
                                .init(color: Color(uiColor: .secondaryLabel), location: 0),
                                .init(color: Color(uiColor: .secondaryLabel), location: 0.35),
                                .init(color: .primary, location: 0.5),
                                .init(color: Color(uiColor: .secondaryLabel), location: 0.65),
                                .init(color: Color(uiColor: .secondaryLabel), location: 1),
                            ],
                            startPoint: UnitPoint(x: start, y: 0.5),
                            endPoint: UnitPoint(x: start + 2.5, y: 0.5)
                        )
                    )
            }
        } else {
            Text(text)
                .lineLimit(1)
                .foregroundStyle(.secondary)
        }
    }
}

private struct AssistantStep: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let item: AssistantItem
    let working: Bool
    @State private var summaryShown = false

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: Spacing.s) {
            lead
                .font(.footnote)
                .glyphColumn(16, relativeTo: .footnote)
            VStack(alignment: .leading, spacing: Spacing.xxs) {
                if item.kind == .thinking && !item.text.isEmpty {
                    Button {
                        withAnimation(reduceMotion ? nil : .easeOut(duration: 0.2)) { summaryShown.toggle() }
                    } label: {
                        WorkingLabel(text: title, working: running)
                            .expandedTouchArea(4)
                    }
                    .buttonStyle(.plain)
                    .accessibilityValue(summaryShown ? AppLanguage.text("Expanded") : AppLanguage.text("Collapsed"))
                } else {
                    WorkingLabel(text: title, working: running)
                }
                if let detail = item.detail {
                    Text(shown(detail, amountsHidden: model.amountsHidden))
                        .font(.footnote)
                        .foregroundStyle(.tertiary)
                }
                if summaryShown {
                    AssistantMarkdownText(content: shown(item.text, amountsHidden: model.amountsHidden), partial: false, fadesIn: false, quotable: false)
                        .equatable()
                        .font(.footnote)
                        .foregroundStyle(.tertiary)
                        .transition(.opacity)
                }
            }
        }
        .accessibilityElement(children: .combine)
    }

    private var running: Bool {
        working && item.isOpen && item.kind != .note
    }

    private var title: String {
        switch item.kind {
        case .thinking:
            if item.state == .active { return AppLanguage.text("Thinking") }
            return item.seconds.map { AppLanguage.text("Thought for \($0)s") } ?? AppLanguage.text("Thought")
        case .note, .text:
            return shown(item.text, amountsHidden: model.amountsHidden)
        case .tool:
            return shown(item.label, amountsHidden: model.amountsHidden)
        case .approval:
            return shown(item.card?.title ?? "", amountsHidden: model.amountsHidden)
        }
    }

    @ViewBuilder
    private var lead: some View {
        if item.kind == .note || item.isOpen {
            Color.clear.frame(width: 1, height: 1)
        } else if item.state == .failed {
            Image(systemName: "exclamationmark.circle")
                .foregroundStyle(ExpensesTheme.expense(for: scheme))
                .accessibilityLabel("Failed")
        } else if item.state == .stopped {
            Image(systemName: "minus.circle")
                .foregroundStyle(.tertiary)
                .accessibilityLabel("Stopped")
        } else {
            Image(systemName: "checkmark.circle")
                .foregroundStyle(.tertiary)
                .accessibilityLabel("Done")
        }
    }
}

private struct AssistantMarkdownText: View, Equatable {
    let content: String
    let partial: Bool
    let fadesIn: Bool
    var quotable = true

    var body: some View {
        let blocks = MarkdownBlock.parse(partial ? Self.healed(content) : content)
        VStack(alignment: .leading, spacing: Spacing.m) {
            ForEach(Array(blocks.enumerated()), id: \.offset) { _, block in
                blockView(block)
                    .transition(.opacity)
            }
        }
        .animation(fadesIn ? .easeOut(duration: 0.24) : nil, value: blocks.count)
        .textSelection(.enabled)
    }

    private static func healed(_ text: String) -> String {
        if text.components(separatedBy: "```").count.isMultiple(of: 2) {
            return text
        }
        var healed = text
        if healed.replacing("```", with: "").components(separatedBy: "`").count.isMultiple(of: 2) {
            healed += "`"
        }
        if healed.components(separatedBy: "**").count.isMultiple(of: 2) {
            healed = healed.hasSuffix("**") ? String(healed.dropLast(2)) : healed + "**"
        }
        return healed
    }

    @ViewBuilder
    private func blockView(_ block: MarkdownBlock) -> some View {
        switch block {
        case let .paragraph(text):
            prose(text)
        case let .heading(level, text):
            prose(text, headingLevel: level)
                .accessibilityAddTraits(.isHeader)
        case let .quote(text):
            prose(text, secondary: true)
                .padding(.leading, Spacing.m)
                .overlay(alignment: .leading) {
                    Capsule()
                        .fill(.quaternary)
                        .frame(width: 3)
                }
        case let .code(text):
            ScrollView(.horizontal) {
                Group {
                    if quotable && !partial {
                        QuotableText(text: AttributedString(text), style: .subheadline) { .monospacedSystemFont(ofSize: $0, weight: .regular) }
                    } else {
                        Text(text)
                            .font(.subheadline.monospaced())
                    }
                }
                .padding(Spacing.m)
            }
            .scrollBounceBehavior(.basedOnSize, axes: .horizontal)
            .background(Color.primary.opacity(0.05), in: .rect(cornerRadius: 12))
        case let .table(header, rows, trailing):
            ScrollView(.horizontal) {
                Grid(alignment: .leading, horizontalSpacing: Spacing.l, verticalSpacing: Spacing.s) {
                    GridRow {
                        ForEach(header.indices, id: \.self) { column in
                            cell(header[column], header: true)
                                .gridColumnAlignment(trailing[column] ? .trailing : .leading)
                        }
                    }
                    Divider()
                    ForEach(rows.indices, id: \.self) { index in
                        GridRow {
                            ForEach(rows[index].indices, id: \.self) { column in
                                cell(rows[index][column])
                            }
                        }
                    }
                }
                .font(.subheadline)
                .monospacedDigit()
            }
            .scrollBounceBehavior(.basedOnSize, axes: .horizontal)
        case let .list(rows):
            VStack(alignment: .leading, spacing: Spacing.xs) {
                ForEach(rows.indices, id: \.self) { index in
                    HStack(alignment: .firstTextBaseline, spacing: Spacing.s) {
                        Text(rows[index].marker)
                            .foregroundStyle(.secondary)
                            .frame(minWidth: 16, alignment: .trailing)
                        prose(rows[index].text)
                    }
                }
            }
        }
    }

    @ViewBuilder
    private func cell(_ text: AttributedString, header: Bool = false) -> some View {
        if quotable && !partial {
            QuotableText(text: text, style: .subheadline) { .monospacedDigitSystemFont(ofSize: $0, weight: header ? .medium : .regular) }
        } else {
            Text(text)
                .fontWeight(header ? .medium : nil)
        }
    }

    @ViewBuilder
    private func prose(_ text: AttributedString, headingLevel: Int? = nil, secondary: Bool = false) -> some View {
        let style: UIFont.TextStyle = switch headingLevel {
        case nil: .body
        case 1: .title3
        case 2: .headline
        default: .subheadline
        }
        if quotable && !partial {
            QuotableText(text: text, style: style, semibold: headingLevel != nil, secondary: secondary)
        } else {
            Text(text)
                .font(headingLevel == nil ? nil : Font.system(textStyle(style)).weight(.semibold))
                .foregroundStyle(secondary ? AnyShapeStyle(.secondary) : AnyShapeStyle(.foreground))
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func textStyle(_ style: UIFont.TextStyle) -> Font.TextStyle {
        switch style {
        case .title3: .title3
        case .headline: .headline
        default: .subheadline
        }
    }
}

enum MarkdownBlock {
    case paragraph(AttributedString)
    case heading(level: Int, AttributedString)
    case list(rows: [ListRow])
    case quote(AttributedString)
    case code(String)
    case table(header: [AttributedString], rows: [[AttributedString]], trailing: [Bool])

    struct ListRow {
        let marker: String
        let text: AttributedString
    }

    static func parse(_ content: String) -> [MarkdownBlock] {
        var blocks: [MarkdownBlock] = []
        var paragraphLines: [String] = []
        var listRows: [ListRow] = []
        var tableLines: [String] = []
        var quoteLines: [String] = []
        var codeLines: [String]?

        func flushParagraph() {
            guard !paragraphLines.isEmpty else { return }
            blocks.append(.paragraph(inline(paragraphLines.joined(separator: " "))))
            paragraphLines.removeAll(keepingCapacity: true)
        }
        func flushList() {
            guard !listRows.isEmpty else { return }
            blocks.append(.list(rows: listRows))
            listRows.removeAll(keepingCapacity: true)
        }
        func flushTable() {
            guard !tableLines.isEmpty else { return }
            blocks.append(table(tableLines) ?? .paragraph(inline(tableLines.joined(separator: " "))))
            tableLines.removeAll(keepingCapacity: true)
        }
        func flushQuote() {
            guard !quoteLines.isEmpty else { return }
            let paragraphs = quoteLines.split(separator: "").map { $0.joined(separator: " ") }
            blocks.append(.quote(inline(paragraphs.joined(separator: "\n\n"))))
            quoteLines.removeAll(keepingCapacity: true)
        }

        for rawLine in content.split(separator: "\n", omittingEmptySubsequences: false) {
            let line = withoutImages(String(rawLine)).trimmingCharacters(in: .whitespaces)

            if let code = codeLines {
                if line.count >= 3, line.allSatisfy({ $0 == "`" }) {
                    blocks.append(.code(code.joined(separator: "\n")))
                    codeLines = nil
                } else {
                    codeLines = code + [String(rawLine)]
                }
                continue
            }
            if !line.hasPrefix("|") {
                flushTable()
            }
            if !line.hasPrefix(">") {
                flushQuote()
            }

            if line.hasPrefix("```"), !line.drop(while: { $0 == "`" }).contains("`") {
                flushParagraph()
                flushList()
                codeLines = []
            } else if line.hasPrefix("|") {
                flushParagraph()
                flushList()
                tableLines.append(line)
            } else if line.hasPrefix(">") {
                flushParagraph()
                flushList()
                quoteLines.append(line.dropFirst().trimmingCharacters(in: .whitespaces))
            } else if line.isEmpty {
                flushParagraph()
                flushList()
            } else if let heading = parseHeading(line) {
                flushParagraph()
                flushList()
                blocks.append(heading)
            } else if let item = parseBullet(line) {
                flushParagraph()
                listRows.append(ListRow(marker: "•", text: inline(item)))
            } else if let (number, rest) = parseNumbered(line) {
                flushParagraph()
                listRows.append(ListRow(marker: "\(number).", text: inline(rest)))
            } else {
                flushList()
                paragraphLines.append(line)
            }
        }
        if let codeLines {
            blocks.append(.code(codeLines.joined(separator: "\n")))
        }
        flushParagraph()
        flushList()
        flushTable()
        flushQuote()
        return blocks
    }

    private static func withoutImages(_ line: String) -> String {
        guard line.contains("![") else { return line }
        return line.replacing(#/!\[[^\]]*\]\([^)]*\)/#, with: "")
    }

    static func plainText(_ content: String) -> String {
        parse(content).map { block in
            switch block {
            case let .paragraph(text), let .heading(_, text), let .quote(text):
                String(text.characters)
            case let .list(rows):
                rows.map { "\($0.marker) \(String($0.text.characters))" }.joined(separator: "\n")
            case let .code(text):
                text
            case let .table(header, rows, _):
                ([header] + rows).map { $0.map { String($0.characters) }.joined(separator: ", ") }.joined(separator: "\n")
            }
        }
        .joined(separator: "\n")
    }

    private static func table(_ lines: [String]) -> MarkdownBlock? {
        let rows = lines.map { line in
            var row = Substring(line.replacing("\\|", with: "\u{1}"))
            if row.hasPrefix("|") { row = row.dropFirst() }
            if row.hasSuffix("|") { row = row.dropLast() }
            return row.split(separator: "|", omittingEmptySubsequences: false).map {
                $0.replacing("\u{1}", with: "\\|").trimmingCharacters(in: .whitespaces)
            }
        }
        guard rows.count > 1, rows[1].allSatisfy({ $0.wholeMatch(of: #/:?-+:?/#) != nil }) else { return nil }
        let header = rows[0]
        let body = rows.dropFirst(2).map { row in
            header.indices.map { $0 < row.count ? row[$0] : "" }
        }
        let trailing = header.indices.map { column in
            let cells = body.map { $0[column] }.filter { !$0.isEmpty }
            return !cells.isEmpty && cells.allSatisfy { $0.wholeMatch(of: #/[-−+]?[€$]?\s?[\d•][\d•.,\s\x{00A0}\x{202F}]*\s?(?:€|\$|%|EUR)?/#) != nil }
        }
        return .table(header: header.map(inline), rows: body.map { $0.map(inline) }, trailing: trailing)
    }

    private static func parseHeading(_ line: String) -> MarkdownBlock? {
        guard line.first == "#" else { return nil }
        var level = 0
        var index = line.startIndex
        while index < line.endIndex, line[index] == "#", level < 6 {
            level += 1
            index = line.index(after: index)
        }
        guard index < line.endIndex, line[index] == " " else { return nil }
        return .heading(level: level, inline(String(line[line.index(after: index)...])))
    }

    private static func parseBullet(_ line: String) -> String? {
        for marker in ["- ", "* ", "+ "] where line.hasPrefix(marker) {
            return String(line.dropFirst(marker.count))
        }
        return nil
    }

    private static func parseNumbered(_ line: String) -> (Int, String)? {
        var digits = ""
        var index = line.startIndex
        while index < line.endIndex, line[index].isNumber {
            digits.append(line[index])
            index = line.index(after: index)
        }
        guard !digits.isEmpty, let number = Int(digits),
              index < line.endIndex, line[index] == "."
        else { return nil }
        let afterDot = line.index(after: index)
        guard afterDot < line.endIndex, line[afterDot] == " " else { return nil }
        return (number, String(line[line.index(after: afterDot)...]))
    }

    private static func inline(_ text: String) -> AttributedString {
        let options = AttributedString.MarkdownParsingOptions(
            allowsExtendedAttributes: false,
            interpretedSyntax: .inlineOnlyPreservingWhitespace,
            failurePolicy: .returnPartiallyParsedIfPossible
        )
        var attributed = (try? AttributedString(markdown: text, options: options)) ?? AttributedString(text)
        let links = attributed.runs.compactMap { run in run.link.map { (run.range, $0.scheme) } }
        for (range, scheme) in links {
            guard scheme == "page" || scheme == "transaction" else {
                attributed[range].link = nil
                continue
            }
            attributed[range].underlineStyle = Text.LineStyle(pattern: .solid, color: Color(uiColor: .tertiaryLabel))
        }
        return attributed
    }
}

#Preview {
    NavigationStack {
        AssistantView()
            .environment(AppModel())
    }
}
