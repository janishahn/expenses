import { createContext, useContext } from "react"
import type { components } from "./api-schema"

export type AuthUser = components["schemas"]["AuthUserOut"]

export type AIFeature = "spending_chat" | "transaction_triage" | "rule_mining" | "receipt_items"

export type AdminElevationState = "unknown" | "required" | "elevated"

export type AuthState = {
  ready: boolean
  setupRequired: boolean
  setupTokenRequired: boolean
  signupAllowed: boolean
  aiFeatures: AIFeature[]
  authenticated: boolean
  user: AuthUser | null
  adminElevation: AdminElevationState
}

type AuthCredentials = {
  username: string
  password: string
  setupToken?: string
}

export type AuthContextValue = AuthState & {
  refreshAuthState: () => Promise<void>
  setup: (credentials: AuthCredentials) => Promise<void>
  login: (credentials: AuthCredentials) => Promise<void>
  signup: (credentials: AuthCredentials) => Promise<void>
  logout: () => Promise<void>
  // `signal` stops a check that no longer matters, such as one from before a sign-out.
  ensureAdminElevation: (force?: boolean, signal?: AbortSignal) => Promise<AdminElevationState>
  elevateAdmin: (password: string) => Promise<void>
}

const AUTH_ROUTE_PATHS = new Set(["/setup", "/login", "/signup"])

export const AuthContext = createContext<AuthContextValue | null>(null)

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext)
  if (!context) {
    throw new Error("useAuth must be used inside AuthProvider")
  }
  return context
}

// The modules a user has switched on; at least one always is.
export type Modules = { expenses: boolean; portfolio: boolean }

export function useModules(): Modules {
  const { user } = useAuth()
  return { expenses: user?.expenses_enabled ?? true, portfolio: user?.portfolio_enabled ?? false }
}

export function getSafeRedirectTarget(rawTarget: string | null, fallback = "/"): string {
  if (!rawTarget || !rawTarget.startsWith("/") || rawTarget.startsWith("//")) {
    return fallback
  }
  try {
    const candidate = new URL(rawTarget, window.location.origin)
    if (candidate.origin !== window.location.origin) {
      return fallback
    }
    if (AUTH_ROUTE_PATHS.has(candidate.pathname)) {
      return fallback
    }
    const value = `${candidate.pathname}${candidate.search}${candidate.hash}`
    return value || fallback
  } catch (error) {
    if (!(error instanceof TypeError)) {
      throw error
    }
    return fallback
  }
}
