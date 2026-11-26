import React, {useEffect, useRef, useState} from "react"
import {agentRequests, fileBytesUrl} from "../agent/api.ts"
import {taskApi} from "../tasks/api.ts"
import type {ArtifactNode, TaskKind} from "../tasks/api.ts"
import {collectDirs, countFiles, formatBytes} from "./tree.ts"
import {Markdown} from "../../components.tsx"
import "./ArtifactBrowser.css"

type Preview = {kind: string; name: string; path: string; size: number; text?: string; media_type?: string}

const taskApis = {deepresearch: taskApi("deepresearch"), autoresearch: taskApi("autoresearch")}

function getFileType(name: string) {
    const ext = (name.split(".").pop() ?? "").toLowerCase()
    const m: Record<string, string> = {
        md: "Markdown 文档", mdx: "MDX 文档", txt: "文本文件",
        js: "JavaScript", ts: "TypeScript", tsx: "TypeScript React", jsx: "JavaScript React",
        py: "Python 源码", json: "JSON 数据", csv: "CSV 表格",
        html: "HTML 文档", css: "CSS 样式", yaml: "YAML 配置", yml: "YAML 配置",
        png: "PNG 图片", jpg: "JPEG 图片", jpeg: "JPEG 图片", gif: "GIF 图片", svg: "SVG 矢量图",
        pdf: "PDF 文档", zip: "ZIP 压缩包",
    }
    return m[ext] ?? (ext ? `${ext.toUpperCase()} 文件` : "未知类型")
}

const PDF_STYLE = `body{font-family:system-ui,sans-serif;max-width:820px;margin:40px auto;padding:20px;line-height:1.75;color:#1f2733}pre,code{font-family:ui-monospace,monospace;background:#f5f7fa;border-radius:4px;font-size:13px}code{padding:.15em .4em}pre{padding:16px;overflow-x:auto}pre code{background:none;padding:0}h1,h2,h3{border-bottom:1px solid #e5e9f0;padding-bottom:.4em}table{border-collapse:collapse;width:100%}td,th{border:1px solid #dce2ed;padding:6px 12px}img{max-width:100%}blockquote{border-left:3px solid #c0cad8;margin:0;padding-left:1em;color:#5b6676}`

function IconInfo() {
    return <svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <circle cx="8" cy="8" r="6"/><path d="M8 7v4M8 5h.01"/>
    </svg>
}

function IconMaximize() {
    return <svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M2 6V2h4M10 2h4v4M14 10v4h-4M6 14H2v-4"/>
    </svg>
}

function IconMinimize() {
    return <svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M6 2v4H2M10 2v4h4M10 14v-4h4M6 14v-4H2"/>
    </svg>
}

function IconClose() {
    return <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
        <path d="M3 3l10 10M13 3L3 13"/>
    </svg>
}

function IconPdf() {
    return <svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M9 2H4a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1V6z"/>
        <path d="M9 2v4h4"/>
    </svg>
}

function FileIcon({dir}: {dir: boolean}) {
    return <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" strokeWidth="1.7"
                strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        {dir ? <path d="M3.5 7.5a2 2 0 0 1 2-2h3.6l1.7 2h7.7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>
            : <><path d="M6 3h7l5 5v13H6z"/><path d="M13 3v5h5"/></>}
    </svg>
}

export default function ArtifactBrowser({kind, taskId, refreshKey = 0}: {
    kind: TaskKind; taskId: string; refreshKey?: number
}) {
    const [entries, setEntries] = useState<ArtifactNode[]>([])
    const [expanded, setExpanded] = useState<Set<string>>(new Set())
    const [selectedPath, setSelectedPath] = useState<string | null>(null)
    const [preview, setPreview] = useState<Preview | null>(null)
    const [previewError, setPreviewError] = useState("")
    const [previewLoading, setPreviewLoading] = useState(false)
    const [error, setError] = useState("")
    const [loading, setLoading] = useState(true)
    const [reload, setReload] = useState(0)
    const [mdSource, setMdSource] = useState(false)
    const [previewFull, setPreviewFull] = useState(false)
    const [showProps, setShowProps] = useState(false)
    const [treeWidth, setTreeWidth] = useState(300)
    const [resizing, setResizing] = useState(false)
    const markdownRef = useRef<HTMLDivElement>(null)
    const knownDirs = useRef<Set<string>>(new Set())
    const lastTask = useRef<string | null>(null)

    useEffect(() => {
        if (lastTask.current !== taskId) {
            lastTask.current = taskId
            knownDirs.current = new Set()
            setExpanded(new Set())
            setSelectedPath(null)
            setPreview(null)
            setEntries([])
        }
    }, [taskId])

    useEffect(() => {
        setMdSource(false)
        setPreviewFull(false)
        setShowProps(false)
    }, [selectedPath])

    useEffect(() => {
        let active = true
        setLoading(true)
        taskApis[kind].artifactsTree(taskId).then(result => {
            if (!active) return
            const nodes = Array.isArray(result.entries) ? result.entries : []
            setEntries(nodes)
            setError("")
            const dirs = collectDirs(nodes)
            setExpanded(previous => {
                const next = new Set(previous)
                for (const dir of dirs) if (!knownDirs.current.has(dir)) next.add(dir)
                knownDirs.current = new Set(dirs)
                return next
            })
        }).catch(reason => {
            if (active) setError(String(reason))
        }).finally(() => {
            if (active) setLoading(false)
        })
        return () => {
            active = false
        }
    }, [kind, taskId, refreshKey, reload])

    useEffect(() => {
        const timer = window.setInterval(() => setReload(value => value + 1), 10000)
        return () => window.clearInterval(timer)
    }, [taskId])

    useEffect(() => {
        if (!selectedPath) {
            setPreview(null)
            setPreviewError("")
            return
        }
        let active = true
        setPreviewLoading(true)
        setPreviewError("")
        agentRequests.file(selectedPath).then(async response => {
            if (!response.ok) throw new Error(`HTTP ${response.status}`)
            return await response.json() as Preview
        }).then(value => {
            if (active) setPreview(value)
        }).catch(() => {
            if (active) {
                setPreview(null)
                setPreviewError("无法读取该文件，可能已移动或仍在写入。")
            }
        }).finally(() => {
            if (active) setPreviewLoading(false)
        })
        return () => {
            active = false
        }
    }, [selectedPath, reload])

    function onDividerMouseDown(e: React.MouseEvent) {
        e.preventDefault()
        const startX = e.clientX
        const startW = treeWidth
        setResizing(true)
        document.body.style.cursor = "col-resize"
        document.body.style.userSelect = "none"

        function handleMove(ev: MouseEvent) {
            const next = Math.max(160, Math.min(600, startW + ev.clientX - startX))
            setTreeWidth(next)
        }

        function handleUp() {
            setResizing(false)
            document.body.style.cursor = ""
            document.body.style.userSelect = ""
            document.removeEventListener("mousemove", handleMove)
            document.removeEventListener("mouseup", handleUp)
        }

        document.addEventListener("mousemove", handleMove)
        document.addEventListener("mouseup", handleUp)
    }

    function toggle(path: string) {
        setExpanded(previous => {
            const next = new Set(previous)
            if (next.has(path)) next.delete(path)
            else next.add(path)
            return next
        })
    }

    function expandAll() {
        setExpanded(new Set(collectDirs(entries)))
    }

    function collapseAll() {
        setExpanded(new Set())
    }

    function downloadAsPdf() {
        if (!preview) return
        const html = markdownRef.current?.innerHTML
            ?? `<pre style="white-space:pre-wrap;font-family:ui-monospace,monospace">${(preview.text ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")}</pre>`
        const win = window.open("", "_blank")
        if (!win) return
        win.document.write(`<!DOCTYPE html><html><head><meta charset="utf-8"><title>${preview.name.replace(/</g, "&lt;")}</title><style>${PDF_STYLE}</style></head><body>${html}</body></html>`)
        win.document.close()
        win.focus()
        setTimeout(() => win.print(), 200)
    }

    function renderNodes(nodes: ArtifactNode[], depth: number) {
        return nodes.map(node => {
            const open = expanded.has(node.path)
            const download = node.type === "file"
                ? fileBytesUrl(node.path)
                : `${taskApis[kind].artifactsZipUrl(taskId)}?path=${encodeURIComponent(node.path)}`
            return <div key={node.path}>
                <div className={`artifact-row ${node.type === "file" && selectedPath === node.path ? "is-selected" : ""}`}
                     style={{paddingLeft: 8 + depth * 14}}>
                    {node.type === "dir" ? <button type="button" className="artifact-toggle" aria-expanded={open}
                                                  onClick={() => toggle(node.path)}>
                        <span className={`artifact-chevron ${open ? "is-open" : ""}`} aria-hidden="true">
                            <svg viewBox="0 0 16 16" width="10" height="10" fill="none" stroke="currentColor"
                                 strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="m6 3 5 5-5 5"/></svg>
                        </span>
                        <FileIcon dir/>
                        <span className="artifact-name">{node.name}</span>
                    </button> : <button type="button" className="artifact-toggle" title="查看文件"
                                       onClick={() => setSelectedPath(node.path)}>
                        <span className="artifact-chevron is-leaf" aria-hidden="true"/>
                        <FileIcon dir={false}/>
                        <span className="artifact-name">{node.name}</span>
                        {typeof node.size === "number" && <span className="artifact-size">{formatBytes(node.size)}</span>}
                    </button>}
                    <a className="artifact-download" href={download} download title={node.type === "dir" ? "打包下载此目录" : "下载此文件"}
                       aria-label={node.type === "dir" ? `打包下载 ${node.name}` : `下载 ${node.name}`}>
                        <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" strokeWidth="1.7"
                             strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                            <path d="M12 4v10m0 0 4-4m-4 4-4-4M5 18h14"/>
                        </svg>
                    </a>
                </div>
                {node.type === "dir" && open && <div>{renderNodes(node.children ?? [], depth + 1)}</div>}
            </div>
        })
    }

    const total = countFiles(entries)
    const isMd = preview?.kind === "text" && /\.mdx?$/i.test(preview.name)

    return <div className="artifact-browser">
        <div className="artifact-toolbar">
            <div className="artifact-title">任务产物 <span className="artifact-count">{total} 个文件</span></div>
            <div className="artifact-actions">
                <button type="button" className="artifact-button" onClick={expandAll}>展开全部</button>
                <button type="button" className="artifact-button" onClick={collapseAll}>收起全部</button>
                <button type="button" className="artifact-button" disabled={loading} onClick={() => setReload(value => value + 1)}>
                    {loading ? "刷新中…" : "刷新"}
                </button>
                <a className="artifact-button is-primary" href={taskApis[kind].artifactsZipUrl(taskId)} download>下载全部</a>
            </div>
        </div>
        {error && <div className="artifact-alert" role="alert">产物列表加载失败：{error}</div>}
        {!error && !entries.length && !loading && <div className="artifact-empty">
            <strong>暂无产物</strong>
            <span>任务开始执行后，生成的代码、模型和报告会按轮次保存在工作目录的 {kind === "autoresearch" ? "auto-research" : "deep-research"}/&lt;任务ID&gt;/ 下，并显示在这里。</span>
        </div>}
        {!!entries.length && <div className="artifact-layout">
            <div className="artifact-tree" role="tree" aria-label="产物目录树" style={{width: treeWidth}}>{renderNodes(entries, 0)}</div>
            <div className={`artifact-divider${resizing ? " is-dragging" : ""}`} onMouseDown={onDividerMouseDown} role="separator" aria-label="拖动调整宽度" />
            <div className={`artifact-preview${previewFull ? " is-fullscreen" : ""}`}>
                {!selectedPath ? <div className="artifact-preview-placeholder">
                    <strong>选择文件查看内容</strong>
                    <span>左侧按目录树展示每一轮的代码、模型与指标；文件可预览并单独下载，目录可打包下载。</span>
                </div> : <>
                    <div className="artifact-preview-header">
                        <span className="artifact-preview-name" title={selectedPath}>{preview?.name ?? selectedPath.split(/[\\/]/).pop()}</span>
                        <div className="artifact-preview-toolbar">
                            {isMd ? (
                                <div className="artifact-mode-toggle">
                                    <button type="button" className={!mdSource ? "is-active" : ""} onClick={() => setMdSource(false)}>预览</button>
                                    <button type="button" className={mdSource ? "is-active" : ""} onClick={() => setMdSource(true)}>源码</button>
                                </div>
                            ) : null}
                            <button type="button" className={`artifact-icon-btn${showProps ? " is-active" : ""}`} title="文件属性" onClick={() => setShowProps(p => !p)}>
                                <IconInfo />
                            </button>
                            {isMd && !mdSource ? (
                                <button type="button" className="artifact-icon-btn" title="下载 PDF" onClick={downloadAsPdf}>
                                    <IconPdf />
                                </button>
                            ) : null}
                            <button type="button" className="artifact-icon-btn" title={previewFull ? "退出全屏" : "全屏"} onClick={() => setPreviewFull(f => !f)}>
                                {previewFull ? <IconMinimize /> : <IconMaximize />}
                            </button>
                            {selectedPath && (
                                <a className="artifact-button" href={fileBytesUrl(selectedPath)} download title="下载此文件">下载</a>
                            )}
                            <button type="button" className="artifact-icon-btn" title="关闭预览" onClick={() => setSelectedPath(null)}>
                                <IconClose />
                            </button>
                        </div>
                    </div>
                    {showProps && preview ? (
                        <div className="artifact-preview-props">
                            <div className="artifact-props-row"><span className="artifact-props-key">文件名</span><span className="artifact-props-val">{preview.name}</span></div>
                            <div className="artifact-props-row"><span className="artifact-props-key">路径</span><span className="artifact-props-val">{preview.path}</span></div>
                            <div className="artifact-props-row"><span className="artifact-props-key">大小</span><span className="artifact-props-val">{formatBytes(preview.size)}</span></div>
                            <div className="artifact-props-row"><span className="artifact-props-key">类型</span><span className="artifact-props-val">{getFileType(preview.name)}</span></div>
                        </div>
                    ) : null}
                    <div className="artifact-preview-body">
                        {previewLoading && <div className="artifact-preview-note">正在读取…</div>}
                        {!previewLoading && previewError && <div className="artifact-preview-note" role="alert">{previewError}</div>}
                        {!previewLoading && preview?.kind === "text" && isMd && !mdSource && (
                            <div className="artifact-markdown" ref={markdownRef}><Markdown text={preview.text ?? ""} /></div>
                        )}
                        {!previewLoading && preview?.kind === "text" && (!isMd || mdSource) && (
                            <pre className="artifact-code">{preview.text}</pre>
                        )}
                        {!previewLoading && preview?.kind === "image" && <img className="artifact-image"
                                                                              src={fileBytesUrl(selectedPath, true)} alt={preview.name}/>}
                        {!previewLoading && preview && preview.kind === "too_large" &&
                            <div className="artifact-preview-note">文件较大，已跳过预览。请直接下载（{formatBytes(preview.size)}）。</div>}
                        {!previewLoading && preview?.kind === "unsupported" &&
                            <div className="artifact-preview-note">此类型暂不支持在线预览。请直接下载（{formatBytes(preview.size)}）。</div>}
                    </div>
                </>}
            </div>
        </div>}
    </div>
}
