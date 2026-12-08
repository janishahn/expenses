import { t } from "../i18n/messages"
import { useState, type FormEvent } from "react"
import { useNavigate, useSearchParams } from "react-router-dom"
import { getApiErrorMessage, useAuth } from "../app/auth"
import { AuthCard } from "../components/ui/Bare"
import { LinkButton } from "../components/ui/Button"
import { Field, FieldGrid, TextField } from "../components/ui/TextField"

function SignupPage() {
  const { signup } = useAuth()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const [username, setUsername] = useState("")
  const [password, setPassword] = useState("")
  const [errorMessage, setErrorMessage] = useState("")
  const [fieldErrors, setFieldErrors] = useState<{ username?: string; password?: string }>({})
  const [submitting, setSubmitting] = useState(false)

  const redirectTarget = searchParams.get("redirect")
  const loginHref = redirectTarget ? `/login?redirect=${encodeURIComponent(redirectTarget)}` : "/login"

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setErrorMessage("")
    const empty = {
      username: username.trim() ? undefined : t("Enter a username."),
      password: password ? undefined : t("Enter a password."),
    }
    setFieldErrors(empty)
    if (empty.username || empty.password) return
    setSubmitting(true)
    try {
      await signup({ username, password })
      const nextParams = new URLSearchParams()
      nextParams.set("signup", "success")
      nextParams.set("username", username.trim())
      if (redirectTarget) {
        nextParams.set("redirect", redirectTarget)
      }
      navigate(`/login?${nextParams.toString()}`, { replace: true })
    } catch (error) {
      setErrorMessage(getApiErrorMessage(error, t("Unable to create account.")))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <AuthCard
      title={t("Create account")}
      onSubmit={onSubmit}
      submitLabel={submitting ? t("Creating account…") : t("Create account")}
      submitting={submitting}
      error={errorMessage}
      footer={
        <LinkButton variant="ghost" to={loginHref}>{t("Sign in instead")}</LinkButton>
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
            autoComplete="new-password"
            required
          />
        </Field>
      </FieldGrid>
    </AuthCard>
  )
}

export default SignupPage
