import { t } from "../i18n/messages"
import { useState } from "react"
import { getApiErrorMessage } from "../app/api"
import type { PortfolioInstrument } from "../app/api-types"
import {
  useAllInstrumentSettings,
  useInstrumentSettings,
  useTagTargets,
  useUpdateInstrumentSettings,
} from "../app/portfolio-reports"
import { Combobox, type ComboboxOption } from "../components/ui/Combobox"
import { Notes } from "../components/ui/Notes"
import { Property, PropertyButton } from "../components/ui/PropertyList"

const NO_TAG = ""

// The security's tag, a property for the Security card's list.
export function HoldingTagProperties({ instrument }: { instrument: PortfolioInstrument }) {
  const settings = useInstrumentSettings(instrument.id)
  const all = useAllInstrumentSettings()
  const targets = useTagTargets()
  const update = useUpdateInstrumentSettings(instrument.id)
  const [error, setError] = useState<string | null>(null)
  const tag = settings.data?.tag ?? null
  const save = (value: string | null) => {
    setError(null)
    update.mutate({ tag: value }, { onError: (failure) => setError(getApiErrorMessage(failure, t("Unable to save."))) })
  }
  const tags = [...new Set([...(all.data?.settings ?? []).map((entry) => entry.tag), ...(targets.data?.targets ?? []).map((entry) => entry.tag)])]
    .filter((name): name is string => Boolean(name))
    .sort((a, b) => a.localeCompare(b))
  const tagOptions: ComboboxOption<string>[] = [
    ...(tag ? [{ value: NO_TAG, label: t("No tag") }] : []),
    ...tags.map((name) => ({ value: name, label: name })),
  ]
  return (
    <Property label={t("Tag")} editable error={error}>
      <Combobox
        label={t("Tag")}
        trigger={<PropertyButton empty={!tag}>{tag ?? t("None")}</PropertyButton>}
        options={tagOptions}
        selected={tag ? [tag] : []}
        placeholder={t("Tag")}
        onSelect={(value) => save(value === NO_TAG ? null : value)}
        onCreate={(name) => save(name)}
      />
    </Property>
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
