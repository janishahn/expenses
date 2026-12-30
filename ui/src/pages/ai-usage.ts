import { language, t } from "../i18n/messages"
import { useSearchParams } from "react-router-dom"
import type { AIFeature } from "../app/auth-context"

export const FEATURE_NAMES: Record<AIFeature, string> = {
  spending_chat: t("Assistant"),
  chat_titles: t("Chat titles"),
  transaction_triage: t("Categorization suggestions"),
  rule_mining: t("Rule suggestions"),
  receipt_items: t("Receipt items"),
}

export type UsageScope = { feature: AIFeature; backend: string | null; model: string }

export function useUsageScope(): UsageScope | null {
  const [params] = useSearchParams()
  const feature = params.get("feature")
  const model = params.get("model")
  if (!model || !feature || !(feature in FEATURE_NAMES)) return null
  return { feature: feature as AIFeature, backend: params.get("backend"), model }
}

export function featurePhrase(feature: AIFeature): string {
  return language === "de" || feature === "spending_chat" ? FEATURE_NAMES[feature] : FEATURE_NAMES[feature].toLowerCase()
}

export function usageScopeTitle(scope: UsageScope): string {
  return t("{model} for {feature}", { model: scope.model, feature: featurePhrase(scope.feature) })
}
