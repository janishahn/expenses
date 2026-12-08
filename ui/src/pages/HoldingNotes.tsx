import { useState } from "react"
import { getApiErrorMessage } from "../app/api"
import type { PortfolioInstrument } from "../app/api-types"
import { formatPercent, formatRate } from "../app/format"
import { decimalUnitsInput, parseScaled } from "../app/portfolio"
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
import { TERMS } from "../app/terms"
import { InlineText, Property, PropertyButton } from "../components/ui/PropertyList"

const NO_TAG = ""
const DEFAULT_TYPE = "default"
// Kinds that charge a yearly expense ratio.
const TER_KINDS = new Set<PortfolioInstrument["kind"]>(["etf", "fund", "etc"])

// The security's tag, for a fund its fund type, and for a fund, ETF or ETC its TER: properties for the
// Security card's list.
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
    update.mutate({ [field]: value }, { onError: (failure) => setError({ field, message: getApiErrorMessage(failure, "Unable to save.") }) })
  }
  const tags = [...new Set([...(all.data?.settings ?? []).map((entry) => entry.tag), ...(targets.data?.targets ?? []).map((entry) => entry.tag)])]
    .filter((name): name is string => Boolean(name))
    .sort((a, b) => a.localeCompare(b))
  const tagOptions: ComboboxOption<string>[] = [
    ...(tag ? [{ value: NO_TAG, label: "No tag" }] : []),
    ...tags.map((name) => ({ value: name, label: name })),
  ]
  const isEtf = instrument.kind === "etf"
  const typeOptions: ComboboxOption<string>[] = [
    { value: DEFAULT_TYPE, label: isEtf ? "Equity fund, as an ETF" : "Not a fund" },
    ...FUND_TYPES.map((entry) => ({ value: entry.value, label: entry.label, end: formatPercent(entry.exempt) })),
  ]
  return (
    <>
      <Property label="Tag" editable error={error?.field === "tag" ? error.message : null}>
        <Combobox
          label="Tag"
          trigger={<PropertyButton empty={!tag}>{tag ?? "None"}</PropertyButton>}
          options={tagOptions}
          selected={tag ? [tag] : []}
          placeholder="Tag"
          onSelect={(value) => save("tag", value === NO_TAG ? null : value)}
          onCreate={(name) => save("tag", name)}
        />
      </Property>
      {holdsFundType(instrument) || fundType ? (
        <Property label="Fund type" definition={TERMS["Fund type"]} editable error={error?.field === "fund_type" ? error.message : null}>
          <Combobox
            label="Fund type"
            trigger={
              <PropertyButton empty={!fundType && !isEtf}>
                {fundType ? fundTypeLabel(fundType) : isEtf ? "Equity fund" : "None"}
              </PropertyButton>
            }
            options={typeOptions}
            selected={[fundType ?? DEFAULT_TYPE]}
            onSelect={(value) => save("fund_type", value === DEFAULT_TYPE ? null : value)}
          />
        </Property>
      ) : null}
      {TER_KINDS.has(instrument.kind) ? <TerProperty instrumentId={instrument.id} /> : null}
    </>
  )
}

// A fund's yearly expense ratio, entered by hand as a percent with up to three decimals.
function TerProperty({ instrumentId }: { instrumentId: number }) {
  const settings = useInstrumentSettings(instrumentId)
  const update = useUpdateInstrumentSettings(instrumentId)
  const [error, setError] = useState<string | null>(null)
  const ter = settings.data?.ter_e5 ?? null
  // Stored in hundred-thousandths: "0,12" is 120.
  const save = async (text: string) => {
    const typed = text.replace("%", "").trim()
    const value = typed ? parseScaled(typed, 3) : null
    if (typed && (value === null || value > 100_000)) {
      setError("Enter a percent with up to three decimals.")
      return false
    }
    setError(null)
    try {
      await update.mutateAsync({ ter_e5: value })
      return true
    } catch (failure) {
      setError(getApiErrorMessage(failure, "Unable to save."))
      return false
    }
  }
  return (
    <Property label="TER" definition={TERMS.TER} editable>
      <InlineText
        label="TER"
        inputMode="decimal"
        value={ter === null ? "" : decimalUnitsInput(ter, 3)}
        display={ter === null ? undefined : formatRate(ter / 100_000)}
        placeholder="None"
        error={error}
        onCancel={() => setError(null)}
        onSave={save}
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
          setError(getApiErrorMessage(failure, "Unable to save notes."))
          return false
        }
      }}
    />
  )
}
