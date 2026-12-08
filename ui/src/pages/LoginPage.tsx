import { t } from "../i18n/messages"
import { useState, type FormEvent } from "react"
import { useNavigate, useSearchParams } from "react-router-dom"
import { getApiErrorMessage, getSafeRedirectTarget, useAuth } from "../app/auth"
import { AuthCard } from "../components/ui/Bare"
import { LinkButton } from "../components/ui/Button"
import { Field, FieldGrid, TextField } from "../components/ui/TextField"

function LoginPage() {
  const { login, signupAllowed } = useAuth()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const [username, setUsername] = useState(() => searchParams.get("username") || "")
  const [password, setPassword] = useState("")
  const [errorMessage, setErrorMessage] = useState("")
  const [fieldErrors, setFieldErrors] = useState<{ username?: string; password?: string }>({})
  const [submitting, setSubmitting] = useState(false)

  const redirectTarget = searchParams.get("redirect")
  const signupHref = redirectTarget ? `/signup?redirect=${encodeURIComponent(redirectTarget)}` : "/signup"

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setErrorMessage("")
    const empty = {
      username: username.trim() ? undefined : t("Enter your username."),
      password: password ? undefined : t("Enter your password."),
    }
    setFieldErrors(empty)
    if (empty.username || empty.password) return
    setSubmitting(true)
    try {
      await login({ username, password })
      navigate(getSafeRedirectTarget(redirectTarget, "/"), { replace: true })
    } catch (error) {
      setErrorMessage(getApiErrorMessage(error, t("Unable to sign in.")))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <AuthCard
      title={t("Sign in")}
      onSubmit={onSubmit}
      submitLabel={submitting ? t("Signing in…") : t("Sign in")}
      submitting={submitting}
      error={errorMessage}
      notice={searchParams.get("signup") === "success" ? t("Account created. Sign in to continue.") : undefined}
      footer={
        signupAllowed ? (
          <LinkButton variant="ghost" to={signupHref}>{t("Create account")}</LinkButton>
        ) : null
      }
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
        <Field label={t("Password")} error={fieldErrors.password}>
          <TextField
            type="password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            autoComplete="current-password"
            required
          />
        </Field>
      </FieldGrid>
    </AuthCard>
  )
}

export default LoginPage
