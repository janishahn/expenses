import SwiftUI
import XCTest
@testable import ExpensesApp

final class AppRulesTests: XCTestCase {
    private let nbsp = "\u{00A0}"
    private let minus = "\u{2212}"

    func testAssistantKeepsHistorySeparateFromTheEndAsTheKeyboardMoves() {
        for bottom: CGFloat in [390, 240, 90] {
            func geometry(offset: CGFloat) -> ScrollGeometry {
                ScrollGeometry(
                    contentOffset: CGPoint(x: 0, y: offset),
                    contentSize: CGSize(width: 400, height: 1_600),
                    contentInsets: EdgeInsets(top: 100, leading: 0, bottom: bottom, trailing: 0),
                    containerSize: CGSize(width: 400, height: 800)
                )
            }
            func visibility(pointsBack: CGFloat, answerEnd: CGFloat = 1_584) -> AssistantScrollVisibility {
                let offsetAtEnd = 1_600 + bottom - geometry(offset: 0).visibleRect.height
                return AssistantScrollVisibility(geometry: geometry(offset: offsetAtEnd - pointsBack), answerEnd: answerEnd)
            }

            XCTAssertTrue(visibility(pointsBack: 0).atEnd)
            XCTAssertTrue(visibility(pointsBack: -30).atEnd)
            XCTAssertFalse(visibility(pointsBack: 120).atEnd)
            XCTAssertTrue(visibility(pointsBack: 120).showsJumpButton)
            XCTAssertFalse(visibility(pointsBack: 120, answerEnd: 1_400).showsJumpButton)
        }
    }

    func testTheLockReturnsOnlyAfterTheGracePeriodAndNeverLoopsAfterACancel() {
        let protectedAt = Date(timeIntervalSince1970: 1_000)
        let grace: TimeInterval = 20
        let afterGrace = protectedAt.addingTimeInterval(grace + 1)
        let rows: [(LocalUnlockStatus, ScenePhase, Date, LocalUnlockStatus, Bool)] = [
            (
                LocalUnlockStatus(state: .failed(nil), lastProtectedAt: protectedAt, coversProtectedContent: true),
                .active, afterGrace,
                LocalUnlockStatus(state: .failed(nil), lastProtectedAt: protectedAt, coversProtectedContent: false),
                false
            ),
            (
                LocalUnlockStatus(state: .unlocked, lastProtectedAt: protectedAt, coversProtectedContent: true),
                .active, afterGrace,
                LocalUnlockStatus(state: .locked, lastProtectedAt: protectedAt, coversProtectedContent: false),
                true
            ),
            (
                LocalUnlockStatus(state: .unlocked, lastProtectedAt: protectedAt, coversProtectedContent: true),
                .active, protectedAt.addingTimeInterval(grace - 1),
                LocalUnlockStatus(state: .unlocked, lastProtectedAt: nil, coversProtectedContent: false),
                false
            ),
            (
                LocalUnlockStatus(state: .failed(nil), lastProtectedAt: protectedAt, coversProtectedContent: false),
                .background, afterGrace,
                LocalUnlockStatus(state: .locked, lastProtectedAt: protectedAt, coversProtectedContent: false),
                false
            ),
            (
                LocalUnlockStatus(state: .unlocked, lastProtectedAt: nil, coversProtectedContent: false),
                .inactive, protectedAt,
                LocalUnlockStatus(state: .unlocked, lastProtectedAt: protectedAt, coversProtectedContent: true),
                false
            ),
        ]
        for (status, phase, now, expected, dismisses) in rows {
            let (next, dismissesPresentedContent) = status.after(phase, now: now, grace: grace)
            XCTAssertEqual(next, expected, "\(status.state) on \(phase)")
            XCTAssertEqual(dismissesPresentedContent, dismisses, "\(status.state) on \(phase)")
        }
    }

    func testFiguresReadAsTheWebWritesThem() {
        let rows: [(String, String)] = [
            (AppFormatters.euros(123_456), "1\(nbsp)234,56\(nbsp)€"),
            (AppFormatters.euros(-420), "\(minus)4,20\(nbsp)€"),
            (AppFormatters.signedEuros(305_000), "+3\(nbsp)050,00\(nbsp)€"),
            (AppFormatters.signedEuros(-420), "\(minus)4,20\(nbsp)€"),
            (AppFormatters.euros(250, decimals: false), "3\(nbsp)€"),
            (AppFormatters.euros(-250, decimals: false), "\(minus)3\(nbsp)€"),
            (AppFormatters.percent(0.43), "43\(nbsp)%"),
            (AppFormatters.percent(-0.0432, decimals: 2), "\(minus)4,32\(nbsp)%"),
            (AppFormatters.percent(0.0432, decimals: 1), "4,3\(nbsp)%"),
            (AppFormatters.percent(0.0432), "4\(nbsp)%"),
            (AppFormatters.share(0.004), "<1\(nbsp)%"),
            (AppFormatters.percentChange(0.006), "+0,6\(nbsp)%"),
            (AppFormatters.percentChange(-0.012), "\(minus)1,2\(nbsp)%"),
            (AppFormatters.percentChange(0), "0,0\(nbsp)%"),
            (AppFormatters.points(-23.2), "\(minus)23,2\(nbsp)pp"),
            (AppFormatters.shares(21_769_710_000), "217,6971"),
            (AppFormatters.shares(120_000_000_000), "1\(nbsp)200"),
            (AppFormatters.shares(125_000), "0,00125"),
            (AppFormatters.price(104_820_000), "104,82\(nbsp)€"),
            (AppFormatters.price(312_500), "0,3125\(nbsp)€"),
            (AppFormatters.price(47_486_910_000, currency: "USD"), "47\(nbsp)486,91\(nbsp)$"),
        ]
        for (actual, expected) in rows {
            XCTAssertEqual(actual, expected)
        }
    }

    func testAmountFieldsReadOnlyUnambiguousCents() {
        let amounts: [(String, Int?)] = [
            ("12,34", 1234),
            ("12.34", 1234),
            ("1 234,56", 123_456),
            ("12,345", nil),
            ("-1", nil),
            ("abc", nil),
        ]
        for (raw, cents) in amounts {
            XCTAssertEqual(AppFormatters.parseAmountCents(raw), cents, raw)
        }
        XCTAssertEqual(AppFormatters.parseSignedAmountCents("\(minus)4,20"), -420)

        let scaled: [(String, Int, Int?)] = [
            ("238,15", 6, 238_150_000),
            ("1.234,56", 2, 123_456),
            ("1,234.56", 2, 123_456),
            ("12.34,56", 8, nil),
            ("12,34.56", 6, nil),
            ("1.500", 2, nil),
            ("0,123", 2, nil),
        ]
        for (raw, places, units) in scaled {
            XCTAssertEqual(AppFormatters.parseScaled(raw, places: places), units, raw)
        }
        let shares = 12_345_678_000
        XCTAssertEqual(AppFormatters.parseScaled(AppFormatters.scaledInput(shares, places: 8), places: 8), shares)
    }

    func testMarketValueRoundsHalfUpPastInt64() {
        XCTAssertEqual(AppFormatters.marketValueCents(quantityE8: 1_000_000_000, priceMicros: 104_825_000), 104_825)
        XCTAssertEqual(AppFormatters.marketValueCents(quantityE8: 100_000_000, priceMicros: 5_000), 1)
        XCTAssertEqual(AppFormatters.marketValueCents(quantityE8: 100_000_000_000_000, priceMicros: 1_000_000_000), 100_000_000_000)
    }

    func testBookingAmountsReadGroupingOnlyWhenItIsUnambiguous() {
        let rows: [(String, Int?)] = [
            (",5", 50),
            ("1.234,56 €", 123_456),
            ("1,234.56", 123_456),
            ("1.234.567", 123_456_700),
            ("1.234", nil),
            ("12.34,56", nil),
            ("12,345", nil),
            ("9999999999999", 999_999_999_999_900),
            ("99999999999999", nil),
            ("", nil),
        ]
        for (raw, cents) in rows {
            XCTAssertEqual(bookingCents(raw), cents, raw)
        }
        XCTAssertEqual(bookingSignedCents("\(minus)12,5"), -1250)
    }

    func testAssistantAnswersLoadNoImagesAndLinkOnlyIntoTheApp() throws {
        let withImage = MarkdownBlock.plainText("Total ![receipt](https://example.com/leak?q=Rent) shown")
        XCTAssertFalse(withImage.contains("receipt"))
        XCTAssertFalse(withImage.contains("example.com"))

        let blocks = MarkdownBlock.parse("[Budgets](page:budgets), [Rent](transaction:42) and [a site](https://example.com)")
        guard case let .paragraph(text) = try XCTUnwrap(blocks.first) else {
            return XCTFail("Expected a paragraph")
        }
        XCTAssertEqual(text.runs.compactMap(\.link), [URL(string: "page:budgets")!, URL(string: "transaction:42")!])
        XCTAssertTrue(String(text.characters).contains("a site"))
    }

    @MainActor
    func testRemovingAQuoteKeepsItsReplyAndASentMessageReadsBackAsQuotesAndReplies() {
        let draft = AssistantDraft()
        draft.text(of: draft.main.id).wrappedValue = "Two things"
        for (quote, reply) in [("Rent: 434,56 €", "Did this change?"), ("less than\nin April", "By how much?")] {
            draft.addQuote(quote)
            draft.text(of: draft.main.id).wrappedValue = reply
        }
        draft.removeQuote(draft.parts[1].id)
        XCTAssertEqual(draft.message, "Two things\nDid this change?\n\n> less than\n> in April\n\nBy how much?")

        for message in [draft.message, draft.message.replacing("\n", with: "\r\n")] {
            XCTAssertEqual(AssistantMessagePart.parts(of: message), [
                AssistantMessagePart(quoted: false, text: "Two things\nDid this change?"),
                AssistantMessagePart(quoted: true, text: "less than\nin April"),
                AssistantMessagePart(quoted: false, text: "By how much?"),
            ])
        }
        draft.removeAllQuotes()
        XCTAssertEqual(draft.message, "Two things\nDid this change?\nBy how much?")
    }

    func testDownloadsKeepOnlyASafeBaseName() {
        let rows: [(String?, String?)] = [
            ("attachment; filename=\"../../etc/passwd\"", "passwd"),
            ("attachment; filename=\"a;b.csv\"", "a_b.csv"),
            ("attachment; filename*=UTF-8''Kassenbon%20M%C3%A4rz.pdf", "Kassenbon März.pdf"),
            ("attachment; filename=\"..\"", nil),
            (nil, nil),
        ]
        let client = ExpensesAPIClient()
        for (disposition, filename) in rows {
            let response = HTTPURLResponse(
                url: URL(string: "https://example.com")!,
                statusCode: 200,
                httpVersion: nil,
                headerFields: disposition.map { ["Content-Disposition": $0] }
            )!
            XCTAssertEqual(client.filename(from: response), filename, disposition ?? "no header")
        }
    }

    func testAPIDatesDecodeInUTCUnlessTheyCarryAZone() throws {
        let rows: [(String, String)] = [
            ("2026-05-17", "2026-05-17T00:00:00Z"),
            ("2028-02-29", "2028-02-29T00:00:00Z"),
            ("2026-05-17T03:00:00", "2026-05-17T03:00:00Z"),
            ("2026-05-17T03:00:00+02:00", "2026-05-17T01:00:00Z"),
        ]
        let decoder = ExpensesAPIClient().decoder
        let utc = ISO8601DateFormatter()
        for (value, expected) in rows {
            let date = try decoder.decode(Date.self, from: Data("\"\(value)\"".utf8))
            XCTAssertEqual(date, utc.date(from: expected), value)
        }
        XCTAssertThrowsError(try decoder.decode(Date.self, from: Data(#""2026-5-17X""#.utf8)))
    }

    func testPortfolioPagesOpenInTheirOwnTabThenInPortfoliosThenInMore() {
        let both = AppModules(expenses: true, portfolio: true)
        let alone = AppModules(expenses: false, portfolio: true)
        let rows: [([AppDestination], AppModules, [AppDestination], AppDestination)] = [
            ([.dashboard, .transactions], both, [.portfolio], .more),
            ([.dashboard, .portfolio], both, [], .portfolio),
            ([.dashboard, .portfolioDividends], both, [.portfolio], .portfolioDividends),
            ([.portfolio, .portfolioDividends], both, [], .portfolioDividends),
            ([.portfolio, .portfolioActivity], alone, [.portfolioDividends, .portfolioYear], .more),
        ]
        for (tabs, modules, listed, dividends) in rows {
            XCTAssertEqual(AppDestination.portfolioRows(tabs: tabs, modules: modules), listed, "\(tabs)")
            XCTAssertEqual(AppDestination.portfolioDividends.tab(in: tabs, modules: modules), dividends, "\(tabs)")
        }
        XCTAssertEqual(AppDestination.recurring.tab(in: [.portfolio], modules: both), .more)
    }

    func testDividendsCountTheChosenDepotOrEveryRealOne() {
        func depot(_ id: Int, _ kind: PortfolioAccountKind) -> PortfolioAccount {
            PortfolioAccount(id: id, name: "Depot \(id)", institution: nil, archivedAt: nil, kind: kind)
        }
        func dividend(_ id: Int, depotID: Int) -> PortfolioTransaction {
            PortfolioTransaction(
                id: id, accountID: depotID, kind: .dividend, occurredOn: PortfolioDay.date("2026-05-17")!, instrument: nil,
                quantityE8: nil, priceMicros: nil, grossCents: 100, feeCents: 0, taxCents: 0, netCents: 100,
                splitNumerator: nil, splitDenominator: nil, carriedCostCents: nil, carriedAcquiredOn: nil,
                source: .manual, note: nil, createdAt: .now
            )
        }
        let rows: [(Int?, [Int])] = [(nil, [1, 2]), (1, [1]), (3, [3])]
        for (depotID, expected) in rows {
            let page = DividendsPage(
                dividends: PortfolioDividends(months: [], instruments: []),
                feesTaxes: PortfolioFeesTaxes(years: []),
                bookings: [1, 2, 3].map { dividend($0, depotID: $0) },
                depots: [depot(1, .real), depot(2, .real), depot(3, .paper)],
                depotID: depotID
            )
            XCTAssertEqual(page.payments(in: 2026).map(\.id), expected, "\(String(describing: depotID))")
        }
    }
}
