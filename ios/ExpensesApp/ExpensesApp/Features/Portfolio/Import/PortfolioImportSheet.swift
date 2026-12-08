// Owner: D
import SwiftUI
import UniformTypeIdentifiers

/// Imports statements, holdings files and a bookings csv from Files.
///
/// Consorsbank or ING statements (PDF), ZIP archives of them, Consorsbank's holdings file, or
/// one CSV file of bookings: choose them, preview the bookings they hold and the depot they go
/// to, then import the new ones. The depot follows the depot number the files name; without
/// one, the request's depot while it is active, else the likely one. When the first preview
/// leaves nothing to decide, the files are imported at once; otherwise the preview's Depot
/// changes the depot, New Depot names one the import creates, and Import stores them. Either
/// way the sheet ends on what was imported, with Undo Import.
struct PortfolioImportSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    let request: ImportRequest

    /// The files and the depot they were previewed for, so the import goes where the preview
    /// showed.
    private struct Batch {
        let files: [PortfolioImportFile]
        let target: PortfolioImportTarget
    }

    /// The first preview left nothing to decide: the files are imported without a review, or
    /// nothing in them is new.
    private enum AtOnce {
        case importing
        case nothingNew
    }

    private enum Stage {
        case choose
        case reading
        case importing
        case review
        case done
        case nothingNew
    }

    private enum DepotChoice: Hashable {
        case depot(Int)
        case new
    }

    @State private var choosing = false
    @State private var batch: Batch?
    @State private var preview: PortfolioImportPreview?
    @State private var reading = false
    @State private var atOnce: AtOnce?
    @State private var result: PortfolioImportResult?
    @State private var committing = false
    @State private var undoing = false
    // A new depot's name as typed; the preview's proposal until then.
    @State private var newName: String?
    // ISINs typed for holdings the preview could not resolve, by WKN.
    @State private var typed: [String: String] = [:]
    @State private var readError: String?
    @State private var previewError: APIErrorInfo?
    @State private var commitError: APIErrorInfo?
    @State private var undoError: APIErrorInfo?
    @State private var bookings: [PortfolioTransaction] = []
    @State private var readTask: Task<Void, Never>?
    @State private var template: PortfolioCSVDocument?
    @State private var templateError: String?
    @State private var imported = 0

    private static let isinPattern = /^[A-Z]{2}[A-Z0-9]{9}\d$/
    private static let failureID = "failure"
    private static let depotID = "depot"
    // The server's cap on one upload (PORTFOLIO_UPLOAD_MAX_BYTES in core/body_limit.py).
    private nonisolated static let uploadLimit = 100 * 1024 * 1024
    private nonisolated static var tooLarge: String { AppLanguage.text("These files are too large to upload at once. Import fewer files.") }

    var body: some View {
        NavigationStack {
            ScrollViewReader { proxy in
                List {
                    content
                }
                // Errors from the bottom bar's button show at the top, so the list goes to them.
                .onChange(of: failure) {
                    if failure != nil, stage != .choose {
                        withAnimation(reduceMotion ? nil : .default) {
                            proxy.scrollTo(Self.failureID, anchor: .top)
                        }
                    }
                }
                .onChange(of: nameTaken) {
                    if nameTaken {
                        withAnimation(reduceMotion ? nil : .default) {
                            proxy.scrollTo(Self.depotID, anchor: .top)
                        }
                    }
                }
            }
            .navigationTitle("Import Bookings")
            .navigationBarTitleDisplayMode(.inline)
            .expensesScreenStyle()
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    if stage != .done && stage != .nothingNew {
                        Button("Cancel", role: .cancel) {
                            readTask?.cancel()
                            dismiss()
                        }
                        .disabled(storing)
                    }
                }
                if stage == .done || stage == .nothingNew {
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Done", role: .confirm) {
                            dismiss()
                        }
                        .disabled(undoing)
                    }
                }
            }
            .safeAreaBar(edge: .bottom) {
                if stage == .review, let preview {
                    primaryButton(preview)
                        .padding(.horizontal, Spacing.l)
                        .padding(.bottom, Spacing.s)
                }
            }
        }
        // Reading stores nothing, so it can be cancelled; storing can't.
        .interactiveDismissDisabled(storing)
        // A preview still running when the sheet goes must not import at once.
        .onDisappear {
            readTask?.cancel()
        }
        .fileImporter(isPresented: $choosing, allowedContentTypes: [.pdf, .zip, .commaSeparatedText], allowsMultipleSelection: true) { picked in
            switch picked {
            case .success(let urls) where !urls.isEmpty:
                choose(urls)
            case .success:
                break
            case .failure(let error):
                readError = error.localizedDescription
            }
        }
        .portfolioCSVExporter($template)
        .sensoryFeedback(.success, trigger: imported)
        .task {
            // The likely depot and the securities' names need the depots and bookings.
            async let depots: Void = model.loadDepots()
            async let bookings = model.chart { try await $0.portfolioTransactions(token: $1) }
            let (_, loaded) = await (depots, bookings)
            if case .success(let list) = loaded {
                self.bookings = list
            }
        }
    }

    // MARK: Content

    @ViewBuilder
    private var content: some View {
        // Before any files, the error shows under the actions, so they keep their place.
        if let failure, stage != .choose {
            Section {
                FieldError(failure)
            }
            .id(Self.failureID)
            .expensesRowBackground()
        }
        switch stage {
        case .choose:
            chooseSection
        case .reading, .importing:
            Section {
                if let batch {
                    LabeledContent("Files", value: importFilesLabel(batch.files))
                }
                HStack(spacing: Spacing.s) {
                    ProgressView()
                    Text(stage == .importing ? AppLanguage.text("Importing…") : AppLanguage.text("Reading the files and looking up their securities…"))
                        .foregroundStyle(.secondary)
                }
            }
            .expensesRowBackground()
        case .review:
            if let batch, let preview {
                depotSection(preview)
                ImportPreviewSections(
                    preview: preview,
                    files: batch.files,
                    names: names,
                    typed: $typed,
                    disabled: pending,
                    retry: previewAgain,
                    chooseOther: importable(preview) ? chooseOther : nil
                )
            }
        case .done:
            if let batch, let preview, let result {
                ImportDoneSections(preview: preview, files: batch.files, result: result, depotName: name(preview), undoing: undoing) {
                    Task { await undo(result) }
                }
            }
        case .nothingNew:
            if let batch, let preview {
                ImportNothingNewSections(preview: preview, files: batch.files)
            }
        }
    }

    private var chooseSection: some View {
        Section {
            VStack(spacing: Spacing.l) {
                Image(systemName: "doc.on.doc")
                    .font(.largeTitle)
                    .foregroundStyle(.secondary)
                    .accessibilityHidden(true)
                Text("Choose Consorsbank's holdings file, Consorsbank or ING statements (PDF or ZIP), or a CSV file of bookings on its own")
                    .multilineTextAlignment(.center)
                    .foregroundStyle(.secondary)
                AuthPrimaryButton(AppLanguage.text("Choose Files")) {
                    readError = nil
                    choosing = true
                }
                Button("CSV Template", systemImage: "tablecells") {
                    Task { await downloadTemplate() }
                }
                if let error = failure ?? templateError {
                    FieldError(error)
                }
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, Spacing.xxl)
        }
        .listRowBackground(Color.clear)
    }

    private func depotSection(_ preview: PortfolioImportPreview) -> some View {
        // Archived depots stay out, unless the files go to one.
        let shown = model.depotList.filter { !$0.isArchived || $0.id == preview.depot.accountID }
        return Section {
            Picker(selection: Binding(
                get: { preview.depot.accountID.map(DepotChoice.depot) ?? .new },
                set: changeDepot
            )) {
                ForEach(shown) { depot in
                    Text(model.depotList.depotName(depot.id)).tag(DepotChoice.depot(depot.id))
                }
                Text("New Depot").tag(DepotChoice.new)
            } label: {
                HStack(spacing: Spacing.s) {
                    Text("Depot")
                    if reading {
                        ProgressView()
                    }
                }
            }
            // In ink, as the booking and filter sheets show their menus' values.
            .tint(.primary)
            .disabled(pending)
            if preview.depot.accountID == nil {
                LabeledContent {
                    TextField("Name", text: Binding(
                        get: { name(preview) },
                        set: { value in
                            newName = value
                            commitError = nil
                        }
                    ))
                    .multilineTextAlignment(.trailing)
                } label: {
                    Text("Name")
                }
                .disabled(pending)
                .fieldError(nameTaken ? commitError?.message : nil)
            }
        }
        .id(Self.depotID)
        .expensesRowBackground()
    }

    @ViewBuilder
    private func primaryButton(_ preview: PortfolioImportPreview) -> some View {
        if !importable(preview) {
            ImportBarButton(title: AppLanguage.text("Choose Other Files"), action: chooseOther)
        } else if stale || previewError != nil {
            // A failed preview of another depot leaves the one shown stale.
            ImportBarButton(title: AppLanguage.text("Preview Again"), action: previewAgain)
                .disabled(pending)
        } else {
            ImportBarButton(title: committing ? AppLanguage.text("Importing…") : importLabel(preview)) {
                guard let batch else {
                    return
                }
                Task { await store(batch, preview, typed: typed, name: name(preview).trimmingCharacters(in: .whitespaces)) }
            }
            .disabled(!canImport(preview) || pending)
        }
    }

    // MARK: State

    private var stage: Stage {
        guard batch != nil else {
            return reading ? .reading : .choose
        }
        if preview != nil && result != nil {
            return .done
        }
        if atOnce == .importing && committing {
            return .importing
        }
        if preview != nil {
            return atOnce == .nothingNew ? .nothingNew : .review
        }
        return reading ? .reading : .choose
    }

    private var pending: Bool {
        reading || committing || undoing
    }

    private var storing: Bool {
        committing || undoing
    }

    /// A new depot's name is taken; the error shows at the name field.
    private var nameTaken: Bool {
        commitError?.statusCode == 409 && preview?.depot.accountID == nil
    }

    /// The same upload was imported meanwhile: its counts are stale, so it is previewed again.
    private var stale: Bool {
        commitError?.statusCode == 409 && preview?.depot.accountID != nil
    }

    private var failure: String? {
        if let readError {
            return readError
        }
        if let undoError {
            return undoError.message
        }
        // A taken name shows at the name field.
        if nameTaken {
            return nil
        }
        guard let failed = previewError ?? commitError else {
            return nil
        }
        // A proxy may answer 413 with a page of its own, so the message names the cause.
        if failed.statusCode == 413 {
            return Self.tooLarge
        }
        return failed.message
    }

    /// Booked securities' names by ISIN.
    private var names: [String: String] {
        Dictionary(bookedInstruments(bookings).map { ($0.isin, $0.displayName) }) { first, _ in first }
    }

    private func name(_ preview: PortfolioImportPreview) -> String {
        preview.depot.accountID == nil ? newName ?? preview.depot.name : preview.depot.name
    }

    private func newHoldings(_ preview: PortfolioImportPreview) -> Bool {
        preview.holdings.map { !$0.alreadyImported } ?? false
    }

    /// No errors, and new bookings or new holdings to store.
    private func importable(_ preview: PortfolioImportPreview) -> Bool {
        preview.errors.isEmpty && (preview.newCount > 0 || newHoldings(preview))
    }

    /// Every holding's ISIN: found by the preview, else typed.
    private func holdingISINs(_ preview: PortfolioImportPreview, typed: [String: String]) -> [String: String] {
        Dictionary((preview.holdings?.positions ?? []).map { ($0.wkn, $0.isin ?? typed[$0.wkn] ?? "") }) { first, _ in first }
    }

    private func canImport(_ preview: PortfolioImportPreview) -> Bool {
        if preview.depot.accountID == nil && name(preview).trimmingCharacters(in: .whitespaces).isEmpty {
            return false
        }
        guard newHoldings(preview) else {
            return preview.newCount > 0
        }
        return holdingISINs(preview, typed: typed).values.allSatisfy { $0.wholeMatch(of: Self.isinPattern) != nil }
    }

    /// "Import Holdings and 3 Bookings", "Import Holdings", or "Import 3 Bookings".
    private func importLabel(_ preview: PortfolioImportPreview) -> String {
        let bookings = importedBookingCount(preview.newCount)
        guard newHoldings(preview) else {
            return AppLanguage.text("Import \(bookings)")
        }
        return preview.newCount > 0 ? AppLanguage.text("Import Holdings and \(bookings)") : AppLanguage.text("Import Holdings")
    }

    /// Nothing to decide (no errors, the depot certain, no other depot's documents, every
    /// holding's ISIN found): the files are imported at once, or said to be imported before
    /// when nothing is new.
    private func atOnce(for preview: PortfolioImportPreview) -> AtOnce? {
        guard preview.errors.isEmpty, preview.otherDepots.isEmpty, preview.depot.certain,
              (preview.holdings?.positions ?? []).allSatisfy({ $0.isin != nil }) else {
            return nil
        }
        return preview.newCount > 0 || newHoldings(preview) ? .importing : .nothingNew
    }

    // MARK: Actions

    /// Reads the chosen files and previews them; the first preview imports them at once when
    /// it leaves nothing to decide.
    private func choose(_ urls: [URL]) {
        readTask?.cancel()
        readError = nil
        reading = true
        readTask = Task {
            let read = await Task.detached { Self.readFiles(urls) }.value
            guard !Task.isCancelled else {
                return
            }
            switch read {
            case .failure(let error):
                reading = false
                readError = error.message
            case .success(let files):
                newName = nil
                typed = [:]
                let suggested = model.depotList.likelyDepot(bookings: bookings, preferred: request.depotID)
                let next = Batch(files: files, target: .automatic(suggested: suggested))
                run(next) { previewed in
                    let decided = atOnce(for: previewed)
                    atOnce = decided
                    if decided == .importing {
                        await store(next, previewed, typed: [:], name: previewed.depot.name)
                    }
                }
            }
        }
    }

    // Off the main actor, so a large selection doesn't hold up the sheet. A selection the
    // server would refuse stops before it is read, so it can't fill the memory.
    private nonisolated static func readFiles(_ urls: [URL]) -> Result<[PortfolioImportFile], APIErrorInfo> {
        var files: [PortfolioImportFile] = []
        var total = 0
        for url in urls {
            let access = url.startAccessingSecurityScopedResource()
            defer {
                if access {
                    url.stopAccessingSecurityScopedResource()
                }
            }
            total += (try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
            guard total <= uploadLimit else {
                return .failure(APIErrorInfo(message: tooLarge))
            }
            guard let data = try? Data(contentsOf: url) else {
                return .failure(APIErrorInfo(message: AppLanguage.text("Couldn't read \(url.lastPathComponent).")))
            }
            files.append(PortfolioImportFile(name: url.lastPathComponent, data: data))
        }
        return .success(files)
    }

    private func run(_ next: Batch, onPreviewed: ((PortfolioImportPreview) async -> Void)? = nil) {
        readTask?.cancel()
        batch = next
        atOnce = nil
        result = nil
        commitError = nil
        previewError = nil
        undoError = nil
        reading = true
        readTask = Task {
            let previewed = await model.chart { try await $0.previewPortfolioImport(files: next.files, target: next.target, token: $1) }
            guard !Task.isCancelled else {
                return
            }
            reading = false
            switch previewed {
            case .success(let data):
                preview = data
                await onPreviewed?(data)
            case .failure(let error):
                previewError = error
            }
        }
    }

    private func previewAgain() {
        guard let batch else {
            return
        }
        run(batch)
    }

    private func chooseOther() {
        readTask?.cancel()
        batch = nil
        preview = nil
        reading = false
        atOnce = nil
        result = nil
        newName = nil
        typed = [:]
        readError = nil
        previewError = nil
        commitError = nil
        undoError = nil
        choosing = true
    }

    private func changeDepot(_ choice: DepotChoice) {
        guard let batch, let preview else {
            return
        }
        newName = nil
        switch choice {
        case .depot(let id):
            run(Batch(files: batch.files, target: .depot(id)))
        case .new:
            run(Batch(files: batch.files, target: .newDepot(name: preview.depot.newName)))
        }
    }

    private func store(_ batch: Batch, _ preview: PortfolioImportPreview, typed: [String: String], name: String) async {
        let target: PortfolioImportTarget = preview.depot.accountID.map { .depot($0) } ?? .newDepot(name: name)
        let isins = preview.holdings == nil ? [:] : holdingISINs(preview, typed: typed)
        committing = true
        commitError = nil
        let stored = await model.perform { try await $0.commitPortfolioImport(files: batch.files, target: target, isins: isins, token: $1) }
        committing = false
        switch stored {
        case .success(let done):
            result = done
            imported += 1
            // The server looks up new securities and fetches their prices after it answers.
            model.portfolio.changed(lookingUp: done.importedCount > 0 || done.holdingsImported)
            if done.depotCreated || done.depotNumberSet {
                await model.loadDepots()
            }
        case .failure(let error):
            commitError = error
        }
    }

    private func undo(_ result: PortfolioImportResult) async {
        undoing = true
        undoError = nil
        let undone = await model.perform { try await $0.undoPortfolioImport(result.undo, token: $1) }
        switch undone {
        case .success:
            model.portfolio.changed()
            if result.depotCreated || result.depotNumberSet {
                await model.loadDepots()
            }
            imported += 1
            dismiss()
        case .failure(let error):
            undoing = false
            undoError = error
        }
    }

    private func downloadTemplate() async {
        templateError = nil
        switch await model.chart({ try await $0.portfolioImportTemplate(token: $1) }) {
        case .success(let download):
            template = PortfolioCSVDocument(download)
        case .failure(let error):
            templateError = error.message
        }
    }
}

/// The sheet's bar button: the main button's look on an opaque backing, so the list never
/// shows through it, and the system's disabled colors while it waits for input.
private struct ImportBarButton: View {
    @Environment(\.colorScheme) private var scheme
    @Environment(\.isEnabled) private var isEnabled

    let title: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(title)
                .fontWeight(.semibold)
                .foregroundStyle(isEnabled ? AnyShapeStyle(ExpensesTheme.background(for: scheme)) : AnyShapeStyle(.secondary))
                .frame(maxWidth: .infinity)
        }
        .buttonStyle(.borderedProminent)
        .controlSize(.large)
        .background(ExpensesTheme.background(for: scheme), in: .capsule)
    }
}
