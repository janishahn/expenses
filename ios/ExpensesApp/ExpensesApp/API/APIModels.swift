import Foundation

struct MobileStatus: Codable, Equatable {
    let app: String
    let version: String
    let setupRequired: Bool
    let setupTokenRequired: Bool
    let signupAllowed: Bool
    let timezone: String
    let receiptMaxBytes: Int
    let aiFeatures: [String]

    enum CodingKeys: String, CodingKey {
        case app
        case version
        case setupRequired = "setup_required"
        case setupTokenRequired = "setup_token_required"
        case signupAllowed = "signup_allowed"
        case timezone
        case receiptMaxBytes = "receipt_max_bytes"
        case aiFeatures = "ai_features"
    }
}

struct MobileAuthRequest: Codable {
    let username: String
    let password: String
    let deviceID: String
    let deviceName: String

    enum CodingKeys: String, CodingKey {
        case username
        case password
        case deviceID = "device_id"
        case deviceName = "device_name"
    }
}

struct MobileAuthIdentity: Codable, Equatable {
    let authenticated: Bool
    var user: AuthUser?
    let token: String?
    let session: MobileSession?

    func withoutToken() -> MobileAuthIdentity {
        MobileAuthIdentity(
            authenticated: authenticated,
            user: user,
            token: nil,
            session: session
        )
    }
}

struct AuthUser: Codable, Equatable {
    let id: Int
    let username: String
    let isAdmin: Bool
    // The user's modules and phone tab bar, which a saved preference change updates.
    var expensesEnabled: Bool
    var portfolioEnabled: Bool
    var phoneTabs: [PhoneTab]?

    enum CodingKeys: String, CodingKey {
        case id
        case username
        case isAdmin = "is_admin"
        case expensesEnabled = "expenses_enabled"
        case portfolioEnabled = "portfolio_enabled"
        case phoneTabs = "phone_tabs"
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decode(Int.self, forKey: .id)
        username = try container.decode(String.self, forKey: .username)
        isAdmin = try container.decode(Bool.self, forKey: .isAdmin)
        // A server from before modules tracks expenses alone.
        expensesEnabled = try container.decodeIfPresent(Bool.self, forKey: .expensesEnabled) ?? true
        portfolioEnabled = try container.decodeIfPresent(Bool.self, forKey: .portfolioEnabled) ?? false
        phoneTabs = try PhoneTab.decodeStored(container, forKey: .phoneTabs)
    }
}

struct MobileSession: Codable, Equatable, Identifiable {
    let id: Int
    let deviceID: String
    let deviceName: String
    let createdAt: Date
    let lastUsedAt: Date?
    let expiresAt: Date
    let revokedAt: Date?
    let elevatedUntil: Date?

    enum CodingKeys: String, CodingKey {
        case id
        case deviceID = "device_id"
        case deviceName = "device_name"
        case createdAt = "created_at"
        case lastUsedAt = "last_used_at"
        case expiresAt = "expires_at"
        case revokedAt = "revoked_at"
        case elevatedUntil = "elevated_until"
    }
}

struct AdminElevationResponse: Codable, Equatable {
    let elevated: Bool
    let elevatedUntil: Date?

    enum CodingKeys: String, CodingKey {
        case elevated
        case elevatedUntil = "elevated_until"
    }
}

struct AdminElevationRequest: Codable, Equatable {
    let password: String
}

struct APIErrorInfo: LocalizedError, Equatable {
    var message: String
    var statusCode: Int?
    var requestID: String?

    var errorDescription: String? { message }
}
