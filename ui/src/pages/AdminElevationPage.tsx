import { t } from "../i18n/messages"
import { useState, type FormEvent } from "react"
import { useQuery } from "@tanstack/react-query"
import { Navigate, useNavigate, useSearchParams } from "react-router-dom"
import { getApiErrorMessage, getSafeRedirectTarget, useAuth } from "../app/auth"
import { Button, LinkButton } from "../components/ui/Button"
import { LoadingBody } from "../components/ui/Panel"
import { LockedCard, SettingsShell } from "../components/ui/SettingsShell"
import { Field, FieldGrid, TextField } from "../components/ui/TextField"
import { adminSectionOf, useSettingsGroups } from "./settings-nav"

function toSafeAdminRedirect(raw: string | null): string {
  const target = getSafeRedirectTarget(raw, "/admin")
  return target.startsWith("/admin") ? target : "/admin"
}

function AdminElevationPage() {
  const { user, ensureAdminElevation, elevateAdmin } = useAuth()
  const groups = useSettingsGroups()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const [password, setPassword] = useState("")
  const [errorMessage, setErrorMessage] = useState("")
  const [submitting, setSubmitting] = useState(false)

  const redirectTarget = toSafeAdminRedirect(searchParams.get("redirect"))

  const access = useQuery({
    queryKey: ["auth", "admin-elevation", user?.id],
    queryFn: ({ signal }) => ensureAdminElevation(false, signal).catch(() => "required" as const),
    enabled: Boolean(user?.is_admin),
    staleTime: Infinity,
    gcTime: 0,
  })
  const elevated = access.data === "elevated"
  const checking = !access.data || elevated

  if (!user?.is_admin) {
    return <Navigate to="/" replace />
  }

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!password) {
      setErrorMessage(t("Enter your password."))
      return
    }
    setSubmitting(true)
    setErrorMessage("")
    try {
      await elevateAdmin(password)
      navigate(redirectTarget, { replace: true })
    } catch (error) {
      setErrorMessage(getApiErrorMessage(error, t("Unable to elevate admin access.")))
    } finally {
      setSubmitting(false)
      setPassword("")
    }
  }

  return (
    <>
      {elevated ? <Navigate to={redirectTarget} replace /> : null}
      <SettingsShell title={t("Admin")} groups={groups} current={adminSectionOf(redirectTarget)}>
        {checking ? (
          <LoadingBody label={t("Checking admin access…")} />
        ) : (
          <LockedCard
            title={t("Enter your password")}
            onSubmit={onSubmit}
            actions={
              <>
                <LinkButton variant="ghost" to="/settings">{t("Cancel")}</LinkButton>
                <Button type="submit" variant="primary" disabled={submitting} aria-busy={submitting || undefined}>
                  {t("Unlock")}
                </Button>
              </>
            }
          >
            <FieldGrid stacked>
              <Field label={t("Password")} error={errorMessage || null}>
                <TextField
                  type="password"
                  autoComplete="current-password"
                  autoFocus
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                />
              </Field>
            </FieldGrid>
          </LockedCard>
        )}
      </SettingsShell>
    </>
  )
}

export default AdminElevationPage
