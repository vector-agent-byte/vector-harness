import { useEffect, useRef, useState } from "react"
import { parseDirs, readError } from "../../api.ts"
import { errorLabel } from "../../format.ts"
import type { DirListing, NamedPath } from "../../types.ts"
import { agentRequests } from "./api.ts"
import type { useAgentFiles } from "./useAgentFiles.ts"

export function FileManager({ files }: { files: ReturnType<typeof useAgentFiles> }) {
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
