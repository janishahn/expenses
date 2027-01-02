import type { ComponentProps } from "react"
import { useLocation, useNavigate } from "react-router-dom"
import { useIsDesktop } from "../components/ui/layout-state"
import { MenuItem } from "../components/ui/Menu"
import { PORTFOLIO, PORTFOLIO_ITEMS, navHref, portfolioPage } from "../components/ui/nav"
import { Panel } from "../components/ui/Panel"
import { t } from "../i18n/messages"

export function PortfolioPanel(props: ComponentProps<typeof Panel>) {
  const isDesktop = useIsDesktop()
  const navigate = useNavigate()
  const { pathname, search } = useLocation()
  const current = portfolioPage(pathname)
  const titleMenu = {
    label: t("{title} sections", { title: t("Portfolio") }),
    items: PORTFOLIO_ITEMS.map((item) => (
      <MenuItem key={item.to} icon={item.icon} checked={item === current} onSelect={() => navigate(navHref(item, search))}>
        {item.to === PORTFOLIO ? t("Overview") : item.label}
      </MenuItem>
    )),
  }
  return <Panel {...props} titleMenu={isDesktop ? undefined : titleMenu} />
}
