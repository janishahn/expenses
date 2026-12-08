import { t } from "../i18n/messages"
import { useState, type FormEvent } from "react"
import { useNavigate, useSearchParams } from "react-router-dom"
import { apiFetch } from "../app/api"
import { getApiErrorMessage, getSafeRedirectTarget, useAuth } from "../app/auth"
import { AuthCard } from "../components/ui/Bare"
import { SegmentedControl } from "../components/ui/SegmentedControl"
import { Field, FieldGrid, TextField } from "../components/ui/TextField"

type ModuleChoice = "expenses" | "portfolio" | "both"
const MODULE_OPTIONS: Array<{ value: ModuleChoice; label: string }> = [
  { value: "expenses", label: t("Expenses") },
  { value: "portfolio", label: t("Portfolio") },
  { value: "both", label: t("Both") },
]

function SetupPage() {
  const { setup, setupTokenRequired, refreshAuthState } = useAuth()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const [username, setUsername] = useState("")
  const [password, setPassword] = useState("")
  const [setupToken, setSetupToken] = useState("")
  const [modules, setModules] = useState<ModuleChoice>("expenses")
  const [errorMessage, setErrorMessage] = useState("")
  const [fieldErrors, setFieldErrors] = useState<{ username?: string; setupToken?: string; password?: string }>({})
  const [submitting, setSubmitting] = useState(false)

  const redirectTarget = searchParams.get("redirect")

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setErrorMessage("")
    const empty = {
      username: username.trim() ? undefined : t("Enter a username."),
      setupToken: !setupTokenRequired || setupToken.trim() ? undefined : t("Enter the setup token."),
      password: password ? undefined : t("Enter a password."),
    }
    setFieldErrors(empty)
    if (empty.username || empty.setupToken || empty.password) return
    setSubmitting(true)
    try {
      await setup({ username, password, setupToken: setupToken.trim() })
    } catch (error) {
      setErrorMessage(getApiErrorMessage(error, t("Unable to complete setup.")))
      setSubmitting(false)
      return
    }
    // The account exists now; a module choice that fails to save is made again in Settings.
    try {
      if (modules !== "expenses") {
        await apiFetch("/api/portfolio/preferences", {
          method: "PUT",
          body: JSON.stringify({ expenses_enabled: modules === "both", portfolio_enabled: true }),
        })
        await refreshAuthState()
      }
      navigate(getSafeRedirectTarget(redirectTarget, "/"), { replace: true })
    } catch {
      navigate("/settings/modules", { replace: true })
    }
  }

  return (
    <AuthCard
      title={t("Create the admin account")}
      onSubmit={onSubmit}
      submitLabel={submitting ? t("Setting up…") : t("Create account")}
      submitting={submitting}
      error={errorMessage}
    >
      <FieldGrid stacked>
        <Field label={t("Username")} error={fieldErrors.username}>
          <TextField
            value={username}
            onChange={(event) => setUsername(event.target.value)}
            autoComplete="username"
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
            required
            autoFocus
          />
        </Field>
        {setupTokenRequired ? (
          <Field label={t("Setup token")} error={fieldErrors.setupToken}>
            <TextField
              type="password"
              value={setupToken}
              onChange={(event) => setSetupToken(event.target.value)}
              autoComplete="one-time-code"
              required
            />
          </Field>
        ) : null}
        <Field label={t("Password")} error={fieldErrors.password}>
          <TextField
            type="password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            autoComplete="new-password"
            required
          />
        </Field>
        <Field label={t("Track")}>
          <SegmentedControl label={t("Track")} value={modules} options={MODULE_OPTIONS} onChange={setModules} fullWidth />
        </Field>
      </FieldGrid>
    </AuthCard>
  )
}

export default SetupPage
