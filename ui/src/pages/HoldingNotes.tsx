import { t } from "../i18n/messages"
import { useState } from "react"
import { getApiErrorMessage } from "../app/api"
import type { PortfolioInstrument } from "../app/api-types"
import { formatPercent } from "../app/format"
import {
  FUND_TYPES,
  fundTypeLabel,
  holdsFundType,
  useAllInstrumentSettings,
  useInstrumentSettings,
  useTagTargets,
  useUpdateInstrumentSettings,
} from "../app/portfolio-reports"
import { Combobox, type ComboboxOption } from "../components/ui/Combobox"
import { Notes } from "../components/ui/Notes"
import { term } from "../app/terms"
import { Property, PropertyButton } from "../components/ui/PropertyList"

const NO_TAG = ""
const DEFAULT_TYPE = "default"

// The security's tag and, for a fund, its fund type: two properties for the Security card's list.
export function HoldingTagProperties({ instrument }: { instrument: PortfolioInstrument }) {
  const settings = useInstrumentSettings(instrument.id)
  const all = useAllInstrumentSettings()
  const targets = useTagTargets()
  const update = useUpdateInstrumentSettings(instrument.id)
  const [error, setError] = useState<{ field: "tag" | "fund_type"; message: string } | null>(null)
  const tag = settings.data?.tag ?? null
  const fundType = settings.data?.fund_type ?? null
  const save = (field: "tag" | "fund_type", value: string | null) => {
    setError(null)
    update.mutate({ [field]: value }, { onError: (failure) => setError({ field, message: getApiErrorMessage(failure, t("Unable to save.")) }) })
  }
  const tags = [...new Set([...(all.data?.settings ?? []).map((entry) => entry.tag), ...(targets.data?.targets ?? []).map((entry) => entry.tag)])]
    .filter((name): name is string => Boolean(name))
    .sort((a, b) => a.localeCompare(b))
  const tagOptions: ComboboxOption<string>[] = [
    ...(tag ? [{ value: NO_TAG, label: t("No tag") }] : []),
    ...tags.map((name) => ({ value: name, label: name })),
  ]
  const isEtf = instrument.kind === "etf"
  const typeOptions: ComboboxOption<string>[] = [
    { value: DEFAULT_TYPE, label: isEtf ? t("Equity fund, as an ETF") : t("Not a fund") },
    ...FUND_TYPES.map((entry) => ({ value: entry.value, label: entry.label, end: formatPercent(entry.exempt) })),
  ]
  return (
    <>
      <Property label={t("Tag")} editable error={error?.field === "tag" ? error.message : null}>
        <Combobox
          label={t("Tag")}
          trigger={<PropertyButton empty={!tag}>{tag ?? t("None")}</PropertyButton>}
          options={tagOptions}
          selected={tag ? [tag] : []}
          placeholder={t("Tag")}
          onSelect={(value) => save("tag", value === NO_TAG ? null : value)}
          onCreate={(name) => save("tag", name)}
        />
      </Property>
      {holdsFundType(instrument) || fundType ? (
        <Property {...term("Fund type")} editable error={error?.field === "fund_type" ? error.message : null}>
          <Combobox
            label={t("Fund type")}
            trigger={
              <PropertyButton empty={!fundType && !isEtf}>
                {fundType ? fundTypeLabel(fundType) : isEtf ? t("Equity fund") : t("None")}
              </PropertyButton>
            }
            options={typeOptions}
            selected={[fundType ?? DEFAULT_TYPE]}
            onSelect={(value) => save("fund_type", value === DEFAULT_TYPE ? null : value)}
          />
        </Property>
      ) : null}
    </>
  )
}

// The security's own notes, below the Security card's properties.
export function HoldingNotes({ instrumentId }: { instrumentId: number }) {
  const settings = useInstrumentSettings(instrumentId)
  const update = useUpdateInstrumentSettings(instrumentId)
  const [error, setError] = useState<string | null>(null)
  return (
    <Notes
      value={settings.data?.note ?? ""}
      error={error}
      onSave={async (next) => {
        setError(null)
        try {
          await update.mutateAsync({ note: next || null })
          return true
        } catch (failure) {
          setError(getApiErrorMessage(failure, t("Unable to save notes.")))
          return false
        }
      }}
    />
  )
}
