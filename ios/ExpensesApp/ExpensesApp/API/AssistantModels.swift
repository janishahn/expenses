import Foundation

struct AssistantMessageRequest {
    let chatID: String?
    let message: String
    let images: [Data]
}

struct AssistantCapabilities: Decodable {
    let images: Bool
}

enum AssistantImage: Hashable {
    case attached(Data)
    case saved(Int)
}

struct AssistantSettings: Codable, Equatable {
    var chatDays: Int

    enum CodingKeys: String, CodingKey {
        case chatDays = "chat_days"
    }
}

struct AssistantDecisionRequest: Encodable {
    let itemID: String
    let approve: Bool

    enum CodingKeys: String, CodingKey {
        case itemID = "item_id"
        case approve
    }
}

struct AssistantApprovalCard: Decodable, Equatable {
    struct Row: Decodable, Equatable {
        struct Category: Decodable, Equatable {
            let id: Int
            let name: String
            let icon: String?
        }

        let title: String
        let detail: String?
        let tags: [String]
        let lines: [String]
        let category: Category?
        let date: Date?
        let amountCents: Int?
        let ofCents: Int?
        let income: Bool

        enum CodingKeys: String, CodingKey {
            case title, detail, tags, lines, category, date, income
            case amountCents = "amount_cents"
            case ofCents = "of_cents"
        }
    }

    let title: String
    let meta: String?
    let verb: String
    let done: String
    let rows: [Row]
    let totalCents: Int?
    let totalOfCents: Int?

    enum CodingKeys: String, CodingKey {
        case title, meta, verb, done, rows
        case totalCents = "total_cents"
        case totalOfCents = "total_of_cents"
    }
}

struct AssistantItem: Decodable, Identifiable, Equatable {
    enum Kind: String, Decodable {
        case thinking
        case note
        case tool
        case text
        case approval
    }

    enum State: String, Decodable {
        case active, done, running, failed, stopped, streaming, pending, applied, dismissed
    }

    let kind: Kind
    let id: String
    var text: String
    var state: State
    let seconds: Int?
    let label: String
    let detail: String?
    let card: AssistantApprovalCard?
    let message: String?

    enum CodingKeys: String, CodingKey {
        case kind, id, text, state, seconds, label, detail, card, message
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        kind = try container.decode(Kind.self, forKey: .kind)
        id = try container.decode(String.self, forKey: .id)
        text = try container.decodeIfPresent(String.self, forKey: .text) ?? ""
        state = try container.decode(State.self, forKey: .state)
        seconds = try container.decodeIfPresent(Int.self, forKey: .seconds)
        label = try container.decodeIfPresent(String.self, forKey: .label) ?? ""
        detail = try container.decodeIfPresent(String.self, forKey: .detail)
        card = try container.decodeIfPresent(AssistantApprovalCard.self, forKey: .card)
        message = try container.decodeIfPresent(String.self, forKey: .message)
    }

    var isOpen: Bool {
        state == .active || state == .running || state == .streaming
    }
}

enum AssistantTurnStatus: String, Decodable {
    case completed, stopped, failed
}

enum AssistantStreamEvent: Decodable {
    case start(chatID: String)
    case item(AssistantItem)
    case delta(id: String, text: String)
    case end(status: AssistantTurnStatus, message: String?)
    case unknown

    private enum CodingKeys: String, CodingKey {
        case type
        case chatID = "chat_id"
        case item, id, text, status, message
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        switch try container.decode(String.self, forKey: .type) {
        case "start":
            self = .start(chatID: try container.decode(String.self, forKey: .chatID))
        case "item":
            self = .item(try container.decode(AssistantItem.self, forKey: .item))
        case "delta":
            self = .delta(
                id: try container.decode(String.self, forKey: .id),
                text: try container.decode(String.self, forKey: .text)
            )
        case "end":
            self = .end(
                status: try container.decode(AssistantTurnStatus.self, forKey: .status),
                message: try container.decodeIfPresent(String.self, forKey: .message)
            )
        default:
            self = .unknown
        }
    }
}

struct AssistantChatSummary: Decodable, Identifiable, Equatable {
    let id: String
    let title: String
    let updatedAt: Date

    enum CodingKeys: String, CodingKey {
        case id, title
        case updatedAt = "updated_at"
    }
}

struct AssistantChat: Decodable {
    struct Turn: Decodable {
        let id: Int
        let userText: String
        let images: [Int]
        let items: [AssistantItem]
        let status: AssistantTurnStatus
        let error: String?

        enum CodingKeys: String, CodingKey {
            case id, images, items, status, error
            case userText = "user_text"
        }
    }

    struct Running: Decodable {
        let userText: String
        let images: [Int]
        let items: [AssistantItem]

        enum CodingKeys: String, CodingKey {
            case images, items
            case userText = "user_text"
        }
    }

    let id: String
    let turns: [Turn]
    let running: Running?
}

struct AssistantTurn: Identifiable, Equatable {
    enum Status: Equatable {
        case streaming
        case completed
        case stopped
        case failed(String)
    }

    let id: String
    let userText: String
    let images: [AssistantImage]
    var items: [AssistantItem]
    var status: Status
    var live: Bool
    var received: Bool

    var answer: String {
        items.filter { $0.kind == .text }.map(\.text).joined(separator: "\n\n")
    }

    var changedData: Bool {
        items.contains { $0.kind == .approval && $0.state == .applied }
    }
}

enum AssistantChatState: Equatable {
    case ready
    case loading
    case failed(String)
}
