import {useRef, useState} from "react"
import ResearchMarkdown from "./ResearchMarkdown.tsx"
import {formatRelativeTime} from "../../format.ts"
import SessionSidebarDivider from "../../SessionSidebarDivider.tsx"
import {statusLabels, useDeepResearch} from "./useDeepResearch.ts"
import ResearchCreateForm from "./ResearchCreateForm.tsx"
import ResearchActivityPanel from "./ResearchActivityPanel.tsx"
import ResearchLogDrawer from "./ResearchLogDrawer.tsx"
import ModelExecutionLogs from "../../ModelExecutionLogs.tsx"
import {phaseLabels} from "./activity.ts"
import {useTaskHistoryActions} from "../tasks/useTaskHistoryActions.tsx"
import "./ResearchActivity.css"
import "../../SelfModeling.css"
import ResearchWorkspaceTabs from "./ResearchWorkspaceTabs.tsx"
import ArtifactBrowser from "../artifacts/ArtifactBrowser.tsx"
import {hasResearchReport, resolveResearchView} from "./researchView.ts"
import type {ResearchViewState} from "./researchView.ts"
import "./ResearchWorkspace.css"
import "./ResearchWorkspacePolish.css"

const PDF_STYLE = `body{font-family:system-ui,sans-serif;max-width:820px;margin:40px auto;padding:20px;line-height:1.75;color:#1f2733}pre,code{font-family:ui-monospace,monospace;background:#f5f7fa;border-radius:4px;font-size:13px}code{padding:.15em .4em}pre{padding:16px;overflow-x:auto}pre code{background:none;padding:0}h1,h2,h3{border-bottom:1px solid #e5e9f0;padding-bottom:.4em}table{border-collapse:collapse;width:100%}td,th{border:1px solid #dce2ed;padding:6px 12px}img{max-width:100%}blockquote{border-left:3px solid #c0cad8;margin:0;padding-left:1em;color:#5b6676}`

function downloadReport(text: string, topic: string) {
  const blob = new Blob([text], {type: "text/markdown"})
  const url = URL.createObjectURL(blob)
  const a = document.createElement("a")
  a.href = url
  a.download = `${topic.slice(0, 50).replace(/[^\w一-龥]+/g, "-")}.md`
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}

export default function DeepResearchPage() {
const {isTaskRunning, sidebarWidth, setSidebarWidth, sidebarCollapsed, setSidebarCollapsed, openId, topicDraft, setTopicDraft, engine, setEngine, directionChoice, customDirections, directionsError, chooseDirection, changeCustomDirections, selectedTaskIndex, setSelectedTaskIndex, copied, logOpen, setLogOpen, followUpDraft, setFollowUpDraft, reportRound, setReportRound, instructionOpen, setInstructionOpen, copiedInstruction, setCopiedInstruction, sessions, errorText, openSession, logs, warnings, isRunning, running, starting, newTask, tasks, progress, selectedTask, taskDetail, totalEvents, childEvents, statusLabel, statusClass, stopResearch, stopping, resumeResearch, refreshStatus, runtime, lastSyncedAt, syncError, sendFollowUp, onTopicKeyDown, onFormSubmit, switchSession, copyPath, runIdleTask, removeTask} = useDeepResearch()
  const {historyProps, historyDialogs} = useTaskHistoryActions(sessions, isTaskRunning, removeTask)
  const [view, setView] = useState<ResearchViewState>({id: null, tab: "process"})
  const reportRef = useRef<HTMLDivElement>(null)

  function printReport() {
    const html = reportRef.current?.innerHTML ?? ""
    const win = window.open("", "_blank")
    if (!win) return
    win.document.write(`<!DOCTYPE html><html><head><meta charset="utf-8"><title>研究报告</title><style>${PDF_STYLE}</style></head><body>${html}</body></html>`)
    win.document.close()
    win.focus()
    setTimeout(() => win.print(), 200)
  }
  const reportTask = openSession && isRunning ? {...openSession, status: "running" as const} : openSession
  const currentView = resolveResearchView(view, reportTask, lastSyncedAt !== undefined)
  if (currentView !== view) setView(currentView)
  const reportAvailable = hasResearchReport(reportTask)
  const rounds = openSession?.rounds ?? []
  const defaultRound = rounds.findLast(round => round.report.trim()) ?? rounds[rounds.length - 1] ?? null
  const selectedRound = reportRound === null ? defaultRound : rounds.find(round => round.index === reportRound) ?? defaultRound
  const reportText = selectedRound?.report ?? openSession?.report ?? ""
  const questions = rounds.filter(round => round.question)
  return (
    <div className={`research-app${openSession ? " has-workspace" : ""}`}>
      {/* Left sidebar */}
      <aside id="research-session-sidebar" className={`research-left ${sidebarCollapsed ? "is-collapsed" : ""}`} style={{width: sidebarWidth}}>
        <div className="research-left-header">
          <div className="research-title">
            <svg
              className="research-title-icon"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <circle cx="10.5" cy="10.5" r="6.5" />
              <path d="m16 16 4.5 4.5" />
            </svg>
            <div className="research-title-name">
              <strong>deep-research</strong>
              <small>深度研究</small>
            </div>
          </div>
        </div>

        <button type="button" className="research-new-task" onClick={newTask}>
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>
          新建研究任务
        </button>

          <div className="research-history">
            <div className="research-history-label">历史研究 · {sessions.length}</div>
            {!sessions.length && <p className="research-history-empty">每一次研究，都会留在这里。</p>}
            <ul className="research-history-list">
              {sessions.map((s) => (
                <li key={s.id}>
                  <button
                    type="button"
                    className={`research-history-item ${s.id === openId ? "is-open" : ""}`}
                    onClick={() => switchSession(s.id)}
                    {...historyProps(s.id)}
                  >
                    <span className="research-history-heading"><span className={`research-history-dot ${s.status}`} aria-hidden="true"/><span className="research-history-topic" title={s.topic}>{s.topic || "无标题研究"}</span></span>
                    <span className="research-history-meta">
                      <span className={`research-history-status ${s.status}`}>{statusLabels[s.status]}</span> · {formatRelativeTime(s.updated_at)}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
      </aside>

      <SessionSidebarDivider sidebarId="research-session-sidebar" collapsed={sidebarCollapsed} onToggle={() => setSidebarCollapsed(value => !value)} onResize={setSidebarWidth}/>

      {/* Main content */}
      <div className="research-main">
        <header className="research-page-header">
          <div><span>深度研究</span><span>/</span><strong>{openSession ? "研究工作区" : "新建任务"}</strong></div>
          <small>本地工作区</small>
        </header>
        {errorText && <div className="research-error" role="alert">{errorText}</div>}
        {/* Top status bar */}
        {openSession && (
          <>
            <div className="research-heading">
              <div className="research-heading-main">
              <div className="research-heading-copy">
              <div className="research-heading-row">
                <h1 className="research-heading-title" title={openSession.topic}>
                  {openSession.topic.split("\n")[0] || "深度研究"}
                </h1>
                {(openSession.topic.length > 40 || openSession.topic.includes("\n")) && (
                  <button
                    type="button"
                    className="research-instruction-toggle"
                    aria-label={instructionOpen ? "收起研究主题" : "展开完整研究主题"}
                    aria-expanded={instructionOpen}
                    onClick={() => setInstructionOpen((v) => !v)}
                  >
                    {instructionOpen ? "▲" : "▼"}
                  </button>
                )}
              </div>
              <div className="research-heading-meta">
                <span>深度研究</span><span aria-hidden="true">·</span>
                <button type="button" className="research-heading-log" onClick={() => setLogOpen(value => !value)}
                  aria-expanded={logOpen} title={`主记录 ${totalEvents} / 子任务活动 ${childEvents}`}>
                  阶段记录 <span>{totalEvents + childEvents}</span>
                </button>
              </div>
              </div>
              <div className="research-heading-actions">
                <span className={`research-status-label ${statusClass}`}>{statusLabel}</span>
                {openSession.status === "idle" && <button type="button" className="research-log-btn" disabled={running} onClick={() => void runIdleTask()}>开始执行</button>}
                {isRunning && <button type="button" className="research-log-btn" disabled={stopping} onClick={() => void stopResearch()}>{stopping ? "正在停止…" : "停止研究"}</button>}
                {["stopped", "error", "interrupted"].includes(openSession.status) && <button type="button" className="research-log-btn" disabled={running}
                  title="基于已有记录与产物继续" onClick={() => void resumeResearch()}>继续研究</button>}
                <button type="button" className="research-log-btn" disabled={running} onClick={() => void removeTask()}>删除任务</button>
              </div>
              </div>
              {instructionOpen && (
                <div className="research-instruction-body">
                  <pre className="research-instruction-text">{openSession.topic}</pre>
                  <button
                    type="button"
                    className="research-instruction-copy"
                    onClick={() => {
                      void navigator.clipboard.writeText(openSession.topic).then(() => {
                        setCopiedInstruction(true)
                        setTimeout(() => setCopiedInstruction(false), 1500)
                      })
                    }}
                  >
                    {copiedInstruction ? "✓ 已复制" : "复制全文"}
                  </button>
                </div>
              )}
              <ResearchActivityPanel key={openId} runtime={runtime} lastSyncedAt={lastSyncedAt} syncError={syncError}
                progress={progress} running={isRunning} statusLabel={statusLabel} onRefresh={() => void refreshStatus()} />
            </div>
          </>
        )}

        {!openSession ? (
          <ResearchCreateForm topic={topicDraft} engine={engine} directionChoice={directionChoice}
            customDirections={customDirections} directionsError={directionsError} running={starting} starting={starting}
            onTopicChange={setTopicDraft} onEngineChange={setEngine} onDirectionChoiceChange={chooseDirection}
            onCustomDirectionsChange={changeCustomDirections} onTopicKeyDown={onTopicKeyDown} onSubmit={onFormSubmit}/>
        ) : (<>
          <ResearchWorkspaceTabs tab={currentView.tab} reportAvailable={reportAvailable} running={isRunning} onChange={tab => setView({id: currentView.id, tab})}/>
          <section key={`${openId}-report`} id="research-report-panel" className="research-workspace-panel" role="tabpanel"
            aria-labelledby="research-report-tab" hidden={currentView.tab !== "report"} tabIndex={0}>
            <div className="research-report-reader">
              <article className="research-report-document">
                <div className="research-report-doc-header">
                  <h2>研究报告</h2>
                  {Boolean(reportText.trim()) && (
                    <div className="research-report-doc-actions">
                      <button type="button" className="research-log-btn" onClick={() => downloadReport(reportText, openSession.topic)}>下载 .md</button>
                      <button type="button" className="research-log-btn" onClick={printReport}>导出 PDF</button>
                    </div>
                  )}
                </div>
                {rounds.length > 1 && (
                  <div className="research-report-history" aria-label="历史研究报告">
                    {rounds.map(round => {
                      const active = round.index === selectedRound?.index
                      return <button key={round.index} type="button" aria-pressed={active}
                        className={`research-report-version${active ? " is-active" : ""}`}
                        title={round.question || undefined}
                        onClick={() => setReportRound(round.index)}>
                        {round.initial ? "首轮报告" : `第 ${round.index + 1} 轮`}
                        {!round.report.trim() && <span className="research-report-version-tag">{isRunning ? "生成中" : "未生成"}</span>}
                      </button>
                    })}
                  </div>
                )}
                {selectedRound && !selectedRound.initial && selectedRound.question && (
                  <div className="research-report-question">
                    <span className="research-report-question-label">本轮提问</span>
                    <p>{selectedRound.question}</p>
                  </div>
                )}
                {selectedRound && !selectedRound.report.trim() && (
                  <div className="research-report-updating" role="status">
                    {isRunning ? "本轮研究正在进行，新报告完成后会显示在这里。" : "本轮研究没有生成报告。"}
                  </div>
                )}
                <div className="research-report-body" ref={reportRef}>
                  <ResearchMarkdown key={`${openId}-${selectedRound?.index ?? 0}`} text={reportAvailable ? reportText : ""}/>
                </div>
              </article>
            </div>
          </section>
          <section key={`${openId}-process`} id="research-process-panel" className="research-workspace-panel research-process-panel" role="tabpanel"
            aria-labelledby="research-process-tab" hidden={currentView.tab !== "process"} tabIndex={0}>
          {questions.length > 0 && (
            <details className="research-question-log" open>
              <summary>提问记录 <span>{questions.length}</span></summary>
              <ol>
                {questions.map(round => <li key={round.index}>
                  <span className="research-question-round">第 {round.index + 1} 轮</span>
                  <p className="research-question-text" title={round.question}>{round.question}</p>
                  <button type="button" className="research-question-report" disabled={!round.report.trim()}
                    onClick={() => {setReportRound(round.index); setView({id: currentView.id, tab: "report"})}}>
                    {round.report.trim() ? "查看报告" : isRunning ? "研究中…" : "无报告"}
                  </button>
                </li>)}
              </ol>
            </details>
          )}
          <div className="research-content">
            {/* Center: task cards */}
            <div className="research-center">
              <div className="research-center-label">任务清单</div>
              {tasks.length === 0 && (
                <div className="research-no-tasks">
                  {isRunning ? "正在规划研究任务…" : "暂无任务数据"}
                </div>
              )}
              <div className="research-task-cards">
                  {[...tasks].reverse().map((task, displayIndex) => {
                    const i = tasks.length - 1 - displayIndex
                    return (
                    <div
                      key={task.id}
                      className={`research-task-card ${task.status} ${selectedTaskIndex === i ? "is-selected" : ""}`}
                      role="button" tabIndex={0}
                      onKeyDown={event => {if (event.key === "Enter" || event.key === " ") {event.preventDefault(); setSelectedTaskIndex(i)}}}
                      onClick={() => setSelectedTaskIndex(i)}
                    >
                      <div className="research-task-card-header">
                        <span className="research-task-card-title">{task.title || `任务 ${i + 1}`}</span>
                        <span className={`research-task-badge ${task.status}`}>
                          {task.status === "completed" ? "已完成" :
                           task.status === "skipped" ? "已跳过" :
                           task.status === "in_progress" ? "进行中" :
                           task.status === "error" ? "出错" :
                           task.status === "pending" ? "待执行" : "状态未知"}
                        </span>
                      </div>
                      {task.description && (
                        <div className="research-task-card-desc">{task.description}</div>
                      )}
                      {runtime?.units.filter(unit => unit.parent_tool_call_id === task.id && unit.phase !== "finished").map(unit => <div key={unit.id} className="research-task-live">
                        {phaseLabels[unit.phase] ?? unit.phase}{unit.active_tools.length ? ` · ${unit.active_tools.map(tool => tool.name).join("、")}` : ""}
                      </div>)}
                    </div>
                    )
                  })}
              </div>
            </div>

            {/* Right: task detail */}
            <div className="research-right">
              {selectedTask && taskDetail ? (
                <>
                  <div className="research-detail-title">{selectedTask.title}</div>
                  {selectedTask.description && <details key={openId + ":" + selectedTask.id} className="research-task-instruction" open><summary>查看完整任务说明</summary>{selectedTask.description}</details>}
                  {taskDetail.inferred && taskDetail.notePath && <p className="research-detail-inference" role="note">笔记路径由执行记录推断，未经核实。</p>}

                  {taskDetail.summary && (
                    <div className="research-detail-section research-summary-section">
                      <div className="research-detail-section-label">任务总结</div>
                      <div className="research-summary-body">
                        <ResearchMarkdown key={`${openId}-${selectedTask.id}`} text={taskDetail.summary} />
                      </div>
                    </div>
                  )}

                  {taskDetail.sources.length > 0 && (
                    <div className="research-detail-section">
                      <div className="research-detail-section-label">最新来源</div>
                      <ul className="research-sources-list">
                        {taskDetail.sources.map((src, i) => (
                          <li key={i}>
                            <a
                              className="research-source-link"
                              href={src.url}
                              target="_blank"
                              rel="noreferrer"
                            >
                              {src.title} ↗
                            </a>
                            {src.inferred && <span className="research-source-inference">推断来源 · 未经核实</span>}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {taskDetail.notePath && (
                    <div className="research-detail-section">
                      <div className="research-detail-section-label">笔记</div>
                      <div className="research-note-row">
                        <span className="research-note-name">
                          {taskDetail.notePath.split(/[/\\]/).pop()}
                        </span>
                        <span className="research-note-tag">笔记</span>
                      </div>
                      <div className="research-path-row">
                        <span className="research-path-label">路径：</span>
                        <span className="research-path-value">{taskDetail.notePath}</span>
                        <button
                          type="button"
                          className="research-copy-btn"
                          onClick={() => copyPath(taskDetail.notePath!)}
                        >
                          {copied ? "已复制" : "复制"}
                        </button>
                      </div>
                    </div>
                  )}

                  {taskDetail.sources.length === 0 && !taskDetail.summary && !taskDetail.notePath && (
                    <div className="research-detail-empty">
                      {isRunning ? "任务正在执行中…" : "该任务尚无详细数据"}
                    </div>
                  )}
                </>
              ) : (
                <div className="research-detail-placeholder">
                  <div className="research-detail-placeholder-icon">📋</div>
                  <div>点击左侧任务列表或任务卡片查看详情</div>
                </div>
              )}
            </div>
          </div>
          </section>
          <section key={`${openId}-artifacts`} id="research-artifacts-panel" className="research-workspace-panel" role="tabpanel"
            aria-labelledby="research-artifacts-tab" hidden={currentView.tab !== "artifacts"} tabIndex={0}>
            <ArtifactBrowser kind="deepresearch" taskId={openId!} refreshKey={openSession.revision}/>
          </section>
          <section key={`${openId}-logs`} id="research-logs-panel" className="research-workspace-panel" role="tabpanel"
            aria-labelledby="research-logs-tab" hidden={currentView.tab !== "logs"} tabIndex={0}>
            <div className="research-logs-scroll">
              <section className="model-log-panel">
                <div className="model-section-heading">
                  <h2>执行日志</h2>
                  <span>{isRunning ? "实时更新" : statusLabel}</span>
                </div>
                {logs.length ? <ModelExecutionLogs key={openId} logs={logs}/> : (
                  <div className="model-empty-small">
                    {isRunning ? "任务已提交，等待智能体输出…" : "暂无执行日志。运行任务后将在这里展示完整执行过程。"}
                  </div>
                )}
              </section>
            </div>
          </section>
        </>)}

        {warnings.length > 0 && <div role="alert" className="research-error">{warnings.join(" · ")}</div>}
        {/* Follow-up composer */}
        {openSession && (
          <form
            className="research-composer"
            onSubmit={(e) => { e.preventDefault(); void sendFollowUp() }}
          >
            <textarea
              className="research-followup-input"
              placeholder={isRunning ? "研究进行中，请稍候…" : "继续提问或补充研究方向，回车发送…"}
              value={followUpDraft}
              disabled={isRunning}
              rows={2}
              onChange={(e) => setFollowUpDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault()
                  void sendFollowUp()
                }
              }}
            />
            <div className="research-composer-actions">
              {isRunning ? (
                <button type="button" className="research-composer-stop" disabled={stopping} onClick={() => void stopResearch()}>
                  {stopping ? "正在停止…" : "■ 停止"}
                </button>
              ) : (
                <button
                  type="submit"
                  className="research-composer-send"
                  disabled={!followUpDraft.trim()}
                >
                  发送
                </button>
              )}
            </div>
          </form>
        )}
      </div>

      {/* Log drawer */}
      {historyDialogs}
      {logOpen && openSession && <ResearchLogDrawer messages={openSession.messages} onClose={() => setLogOpen(false)} />}
    </div>
  )
}
