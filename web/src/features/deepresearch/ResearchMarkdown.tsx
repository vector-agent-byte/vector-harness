import {useEffect, useRef, useState} from "react"
import ReactMarkdown, {defaultUrlTransform} from "react-markdown"
import remarkGfm from "remark-gfm"
import type {FilePreview} from "../../types.ts"
import {fileBytesUrl} from "../agent/api.ts"
import {requestJson, TaskHttpError} from "../tasks/api.ts"
import {isLocalArtifactLink, resolveArtifactPath} from "../artifacts/paths.ts"
import "./ResearchMarkdown.css"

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

function IconPdf() {
    return <svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M9 2H4a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1V6z"/>
        <path d="M9 2v4h4"/>
    </svg>
}

function DocumentBody({text, sourcePath, onOpen}: {text: string; sourcePath?: string; onOpen: (href: string, sourcePath?: string) => void}) {
    return <div className="md"><ReactMarkdown remarkPlugins={[remarkGfm]}
        urlTransform={(url, key) => key === "href" && isLocalArtifactLink(url) ? url : defaultUrlTransform(url)}
        components={{a: ({href, children, title}) => {
            const local = !!href && isLocalArtifactLink(href)
            return <a href={href} title={title} target={local || href?.startsWith("#") ? undefined : "_blank"} rel="noopener noreferrer"
                onClick={local ? event => {event.preventDefault(); onOpen(href!, sourcePath)} : undefined}>{children}</a>
        }}}>{text}</ReactMarkdown></div>
}

export default function ResearchMarkdown({text}: {text: string}) {
    const [preview, setPreview] = useState<{title: string; file?: FilePreview; error?: string} | null>(null)
    const [mdSource, setMdSource] = useState(false)
    const [previewFull, setPreviewFull] = useState(false)
    const [showProps, setShowProps] = useState(false)
    const dialog = useRef<HTMLDialogElement>(null)
    const generation = useRef(0)
    const markdownRef = useRef<HTMLDivElement>(null)
    useEffect(() => () => {generation.current++}, [])
    useEffect(() => {
        if (preview && dialog.current && !dialog.current.open) dialog.current.showModal()
    }, [preview])
    useEffect(() => {
        setMdSource(false)
        setPreviewFull(false)
        setShowProps(false)
    }, [preview?.file?.path])

    function dismiss() {
        generation.current++
        dialog.current?.close()
        setPreview(null)
    }

    async function openArtifact(href: string, sourcePath?: string) {
        const request = ++generation.current
        setPreview({title: href.split(/[\\/]/).pop() || "交付物"})
        try {
            const workdir = await requestJson<{path: string}>("/api/workdir")
            const path = resolveArtifactPath(href, workdir.path, sourcePath)
            const file = await requestJson<Omit<FilePreview, "path">>(`/api/file?path=${encodeURIComponent(path)}`)
            if (request === generation.current) setPreview({title: file.name, file: {...file, path}})
        } catch (error) {
            if (request !== generation.current) return
            const message = error instanceof TaskHttpError && error.status === 404 ? "文件不存在或已移动，请确认交付物路径。"
                : error instanceof Error ? error.message : "文件读取失败，请稍后重试。"
            setPreview({title: "无法打开交付物", error: message})
        }
    }

    function downloadAsPdf() {
        if (!preview?.file) return
        const html = markdownRef.current?.innerHTML
            ?? `<pre style="white-space:pre-wrap;font-family:ui-monospace,monospace">${(preview.file.text ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")}</pre>`
        const win = window.open("", "_blank")
        if (!win) return
        win.document.write(`<!DOCTYPE html><html><head><meta charset="utf-8"><title>${preview.file.name.replace(/</g, "&lt;")}</title><style>${PDF_STYLE}</style></head><body>${html}</body></html>`)
        win.document.close()
        win.focus()
        setTimeout(() => win.print(), 200)
    }

    const isMd = !!preview?.file && /\.mdx?$/i.test(preview.file.name)

    return <>
        <DocumentBody text={text} onOpen={openArtifact}/>
        {preview && <dialog ref={dialog} className={`research-artifact-dialog${previewFull ? " is-fullscreen" : ""}`} aria-label="交付物预览"
            onCancel={event => {event.preventDefault(); dismiss()}} onClick={event => {if (event.target === event.currentTarget) dismiss()}}>
            <div className="research-artifact-frame">
                <header>
                    <strong title={preview.file?.path}>{preview.title}</strong>
                    <div className="research-artifact-toolbar">
                        {isMd && preview.file ? (
                            <div className="rad-mode-toggle">
                                <button type="button" className={!mdSource ? "is-active" : ""} onClick={() => setMdSource(false)}>预览</button>
                                <button type="button" className={mdSource ? "is-active" : ""} onClick={() => setMdSource(true)}>源码</button>
                            </div>
                        ) : null}
                        {preview.file ? (
                            <button type="button" className={`rad-icon-btn${showProps ? " is-active" : ""}`} title="文件属性" onClick={() => setShowProps(p => !p)}>
                                <IconInfo />
                            </button>
                        ) : null}
                        {isMd && !mdSource && preview.file ? (
                            <button type="button" className="rad-icon-btn" title="下载 PDF" onClick={downloadAsPdf}>
                                <IconPdf />
                            </button>
                        ) : null}
                        <button type="button" className="rad-icon-btn" title={previewFull ? "退出全屏" : "全屏"} onClick={() => setPreviewFull(f => !f)}>
                            {previewFull ? <IconMinimize /> : <IconMaximize />}
                        </button>
                        <button type="button" aria-label="关闭预览" onClick={dismiss}>关闭</button>
                    </div>
                </header>
                {showProps && preview.file ? (
                    <div className="research-artifact-props">
                        <div className="rad-props-row"><span className="rad-props-key">文件名</span><span className="rad-props-val">{preview.file.name}</span></div>
                        <div className="rad-props-row"><span className="rad-props-key">路径</span><span className="rad-props-val">{preview.file.path}</span></div>
                        <div className="rad-props-row"><span className="rad-props-key">类型</span><span className="rad-props-val">{getFileType(preview.file.name)}</span></div>
                    </div>
                ) : null}
                <div className="research-artifact-body">
                    {preview.error ? <p role="alert">{preview.error}</p> : !preview.file ? <p role="status">正在读取交付物…</p> : <>
                        {preview.file.kind === "text" && isMd && !mdSource && (
                            <div ref={markdownRef}>
                                <DocumentBody text={preview.file.text} sourcePath={preview.file.path} onOpen={openArtifact}/>
                            </div>
                        )}
                        {preview.file.kind === "text" && (!isMd || mdSource) && <pre>{preview.file.text}</pre>}
                        {preview.file.kind === "image" && <img src={fileBytesUrl(preview.file.path, true)} alt={preview.file.name}/>}
                        {preview.file.kind === "too_large" && <p>文件超过预览大小限制，请下载查看。</p>}
                        {preview.file.kind === "unsupported" && <p>该文件格式暂不支持预览，请下载查看。</p>}
                    </>}
                </div>
                {preview.file && <footer><span>{preview.file.path}</span><a href={fileBytesUrl(preview.file.path)} download>下载文件</a></footer>}
            </div>
        </dialog>}
    </>
}
