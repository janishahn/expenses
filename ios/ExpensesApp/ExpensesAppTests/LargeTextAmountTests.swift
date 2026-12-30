import SwiftUI
import Vision
import XCTest
@testable import ExpensesApp

@MainActor
final class LargeTextAmountTests: XCTestCase {
    private let model = AppModel()

    override func setUp() async throws {
        let defaults = UserDefaults.standard
        let language = defaults.string(forKey: AppLanguage.preferenceKey)
        defaults.set(AppLanguage.german.rawValue, forKey: AppLanguage.preferenceKey)
        addTeardownBlock { defaults.set(language, forKey: AppLanguage.preferenceKey) }
        model.amountsHidden = false
    }

    func testDashboardAmountsAreReadableInFullAtTheLargestTextSize() async throws {
        let bandTotals = [1_310_151, 1_320_252, 1_330_353, 1_340_454, 1_350_555, 1_360_656]
        model.dashboard = try fixture("dashboard") { json in
            json["kpis"] = ["expenses": 1_261_844, "income": 2_234_567, "balance": 2_887_674]
            json["deltas"] = ["expenses": 1_135_794, "income": 0, "balance": 0]
            json["comparison_period"] = ["start": "2026-11-01", "end": "2026-11-30"]
            json["budget_pace"] = ["spent_cents": 1_053_948, "budget_cents": 1_270_000]
            json["category_budget_pulse"] = [
                ["scope_category_id": 3, "scope_label": "Restaurants", "spent_cents": 22_710, "amount_cents": 1_470_010],
            ]
            json["donut"] = [
                "expense_breakdown": [["category_id": 1, "name": "Housing", "amount_cents": 1_785_000, "percent": 100]],
                "income_breakdown": [],
                "has_any_transactions": true,
            ]
            json["recent"] = try rows([261_955, 1_876_543])
            json["durable_purchases"] = []
        }
        model.dashboardBalanceHistory = .success(try fixture("balance_history"))
        model.dashboardForecast = .success(try fixture("forecast") { json in
            var months = json["months"] as! [[String: Any]]
            months[months.count - 1]["end_balance_cents"] = 4_089_700
            json["months"] = months
        })
        model.dashboardSpendingBands = .success(try fixture("category_spending_bands") { json in
            let months = json["months"] as! [[String: Any]]
            json["months"] = zip(months, bandTotals).map { month, total in
                month.merging(["total_cents": total]) { $1 }
            }
        })

        try await assertShows(
            [
                "12 618,44 €", "+11 357,94 €", "10 539,48 €", "12 700,00 €", "28 876,74 €", "22 345,67 €", "+9 727,23 €",
                "14 473 €", "2 619,55 €", "18 765,43 €", "40 897 €",
                "13 101,51 €", "13 202,52 €", "13 303,53 €", "13 404,54 €", "13 505,55 €", "13 606,56 €", "17 850 €",
            ],
            in: DashboardView(path: .constant(NavigationPath()), openBudgets: {}, openTransactions: {}, openPortfolio: {})
        )
    }

    func testLedgerAmountsAreReadableInFullAtTheLargestTextSize() async throws {
        model.transactions = try fixture("transactions") { json in
            var items = try rows([1_234_567, 261_844, 1_876_543, 1_098_765])
            for (index, date) in ["2026-11-30", "2026-11-30", "2026-11-29", "2026-11-28"].enumerated() {
                items[index]["date"] = date
                items[index]["type"] = index < 2 ? "expense" : "income"
            }
            items[1]["amount_cents"] = 300_000
            items[1]["reimbursed_total_cents"] = 38_156
            json["items"] = items
            json["has_more"] = false
        }

        try await assertShows(
            [
                "−14 964,11 €", "12 345,67 €", "2 618,44 €",
                "+18 765,43 €", "+18 765,43 €",
                "+10 987,65 €", "+10 987,65 €",
            ],
            in: TransactionsView(path: .constant(NavigationPath()), selecting: .constant(false))
        )
    }

    private func rows(_ amounts: [Int]) throws -> [[String: Any]] {
        try zip(fixtureJSON("transactions")["items"] as! [[String: Any]], amounts).map { item, cents in
            item.merging([
                "type": "expense", "amount_cents": cents, "net_amount_cents": cents,
                "reimbursed_total_cents": 0, "is_reimbursement": false,
            ]) { $1 }
        }
    }

    private func fixtureJSON(_ name: String) throws -> [String: Any] {
        let url = Bundle(for: Self.self).resourceURL!.appendingPathComponent("Fixtures/\(name).json")
        return try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any])
    }

    private func fixture<Response: Decodable>(_ name: String, edit: (inout [String: Any]) throws -> Void = { _ in }) throws -> Response {
        var json = try fixtureJSON(name)
        try edit(&json)
        return try ExpensesAPIClient().decoder.decode(Response.self, from: JSONSerialization.data(withJSONObject: json))
    }

    private func assertShows(_ amounts: [String], in screen: some View) async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.first as? UIWindowScene)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: 375, height: 812)
        window.traitOverrides.preferredContentSizeCategory = .accessibilityExtraExtraExtraLarge
        window.rootViewController = UIHostingController(rootView: NavigationStack { screen }
            .environment(model)
            .environment(\.locale, AppLanguage.locale))
        window.makeKeyAndVisible()
        defer { window.isHidden = true }
        try await Task.sleep(for: .seconds(1))

        let list = try XCTUnwrap(Self.list(in: window))
        var missing = Self.countAmounts(amounts)
        var lines: Set<String> = []
        for imageScale: CGFloat in [2, 1, 3] where !missing.isEmpty {
            for page in try await pages(of: list, in: window, scale: imageScale) {
                add(XCTAttachment(image: page))
                let read = try Self.readLines(page)
                lines.formUnion(read)
                let seen = Self.countAmounts(read)
                missing = missing.filter { seen[$0.key, default: 0] < $0.value }
            }
        }
        XCTAssertEqual(missing.keys.sorted(), [], "Amounts cut off or missing. Read: \(lines.sorted())")
    }

    private func pages(of list: UICollectionView, in window: UIWindow, scale: CGFloat) async throws -> [UIImage] {
        let format = UIGraphicsImageRendererFormat()
        format.scale = scale
        var pages: [UIImage] = []
        var offset = -list.adjustedContentInset.top
        while true {
            list.contentOffset.y = offset
            try await Task.sleep(for: .milliseconds(300))
            pages.append(UIGraphicsImageRenderer(bounds: window.bounds, format: format).image { _ in
                window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
            })
            let end = list.contentSize.height + list.adjustedContentInset.bottom - list.bounds.height
            if offset >= end {
                return pages
            }
            offset = min(offset + 200, end)
        }
    }

    private static func list(in view: UIView) -> UICollectionView? {
        (view as? UICollectionView) ?? view.subviews.lazy.compactMap(list).first
    }

    private static func readLines(_ page: UIImage) throws -> [String] {
        let request = VNRecognizeTextRequest()
        request.recognitionLanguages = ["de-DE"]
        request.usesLanguageCorrection = false
        try VNImageRequestHandler(cgImage: XCTUnwrap(page.cgImage)).perform([request])
        return (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }
    }

    private static func countAmounts(_ lines: [String]) -> [String: Int] {
        let amounts = lines.flatMap { line in
            line.matches(of: /[+−–—-]?\s?\d{1,3}([\s.,]?\d{3})*([.,]\d{2})?\s?€/).map { match in
                String(match.output.0.replacing(/[\s.,]/, with: "").replacing(/[−–—]/, with: "-"))
            }
        }
        return Dictionary(amounts.map { ($0, 1) }, uniquingKeysWith: +)
    }
}
