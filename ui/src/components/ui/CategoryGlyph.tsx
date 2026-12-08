import type { Icon } from "@phosphor-icons/react"
import { BriefcaseIcon } from "@phosphor-icons/react/Briefcase"
import { BuildingsIcon } from "@phosphor-icons/react/Buildings"
import { CoinIcon } from "@phosphor-icons/react/Coin"
import { CubeIcon } from "@phosphor-icons/react/Cube"
import { QuestionIcon } from "@phosphor-icons/react/Question"
import { StackIcon } from "@phosphor-icons/react/Stack"
import clsx from "clsx"
import type { PortfolioInstrument } from "../../app/api-types"
import { instrumentSlot } from "../../app/portfolio"
import { CategoryIconSvg } from "../CategoryIcon"
import s from "./kit.module.css"
import { categoryColor } from "./tokens"
import { Tooltip } from "./Tooltip"

export function CategoryGlyph({
  color,
  icon,
  name,
  inline = false,
}: {
  // The category's stored palette slot; none is Other.
  color: number | null | undefined
  icon: string | null | undefined
  name: string | null | undefined
  // Inline glyphs sit before text in cells, pills, and tags.
  inline?: boolean
}) {
  return (
    <span aria-hidden="true" className={clsx(s.glyph, inline && s.glyphInline)} style={{ color: categoryColor(color) }}>
      <CategoryIconSvg icon={icon ?? null} label={name} />
    </span>
  )
}

// A faint glyph for rows that stand for an action or kind rather than a category.
// With a label, the glyph names a state, such as a bank row's outcome, and shows it as a tooltip.
export function IconGlyph({ icon: IconComponent, label }: { icon: Icon; label?: string }) {
  if (!label)
    return (
      <span aria-hidden="true" className={clsx(s.glyph, s.faint)}>
        <IconComponent />
      </span>
    )
  return (
    <Tooltip label={label}>
      <span role="img" aria-label={label} className={clsx(s.glyph, s.faint)}>
        <IconComponent aria-hidden="true" />
      </span>
    </Tooltip>
  )
}

// The glyph of a row that has no category or suggestion yet.
export function UnknownGlyph() {
  return <IconGlyph icon={QuestionIcon} />
}

const KIND_ICON: Record<NonNullable<PortfolioInstrument["kind"]>, Icon> = {
  stock: BuildingsIcon,
  etf: StackIcon,
  fund: BriefcaseIcon,
  etc: CubeIcon,
  other: CoinIcon,
}

// A security's glyph: its company logo when the server has one, else its kind's icon in the
// security's palette slot. Unknown kinds (before symbol lookup) show a coin.
export function InstrumentGlyph({ instrument }: { instrument: Pick<PortfolioInstrument, "id" | "kind" | "has_logo"> }) {
  if (instrument.has_logo) {
    return (
      <span aria-hidden="true" className={s.glyph}>
        <img className={s.logo} src={`/api/portfolio/instruments/${instrument.id}/logo`} alt="" />
      </span>
    )
  }
  const IconComponent = KIND_ICON[instrument.kind ?? "other"]
  return (
    <span aria-hidden="true" className={s.glyph} style={{ color: categoryColor(instrumentSlot(instrument)) }}>
      <IconComponent />
    </span>
  )
}
