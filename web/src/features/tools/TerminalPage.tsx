import { Terminal } from "../agent/TerminalPanel.tsx"
import { ToolPage } from "./ToolPage.tsx"

export default function TerminalPage() {
  return <ToolPage fullHeight title="交互终端" description="在当前工作目录中运行持久 Shell；切换页面不会中断正在运行的进程。">
    <Terminal />
  </ToolPage>
}
