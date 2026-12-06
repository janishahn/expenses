import { useEffect, useState, type FormEvent } from "react"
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
  const [checking, setChecking] = useState(true)

  const redirectTarget = toSafeAdminRedirect(searchParams.get("redirect"))

  useEffect(() => {
    let active = true
    void ensureAdminElevation()
      .then((status) => {
        if (!active) return
        if (status === "elevated") {
          navigate(redirectTarget, { replace: true })
          return
        }
        setChecking(false)
      })
      .catch(() => {
        if (active) setChecking(false)
      })
    return () => {
      active = false
    }
  }, [ensureAdminElevation, navigate, redirectTarget])

  if (!user?.is_admin) {
    return <Navigate to="/" replace />
  }

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!password) {
      setErrorMessage("Enter your password.")
      return
    }
    setSubmitting(true)
    setErrorMessage("")
    try {
      await elevateAdmin(password)
      navigate(redirectTarget, { replace: true })
    } catch (error) {
      setErrorMessage(getApiErrorMessage(error, "Unable to elevate admin access."))
    } finally {
      setSubmitting(false)
      setPassword("")
    }
  }

  return (
    <SettingsShell title="Admin" groups={groups} current={adminSectionOf(redirectTarget)}>
      {checking ? (
        <LoadingBody label="Checking admin access…" />
      ) : (
        <LockedCard
          title="Enter your password"
          onSubmit={onSubmit}
          actions={
            <>
              <LinkButton variant="ghost" to="/settings">
                Cancel
              </LinkButton>
              <Button type="submit" variant="primary" disabled={submitting}>
                {submitting ? "Checking…" : "Unlock"}
              </Button>
            </>
          }
        >
          <FieldGrid stacked>
            <Field label="Password" error={errorMessage || null}>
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
  )
}

export default AdminElevationPage
