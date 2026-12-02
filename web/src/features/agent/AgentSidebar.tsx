import { formatRelativeTime } from "../../format.ts"
import { skillSelectionLabel } from "../../skills.ts"
import SessionSidebarDivider from "../../SessionSidebarDivider.tsx"
import type { DockTab } from "./AgentDock.tsx"
import type { useAgentSession } from "./useAgentSession.ts"
import type { Dispatch, SetStateAction } from "react"

export function AgentSidebar({ session, sidebarWidth, setSidebarWidth, sidebarCollapsed, setSidebarCollapsed, dockTab, setDockTab }: { session: ReturnType<typeof useAgentSession>; sidebarWidth: number; setSidebarWidth: Dispatch<SetStateAction<number>>; sidebarCollapsed: boolean; setSidebarCollapsed: Dispatch<SetStateAction<boolean>>; dockTab: DockTab | null; setDockTab: (tab: DockTab | null) => void }) {
  const { sessions, openId, runningIds, createSession, selectSession, openSessionMenu } = session

  return (
    <>
      <aside id="agent-session-sidebar" className={`sidebar ${sidebarCollapsed ? "is-collapsed" : ""}`} style={{ width: sidebarWidth }}>
        <div className="brand">
          <svg className="brand-icon" aria-hidden="true" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
            <rect x="3" y="7" width="14" height="10" rx="2" />
            <path d="M7 7V5a3 3 0 0 1 6 0v2" />
            <circle cx="7.5" cy="12" r="1" fill="currentColor" stroke="none" />
            <circle cx="12.5" cy="12" r="1" fill="currentColor" stroke="none" />
            <path d="M10 2v2" />
          </svg>
          <div className="brand-name">
            <strong>harness</strong>
            <small>智能体</small>
          </div>
        </div>
        <button type="button" className="new-session" onClick={() => void createSession()}>
          <svg className="new-session-icon" aria-hidden="true" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
            <circle cx="8" cy="8" r="6.5" />
            <line x1="8" y1="5" x2="8" y2="11" />
            <line x1="5" y1="8" x2="11" y2="8" />
          </svg>
          新会话
        </button>
        <div className="side-label">会话</div>
        <ul className="session-list">
          {sessions.map((session) => {
            const open = session.id === openId
            const running = runningIds.includes(session.id)
            const className = [
              "session-item",
              open ? "is-open" : "",
              running ? "is-running" : "",
            ]
              .filter(Boolean)
              .join(" ")
            return (
              <li
                key={session.id}
                className={className}
                onContextMenu={(event) => openSessionMenu(event, session.id)}
              >
                <button
                  type="button"
                  className="session-open"
                  title={`${session.title} · ${skillSelectionLabel(session.skills)}`}
                  aria-current={open ? "true" : undefined}
                  onClick={() => void selectSession(session.id)}
                >
                  <span className="session-history-heading">
                    <i className={`session-history-dot${running ? " is-running" : ""}`} aria-hidden="true" />
                    <span className="session-title">{session.title}</span>
                  </span>
                  <small className="session-history-meta">{running ? "运行中" : "未运行"} · {formatRelativeTime(session.updated_at)}</small>
                </button>
              </li>
            )
          })}
        </ul>
        <div className="sidebar-dock">
          <button
            type="button"
            className={dockTab === "files" ? "dock-button is-active" : "dock-button"}
            aria-pressed={dockTab === "files"}
            onClick={() => setDockTab(dockTab === "files" ? null : "files")}
          >
            <svg viewBox="0 0 16 16" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round">
              <path d="M2 4.5A1.5 1.5 0 0 1 3.5 3h2.8l1.4 1.6h4.8A1.5 1.5 0 0 1 14 6.1v5.4A1.5 1.5 0 0 1 12.5 13h-9A1.5 1.5 0 0 1 2 11.5z" />
            </svg>
            文件管理
          </button>
          <button
            type="button"
            className={dockTab === "terminal" ? "dock-button is-active" : "dock-button"}
            aria-pressed={dockTab === "terminal"}
            onClick={() => setDockTab(dockTab === "terminal" ? null : "terminal")}
          >
            <svg viewBox="0 0 16 16" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round">
              <rect x="2" y="3" width="12" height="10" rx="1.5" />
              <path d="M4.6 6.4 6.8 8.2 4.6 10M8.6 10h2.8" />
            </svg>
            交互终端
          </button>
        </div>
      </aside>
      <SessionSidebarDivider sidebarId="agent-session-sidebar" collapsed={sidebarCollapsed} onToggle={() => setSidebarCollapsed(value => !value)} onResize={setSidebarWidth}/>
    </>
  )
}
