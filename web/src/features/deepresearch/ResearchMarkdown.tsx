import {useEffect, useRef, useState} from "react"
import ReactMarkdown, {defaultUrlTransform} from "react-markdown"
import remarkGfm from "remark-gfm"
import type {FilePreview} from "../../types.ts"
import {fileBytesUrl} from "../agent/api.ts"
import {requestJson, TaskHttpError} from "../tasks/api.ts"
import {isLocalArtifactLink, resolveArtifactPath} from "./artifacts.ts"
import "./ResearchMarkdown.css"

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
    const dialog = useRef<HTMLDialogElement>(null)
    const generation = useRef(0)
    useEffect(() => () => {generation.current++}, [])
    useEffect(() => {
        if (preview && dialog.current && !dialog.current.open) dialog.current.showModal()
    }, [preview])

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

    return <>
        <DocumentBody text={text} onOpen={openArtifact}/>
        {preview && <dialog ref={dialog} className="research-artifact-dialog" aria-label="交付物预览"
            onCancel={event => {event.preventDefault(); dismiss()}} onClick={event => {if (event.target === event.currentTarget) dismiss()}}>
            <div className="research-artifact-frame">
                <header><strong>{preview.title}</strong><button type="button" aria-label="关闭预览" onClick={dismiss}>关闭</button></header>
                <div className="research-artifact-body">
                    {preview.error ? <p role="alert">{preview.error}</p> : !preview.file ? <p role="status">正在读取交付物…</p> : <>
                        {preview.file.kind === "text" && (/\.md$/i.test(preview.file.name)
                            ? <DocumentBody text={preview.file.text} sourcePath={preview.file.path} onOpen={openArtifact}/>
                            : <pre>{preview.file.text}</pre>)}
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
