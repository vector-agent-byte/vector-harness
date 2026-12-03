import { useEffect, useState } from "react"
import "./App.css"
import "./SidebarBrand.css"
import DeepResearch from "./DeepResearch.tsx"
import SelfModeling from "./SelfModeling.tsx"
import HomePage from "./HomePage.tsx"
import { DEFAULT_VISIBILITY, loadVisibilityCache, normalizeAppView, saveVisibilityCache, workspaceEntries } from "./appViews.ts"
import type { AppView, ViewVisibility } from "./appViews.ts"
import { AgentWorkspace } from "./features/agent/AgentWorkspace.tsx"
import { useAgentWorkspace } from "./features/agent/useAgentWorkspace.ts"
import ConfigurationPage from "./features/configuration/ConfigurationPage.tsx"
import { configurationRequests } from "./features/configuration/api.ts"

export default function App() {
  const [visibility, setVisibility] = useState<ViewVisibility | null>(loadVisibilityCache)
  const [appView, setAppView] = useState<AppView>(() => {
    const saved = localStorage.getItem("vh-app-view")
    return normalizeAppView(saved)
  })
  const [tooltipDismissed, setTooltipDismissed] = useState(false)
  const [configurationDirty, setConfigurationDirty] = useState(false)
  const [configurationSaving, setConfigurationSaving] = useState(false)
  const agent = useAgentWorkspace(appView)
  const { sessions, runningIds, listReady, selectSession } = agent.session
  const { workdir } = agent.files
  useEffect(() => {
    localStorage.setItem("vh-app-view", appView)
  }, [appView])

  useEffect(() => {
    let active = true
    void configurationRequests.load().then(configuration => {
      if (!active) return
      const next: ViewVisibility = {
        agent: configuration.visibility_agent,
        deepresearch: configuration.visibility_deepresearch,
        modeling: configuration.visibility_modeling,
        configuration: configuration.visibility_configuration,
      }
      saveVisibilityCache(next)
      setVisibility(next)
      setAppView(current => current !== "home" && !next[current] ? "home" : current)
    }).catch(() => {
      if (!active) return
      setVisibility(current => current ?? { ...DEFAULT_VISIBILITY })
    })
    return () => { active = false }
  }, [])

  useEffect(() => {
    const dismissTooltip = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") setTooltipDismissed(true)
    }
    window.addEventListener("keydown", dismissTooltip)
    return () => window.removeEventListener("keydown", dismissTooltip)
  }, [])

  const visibleEntries = visibility ? workspaceEntries.filter(entry => visibility[entry.id]) : []

  function navigate(view: AppView) {
    if (view === appView) return
    if (view !== "home" && (!visibility || !visibility[view])) return
    if (appView === "configuration") {
      if (configurationSaving) return
      if (configurationDirty && !window.confirm("配置尚未保存，确定放弃修改并离开吗？")) return
    }
    setAppView(view)
  }

  return (
    <div className="app">
      {/* Activity bar — far-left icon strip */}
      <div className="activity-bar">
        <button type="button" className={`activity-logo ${appView === "home" ? "is-active" : ""}`} title="返回首页" aria-label="返回首页" aria-current={appView === "home" ? "page" : undefined} onClick={() => navigate("home")}>
          <svg aria-hidden="true" viewBox="0 0 48 46" fill="none" xmlns="http://www.w3.org/2000/svg">
            <path fill="currentColor" d="M25.946 44.938c-.664.845-2.021.375-2.021-.698V33.937a2.26 2.26 0 0 0-2.262-2.262H10.287c-.92 0-1.456-1.04-.92-1.788l7.48-10.471c1.07-1.497 0-3.578-1.842-3.578H1.237c-.92 0-1.456-1.04-.92-1.788L10.013.474c.214-.297.556-.474.92-.474h28.894c.92 0 1.456 1.04.92 1.788l-7.48 10.471c-1.07 1.498 0 3.579 1.842 3.579h11.377c.943 0 1.473 1.088.89 1.83L25.947 44.94z"/>
          </svg>
        </button>
        <nav className="activity-nav" aria-label="视图切换">
          {visibleEntries.map(entry => <div className="activity-nav-entry" key={entry.id} data-tooltip-dismissed={tooltipDismissed} onMouseEnter={() => setTooltipDismissed(false)} onFocus={() => setTooltipDismissed(false)}>
            <button type="button" className={appView === entry.id ? "activity-item is-active" : "activity-item"} aria-label={entry.title} aria-describedby={`activity-description-${entry.id}`} aria-current={appView === entry.id ? "page" : undefined} onClick={() => navigate(entry.id)}>{entry.title}</button>
            <span className="activity-tooltip" id={`activity-description-${entry.id}`} role="tooltip"><strong>{entry.title}</strong><span>{entry.description}</span></span>
          </div>)}
        </nav>
        {visibility?.configuration ? (
        <button type="button" className={`activity-item activity-configuration${appView === "configuration" ? " is-active" : ""}`} aria-label="配置" title="配置" aria-current={appView === "configuration" ? "page" : undefined} onClick={() => navigate("configuration")}>
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m9 3-.6 2.4-2 .9L4 5.6 2 9l1.8 1.7v2.6L2 15l2 3.4 2.4-.7 2 .9L9 21h6l.6-2.4 2-.9 2.4.7 2-3.4-1.8-1.7v-2.6L22 9l-2-3.4-2.4.7-2-.9L15 3z"/><circle cx="12" cy="12" r="3"/></svg>
          <span>配置</span>
        </button>
        ) : null}
      </div>

      {visibility ? <>
        <div style={{ display: appView === "modeling" ? "flex" : "none", flex: 1, minWidth: 0, minHeight: 0 }}>
          <SelfModeling />
        </div>
        <div style={{ display: appView === "deepresearch" ? "flex" : "none", flex: 1, minWidth: 0, minHeight: 0 }}>
          <DeepResearch />
        </div>
        {appView === "home" ? <HomePage onNavigate={navigate} onOpenSession={id => { navigate("agent"); void selectSession(id) }} sessions={sessions} runningIds={runningIds} listReady={listReady} workdir={workdir} visibility={visibility} /> : appView === "agent" ? <AgentWorkspace agent={agent} /> : null}
        {appView === "configuration" ? <ConfigurationPage onDirtyChange={setConfigurationDirty} onSavingChange={setConfigurationSaving} onSaved={configuration => {
          const next: ViewVisibility = {
            agent: configuration.visibility_agent,
            deepresearch: configuration.visibility_deepresearch,
            modeling: configuration.visibility_modeling,
            configuration: configuration.visibility_configuration,
          }
          saveVisibilityCache(next)
          setVisibility(next)
          void agent.session.refreshList()
          void agent.files.applyWorkdir(configuration.workdir)
        }} /> : null}
      </> : null}
    </div>
  )
}
