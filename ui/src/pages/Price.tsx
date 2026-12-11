import { formatPrice } from "../app/format"
import { usePrivacy } from "../app/privacy"
import { Amount } from "../components/ui/Amount"

export function Price({ micros, currency }: { micros: number; currency?: string }) {
  const hidden = usePrivacy()
  return hidden ? <Amount cents={0} /> : <>{formatPrice(micros, currency)}</>
}
