import "../css/app.css"
import "../vendor/regent_ui/confirm.mjs"
import "../vendor/regent_ui/discussion.mjs"
import "../vendor/regent_ui/pill_select.mjs"
import "../vendor/regent_ui/tip.mjs"

import {Socket} from "phoenix"
import {LiveSocket} from "phoenix_live_view"
import {hooks as colocatedHooks} from "phoenix-colocated/uplift_factory"

import {composeHooks, type Hook} from "./hook_composition"
import {
  browserCsrfToken,
  holdAdoptionWhileLeaving,
  holdSocketDuringCookieRotation,
  installAccountAuthLazyLoader,
  installCrossTabCsrf,
  retireRefusedSession,
  type PinnedSocket,
} from "./auth_lazy"
import {
  brandForShellApp,
  reconcileShellState,
  shellDestinationChanged,
  type ShellState,
} from "./shell_state"
import {arriveAt, installShellPanels} from "./shell_panels"
import {AccountPicture} from "./hooks/account_picture"
import {Datascape} from "./hooks/datascape"
import {HolographicCard} from "./hooks/holographic_card"
import {InfoDialog} from "./hooks/info_dialog"
import {MotionChart} from "./hooks/motion/chart"
import {MotionCrumbs} from "./hooks/motion/crumbs"
import {MotionActivity, MotionCount, MotionList, MotionRefusal} from "./hooks/motion/moments"
import {MotionCascade, MotionTabs, ShellViews} from "./hooks/motion/reveals"
import {MotionPanels} from "./hooks/motion/slides"
import {MotionTravel} from "./hooks/motion/travel"
import {OnchainSteps} from "./hooks/onchain_steps"
import {MenuAgents} from "./hooks/menu_agents"
import {PublicName} from "./hooks/public_name"
import {ProductsMenu} from "./hooks/products_menu"
import {ThemeSwitch} from "./hooks/theme_switch"
import {Conversation} from "./hooks/conversation"
import {VerifiedConnections} from "./hooks/verified_connections"
import {mountMotion} from "./motion"
import {installAgentMessage} from "./agent_message"
import {installAgentTools} from "./agent_tools"
import {installCopyButtons} from "./copy_buttons"
import {reconnectAfterMs, rejoinAfterMs} from "./reconnect"
import {installVisitLog} from "./visit_log"
import {syncTheme} from "./theme"

// First, so an error anywhere below is reported too.
installVisitLog()

type ShellHook = Hook & {
  el: HTMLElement
  cleanup?: () => void
  syncPanels?: () => void
  shellState?: ShellState
  restoreState?: () => void
}

let cachedShellState: ShellState | undefined

// Live navigation keeps the document, so each page restates its theme
// (theme.ts); every theme switch follows what it shows.
window.addEventListener("phx:page-loading-stop", syncTheme)
window.addEventListener("popstate", syncTheme)
window.addEventListener("pageshow", syncTheme)

// Only a browser with its own agent loads the site's tools.
const toolStatus = document.documentElement.dataset
if ("modelContext" in document) void import("./public_tools").then(tools => tools.installPublicTools())
else toolStatus.webmcpStatus = "unsupported"

// The element the address's #fragment names, such as the Account page's pairing box.
const hashTarget = () => {
  const id = decodeURIComponent(window.location.hash.slice(1))
  return id ? document.getElementById(id) : null
}

const shellBehavior: Hook = {
  mounted(this: ShellHook) {
    const shell = this.el
    const root = document.documentElement

    const initialState: ShellState = {
      routeId: shell.dataset.routeId ?? "",
      destination: shell.dataset.destination ?? "",
      menuOpen: shell.dataset.menuOpen === "true",
    }
    root.dataset.brand = brandForShellApp(shell.dataset.app)
    this.shellState = cachedShellState
      ? reconcileShellState(cachedShellState, initialState)
      : initialState

    const menuButton = () =>
      shell.querySelector<HTMLButtonElement>("#mobile-menu-button")
    const drawer = () => shell.querySelector<HTMLElement>("#shell-drawer")
    const scroller = () => shell.querySelector<HTMLElement>("#app-shell-scroller")
    // What the phone menu covers: the page and its bottom bar.
    const pageBehind = () =>
      shell.querySelectorAll<HTMLElement>("#app-shell-scroller, #shell-footer")
    const menuScrim = () =>
      shell.querySelector<HTMLButtonElement>("[data-shell-menu-scrim]")
    const menuFocusables = () =>
      Array.from(
        drawer()?.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ) ?? [],
      ).filter(element => !element.hidden && !element.inert)

    const syncMenuAccessibility = (focusMenu = false, restoreFocus = false) => {
      const menuOpen = this.shellState?.menuOpen === true
      const currentScrim = menuScrim()
      const currentDrawer = drawer()
      pageBehind().forEach(behind => {
        behind.inert = menuOpen
      })
      if (currentScrim) currentScrim.hidden = !menuOpen
      // Open on a phone, the drawer is a modal menu over the page; otherwise it is
      // the page's own rail and list.
      if (currentDrawer && menuOpen) {
        currentDrawer.setAttribute("role", "dialog")
        currentDrawer.setAttribute("aria-modal", "true")
        currentDrawer.setAttribute("aria-label", "Menu")
      } else if (currentDrawer) {
        currentDrawer.removeAttribute("role")
        currentDrawer.removeAttribute("aria-modal")
        currentDrawer.removeAttribute("aria-label")
      }

      if (focusMenu && menuOpen) {
        const [first] = menuFocusables()
        ;(first ?? drawer())?.focus()
      }

      if (restoreFocus && !menuOpen) menuButton()?.focus()
    }

    const closeMenu = (restoreFocus = true) => {
      if (this.shellState) this.shellState.menuOpen = false
      this.restoreState?.()
      syncMenuAccessibility(false, restoreFocus)
    }

    this.restoreState = () => {
      const state = this.shellState
      if (!state) return

      shell.dataset.menuOpen = String(state.menuOpen)
      cachedShellState = state
      menuButton()?.setAttribute("aria-expanded", String(state.menuOpen))
      syncMenuAccessibility()
    }

    const onClick = (event: Event) => {
      const target = event.target instanceof Element ? event.target : null

      if (target?.closest("#mobile-menu-button")) {
        if (this.shellState) this.shellState.menuOpen = !this.shellState.menuOpen
        this.restoreState?.()
        syncMenuAccessibility(this.shellState?.menuOpen === true, true)
      }

      if (target?.closest("[data-shell-menu-scrim], [data-shell-menu-close]")) {
        closeMenu()
      }

      if (target?.closest("#shell-drawer a")) closeMenu()
    }

    const onKeydown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && shell.dataset.menuOpen === "true") {
        event.preventDefault()
        closeMenu()
        return
      }

      if (event.key === "Tab" && shell.dataset.menuOpen === "true") {
        const focusables = menuFocusables()
        const first = focusables.at(0)
        const last = focusables.at(-1)
        const currentDrawer = drawer()

        if (!first || !last) {
          event.preventDefault()
          currentDrawer?.focus()
        } else if (!currentDrawer?.contains(document.activeElement)) {
          event.preventDefault()
          ;(event.shiftKey ? last : first).focus()
        } else if (event.shiftKey && document.activeElement === first) {
          event.preventDefault()
          last.focus()
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault()
          first.focus()
        }
        return
      }

      // An open account or apps menu takes Escape itself, before any section behind it.
      // Otherwise Escape closes the last open section a person can see, inside the open
      // window when one is open; a window with none open inside closes itself.
      if (event.key === "Escape" && !shell.querySelector(":popover-open")) {
        const layer = [...shell.querySelectorAll<HTMLDialogElement>("dialog:modal")].at(-1) ?? shell
        const openDetails = [...layer.querySelectorAll<HTMLDetailsElement>("details[open]")]
          .filter(details => details.checkVisibility())
          .at(-1)

        if (openDetails) {
          openDetails.removeAttribute("open")
          openDetails.querySelector<HTMLElement>("summary")?.focus()
          event.preventDefault()
          return
        }
      }

    }

    const onHistoryNavigation = () => {
      scroller()?.scrollTo({top: 0})
    }

    // LiveView records a new address only once its page is drawn, so what a
    // #fragment names is reached here, after the page has started at its top.
    const onNavigate = () => {
      const named = hashTarget()
      if (named) arriveAt(named)
    }

    // The menu exists only on a phone, so a screen that widens past one closes it.
    const wideScreen = window.matchMedia("(min-width: 48rem)")
    const onWideScreen = () => {
      if (wideScreen.matches && this.shellState?.menuOpen) closeMenu(false)
    }

    shell.addEventListener("click", onClick)
    shell.addEventListener("keydown", onKeydown)
    window.addEventListener("popstate", onHistoryNavigation)
    window.addEventListener("phx:navigate", onNavigate)
    wideScreen.addEventListener("change", onWideScreen)
    const panels = installShellPanels(shell)
    this.syncPanels = panels.sync
    this.restoreState()
    // A page opened at a #fragment starts at what it names, otherwise at its top.
    const opened = hashTarget()
    if (opened) arriveAt(opened)
    else scroller()?.scrollTo({top: 0})
    shell.dataset.behaviorReady = "true"

    this.cleanup = () => {
      closeMenu(false)
      panels.cleanup()
      shell.removeEventListener("click", onClick)
      shell.removeEventListener("keydown", onKeydown)
      window.removeEventListener("popstate", onHistoryNavigation)
      window.removeEventListener("phx:navigate", onNavigate)
      wideScreen.removeEventListener("change", onWideScreen)
    }
  },

  updated(this: ShellHook) {
    document.documentElement.dataset.brand = brandForShellApp(this.el.dataset.app)
    const incoming = {
      routeId: this.el.dataset.routeId ?? "",
      destination: this.el.dataset.destination ?? "",
    }

    const menuWasOpen = this.shellState?.menuOpen === true
    const shouldScroll = this.shellState
      ? shellDestinationChanged(this.shellState, incoming)
      : false
    if (this.shellState) {
      this.shellState = reconcileShellState(this.shellState, incoming)
    }
    this.restoreState?.()
    this.syncPanels?.()
    if (menuWasOpen && this.shellState?.menuOpen === false) {
      this.el.querySelector<HTMLButtonElement>("#mobile-menu-button")?.focus()
    }
    this.el.dataset.behaviorReady = "true"
    // A new page starts at its top, with focus on its heading, so a screen
    // reader announces where the person has arrived.
    if (shouldScroll) {
      this.el.querySelector<HTMLElement>("#app-shell-scroller")?.scrollTo({top: 0})
      this.el.querySelector<HTMLElement>("#route-content h1")?.focus({preventScroll: true})
    }
  },

  destroyed(this: ShellHook) {
    this.cleanup?.()
  },
}

// Design composes presentation behavior here; the Ash-owned behavior remains first.
const showcaseHooks = window.location.pathname.startsWith("/showcase")
  ? (await import("./showcase")).hooks : {}
const labHooks = window.location.pathname === "/animations"
  ? (await import("./motion_lab")).hooks : {}
// Every lab page shares one live session, so each lab page can be reached from any of them.
const [buttonHooks, labPageHooks] = window.location.pathname.startsWith("/animations")
  ? (await Promise.all([import("./site_buttons_lab"), import("./lab_pages")])).map(lab => lab.hooks)
  : [{}, {}]
const hooks = {
  ...showcaseHooks,
  ...labHooks,
  ...buttonHooks,
  ...labPageHooks,
  ...colocatedHooks,
  AccountPicture,
  Datascape,
  HolographicCard,
  InfoDialog,
  MotionActivity,
  MotionCascade,
  MotionChart,
  MotionCount,
  MotionCrumbs,
  MotionList,
  MotionPanels,
  ProductsMenu,
  MotionRefusal,
  MotionTabs,
  MotionTravel,
  OnchainSteps,
  MenuAgents,
  PublicName,
  Conversation,
  ShellBehavior: composeHooks(shellBehavior, ShellViews),
  ThemeSwitch,
  VerifiedConnections,
}
if (!browserCsrfToken()) throw new Error("Missing CSRF token")

// Sign in and refresh renew the session and rotate its CSRF state, so every
// connection and reconnection reads the token the browser holds now.
const liveSocket = new LiveSocket("/live", Socket, {
  params: () => ({_csrf_token: browserCsrfToken()}),
  reconnectAfterMs,
  rejoinAfterMs,
  hooks,
  dom: {
    // Every dialog is opened by the page's own script and the server never renders
    // `open`, so a dialog open in the browser stays open through each patch. The
    // first patch after joining counts too: a press made before the page joined
    // keeps its dialog open.
    onBeforeElUpdated(from: Element, to: Element) {
      if (from instanceof HTMLDialogElement && from.open) to.setAttribute("open", "")
    },
  },
})

// Installed before the first connect, so even the page's opening attempt is
// subject to the barrier. `types.d.ts` describes only the LiveSocket surface
// this application calls, so the transport entry point is named at the cast.
holdSocketDuringCookieRotation(liveSocket.getSocket() as PinnedSocket)
holdAdoptionWhileLeaving()
// Started before the first connect, so a page rendered for a refused cookie
// holds its socket until that cookie is retired.
void retireRefusedSession()
liveSocket.connect()
installAccountAuthLazyLoader()
installCrossTabCsrf()
installCopyButtons()
installAgentMessage()
installAgentTools()
mountMotion(document)
window.liveSocket = liveSocket
