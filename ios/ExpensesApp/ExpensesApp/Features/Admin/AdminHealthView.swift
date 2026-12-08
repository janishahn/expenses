import SwiftUI

/// The server's temperature, load, memory, and disk, and what its data takes up.
struct AdminHealthView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.colorScheme) private var scheme

    @State private var health: Result<AdminSystemHealth, APIErrorInfo>?

    var body: some View {
        List {
            switch health {
            case nil:
                LoadingStateSection(title: AppLanguage.text("Loading server health"))
            case .failure(let error) where error.statusCode == 403:
                AdminUnlockSection(title: AppLanguage.text("Admin access expired")) {
                    await load()
                }
            case .failure(let error):
                UnavailableStateSection(title: AppLanguage.text("Couldn't load server health"), systemImage: "exclamationmark.triangle", message: error.message) {
                    await load()
                }
            case .success(let health):
                Section {
                    MetricGrid {
                        GridRow {
                            Metric(AppLanguage.text("CPU temperature")) {
                                Text(health.cpuTempCelsius.map { "\($0.formatted(.number.locale(AppLanguage.locale).precision(.fractionLength(0...1)))) °C" } ?? AppLanguage.text("Not available"))
                            } detail: {}
                            Metric(AppLanguage.text("Load")) {
                                Text(AppFormatters.percent(health.cpuLoadPercent / 100, decimals: 1))
                            } detail: {}
                        }
                        GridRow {
                            Metric(AppLanguage.text("Memory")) {
                                Text(gigabytes(health.ramUsedBytes))
                            } detail: {
                                Text("of \(gigabytes(health.ramTotalBytes))")
                            }
                            Metric(AppLanguage.text("Disk")) {
                                Text(gigabytes(health.diskUsedBytes))
                            } detail: {
                                Text("of \(gigabytes(health.diskTotalBytes))")
                            }
                        }
                    }
                    .monospacedDigit()
                    .padding(.vertical, Spacing.s)
                }
                .expensesRowBackground()

                Section("Status") {
                    LabeledContent {
                        status(health.status)
                    } label: {
                        Text("Server")
                        if let reason = health.statusReason {
                            Text(reason)
                        }
                    }
                    LabeledContent("Database", value: Int64(health.dbSizeBytes).formatted(.byteCount(style: .binary, allowedUnits: .mb)))
                    LabeledContent("Receipts", value: Int64(health.receiptsSizeBytes).formatted(.byteCount(style: .binary)))
                    LabeledContent("Free disk space", value: Int64(health.diskFreeBytes).formatted(.byteCount(style: .binary)))
                }
                .expensesRowBackground()
            }
        }
        .navigationTitle("Health")
        .expensesScreenStyle()
        .task {
            await load()
        }
        .refreshable {
            await load()
        }
    }

    private func gigabytes(_ bytes: Int) -> String {
        Int64(bytes).formatted(.byteCount(style: .binary, allowedUnits: .gb))
    }

    @ViewBuilder
    private func status(_ status: AdminSystemHealth.Status) -> some View {
        switch status {
        case .healthy:
            Text("\(Image(systemName: "checkmark.circle")) Healthy")
                .foregroundStyle(ExpensesTheme.income(for: scheme))
        case .warm:
            Text("\(Image(systemName: "thermometer.medium")) Warm")
                .foregroundStyle(.secondary)
        case .critical:
            Text("\(Image(systemName: "exclamationmark.triangle")) Critical")
                .foregroundStyle(ExpensesTheme.expense(for: scheme))
        }
    }

    private func load() async {
        health = await model.chart { try await $0.adminSystemHealth(token: $1) }
    }
}
