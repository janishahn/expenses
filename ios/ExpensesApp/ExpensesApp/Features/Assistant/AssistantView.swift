import ImageIO
import SwiftUI

/// Opens the app page an answer links as [Budgets](page:budgets), and says whether
/// the name was one it knows.
struct OpenAppPage {
    let open: (String) -> Bool

    func callAsFunction(_ name: String) -> Bool {
        open(name)
    }
}

extension EnvironmentValues {
    @Entry var openAppPage = OpenAppPage { _ in false }
}

/// The Assistant: one chat at a time, kept on the server, as on the web.
struct AssistantView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.openAppPage) private var openAppPage
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var input = ""
    @State private var attachments: [AssistantAttachment] = []
    @State private var sendTick = 0
    // Bumped to bring the newest question to the top of the screen.
    @State private var scrollRequest = 0
    // A decided card's answer continues below it, so the chat follows its end while it streams.
    @State private var followsDecision = false
    // Coming back to the screen shows the open chat at its latest answer.
    @State private var scrollPosition = ScrollPosition(edge: .bottom)
    @State private var viewportHeight: CGFloat = 0
    @State private var keyboardShown = false
    // Whether the end of the chat is in view.
    @State private var showsEnd = true
    // Where the newest answer ends in the transcript; a live turn's frame reaches further.
    @State private var latestEnd: CGFloat = 0
    // The newest answer ends more than a line below the screen.
    @State private var latestBelow = false
    // The open turn's items when its stream started, so the end announces only what it added.
    @State private var itemsBeforeStream: Set<String> = []
    // A transaction the answer linked as [title](transaction:<id>).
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

    // VoiceOver hears that the Assistant started, then the answer or how it ended, as on the web.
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
                AssistantComposer(input: $input, attachments: $attachments, send: send)
                    .sensoryFeedback(.impact(flexibility: .soft), trigger: sendTick)
            }
            .background(ExpensesBackground())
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
                            // Not lazy: scrolling to a turn must work before it has been laid out.
                            VStack(alignment: .leading, spacing: Spacing.xxl) {
                                turns
                            }
                            .padding(.horizontal, Spacing.xl)
                            .padding(.bottom, Spacing.l)
                        }
                    }
                }
                .coordinateSpace(.named("transcript"))
            }
            .scrollPosition($scrollPosition)
            // Scrolled to its top, a question rests a gap below the header.
            .contentMargins(.top, model.assistantTurns.isEmpty ? 0 : questionGap, for: .scrollContent)
            // The keyboard or a taller message field takes room from the bottom. A chat read at its
            // end keeps the end in view; one scrolled back keeps its place. A streaming answer fills
            // in below its question instead of pulling the chat along.
            .defaultScrollAnchor(showsEnd && (!model.isAssistantStreaming || followsDecision) ? .bottom : nil, for: .sizeChanges)
            // The end counts as in view within the bottom padding, since a sent question can come to
            // rest a few points short of it.
            .onScrollGeometryChange(for: Bool.self) { geometry in
                geometry.contentOffset.y + geometry.contentInsets.top + geometry.containerSize.height
                    >= geometry.contentSize.height - 18
            } action: { _, atEnd in
                showsEnd = atEnd
            }
            .scrollDismissesKeyboard(.interactively)
            // Measured with the keyboard down: a keyboard raised while an answer streams, or still
            // up as a question is sent, would otherwise shrink the live turn and move its question
            // off the top. The keyboard reports itself after the layout, so the height waits a turn.
            .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { height in
                DispatchQueue.main.async {
                    if !keyboardShown {
                        viewportHeight = height
                    }
                }
            }
            .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillShowNotification)) { _ in
                keyboardShown = true
            }
            .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillHideNotification)) { _ in
                keyboardShown = false
            }
            .onScrollGeometryChange(for: Bool.self) { geometry in
                // The visible rect reaches under the composer.
                latestEnd - (geometry.visibleRect.maxY - geometry.contentInsets.bottom) > 48
            } action: { _, below in
                latestBelow = below
            }
            // The header and composer insets settle during the push, after the first position, and
            // would leave the end of the chat under the composer. It stays at its end until the
            // person scrolls or sends.
            .onScrollGeometryChange(for: EdgeInsets.self) { $0.contentInsets } action: { _, _ in
                if scrollRequest == 0, !scrollPosition.isPositionedByUser {
                    scrollPosition.scrollTo(edge: .bottom)
                }
            }
            .onChange(of: scrollRequest) {
                guard let last = model.assistantTurns.last else { return }
                Task {
                    // The keyboard goes down as the question is sent. A scroll started before its
                    // insets change is dropped, which left a question sent from an opened chat in
                    // place.
                    try? await Task.sleep(for: .milliseconds(100))
                    withAnimation(reduceMotion ? nil : .easeOut(duration: 0.25)) {
                        proxy.scrollTo("\(last.id)-q", anchor: .top)
                    }
                }
            }
            // A cleared thread would otherwise keep the old offset and show blank space.
            .onChange(of: model.assistantTurns.isEmpty) { _, empty in
                if empty {
                    scrollPosition.scrollTo(edge: .top)
                }
            }
            // An opened chat starts at its latest answer.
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
                    model.retryLastAssistantTurn()
                    followsDecision = false
                    scrollRequest += 1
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
            // An answer streamed on this screen gets a screen's height, less the bottom padding, so
            // its question can rest at the top while the answer fills in below. The gap above the
            // question is left in: a transcript that exactly fills the screen doesn't scroll to the
            // next question. An opened chat ends at its last answer.
            .frame(minHeight: isLast && turn.live ? max(0, viewportHeight - 18) : nil, alignment: .top)
            .transition(reduceMotion ? .opacity : .opacity.combined(with: .offset(y: 6)))
        }
    }

    // A new chat lists recent chats instead of suggested questions. They take the composer's
    // width and insets, so titles line up with its text and dates with the send button.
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
        // Gone at once when the first question goes in, instead of fading out beneath it.
        .transition(.identity)
    }

    // The newest answer that failed while the screen was open.
    private var liveFailureID: String? {
        guard let last = model.assistantTurns.last, last.live, case .failed = last.status else { return nil }
        return last.id
    }

    private func send() {
        guard !input.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, !model.isAssistantStreaming else { return }
        sendTick += 1
        withAnimation(.easeOut(duration: 0.2)) {
            model.sendAssistantMessage(input, images: attachments.map(\.data))
        }
        input = ""
        attachments = []
        followsDecision = false
        scrollRequest += 1
    }

    private func open(_ id: String) {
        Task { await model.openAssistantChat(id) }
    }
}

/// A photo attached to the next question, with a preview made once rather than on every keystroke.
private struct AssistantAttachment: Identifiable {
    let id = UUID()
    let data: Data
    let preview: UIImage
}

/// The most images one question carries, as the server allows.
private let maxAttachments = 4

/// The message field, in its own view so typing does not re-render the transcript.
private struct AssistantComposer: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    @ScaledMetric(relativeTo: .body) private var sendSize = 34.0
    // Not a Spacing step: one line and this inset stay within the button's height at every
    // text size, so the field is the button's height and the button centers on the line.
    // A fixed inset makes the field taller at default and smaller sizes, and the buttons sink.
    @ScaledMetric(relativeTo: .body) private var fieldInset = 5.5
    @Binding var input: String
    @Binding var attachments: [AssistantAttachment]
    let send: () -> Void
    @State private var stopTick = 0
    @State private var source: ReceiptSource?
    @State private var pickError: String?
    // Photos picked but still being prepared; the question waits for them.
    @State private var preparing = 0

    var body: some View {
        VStack(alignment: .leading, spacing: Spacing.s) {
            if !attachments.isEmpty || preparing > 0 {
                attachedImages
            }
            if let pickError {
                FieldError(pickError)
                    .padding(.horizontal, Spacing.s)
            }
            field
        }
        .sensoryFeedback(.impact(weight: .light), trigger: stopTick)
        .padding(.leading, model.assistantAcceptsImages == true ? Spacing.s : Spacing.l)
        // The same inset around the button keeps it concentric with the bar's rounded end,
        // at every text size the button grows with.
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
            // Room for the remove buttons, which reach past the previews.
            .padding(.top, Spacing.s)
            .padding(.horizontal, Spacing.s)
        }
        .scrollIndicators(.hidden)
    }

    private var field: some View {
        HStack(alignment: .bottom, spacing: Spacing.s) {
            if model.assistantAcceptsImages == true {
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
                .disabled(attachments.count + preparing >= maxAttachments || model.assistantChatState != .ready)
                .accessibilityLabel("Attach Photo")
                .accessibilityIdentifier("assistant.attach")
            }
            TextField("Ask anything", text: $input, axis: .vertical)
                .lineLimit(1...6)
                // The button stays beside the last line as the text grows.
                .padding(.vertical, fieldInset)
                .frame(minHeight: sendSize)
                .accessibilityLabel("Message the Assistant")
                .accessibilityIdentifier("assistant.input")

            Button {
                if model.isAssistantStreaming {
                    stopTick += 1
                    model.cancelAssistantMessage()
                } else {
                    // The answer gets the room the keyboard took. FocusState does not reach a field
                    // in a safe area bar, so the keyboard is dismissed directly. It goes first: a
                    // field cleared while it still has focus keeps the height of the sent text.
                    UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
                    pickError = nil
                    send()
                }
            } label: {
                Image(systemName: model.isAssistantStreaming ? "stop.fill" : "arrow.up")
                    .font(.body.weight(.semibold))
                    // Send and Stop swap in place; a symbol replace drops one out and grows the other.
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

    // A chat that is loading or failed to load has no transcript to answer into.
    private var canSend: Bool {
        !input.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && !model.isAssistantStreaming
            && model.assistantChatState == .ready && preparing == 0
    }
}

private let questionGap: CGFloat = 18

// "Today", "Yesterday", a weekday within the week, then the date.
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

// Amounts in free text, masked like the web's: "€1,234.56", "1 234,56 €", "-12 EUR".
private let textAmount = #/(?:€|\$|\bEUR|\bUSD)\s?[-−]?\d(?:[\d.,\x{00A0}\x{202F} ]*\d)?|[-−]?\d(?:[\d.,\x{00A0}\x{202F} ]*\d)?\s?(?:€|\$|EUR\b|USD\b)/#

private func shown(_ text: String, amountsHidden: Bool) -> String {
    amountsHidden ? text.replacing(textAmount, with: "••••") : text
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
                        // Four full-size previews would be wider than a phone.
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
            Text(shown(text, amountsHidden: model.amountsHidden))
                .fixedSize(horizontal: false, vertical: true)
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
}

/// An image sent with a question. Tapping opens it like a photo.
private struct AssistantQuestionImage: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme
    @Namespace private var zoom
    let image: AssistantImage
    let size: CGFloat
    // The JPEG for the viewer, and a small decode for the preview, so a chat full of
    // photos doesn't hold each one decoded at full size.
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

/// An image sent with a question, on its own; pinch or double-tap to zoom, swipe down to close.
/// It opens on the preview and sharpens once the full image is decoded.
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

/// Reasoning, notes, and ledger reads between answer text and approval cards fold into one
/// activity line each.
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
    // The first icon-only button's glyph, which the row pulls left to line up with the text.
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

    // An answer that changed data can't run again; undoing goes through the Assistant.
    // A question with images can't run on a model that takes none.
    private var canRetry: Bool {
        isLast && !turn.changedData && (turn.images.isEmpty || model.assistantAcceptsImages != false)
    }

    // A failed turn without answer text leads with the labeled Retry, which already lines up.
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
                // The copy glyph's width, so the row stays put while Copied shows its checkmark.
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
        // An icon-only first button pulls left by its glyph's inset in the 44-point target,
        // so the glyph lines up with the text above at every text size.
        .padding(.leading, leadsWithLabeledRetry ? 0 : -max(0, 44 - leadGlyphWidth) / 2)
        .sensoryFeedback(.success, trigger: copied) { _, copied in copied }
        .task(id: copied) {
            guard copied else { return }
            try? await Task.sleep(for: .seconds(2))
            copied = false
        }
    }
}

/// A change the Assistant proposed. Nothing changes until the user approves it; the card then
/// keeps the outcome in place of its buttons.
/// A tag on an approval card row, read-only, like the web tag chip.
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
    // The narrowest a row title gets beside its amounts before they move under it.
    @ScaledMetric(relativeTo: .body) private var titleMinWidth = 120.0
    let item: AssistantItem
    let card: AssistantApprovalCard
    /// Cards streamed while the screen is open rise in; opened chats show them as they are.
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
                // Long cards list eight rows; the rest open on request, before approving.
                let rows = showsAllRows ? card.rows : Array(card.rows.prefix(8))
                if typeSize.isAccessibilitySize {
                    rowList(rows, stacked: true)
                } else {
                    // Every row keeps its amounts beside its title, or every row puts them under it.
                    ViewThatFits(in: .horizontal) {
                        rowList(rows, stacked: false)
                        rowList(rows, stacked: true)
                    }
                }
                if rows.count < card.rows.count {
                    HStack(spacing: Spacing.m) {
                        // Lines up with the row titles at every text size.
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
            .opacity(item.state == .dismissed || item.state == .failed ? 0.55 : 1)

            // The total and the buttons share a line, or the total goes above them; neither wraps.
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
        .animation(reduceMotion ? nil : .easeOut(duration: 0.2), value: item.state)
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

    /// `stacked` puts the amounts under the title. At accessibility sizes the text wraps too, as in
    /// `LedgerRow`.
    private func rowView(_ row: AssistantApprovalCard.Row, stacked: Bool) -> some View {
        let wraps = typeSize.isAccessibilitySize
        // A date never breaks across lines.
        let day = row.date.map { AppFormatters.bookingDay($0).replacing(" ", with: "\u{00A0}") }
        // One fact per line: the detail, the tags, each note or change, then the date. The user
        // reads all of it before approving, so nothing truncates.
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
                    // "Restaurants → Shopping" stays together when "Category:" wraps.
                    Text(shown(line.replacing(" → ", with: "\u{00A0}→\u{00A0}"), amountsHidden: model.amountsHidden))
                }
                if let day {
                    Text(day)
                }
            }
            .font(.subheadline)
            .foregroundStyle(.secondary)
        }
        // The glyph and the amount sit on the title's first line, as in `TrailingRow`.
        return HStack(alignment: .firstTextBaseline, spacing: Spacing.m) {
            if row.category != nil || row.date != nil {
                // A transaction without a category shows the Uncategorized glyph.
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

    /// An amount, or "925,00 € of 1 850,00 €" on one line. When that line can't fit, "of …" goes
    /// under the amount.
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

    @ViewBuilder
    private var decision: some View {
        if item.state == .pending {
            choices
                .transition(.opacity)
        } else {
            outcome
                .transition(.opacity)
        }
    }

    // At the largest text sizes the buttons stack.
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
                // The capsule takes a 44-point target without reaching Dismiss.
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

/// One line for reasoning, notes, and ledger reads. While the Assistant works it names the
/// current step; once the answer starts it folds into a summary that opens to list the steps.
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
            // Only reads that finished count; a stopped turn's reasoning reads "Thought".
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
                    }
                }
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
                    .transition(
                        reduceMotion
                            ? .opacity
                            : .asymmetric(
                                insertion: .opacity.combined(with: .offset(y: 5)),
                                removal: .opacity.combined(with: .offset(y: -5))
                            )
                    )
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
}

/// The current step's name. While the Assistant works a highlight sweeps across it; with
/// Reduce Motion it stays still, and the words alone say what is happening.
private struct WorkingLabel: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let text: String
    let working: Bool

    var body: some View {
        if working && !reduceMotion {
            TimelineView(.animation) { context in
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
                            // Within the gap to the steps around it.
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
                    AssistantMarkdownText(content: shown(item.text, amountsHidden: model.amountsHidden), partial: false, fadesIn: false)
                        .equatable()
                        .font(.footnote)
                        .foregroundStyle(.tertiary)
                        .transition(.opacity)
                }
            }
        }
        .accessibilityElement(children: .combine)
    }

    // A note reads still, as on the web.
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

/// Renders assistant Markdown with real block structure. `AttributedString(markdown:)`
/// folds paragraphs and lists into presentation-intent attributes that `Text` does not
/// turn into line breaks, which flattens multi-paragraph answers into one run and jams
/// sentences together. Splitting into blocks first and parsing only inline syntax per
/// block restores paragraph/list spacing while keeping bold, emphasis, code, and links.
/// Equatable, so a turn whose text has not changed is not parsed again.
private struct AssistantMarkdownText: View, Equatable {
    let content: String
    /// Still streaming: markup opened but not yet closed is closed for display.
    let partial: Bool
    /// New blocks fade in as they stream.
    let fadesIn: Bool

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

    // Half-written bold or code would show its markers until the stream closes them. An open code
    // block shows its text as written.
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
            Text(text)
                .fixedSize(horizontal: false, vertical: true)
        case let .heading(level, text):
            Text(text)
                .font(headingFont(for: level))
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
        case let .quote(text):
            Text(text)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.leading, Spacing.m)
                .overlay(alignment: .leading) {
                    Capsule()
                        .fill(.quaternary)
                        .frame(width: 3)
                }
        case let .code(text):
            ScrollView(.horizontal) {
                Text(text)
                    .font(.subheadline.monospaced())
                    .padding(Spacing.m)
            }
            .scrollBounceBehavior(.basedOnSize, axes: .horizontal)
            .background(Color.primary.opacity(0.05), in: .rect(cornerRadius: 12))
        case let .table(header, rows, trailing):
            ScrollView(.horizontal) {
                Grid(alignment: .leading, horizontalSpacing: Spacing.l, verticalSpacing: Spacing.s) {
                    GridRow {
                        ForEach(header.indices, id: \.self) { column in
                            Text(header[column])
                                .fontWeight(.medium)
                                .gridColumnAlignment(trailing[column] ? .trailing : .leading)
                        }
                    }
                    Divider()
                    ForEach(rows.indices, id: \.self) { index in
                        GridRow {
                            ForEach(rows[index].indices, id: \.self) { column in
                                Text(rows[index][column])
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
                        Text(rows[index].text)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
    }

    private func headingFont(for level: Int) -> Font {
        switch level {
        case 1:
            .title3.weight(.semibold)
        case 2:
            .headline
        default:
            .subheadline.weight(.semibold)
        }
    }
}

private enum MarkdownBlock {
    case paragraph(AttributedString)
    case heading(level: Int, AttributedString)
    case list(rows: [ListRow])
    case quote(AttributedString)
    /// A fenced block, with its line breaks.
    case code(String)
    /// `trailing` marks the columns of figures.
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
        // Inside a fenced code block.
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
            // An empty ">" line starts a new paragraph in the quote.
            let paragraphs = quoteLines.split(separator: "").map { $0.joined(separator: " ") }
            blocks.append(.quote(inline(paragraphs.joined(separator: "\n\n"))))
            quoteLines.removeAll(keepingCapacity: true)
        }

        for rawLine in content.split(separator: "\n", omittingEmptySubsequences: false) {
            // Images never load, as on the web: an image URL could carry quoted text to another
            // server. Their alt text goes too.
            let line = String(rawLine).replacing(#/!\[[^\]]*\]\([^)]*\)/#, with: "").trimmingCharacters(in: .whitespaces)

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

            // A fence's info string has no backticks; "```code```" is inline code.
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
        // A code block still streaming shows what has arrived.
        if let codeLines {
            blocks.append(.code(codeLines.joined(separator: "\n")))
        }
        flushParagraph()
        flushList()
        flushTable()
        flushQuote()
        return blocks
    }

    /// The text without Markdown markers, as VoiceOver reads an answer.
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

    /// A GitHub table: a header row, its "---" separator row, then the body. Nil until the
    /// separator arrives.
    private static func table(_ lines: [String]) -> MarkdownBlock? {
        let rows = lines.map { line in
            // An escaped pipe stays in its cell, where the inline parser unescapes it.
            var row = Substring(line.replacing("\\|", with: "\u{1}"))
            if row.hasPrefix("|") { row = row.dropFirst() }
            if row.hasSuffix("|") { row = row.dropLast() }
            return row.split(separator: "|", omittingEmptySubsequences: false).map {
                $0.replacing("\u{1}", with: "\\|").trimmingCharacters(in: .whitespaces)
            }
        }
        guard rows.count > 1, rows[1].allSatisfy({ $0.wholeMatch(of: #/:?-+:?/#) != nil }) else { return nil }
        let header = rows[0]
        // Rows take the header's columns.
        let body = rows.dropFirst(2).map { row in
            header.indices.map { $0 < row.count ? row[$0] : "" }
        }
        // A column of amounts, counts, or shares, possibly hidden as "••••".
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

    /// Parses only inline syntax (bold/emphasis/code/links) and preserves whitespace so a
    /// partially streamed block degrades to literal text instead of collapsing.
    private static func inline(_ text: String) -> AttributedString {
        let options = AttributedString.MarkdownParsingOptions(
            allowsExtendedAttributes: false,
            interpretedSyntax: .inlineOnlyPreservingWhitespace,
            failurePolicy: .returnPartiallyParsedIfPossible
        )
        var attributed = (try? AttributedString(markdown: text, options: options)) ?? AttributedString(text)
        let links = attributed.runs.compactMap { run in run.link.map { (run.range, $0.scheme) } }
        for (range, scheme) in links {
            // Answers can quote imported transaction text, so links to other sites stay plain text.
            guard scheme == "page" || scheme == "transaction" else {
                attributed[range].link = nil
                continue
            }
            // Links take the app's tint, which matches the text, so they carry an underline as on the web.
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
