import { t } from "../i18n/messages"
import { useQuery } from "@tanstack/react-query"
import { DotsThreeIcon } from "@phosphor-icons/react/DotsThree"
import { useNavigate, useParams } from "react-router-dom"
import { apiFetch } from "../app/api"
import type { CategorySummary } from "../app/api-types"
import { IconButton } from "../components/ui/Button"
import { useIsDesktop } from "../components/ui/layout-state"
import { Menu } from "../components/ui/Menu"
import { Panel, PanelError, PanelLoading } from "../components/ui/Panel"
import { FullView, PeekSection } from "../components/ui/Peek"
import { ruleLabel, type RecurringResponse, type RecurringRule } from "./recurring-rule"
import { RuleCost, RuleHead, RuleMenuItems, RulePosted, RuleProperties, RuleUpcoming } from "./RecurringRuleRecord"
import { useRuleRecord } from "./recurring-record"

const PARENTS = [{ label: t("Recurring"), to: "/recurring" }]

// The rule's peek at page width: name, amount, Cost, Upcoming, and every posted transaction on
// the left, the editable properties on the right. Mobile keeps the peek's order in one column.
function RecurringOccurrencesPage() {
  const { ruleId } = useParams()
  const { data, isLoading, error } = useQuery({
    queryKey: ["recurring"],
    queryFn: () => apiFetch<RecurringResponse>("/api/recurring"),
  })

  if (isLoading) return <PanelLoading title={t("Recurring rule")} parents={PARENTS} label={t("Loading rule…")} />
  if (error || !data) return <PanelError title={t("Recurring rule")} parents={PARENTS} message={t("Unable to load the rule.")} />
  const rule = data.rules.find((entry) => entry.id === Number(ruleId))
  if (!rule) {
    return (
      <PanelError
        title={t("Recurring rule")}
        parents={PARENTS}
        message={t("Rule not found.")}
        returnTo={{ label: t("Back to recurring"), to: "/recurring" }}
      />
    )
  }
  return <RuleFullView key={rule.id} rule={rule} categories={data.categories} />
}

function RuleFullView({ rule: stored, categories }: { rule: RecurringRule; categories: CategorySummary[] }) {
  const navigate = useNavigate()
  const isDesktop = useIsDesktop()
  const record = useRuleRecord(stored)
  const rule = record.view
  const properties = <RuleProperties record={record} categories={categories} />

  return (
    <Panel
      title={ruleLabel(rule)}
      parents={PARENTS}
      layout="fill"
      actions={
        <Menu label={t("More actions")} trigger={<IconButton icon={DotsThreeIcon} label={t("More actions")} />}>
          <RuleMenuItems rule={rule} onDeleted={() => navigate("/recurring", { replace: true })} />
        </Menu>
      }
    >
      <FullView
        main={
          <>
            <RuleHead record={record} />
            {isDesktop ? null : properties}
            <RuleCost rule={rule} />
            <RuleUpcoming rule={rule} />
            <RulePosted rule={rule} />
          </>
        }
        side={isDesktop ? <PeekSection title={t("Settings")}>{properties}</PeekSection> : undefined}
      />
    </Panel>
  )
}

export default RecurringOccurrencesPage
