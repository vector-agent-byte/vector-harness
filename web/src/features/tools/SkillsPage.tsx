import SkillsTab from "../configuration/SkillsTab.tsx"
import "../configuration/ConfigurationPage.css"
import { ToolPage } from "./ToolPage.tsx"

export default function SkillsPage() {
  return <ToolPage title="技能管理" description="管理对所有会话生效的全局技能：启停、编辑，或从 URL、ZIP 导入。">
    <SkillsTab />
  </ToolPage>
}
