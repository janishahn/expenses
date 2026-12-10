import { formatPrice } from "../app/format"
import { usePrivacy } from "../app/privacy"
import { Amount } from "../components/ui/Amount"

// A price per share on screen. Privacy mode hides it like an amount, with the same blurred
// placeholder; strings such as accessible names use formatPricePrivate.
export function Price({ micros, currency }: { micros: number; currency?: string }) {
  const hidden = usePrivacy()
  return hidden ? <Amount cents={0} /> : <>{formatPrice(micros, currency)}</>
}
