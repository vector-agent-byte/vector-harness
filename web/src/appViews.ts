export type WorkspaceView = "agent" | "deepresearch" | "modeling"
export type AppView = "home" | "configuration" | WorkspaceView

export const workspaceEntries: {id: WorkspaceView; brand: string; title: string; description: string; tags: string[]}[] = [
  {id: "agent", brand: "harness", title: "智能体", description: "用自然语言交代任务，让智能体规划步骤、调用工具，协助你处理文件、编写代码和完成日常工作。", tags: ["对话协作", "工具执行", "文件处理"]},
  {id: "deepresearch", brand: "deep-research", title: "深度研究", description: "围绕一个主题拆解问题、检索资料，汇总多方向的发现，形成有参考来源的研究报告。", tags: ["主题研究", "资料检索", "报告生成"]},
  {id: "modeling", brand: "auto-research", title: "自进化建模", description: "提供数据和目标，自动探索特征与模型方案，对比实验指标，持续寻找更优的建模结果。", tags: ["自动实验", "模型评估", "迭代优化"]},
]

export type ViewVisibility = Record<WorkspaceView | "configuration", boolean>

export const DEFAULT_VISIBILITY: ViewVisibility = {agent: true, deepresearch: true, modeling: true, configuration: true}

const VISIBILITY_KEY = "vh-view-visibility"

export const VISIBILITY_ITEMS: {id: keyof ViewVisibility; title: string; description: string}[] = [
  {id: "agent", title: "智能体（harness）", description: "对话协作、工具执行与文件处理入口。"},
  {id: "deepresearch", title: "深度研究（deep-research）", description: "主题检索与研究报告入口。"},
  {id: "modeling", title: "自进化建模（auto-research）", description: "自动建模实验与迭代优化入口。"},
  {id: "configuration", title: "配置入口", description: "左侧栏最下方的配置按钮；关闭后只能从本页重新打开。"},
]

export function loadVisibility(): ViewVisibility {
  try {
    const raw = localStorage.getItem(VISIBILITY_KEY)
    if (!raw) return { ...DEFAULT_VISIBILITY }
    const parsed: unknown = JSON.parse(raw)
    if (typeof parsed !== "object" || parsed === null) return { ...DEFAULT_VISIBILITY }
    const record = parsed as Record<string, unknown>
    const result: ViewVisibility = { ...DEFAULT_VISIBILITY }
    for (const key of Object.keys(result) as (keyof ViewVisibility)[]) {
      if (typeof record[key] === "boolean") result[key] = record[key]
    }
    return result
  } catch {
    return { ...DEFAULT_VISIBILITY }
  }
}

export function saveVisibility(visibility: ViewVisibility) {
  try {
    localStorage.setItem(VISIBILITY_KEY, JSON.stringify(visibility))
  } catch {}
}

export function normalizeAppView(value: unknown, visibility?: ViewVisibility): AppView {
  if (value !== "agent" && value !== "deepresearch" && value !== "modeling" && value !== "configuration") return "home"
  if (visibility && !visibility[value]) return "home"
  return value
}
