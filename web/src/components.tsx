import { useEffect, useRef, useState, useCallback } from "react"
import ReactMarkdown, { defaultUrlTransform } from "react-markdown"
import remarkGfm from "remark-gfm"
import { isLocalArtifactLink, resolveArtifactPath } from "./features/artifacts/paths.ts"
import { fileBytesUrl } from "./features/agent/api.ts"
import { reflectionInitiallyOpen, reflectionPreview } from "./reflection.ts"
import type { ChatMessage, LiveTurn, StatusKind, TodoItem } from "./types.ts"

export function Markdown({ text, onOpenFile, workdir, sourcePath }: { text: string; onOpenFile?: (href: string) => void; workdir?: string; sourcePath?: string }) {
  if (text === "") return null
  function localUrl(href: string, inline = false) {
    if (!workdir) return undefined
    try {
      return fileBytesUrl(resolveArtifactPath(href, workdir, sourcePath), inline)
    } catch {
      return undefined
    }
  }
  return (
    <div className="md">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        urlTransform={url => isLocalArtifactLink(url) ? url : defaultUrlTransform(url)}
        components={{
          img: ({src, alt, title}) => {
            const resolved = src && isLocalArtifactLink(src) ? localUrl(src, true) : src
            return resolved ? <img src={resolved} alt={alt} title={title} /> : <span>{alt || "图片暂不可用"}</span>
          },
          a: ({ href, children, title }) => {
            const local = !!href && isLocalArtifactLink(href)
            return (
              <a
                href={local ? localUrl(href!) : href}
                download={local && !onOpenFile ? "" : undefined}
                title={title}
                className={local ? "md-file-link" : undefined}
                target={local || href?.startsWith("#") ? undefined : "_blank"}
                rel={local ? undefined : "noopener noreferrer"}
                onClick={local && onOpenFile ? (event) => {
                  event.preventDefault()
                  onOpenFile?.(href!)
                } : undefined}
              >{children}</a>
            )
          },
        }}
      >{text}</ReactMarkdown>
    </div>
  )
}

export function TodoList({ todos }: { todos: TodoItem[] }) {
  const done = todos.filter((t) => t.status === "completed").length
  const pct = todos.length > 0 ? Math.round((done / todos.length) * 100) : 0
  return (
    <div className="plan-card">
      <div className="plan-header">
        <span className="plan-label">计划</span>
        <span className="plan-fraction">{done} / {todos.length}</span>
        <div className="plan-bar-wrap">
          <div className="plan-bar-fill" style={{ width: `${pct}%` }} />
        </div>
      </div>
      <ul className="plan-list">
        {todos.map((todo, i) => (
          <li key={todo.id ?? i} className={`plan-item ${todo.status}`}>
            <span className="plan-icon" aria-hidden="true">
              {todo.status === "completed" ? "✓" : todo.status === "in_progress" ? "▶" : "○"}
            </span>
            <span className="plan-content">{todo.content}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

export function ReflectionCard({ pass, text }: { pass: boolean; text: string }) {
  return (
    <details className={`reflection-card ${pass ? "pass" : "needs-work"}`} open={reflectionInitiallyOpen(text)}>
      <summary className="reflection-summary">
        <span className="reflection-heading">
          <span className="reflection-title">反思审查</span>
          <span className="reflection-verdict">{pass ? "通过" : "需改进"}</span>
          <span className="reflection-toggle" aria-hidden="true" />
        </span>
        {text ? <span className="reflection-preview">{reflectionPreview(text)}</span> : null}
      </summary>
      {text ? <div className="reflection-text"><Markdown text={text} /></div> : null}
    </details>
  )
}

export function ThinkingBlock({ text, streaming }: { text: string; streaming: boolean }) {
  const [expanded, setExpanded] = useState(true)
  const prevStreaming = useRef(streaming)
  useEffect(() => {
    if (prevStreaming.current && !streaming) setExpanded(false)
    prevStreaming.current = streaming
  }, [streaming])
  return (
    <div className="thinking-block">
      <button
        type="button"
        className="thinking-toggle"
        aria-expanded={expanded}
        onClick={() => setExpanded((v) => !v)}
      >
        <span className="thinking-sparkle" aria-hidden="true">✦</span>
        <span className="thinking-title">思考</span>
        {streaming ? <span className="thinking-pulse" aria-hidden="true" /> : null}
        <span className="thinking-chevron" aria-hidden="true">{expanded ? "▴" : "▾"}</span>
      </button>
      {expanded ? (
        <div className="thinking-body">
          <Markdown text={text} />
        </div>
      ) : null}
    </div>
  )
}

const STATUS_CONFIG: Record<string, { icon: string; title: string; hint: string; kind: StatusKind }> = {
  max_steps: { icon: "⚡", title: "已达步数上限", hint: "任务可能未完整执行，可继续输入指令", kind: "warn" },
  error:     { icon: "✕", title: "模型请求失败", hint: "接口出错，请稍后重试或检查配置", kind: "error" },
  stopped:   { icon: "◼", title: "已停止", hint: "任务已手动中止", kind: "neutral" },
}

export function StatusNote({ status }: { status: string }) {
  const cfg = STATUS_CONFIG[status] ?? { icon: "·", title: status, hint: "", kind: "neutral" as StatusKind }
  return (
    <div className={`status-note status-note-${cfg.kind}`}>
      <span className="status-note-icon" aria-hidden="true">{cfg.icon}</span>
      <div className="status-note-body">
        <span className="status-note-title">{cfg.title}</span>
        {cfg.hint ? <span className="status-note-hint">{cfg.hint}</span> : null}
      </div>
    </div>
  )
}

function traceRoleLabel(role: string): string {
  if (role === "user") return "用户"
  if (role === "assistant") return "助手"
  if (role === "tool") return "工具"
  return role
}

function traceSnippet(msg: ChatMessage): string {
  if (msg.tool_calls && msg.tool_calls.length > 0) {
    return msg.tool_calls
      .filter((c) => c.name)
      .map((c) => {
        const arg = c.args ? Object.entries(c.args).map(([k, v]) => `${k}=${String(v).slice(0, 40)}`).join(", ") : ""
        return `${c.name}(${arg})`
      })
      .join(" · ")
  }
  return msg.content.replace(/\s+/g, " ").slice(0, 160)
}

export function TraceView({ messages, live }: { messages: ChatMessage[]; live: LiveTurn | null }) {
  const rows: Array<{ role: string; label: string; snippet: string; isError: boolean; isLive: boolean }> = []
  for (const msg of messages) {
    if (!msg.content && !msg.tool_calls?.length) continue
    rows.push({
      role: msg.role,
      label: traceRoleLabel(msg.role),
      snippet: traceSnippet(msg),
      isError: msg.is_error,
      isLive: false,
    })
  }
  if (live) {
    if (live.thinking) rows.push({ role: "thinking", label: "思考", snippet: live.thinking.replace(/\s+/g, " ").slice(0, 160), isError: false, isLive: true })
    if (live.text) rows.push({ role: "assistant", label: "助手", snippet: live.text.replace(/\s+/g, " ").slice(0, 160), isError: false, isLive: true })
    for (const tool of live.tools) {
      if (tool.name) rows.push({ role: "tool", label: "工具", snippet: tool.name, isError: false, isLive: true })
    }
  }
  return (
    <div className="trace-view">
      {rows.map((row, i) => (
        <div key={i} className={`trace-row trace-${row.role}${row.isError ? " is-error" : ""}${row.isLive ? " is-live" : ""}`}>
          <span className="trace-role">{row.label}</span>
          <span className="trace-snippet">{row.snippet}</span>
        </div>
      ))}
      {rows.length === 0 ? <div className="trace-empty">暂无轨迹</div> : null}
    </div>
  )
}

const CHAIN_NODE_INFO: Record<string, { title: string; desc: string; color: string }> = {
  ToolReflect: { title: "反思审查", desc: "执行完成后调用审查官，不通过则注入批评重跑", color: "purple" },
  TodoPlan:    { title: "计划分解", desc: "先用 update_todos 拆任务，逐步推进直到全部完成", color: "amber" },
  Loop:        { title: "工具循环", desc: "ReAct 核心：模型请求 → 执行工具 → 再请求", color: "blue" },
}

export function ChainView({ chain, subagents }: { chain: string; subagents?: boolean }) {
  if (!chain) {
    return <div className="chain-view"><div className="trace-empty">暂无运行链信息</div></div>
  }
  const nodes = chain.split(" -> ")
  return (
    <div className="chain-view">
      <div className="chain-heading">运行链 · 从外到内</div>
      <div className="chain-nodes">
        {nodes.map((name, index) => {
          const info = CHAIN_NODE_INFO[name]
          const color = info?.color ?? "gray"
          const isLoop = name === "Loop"
          return (
            <div key={name} className="chain-step">
              <div className={`chain-node chain-node-${color}`}>
                <div className="chain-node-name">{name}</div>
                {info ? (
                  <>
                    <div className="chain-node-title">{info.title}</div>
                    <div className="chain-node-desc">{info.desc}</div>
                  </>
                ) : null}
                {isLoop && subagents ? (
                  <div className="chain-subagent">
                    <div className="chain-subagent-line" aria-hidden="true" />
                    <div className="chain-subagent-node">
                      <span className="chain-subagent-name">delegate</span>
                      <span className="chain-subagent-arrow" aria-hidden="true">→</span>
                      <span className="chain-subagent-name">子 Loop</span>
                      <span className="chain-subagent-desc">并行子代理，独立内存会话</span>
                    </div>
                  </div>
                ) : null}
              </div>
              {index < nodes.length - 1 ? (
                <div className="chain-connector" aria-hidden="true" />
              ) : null}
            </div>
          )
        })}
      </div>
    </div>
  )
}

export interface AskUserArgs {
  question: string
  options?: string[]
  allow_free_text?: boolean
  context?: string
}

const FREE_OPTION = "__free__"

export function AskUserCard({
  args,
  answered,
  onChoose,
}: {
  args: AskUserArgs
  answered: boolean
  onChoose: (text: string) => void
}) {
  const options = args.options ?? []
  const allowFree = args.allow_free_text ?? options.length === 0
  const [selected, setSelected] = useState<string | null>(
    options.length > 0 ? "0" : allowFree ? FREE_OPTION : null,
  )
  const [freeText, setFreeText] = useState("")
  const [submitted, setSubmitted] = useState(false)
  const freeMode = selected === FREE_OPTION
  const locked = answered || submitted
  const canSubmit = !locked && (freeMode ? freeText.trim().length > 0 : selected !== null)

  const submit = useCallback(() => {
    if (locked) return
    if (freeMode) {
      const text = freeText.trim()
      if (!text) return
      setSubmitted(true)
      onChoose(text)
      return
    }
    if (selected === null) return
    setSubmitted(true)
    onChoose(options[Number(selected)])
  }, [locked, freeMode, freeText, onChoose, options, selected])

  const choose = (value: string) => {
    if (locked) return
    setSelected(value)
  }

  return (
    <div className={`ask-user-card${answered ? " ask-user-card--answered" : ""}${submitted && !answered ? " ask-user-card--submitted" : ""}`}>
      {args.context ? (
        <div className="ask-user-context">{args.context}</div>
      ) : null}
      <div className="ask-user-question">{args.question}</div>
      <div className="ask-user-options">
        {options.map((opt, i) => (
          <button
            key={i}
            type="button"
            className={`ask-user-opt${selected === String(i) ? " is-selected" : ""}`}
            disabled={locked}
            onClick={() => choose(String(i))}
          >
            {opt}
          </button>
        ))}
        {allowFree && freeMode ? (
          <input
            type="text"
            className="ask-user-opt ask-user-free-input is-selected"
            placeholder="或自己填写…"
            autoFocus
            disabled={locked}
            value={freeText}
            onChange={(e) => setFreeText(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") submit() }}
          />
        ) : allowFree && options.length > 0 ? (
          <button
            type="button"
            className="ask-user-opt ask-user-opt-free"
            disabled={locked}
            onClick={() => choose(FREE_OPTION)}
          >
            或自己填写
          </button>
        ) : null}
      </div>
      <div className="ask-user-actions">
        <button
          type="button"
          className="ask-user-submit"
          onClick={submit}
          disabled={!canSubmit}
        >
          提交
        </button>
      </div>
      <div className="ask-user-hint">
        {answered ? "已回答" : submitted ? "已提交，等待回复…" : freeMode ? "填写后按回车或点击提交" : "请选择一个选项后提交"}
      </div>
    </div>
  )
}
