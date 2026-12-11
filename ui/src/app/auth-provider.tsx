import { language, t } from "../i18n/messages"
import { useCallback, useMemo, useState, type ReactNode } from "react"
import { hashKey, queryOptions, useQuery, useQueryClient } from "@tanstack/react-query"
import { apiFetch, resetApiClientState } from "./api"
import {
  AuthContext,
  type AdminElevationState,
  type AIFeature,
  type AuthContextValue,
  type AuthState,
  type AuthUser,
} from "./auth-context"

type AuthBootstrapStatus = {
  setup_required: boolean
  setup_token_required: boolean
  signup_allowed: boolean
  ai_features: AIFeature[]
  authenticated: boolean
  user: AuthUser | null
  // Null while signed out.
  uncategorized_count: number | null
}

type AuthIdentity = {
  authenticated: boolean
  user: AuthUser | null
}

type AuthCredentials = {
  username: string
  password: string
  setupToken?: string
}

const SIGNED_OUT_STATE: AuthState = {
  ready: false,
  setupRequired: true,
  setupTokenRequired: false,
  signupAllowed: false,
  aiFeatures: [],
  authenticated: false,
  user: null,
  adminElevation: "unknown",
}

function toAuthState(payload: AuthBootstrapStatus, adminElevation: AdminElevationState): AuthState {
  return {
    ready: true,
    setupRequired: payload.setup_required,
    setupTokenRequired: payload.setup_token_required ?? false,
    signupAllowed: payload.signup_allowed ?? false,
    aiFeatures: payload.ai_features,
    authenticated: payload.authenticated,
    user: payload.user,
    adminElevation,
  }
}

const AUTH_QUERY_ROOT = "auth"

// The sidebar's Uncategorized count arrives with the status, so the row is there on first paint.
// A status cancelled by a sign-in or sign-out writes nothing.
const bootstrapStatusQuery = queryOptions({
  queryKey: [AUTH_QUERY_ROOT, "bootstrap-status"],
  queryFn: async ({ client, signal }) => {
    const payload = await apiFetch<AuthBootstrapStatus>("/api/auth/bootstrap-status", { signal })
    if (!signal.aborted && typeof payload.uncategorized_count === "number") {
      client.setQueryData(["transactions", "uncategorized", "count"], { total: payload.uncategorized_count })
    }
    return payload
  },
  staleTime: Infinity,
  retry: false,
})
const BOOTSTRAP_STATUS_HASH = hashKey(bootstrapStatusQuery.queryKey)

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const bootstrap = useQuery(bootstrapStatusQuery)
  const [adminElevation, setAdminElevation] = useState<AdminElevationState>("unknown")
  // A failed first status leaves the signed-out defaults, ready; a later refresh keeps the app shown.
  const state = useMemo<AuthState>(
    () =>
      bootstrap.data
        ? toAuthState(bootstrap.data, adminElevation)
        : { ...SIGNED_OUT_STATE, ready: bootstrap.isFetched },
    [bootstrap.data, bootstrap.isFetched, adminElevation]
  )

  // Sign-in and sign-out drop the previous session's data and the auth checks still running for it,
  // so a late answer cannot bring that session back. The status stays until the auth calls below
  // refresh it.
  const clearClientState = useCallback(() => {
    resetApiClientState()
    void queryClient.cancelQueries({ queryKey: [AUTH_QUERY_ROOT] })
    queryClient.removeQueries({
      predicate: (query) => query.queryHash !== BOOTSTRAP_STATUS_HASH,
    })
    queryClient.getMutationCache().clear()
  }, [queryClient])

  const clearAdminClientState = useCallback(() => {
    resetApiClientState()
    queryClient.removeQueries({ queryKey: ["admin"] })
  }, [queryClient])

  const refreshAuthState = useCallback(async () => {
    await queryClient.fetchQuery({ ...bootstrapStatusQuery, staleTime: 0 })
    setAdminElevation("unknown")
  }, [queryClient])

  const setIdentity = useCallback(
    (identity: AuthIdentity) => {
      queryClient.setQueryData(bootstrapStatusQuery.queryKey, (previous) =>
        previous && { ...previous, authenticated: identity.authenticated, user: identity.user }
      )
      setAdminElevation("unknown")
    },
    [queryClient]
  )

  const setup = useCallback(
    async (credentials: AuthCredentials) => {
      const payload = await apiFetch<AuthIdentity>("/api/auth/setup", {
        method: "POST",
        headers: credentials.setupToken
          ? { "X-Setup-Token": credentials.setupToken }
          : undefined,
        body: JSON.stringify({
          username: credentials.username,
          password: credentials.password,
        }),
      })
      clearClientState()
      await refreshAuthState()
      setIdentity(payload)
    },
    [clearClientState, refreshAuthState, setIdentity]
  )

  const login = useCallback(
    async (credentials: AuthCredentials) => {
      const payload = await apiFetch<AuthIdentity>("/api/auth/login", {
        method: "POST",
        body: JSON.stringify(credentials),
      })
      clearClientState()
      await refreshAuthState()
      setIdentity(payload)
    },
    [clearClientState, refreshAuthState, setIdentity]
  )

  const signup = useCallback(
    async (credentials: AuthCredentials) => {
      await apiFetch("/api/auth/signup", {
        method: "POST",
        body: JSON.stringify(credentials),
      })
      await refreshAuthState()
    },
    [refreshAuthState]
  )

  const logout = useCallback(async () => {
    await apiFetch("/api/auth/logout", { method: "POST" })
    clearClientState()
    setIdentity({ authenticated: false, user: null })
    await refreshAuthState()
  }, [clearClientState, refreshAuthState, setIdentity])

  const ensureAdminElevation = useCallback(
    async (force = false, signal?: AbortSignal): Promise<AdminElevationState> => {
      if (!state.authenticated || !state.user?.is_admin) {
        setAdminElevation("required")
        return "required"
      }
      if (!force && state.adminElevation === "elevated") {
        return "elevated"
      }

      const response = await fetch("/api/admin/info", { headers: { "Accept-Language": language }, signal })
      if (response.ok) {
        setAdminElevation("elevated")
        return "elevated"
      }

      const text = await response.text()
      const code = response.headers.get("X-Error-Code")

      if (response.status === 403 && code === "admin_elevation_required") {
        clearAdminClientState()
        setAdminElevation("required")
        return "required"
      }

      if (response.status === 401) {
        clearClientState()
        queryClient.setQueryData(bootstrapStatusQuery.queryKey, (previous) =>
          previous && { ...previous, setup_required: false, authenticated: false, user: null }
        )
        setAdminElevation("unknown")
        return "required"
      }

      if (response.status === 403 && code === "admin_access_required") {
        setAdminElevation("required")
        return "required"
      }

      throw new Error(text || t("Request failed ({status})", { status: response.status }))
    },
    [clearAdminClientState, clearClientState, queryClient, state.adminElevation, state.authenticated, state.user]
  )

  const elevateAdmin = useCallback(
    async (password: string) => {
      await apiFetch("/api/auth/admin-elevation", {
        method: "POST",
        body: JSON.stringify({ password }),
      })
      clearAdminClientState()
      setAdminElevation("elevated")
    },
    [clearAdminClientState]
  )

  const contextValue = useMemo<AuthContextValue>(
    () => ({
      ...state,
      refreshAuthState,
      setup,
      login,
      signup,
      logout,
      ensureAdminElevation,
      elevateAdmin,
    }),
    [state, refreshAuthState, setup, login, signup, logout, ensureAdminElevation, elevateAdmin]
  )

  return <AuthContext.Provider value={contextValue}>{children}</AuthContext.Provider>
}
