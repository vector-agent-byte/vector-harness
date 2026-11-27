import { useEffect, useRef, useState } from "react"
import { entryMenu as entryMenuLabels, highlightCode, shouldShowPicker } from "../../dirPath.ts"
import { Markdown } from "../../components.tsx"
import { fileBytesUrl } from "./api.ts"
import type { useAgentFiles } from "./useAgentFiles.ts"
import type { useAgentLayout } from "./useAgentLayout.ts"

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

export function AgentFileDialogs({ files, layout }: { files: ReturnType<typeof useAgentFiles>; layout: ReturnType<typeof useAgentLayout> }) {
  const { pickerOpen, setPickerOpen, pickerBrowse, pickerError, pathDraft, setPathDraft, loadDirs, chooseDirectory, entryMenu, entryMenuRef, chooseEntryAction, preview, setPreview, downloadEntry, renameTarget, setRenameTarget, submitRename, deleteTarget, setDeleteTarget, confirmDelete } = files
  const { dialogFrame, beginDialogDrag, beginDialogResize } = layout
  const [mdSource, setMdSource] = useState(false)
  const [previewFull, setPreviewFull] = useState(false)
  const [showProps, setShowProps] = useState(false)
  const markdownRef = useRef<HTMLDivElement>(null)
  useEffect(() => { setMdSource(false); setPreviewFull(false); setShowProps(false) }, [preview?.path])
  const isMd = preview?.kind === "text" && /\.mdx?$/i.test(preview.name)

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

  return (
    <>
      {shouldShowPicker(pickerOpen, pickerBrowse !== null) ? (
        <div className="props-backdrop" onClick={() => setPickerOpen(false)}>
          <div
            {...dialogFrame("picker-dialog workdir-picker")}
            role="dialog"
            aria-label="选择工作目录"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="props-heading" onPointerDown={beginDialogDrag}>选择工作目录</div>
            <form
              className="dir-jump"
              onSubmit={(event) => {
                event.preventDefault()
                void loadDirs(pathDraft, "picker")
              }}
            >
              <input
                value={pathDraft}
                aria-label="文件夹路径"
                onChange={(event) => setPathDraft(event.target.value)}
              />
              <button type="submit">前往</button>
            </form>
            {pickerError ? <div className="picker-error">{pickerError}</div> : null}
            <ul className="dir-list picker-list" aria-label="可选目录">
              {pickerBrowse?.parent ? (
                <li className="is-up">
                  <button type="button" onClick={() => pickerBrowse.parent && void loadDirs(pickerBrowse.parent, "picker")}>
                    ..
                  </button>
                </li>
              ) : null}
              {pickerBrowse
                ? pickerBrowse.dirs.map((dir) => (
                    <li key={dir.path} className="is-dir">
                      <button type="button" onClick={() => void loadDirs(dir.path, "picker")}>
                        {dir.name}
                      </button>
                    </li>
                  ))
                : null}
              {pickerBrowse && pickerBrowse.dirs.length === 0 ? <li className="is-empty">没有子文件夹</li> : null}
              {!pickerBrowse ? <li className="is-empty">{pickerError ? "没有可显示的文件夹" : "正在读取"}</li> : null}
            </ul>
            <div className="dir-actions">
              <button type="button" onClick={() => setPickerOpen(false)}>
                取消
              </button>
              <button
                type="button"
                disabled={pickerBrowse === null}
                onClick={() => {
                  if (pickerBrowse === null) return
                  void chooseDirectory(pickerBrowse.path)
                }}
              >
                使用此目录
              </button>
            </div>
            <div className="dialog-resize" onPointerDown={beginDialogResize} />
          </div>
        </div>
      ) : null}
      {entryMenu ? (
        <div
          ref={entryMenuRef}
          className="session-menu"
          role="menu"
          style={{ left: entryMenu.x, top: entryMenu.y }}
        >
          {entryMenuLabels(entryMenu.kind).map((label) => (
            <button key={label} type="button" role="menuitem" onClick={() => chooseEntryAction(label, entryMenu)}>
              {label}
            </button>
          ))}
        </div>
      ) : null}
      {preview ? (
        <div className="props-backdrop" onClick={() => { if (!previewFull) setPreview(null) }}>
          <div
            {...dialogFrame(`picker-dialog file-preview${previewFull ? " is-fullscreen" : ""}`)}
            role="dialog"
            aria-label="查看文件"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="props-heading preview-heading" onPointerDown={previewFull ? undefined : beginDialogDrag}>
              <span title={preview.path}>{preview.name}</span>
              <div className="preview-heading-toolbar" onPointerDown={(e) => e.stopPropagation()}>
                {isMd ? (
                  <div className="preview-mode-toggle">
                    <button type="button" className={!mdSource ? "is-active" : ""} onClick={() => setMdSource(false)}>预览</button>
                    <button type="button" className={mdSource ? "is-active" : ""} onClick={() => setMdSource(true)}>源码</button>
                  </div>
                ) : null}
                <button type="button" className={`preview-icon-btn${showProps ? " is-active" : ""}`} title="文件属性" onClick={() => setShowProps(p => !p)}>
                  <IconInfo />
                </button>
                {isMd && !mdSource ? (
                  <button type="button" className="preview-icon-btn" title="下载 PDF" onClick={downloadAsPdf}>
                    <IconPdf />
                  </button>
                ) : null}
                <button type="button" className="preview-icon-btn" title={previewFull ? "退出全屏" : "全屏"} onClick={() => setPreviewFull(f => !f)}>
                  {previewFull ? <IconMinimize /> : <IconMaximize />}
                </button>
                <button type="button" className="preview-icon-btn" title="关闭" onClick={() => setPreview(null)}>
                  <IconClose />
                </button>
              </div>
            </div>
            {showProps ? (
              <div className="preview-props-strip">
                <div className="preview-props-row"><span className="preview-props-key">文件名</span><span className="preview-props-val">{preview.name}</span></div>
                <div className="preview-props-row"><span className="preview-props-key">路径</span><span className="preview-props-val">{preview.path}</span></div>
                <div className="preview-props-row"><span className="preview-props-key">类型</span><span className="preview-props-val">{getFileType(preview.name)}</span></div>
              </div>
            ) : null}
            {preview.kind === "text" && isMd && !mdSource ? (
              <div className="preview-markdown md" ref={markdownRef}><Markdown text={preview.text} workdir={files.workdir} sourcePath={preview.path} onOpenFile={href => void files.openPreviewLink(href, preview.path)} /></div>
            ) : null}
            {preview.kind === "text" && (!isMd || mdSource) ? (
              <pre className="preview-text">
                {highlightCode(preview.text, preview.name).map((token, index) =>
                  token.kind === "plain" ? (
                    token.text
                  ) : (
                    <span key={index} className={`tok-${token.kind}`}>
                      {token.text}
                    </span>
                  ),
                )}
              </pre>
            ) : null}
            {preview.kind === "image" && /\.svg$/i.test(preview.name) && preview.text ? (
              <div
                className="preview-image preview-svg"
                // biome-ignore lint/security/noDangerouslySetInnerHtml: local workspace SVG
                dangerouslySetInnerHTML={{ __html: preview.text }}
              />
            ) : preview.kind === "image" ? (
              <img
                className="preview-image"
                alt={preview.name}
                src={fileBytesUrl(preview.path, true)}
              />
            ) : null}
            {preview.kind === "too_large" ? <p className="picker-error">这个文件超过 2MB，不能预览</p> : null}
            {preview.kind === "unsupported" ? <p className="picker-error">这个文件不能预览</p> : null}
            <div className="dir-actions">
              <button type="button" onClick={() => setPreview(null)}>
                关闭
              </button>
              <button type="button" onClick={() => downloadEntry(preview.path)}>
                下载
              </button>
            </div>
            {!previewFull && <div className="dialog-resize" onPointerDown={beginDialogResize} />}
          </div>
        </div>
      ) : null}
      {renameTarget ? (
        <div className="props-backdrop" onClick={() => setRenameTarget(null)}>
          <form
            {...dialogFrame("picker-dialog")}
            aria-label="重命名"
            onClick={(event) => event.stopPropagation()}
            onSubmit={(event) => {
              event.preventDefault()
              void submitRename()
            }}
          >
            <div className="props-heading" onPointerDown={beginDialogDrag}>重命名</div>
            <input
              className="rename-input"
              aria-label="新名称"
              value={renameTarget.draft}
              onChange={(event) =>
                setRenameTarget((current) => (current ? { ...current, draft: event.target.value } : current))
              }
            />
            <div className="dir-actions">
              <button type="button" onClick={() => setRenameTarget(null)}>
                取消
              </button>
              <button type="submit">确定</button>
            </div>
            <div className="dialog-resize" onPointerDown={beginDialogResize} />
          </form>
        </div>
      ) : null}
      {deleteTarget ? (
        <div className="props-backdrop" onClick={() => setDeleteTarget(null)}>
          <div
            {...dialogFrame("picker-dialog")}
            role="dialog"
            aria-label="删除"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="props-heading" onPointerDown={beginDialogDrag}>删除 {deleteTarget.name}？</div>
            <div className="dir-actions">
              <button type="button" onClick={() => setDeleteTarget(null)}>
                取消
              </button>
              <button type="button" onClick={() => void confirmDelete()}>
                删除
              </button>
            </div>
            <div className="dialog-resize" onPointerDown={beginDialogResize} />
          </div>
        </div>
      ) : null}
    </>
  )
}
