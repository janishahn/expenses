import SwiftUI

/// Settings › Depots: every depot with its institution, real ones first, archived ones last.
/// A row opens its edit sheet.
struct DepotsView: View {
    @Environment(AppModel.self) private var model
    @State private var editing: Editing?

    private enum Editing: Identifiable {
        case new
        case depot(PortfolioAccount)

        var id: String {
            switch self {
            case .new: "new"
            case let .depot(depot): "depot-\(depot.id)"
            }
        }
    }

    var body: some View {
        List {
            switch model.portfolio.depots {
            case nil:
                LoadingStateSection(title: AppLanguage.text("Loading depots"))
            case .failure(let error):
                UnavailableStateSection(title: AppLanguage.text("Couldn't load depots"), systemImage: "exclamationmark.triangle", message: error.message) {
                    await model.loadDepots()
                }
            case .success(let depots) where depots.isEmpty:
                UnavailableStateSection(title: AppLanguage.text("No depots yet"), systemImage: "building.columns")
            case .success(let depots):
                Section {
                    // As the scope menu lists them: real depots, then paper ones, archived last.
                    ForEach((depots.filter { !$0.isPaper } + depots.filter(\.isPaper)).archivedLast) { depot in
                        Button {
                            editing = .depot(depot)
                        } label: {
                            row(depot)
                        }
                        .tint(.primary)
                    }
                }
                .expensesRowBackground()
            }
        }
        .refreshable {
            await model.loadDepots()
        }
        .navigationTitle("Depots")
        .expensesScreenStyle()
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button("Add Depot", systemImage: "plus") {
                    editing = .new
                }
            }
        }
        .sheet(item: $editing) { editing in
            switch editing {
            case .new:
                DepotEditSheet(depot: nil)
            case let .depot(depot):
                DepotEditSheet(depot: depot)
            }
        }
        .task {
            await model.loadDepots()
        }
    }

    private func row(_ depot: PortfolioAccount) -> some View {
        TrailingRow {
            VStack(alignment: .leading, spacing: Spacing.xxs) {
                Text(depot.name)
                if let institution = depot.institution {
                    Text(institution)
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                }
            }
        } trailing: {
            if let archivedAt = depot.archivedAt {
                // The server's wall-clock time decodes as UTC, so its day reads in UTC.
                Text("Archived \(AppFormatters.portfolioDate(archivedAt))")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            } else if depot.isPaper {
                Text("Paper")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            }
        }
        .foregroundStyle(depot.isArchived ? .secondary : .primary)
        .contentShape(Rectangle())
    }
}

/// Adds a depot, or edits one with Archive or Restore and Delete. Also opened where a depot is
/// chosen, such as the booking sheet's New Depot…; `onSaved` gets the saved depot.
struct DepotEditSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss

    let depot: PortfolioAccount?
    var onSaved: ((PortfolioAccount) -> Void)?

    @State private var name: String
    @State private var institution: String
    @State private var paper: Bool
    @State private var nameError: String?
    @State private var formError: String?
    @State private var working = false
    @State private var confirmingDelete = false
    @State private var committed = 0
    @FocusState private var nameFocused: Bool

    init(depot: PortfolioAccount?, onSaved: ((PortfolioAccount) -> Void)? = nil) {
        self.depot = depot
        self.onSaved = onSaved
        _name = State(initialValue: depot?.name ?? "")
        _institution = State(initialValue: depot?.institution ?? "")
        _paper = State(initialValue: depot?.isPaper ?? false)
    }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Name", text: $name)
                        .focused($nameFocused)
                        .submitLabel(.done)
                        .onChange(of: name) {
                            nameError = nil
                        }
                        .fieldError(nameError)
                    TextField("Institution", text: $institution)
                        .submitLabel(.done)
                    Toggle("Paper depot", isOn: $paper)
                } footer: {
                    // The consequence of a paper depot, while the switch is on.
                    if paper {
                        Text("A paper depot stays out of all totals, net worth and the year summary.")
                    }
                }
                .expensesRowBackground()

                if let depot {
                    Section {
                        Button(depot.isArchived ? AppLanguage.text("Restore Depot") : AppLanguage.text("Archive Depot")) {
                            Task { await setArchived(!depot.isArchived) }
                        }
                        Button("Delete Depot", role: .destructive) {
                            confirmingDelete = true
                        }
                    }
                    .disabled(working)
                    .expensesRowBackground()
                }

                if let formError {
                    FieldError(formError)
                        .listRowBackground(Color.clear)
                }
            }
            .expensesScreenStyle()
            .navigationTitle(depot == nil ? AppLanguage.text("Add Depot") : AppLanguage.text("Edit Depot"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    DiscardButton(hasChanges: hasChanges)
                        .disabled(working)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(depot == nil ? AppLanguage.text("Add") : AppLanguage.text("Save"), role: .confirm) {
                        Task { await save() }
                    }
                    .disabled(working)
                }
            }
            .alert("Delete \(depot?.name ?? "")?", isPresented: $confirmingDelete) {
                Button("Cancel", role: .cancel) {}
                Button("Delete", role: .destructive) {
                    Task { await delete() }
                }
            } message: {
                Text("This cannot be undone.")
            }
        }
        .interactiveDismissDisabled(hasChanges || working)
        .sensoryFeedback(.success, trigger: committed)
        .onAppear {
            if depot == nil {
                nameFocused = true
            }
        }
    }

    private var hasChanges: Bool {
        name != (depot?.name ?? "") || institution != (depot?.institution ?? "") || paper != (depot?.isPaper ?? false)
    }

    private func save() async {
        let trimmedName = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmedName.isEmpty else {
            nameError = AppLanguage.text("Enter a name.")
            return
        }
        let trimmedInstitution = institution.trimmingCharacters(in: .whitespacesAndNewlines)
        formError = nil
        working = true
        defer { working = false }
        let body = PortfolioAccountRequest(name: trimmedName, institution: trimmedInstitution.isEmpty ? nil : trimmedInstitution, kind: paper ? .paper : .real)
        switch await model.saveDepot(id: depot?.id, body) {
        case .success(let saved):
            committed += 1
            onSaved?(saved)
            dismiss()
        case .failure(let error):
            formError = error.message
        }
    }

    private func setArchived(_ archived: Bool) async {
        guard let depot else {
            return
        }
        formError = nil
        working = true
        defer { working = false }
        switch await model.setDepotArchived(id: depot.id, archived: archived) {
        case .success:
            committed += 1
            dismiss()
        case .failure(let error):
            formError = error.message
        }
    }

    private func delete() async {
        guard let depot else {
            return
        }
        formError = nil
        working = true
        defer { working = false }
        switch await model.deleteDepot(id: depot.id) {
        case .success:
            committed += 1
            dismiss()
        case .failure(let error):
            formError = error.message
        }
    }
}
