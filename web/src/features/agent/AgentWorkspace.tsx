import type { useAgentWorkspace } from "./useAgentWorkspace.ts"
import { AgentSidebar } from "./AgentSidebar.tsx"
import { AgentConversation } from "./AgentConversation.tsx"
import { AgentDock } from "./AgentDock.tsx"
import { AgentFilePanel } from "./AgentFilePanel.tsx"
import { AgentSkillDialog } from "./AgentSkillDialog.tsx"
import { AgentFileDialogs } from "./AgentFileDialogs.tsx"
import { AgentSessionDialogs } from "./AgentSessionDialogs.tsx"

export function AgentWorkspace({ agent }: { agent: ReturnType<typeof useAgentWorkspace> }) {
  const { session, files, layout, navigation, viewMode, setViewMode, dockTab, setDockTab } = agent
  return (
    <>
      <AgentSidebar {...agent} />
      <AgentConversation session={session} navigation={navigation} viewMode={viewMode} setViewMode={setViewMode} workdir={files.workdir} onOpenFile={href => void files.openPreviewLink(href)} />
      <AgentFilePanel files={files} layout={layout} inputLocked={session.inputLocked} />
      <AgentDock files={files} dockTab={dockTab} setDockTab={setDockTab} />
      <AgentSkillDialog session={session} layout={layout} />
      <AgentFileDialogs files={files} layout={layout} />
      <AgentSessionDialogs session={session} layout={layout} />
    </>
  )
}
