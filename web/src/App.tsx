import { useEffect, useRef, useState } from "react"
import "./App.css"
import "./SidebarBrand.css"
import DeepResearch from "./DeepResearch.tsx"
import SelfModeling from "./SelfModeling.tsx"
import HomePage from "./HomePage.tsx"
import { DEFAULT_VISIBILITY, isVisibilityView, loadVisibilityCache, normalizeAppView, saveVisibilityCache, workspaceEntries } from "./appViews.ts"
import type { AppView, ToolView, ViewVisibility } from "./appViews.ts"
import { loadBrandingCache, saveBrandingCache } from "./branding.ts"
import type { Branding } from "./branding.ts"
import type { ReactNode } from "react"
import { AgentWorkspace } from "./features/agent/AgentWorkspace.tsx"
import { useAgentWorkspace } from "./features/agent/useAgentWorkspace.ts"
import ConfigurationPage from "./features/configuration/ConfigurationPage.tsx"
import { configurationRequests } from "./features/configuration/api.ts"
import SkillsPage from "./features/tools/SkillsPage.tsx"
import FilesPage from "./features/tools/FilesPage.tsx"
import TerminalPage from "./features/tools/TerminalPage.tsx"

const toolsIcon = <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="3.5" y="3.5" width="7" height="7" rx="1.8"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.8"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.8"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.8"/></svg>

const toolEntries: {id: ToolView; title: string; description: string; icon: ReactNode}[] = [
  {id: "skills", title: "技能管理", description: "查看与启用技能", icon: <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 3.5 13.7 8l4.5 1.7-4.5 1.7L12 16l-1.7-4.6L5.8 9.7 10.3 8z"/><path d="m18.4 15.4.9 2.2 2.2.9-2.2.9-.9 2.2-.9-2.2-2.2-.9 2.2-.9z"/></svg>},
  {id: "files", title: "文件管理", description: "浏览工作目录与预览", icon: <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M3.5 6.5A2 2 0 0 1 5.5 4.5h4l2 2.3h7A2 2 0 0 1 20.5 8.8v8.2a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/></svg>},
  {id: "terminal", title: "交互终端", description: "在项目目录执行命令", icon: <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="3" y="4.5" width="18" height="15" rx="2"/><path d="m7.5 9.5 3 2.5-3 2.5M13 14.8h4"/></svg>},
]

export default function App() {
  const [visibility, setVisibility] = useState<ViewVisibility | null>(loadVisibilityCache)
  const [branding, setBranding] = useState<Branding>(loadBrandingCache)
  const [appView, setAppView] = useState<AppView>(() => {
    const saved = localStorage.getItem("vh-app-view")
    return normalizeAppView(saved)
  })
  const [terminalReady, setTerminalReady] = useState(appView === "terminal")
  const [toolsOpen, setToolsOpen] = useState(false)
  const toolsRef = useRef<HTMLDivElement>(null)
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
    if (appView === "terminal") setTerminalReady(true)
  }, [appView])

  useEffect(() => {
    document.title = branding.name
  }, [branding.name])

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
      const brand = { name: configuration.brand_name, title: configuration.home_title, intro: configuration.home_intro }
      saveBrandingCache(brand)
      setBranding(brand)
      setAppView(current => current !== "home" && isVisibilityView(current) && !next[current] ? "home" : current)
    }).catch(() => {
      if (!active) return
      setVisibility(current => current ?? { ...DEFAULT_VISIBILITY })
    })
    return () => { active = false }
  }, [])

  useEffect(() => {
    const dismissTooltip = (event: globalThis.KeyboardEvent) => {
      if (event.key === "Escape") {
        setTooltipDismissed(true)
        setToolsOpen(false)
      }
    }
    const dismissTools = (event: globalThis.MouseEvent) => {
      if (!toolsRef.current?.contains(event.target as Node)) setToolsOpen(false)
    }
    window.addEventListener("keydown", dismissTooltip)
    window.addEventListener("mousedown", dismissTools)
    return () => {
      window.removeEventListener("keydown", dismissTooltip)
      window.removeEventListener("mousedown", dismissTools)
    }
  }, [])

  const visibleEntries = visibility ? workspaceEntries.filter(entry => visibility[entry.id]) : []

  function navigate(view: AppView) {
    if (view === appView) return
    if (view !== "home" && isVisibilityView(view) && (!visibility || !visibility[view])) return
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
        <div className="activity-tools">
          <div className="activity-tool-entry" ref={toolsRef}>
            <button type="button" className={`activity-item activity-tool${appView === "skills" || appView === "files" || appView === "terminal" ? " is-active" : ""}`} aria-label="工具" title="工具" aria-haspopup="menu" aria-expanded={toolsOpen} aria-controls="activity-tools-menu" onClick={() => setToolsOpen(open => !open)}>
              {toolsIcon}
            </button>
            {toolsOpen ? (
              <div className="activity-tools-menu" id="activity-tools-menu" role="menu" aria-label="工具">
                {toolEntries.map(entry => (
                  <button type="button" role="menuitem" key={entry.id} className={`activity-tools-menu-item${appView === entry.id ? " is-active" : ""}`} onClick={() => {
                    setToolsOpen(false)
                    navigate(entry.id)
                  }}>
                    {entry.icon}
                    <span className="activity-tools-menu-text">
                      <strong>{entry.title}</strong>
                      <span>{entry.description}</span>
                    </span>
                  </button>
                ))}
              </div>
            ) : null}
          </div>
          {visibility?.configuration ? (
          <button type="button" className={`activity-item activity-configuration${appView === "configuration" ? " is-active" : ""}`} aria-label="配置" title="配置" aria-current={appView === "configuration" ? "page" : undefined} onClick={() => navigate("configuration")}>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m9 3-.6 2.4-2 .9L4 5.6 2 9l1.8 1.7v2.6L2 15l2 3.4 2.4-.7 2 .9L9 21h6l.6-2.4 2-.9 2.4.7 2-3.4-1.8-1.7v-2.6L22 9l-2-3.4-2.4.7-2-.9L15 3z"/><circle cx="12" cy="12" r="3"/></svg>
          </button>
          ) : null}
        </div>
      </div>

      {visibility ? <>
        <div style={{ display: appView === "modeling" ? "flex" : "none", flex: 1, minWidth: 0, minHeight: 0 }}>
          <SelfModeling />
        </div>
        <div style={{ display: appView === "deepresearch" ? "flex" : "none", flex: 1, minWidth: 0, minHeight: 0 }}>
          <DeepResearch />
        </div>
        {appView === "home" ? <HomePage onNavigate={navigate} onOpenSession={id => { navigate("agent"); void selectSession(id) }} sessions={sessions} runningIds={runningIds} listReady={listReady} workdir={workdir} visibility={visibility} branding={branding} /> : appView === "agent" ? <AgentWorkspace agent={agent} /> : null}
        {appView === "configuration" ? <ConfigurationPage onDirtyChange={setConfigurationDirty} onSavingChange={setConfigurationSaving} onSaved={configuration => {
          const next: ViewVisibility = {
            agent: configuration.visibility_agent,
            deepresearch: configuration.visibility_deepresearch,
            modeling: configuration.visibility_modeling,
            configuration: configuration.visibility_configuration,
          }
          saveVisibilityCache(next)
          setVisibility(next)
          const brand = { name: configuration.brand_name, title: configuration.home_title, intro: configuration.home_intro }
          saveBrandingCache(brand)
          setBranding(brand)
          void agent.session.refreshList()
          void agent.files.applyWorkdir(configuration.workdir)
        }} /> : null}
      </> : null}

      {appView === "skills" ? <SkillsPage /> : null}
      {appView === "files" ? <FilesPage files={agent.files} /> : null}
      <div style={{ display: appView === "terminal" && terminalReady ? "flex" : "none", flex: 1, minWidth: 0, minHeight: 0 }}>
        {terminalReady ? <TerminalPage /> : null}
      </div>
    </div>
  )
}
