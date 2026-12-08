import SwiftUI

/// The server's version and environment, and where its database and logs live.
struct AdminSystemView: View {
    @Environment(AppModel.self) private var model

    @State private var info: Result<AdminInfo, APIErrorInfo>?

    var body: some View {
        List {
            switch info {
            case nil:
                LoadingStateSection(title: AppLanguage.text("Loading system information"))
            case .failure(let error) where error.statusCode == 403:
                AdminUnlockSection(title: AppLanguage.text("Admin access expired")) {
                    await load()
                }
            case .failure(let error):
                UnavailableStateSection(title: AppLanguage.text("Couldn't load system information"), systemImage: "exclamationmark.triangle", message: error.message) {
                    await load()
                }
            case .success(let info):
                Section {
                    LabeledContent("Version", value: info.appVersion)
                    LabeledContent("Environment", value: info.environment)
                    file(AppLanguage.text("Database"), detail: info.dbPath)
                    LabeledContent("Database size", value: megabytes(info.dbSizeMB))
                    LabeledContent("Modified", value: info.dbModified.map(AppFormatters.dateTime) ?? AppLanguage.text("Unknown"))
                    file(AppLanguage.text("Logs"), detail: info.logPath)
                    LabeledContent("Log size", value: "\(megabytes(info.logSizeMB)) in \(info.logRetainedFiles == 1 ? "1 file" : "\(info.logRetainedFiles) files")")
                    LabeledContent("Logs modified", value: info.logModified.map(AppFormatters.dateTime) ?? AppLanguage.text("Unknown"))
                }
                .expensesRowBackground()
            }
        }
        .navigationTitle("System")
        .expensesScreenStyle()
        .task {
            await load()
        }
        .refreshable {
            await load()
        }
    }

    // A path is too long to sit beside its label.
    private func file(_ title: String, detail: String) -> some View {
        VStack(alignment: .leading, spacing: Spacing.xxs) {
            Text(title)
            Text(detail)
                .font(.subheadline)
                .foregroundStyle(.secondary)
                .textSelection(.enabled)
        }
    }

    private func megabytes(_ value: Double) -> String {
        "\(value.formatted(.number.locale(AppLanguage.locale).precision(.fractionLength(0...1)))) MB"
    }

    private func load() async {
        info = await model.chart { try await $0.adminInfo(token: $1) }
    }
}
