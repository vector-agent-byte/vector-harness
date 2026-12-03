import { useEffect, useRef, useState } from "react"
import { FitAddon } from "@xterm/addon-fit"
import { Terminal as XTerm } from "@xterm/xterm"
import "@xterm/xterm/css/xterm.css"
import { parseDirs, readError } from "../../api.ts"
import { errorLabel } from "../../format.ts"
import type { DirListing, NamedPath } from "../../types.ts"
import { agentRequests } from "./api.ts"
import type { useAgentFiles } from "./useAgentFiles.ts"

type DockTab = "files" | "terminal"

function FileManager({ files }: { files: ReturnType<typeof useAgentFiles> }) {
  const [listing, setListing] = useState<DirListing | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [deleteTarget, setDeleteTarget] = useState<NamedPath | null>(null)
  const picker = useRef<HTMLInputElement>(null)

  async function load(target: string) {
    try {
      const response = await agentRequests.dirs(target)
      if (!response.ok) {
        setError(errorLabel(await readError(response)))
        return
      }
      const body = parseDirs(await response.json())
      if (body === null) return
      setListing(body)
      setError(null)
    } catch {
      setError("读取目录失败")
    }
  }

  useEffect(() => {
    if (files.workdir !== "") void load(files.workdir)
  }, [files.workdir])

  async function upload(selected: FileList | null) {
    if (listing === null || selected === null || selected.length === 0) return
    setBusy(true)
    const failures: string[] = []
    for (const file of Array.from(selected)) {
      try {
        const response = await agentRequests.uploadFile(listing.path, file)
        if (!response.ok) failures.push(`${file.name}：${errorLabel(await readError(response))}`)
      } catch {
        failures.push(`${file.name}：上传失败`)
      }
    }
    setBusy(false)
    if (picker.current) picker.current.value = ""
    await load(listing.path)
    files.refreshListing()
    setError(failures.length > 0 ? failures.join("；") : null)
  }

  async function confirmDelete() {
    if (deleteTarget === null) return
    try {
      const response = await agentRequests.deleteFile(deleteTarget.path)
      if (!response.ok) {
        setError(errorLabel(await readError(response)))
        return
      }
      setDeleteTarget(null)
      if (listing !== null) await load(listing.path)
      files.refreshListing()
    } catch {
      setError("删除失败")
    }
  }

  return (
    <div className="agent-dock-files">
      <div className="agent-dock-pathbar">
        <button type="button" className="agent-dock-icon" title="刷新" aria-label="刷新" onClick={() => listing && void load(listing.path)}>
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <path d="M2.6 8a5.4 5.4 0 0 1 9.1-4" />
            <path d="M11.7 2.4v3.1H8.6" />
            <path d="M13.4 8a5.4 5.4 0 0 1-9.1 4" />
            <path d="M4.3 13.6V10.5H7.4" />
          </svg>
        </button>
        <span className="agent-dock-path" title={listing?.path ?? files.workdir}>{listing?.path ?? files.workdir}</span>
        <button type="button" className="agent-dock-upload" disabled={busy || listing === null} onClick={() => picker.current?.click()}>
          {busy ? "上传中…" : "上传"}
        </button>
        <input
          ref={picker}
          type="file"
          multiple
          hidden
          aria-label="选择要上传的文件"
          onChange={(event) => void upload(event.target.files)}
        />
      </div>
      {error ? <div className="picker-error agent-dock-error">{error}</div> : null}
      <ul className="dir-list agent-dock-list" aria-label="文件列表">
        {listing?.parent ? (
          <li className="is-up">
            <button type="button" onClick={() => listing.parent && void load(listing.parent)}>..</button>
          </li>
        ) : null}
        {listing?.dirs.map((dir) => (
          <li key={dir.path} className="is-dir agent-dock-row">
            <button type="button" className="agent-dock-entry" onClick={() => void load(dir.path)}>{dir.name}</button>
            <button type="button" className="agent-dock-row-action" onClick={() => setDeleteTarget(dir)}>删除</button>
          </li>
        ))}
        {listing?.files.map((file) => (
          <li key={file.path} className="is-file agent-dock-row">
            <button type="button" className="agent-dock-entry" onClick={() => void files.openPreview(file.path, file.name)}>{file.name}</button>
            <button type="button" className="agent-dock-row-action" onClick={() => void files.openPreview(file.path, file.name)}>预览</button>
            <button type="button" className="agent-dock-row-action" onClick={() => files.downloadEntry(file.path)}>下载</button>
            <button type="button" className="agent-dock-row-action is-danger" onClick={() => setDeleteTarget(file)}>删除</button>
          </li>
        ))}
        {listing !== null && listing.dirs.length === 0 && listing.files.length === 0 ? (
          <li className="is-empty">这个目录是空的</li>
        ) : null}
        {listing === null ? <li className="is-empty">正在读取…</li> : null}
      </ul>
      {deleteTarget ? (
        <div className="agent-dock-confirm">
          <span>删除 {deleteTarget.name}？</span>
          <button type="button" onClick={() => setDeleteTarget(null)}>取消</button>
          <button type="button" className="is-danger" onClick={() => void confirmDelete()}>删除</button>
        </div>
      ) : null}
    </div>
  )
}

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

function Terminal() {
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

export function AgentDock({ files, dockTab, setDockTab }: {
  files: ReturnType<typeof useAgentFiles>
  dockTab: DockTab | null
  setDockTab: (tab: DockTab | null) => void
}) {
  if (dockTab === null) return null
  return (
    <div className="props-backdrop" onClick={() => setDockTab(null)}>
      <div
        className="picker-dialog agent-dock"
        role="dialog"
        aria-label={dockTab === "files" ? "文件管理" : "交互终端"}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="agent-dock-heading">
          <div className="agent-dock-tabs" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={dockTab === "files"}
              className={dockTab === "files" ? "agent-dock-tab is-active" : "agent-dock-tab"}
              onClick={() => setDockTab("files")}
            >
              文件管理
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={dockTab === "terminal"}
              className={dockTab === "terminal" ? "agent-dock-tab is-active" : "agent-dock-tab"}
              onClick={() => setDockTab("terminal")}
            >
              交互终端
            </button>
          </div>
          <button type="button" className="agent-dock-close" aria-label="关闭" onClick={() => setDockTab(null)}>
            <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 3l10 10M13 3L3 13" /></svg>
          </button>
        </div>
        {dockTab === "files" ? <FileManager files={files} /> : <Terminal />}
      </div>
    </div>
  )
}

export type { DockTab }
