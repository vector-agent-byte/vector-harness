import type { useAgentFiles } from "../agent/useAgentFiles.ts"
import { FileManager } from "../agent/FileManager.tsx"
import { ToolPage } from "./ToolPage.tsx"

export default function FilesPage({ files }: { files: ReturnType<typeof useAgentFiles> }) {
  return <ToolPage fullHeight title="文件管理" description="浏览工作目录，上传、预览、下载或删除文件。">
    {files.workdir ? <FileManager files={files} /> : <div className="tool-page-placeholder" role="status">正在读取工作目录…</div>}
  </ToolPage>
}
