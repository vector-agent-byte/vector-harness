import { useEffect, useRef, useState } from "react"
import { FitAddon } from "@xterm/addon-fit"
import { Terminal as XTerm } from "@xterm/xterm"
import "@xterm/xterm/css/xterm.css"
import { agentRequests } from "./api.ts"

type ConnStatus = "connecting" | "connected" | "exited" | "error"

const TERMINAL_THEME = {
  background: "#0d1117",
  foreground: "#c9d1d9",
  cursor: "#58a6ff",
  selectionBackground: "#264f78",
  black: "#484f58",
  red: "#ff7b72",
  green: "#3fb950",
  yellow: "#d29922",
  blue: "#58a6ff",
  magenta: "#bc8cff",
  cyan: "#39c5cf",
  white: "#b1bac4",
  brightBlack: "#6e7681",
  brightRed: "#ffa198",
  brightGreen: "#56d364",
  brightYellow: "#e3b341",
  brightBlue: "#79c0ff",
  brightMagenta: "#d2a8ff",
  brightCyan: "#56d4dd",
  brightWhite: "#f0f6fc",
}

export function Terminal() {
  const [status, setStatus] = useState<ConnStatus>("connecting")
  const [platform, setPlatform] = useState("")
  const [shell, setShell] = useState("")
  const mountRef = useRef<HTMLDivElement>(null)
  const termRef = useRef<XTerm | null>(null)
  const fitRef = useRef<FitAddon | null>(null)
  const esRef = useRef<EventSource | null>(null)
  const disposedRef = useRef(false)

  function attachStream(term: XTerm): EventSource {
    const es = new EventSource("/api/terminal/stream")
    esRef.current = es
    es.onopen = () => setStatus("connected")
    es.onerror = () => setStatus(prev => (prev === "exited" ? "exited" : "error"))
    es.onmessage = (event) => {
      let msg: { type?: unknown; text?: unknown }
      try {
        msg = JSON.parse(event.data) as { type?: unknown; text?: unknown }
      } catch {
        return
      }
      if (msg.type === "output" && typeof msg.text === "string") {
        term.write(msg.text)
      } else if (msg.type === "exit") {
        setStatus("exited")
        es.close()
        if (esRef.current === es) esRef.current = null
        term.write("\r\n\x1b[38;5;244m[Shell 已退出，点击重启]\x1b[0m\r\n")
      }
    }
    return es
  }

  useEffect(() => {
    const term = new XTerm({
      cursorBlink: true,
      fontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace",
      fontSize: 13,
      lineHeight: 1.2,
      scrollback: 5000,
      theme: TERMINAL_THEME,
    })
    const fit = new FitAddon()
    term.loadAddon(fit)
    const mount = mountRef.current
    if (mount) {
      term.open(mount)
      try {
        fit.fit()
      } catch {}
    }
    termRef.current = term
    fitRef.current = fit
    disposedRef.current = false

    term.onData((data) => {
      void agentRequests.terminalInput(data).catch(() => undefined)
    })
    term.onResize(({ cols, rows }) => {
      if (cols > 0 && rows > 0) void agentRequests.terminalResize(cols, rows).catch(() => undefined)
    })
    term.focus()

    const observer = new ResizeObserver(() => {
      try {
        fit.fit()
      } catch {}
    })
    if (mount) observer.observe(mount)

    void (async () => {
      try {
        const r = await agentRequests.terminalInfo()
        if (r.ok) {
          const b = await r.json() as { platform?: unknown; shell?: unknown }
          if (typeof b.platform === "string") setPlatform(b.platform)
          if (typeof b.shell === "string") setShell(b.shell)
        }
      } catch {}
    })()

    const es = attachStream(term)
    const raf = requestAnimationFrame(() => {
      try {
        fit.fit()
      } catch {}
      term.focus()
    })

    return () => {
      disposedRef.current = true
      cancelAnimationFrame(raf)
      observer.disconnect()
      es.close()
      if (esRef.current === es) esRef.current = null
      term.dispose()
      termRef.current = null
      fitRef.current = null
    }
  }, [])

  async function restart() {
    const term = termRef.current
    if (!term) return
    esRef.current?.close()
    esRef.current = null
    setStatus("connecting")
    term.reset()
    try {
      await agentRequests.terminalReset()
    } catch {}
    if (disposedRef.current || termRef.current !== term) return
    try {
      fitRef.current?.fit()
    } catch {}
    attachStream(term)
    term.focus()
  }

  function clearScreen() {
    termRef.current?.clear()
  }

  const statusLabel = status === "connected" ? "已连接" : status === "connecting" ? "连接中…" : status === "exited" ? "已退出" : "断开"
  const shellLabel = platform && shell ? `${platform} · ${shell}` : platform || shell || ""

  return (
    <div className="agent-terminal">
      <div className="agent-terminal-bar">
        <span className={`agent-terminal-dot is-${status}`} aria-hidden="true" />
        <span className="agent-terminal-status">{statusLabel}</span>
        {shellLabel ? <span className="agent-terminal-shell">{shellLabel}</span> : null}
        <button type="button" className="agent-terminal-action" onClick={clearScreen}>清空</button>
        <button type="button" className="agent-terminal-action" onClick={() => void restart()}>重启</button>
      </div>
      <div className="agent-terminal-screen" ref={mountRef} />
    </div>
  )
}
