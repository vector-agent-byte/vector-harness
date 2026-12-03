export type WorkspaceView = "agent" | "deepresearch" | "modeling"
export type ToolView = "skills" | "files" | "terminal"
export type AppView = "home" | "configuration" | ToolView | WorkspaceView

export const workspaceEntries: {id: WorkspaceView; brand: string; title: string; description: string; tags: string[]}[] = [
  {id: "agent", brand: "harness", title: "智能体", description: "用自然语言交代任务，让智能体规划步骤、调用工具，协助你处理文件、编写代码和完成日常工作。", tags: ["对话协作", "工具执行", "文件处理"]},
  {id: "deepresearch", brand: "deep-research", title: "深度研究", description: "围绕一个主题拆解问题、检索资料，汇总多方向的发现，形成有参考来源的研究报告。", tags: ["主题研究", "资料检索", "报告生成"]},
  {id: "modeling", brand: "auto-research", title: "自进化建模", description: "提供数据和目标，自动探索特征与模型方案，对比实验指标，持续寻找更优的建模结果。", tags: ["自动实验", "模型评估", "迭代优化"]},
]

export type ViewVisibility = Record<WorkspaceView | "configuration", boolean>

export const DEFAULT_VISIBILITY: ViewVisibility = {agent: true, deepresearch: true, modeling: true, configuration: true}

export const VISIBILITY_ITEMS: {id: keyof ViewVisibility; title: string; description: string}[] = [
  {id: "agent", title: "智能体（harness）", description: "对话协作、工具执行与文件处理入口。"},
  {id: "deepresearch", title: "深度研究（deep-research）", description: "主题检索与研究报告入口。"},
  {id: "modeling", title: "自进化建模（auto-research）", description: "自动建模实验与迭代优化入口。"},
  {id: "configuration", title: "配置入口", description: "左侧栏最下方的配置按钮；关闭并保存后需手动编辑 config.toml 才能恢复。"},
]

export function isVisibilityView(view: AppView): view is keyof ViewVisibility {
  return view === "agent" || view === "deepresearch" || view === "modeling" || view === "configuration"
}

export function normalizeAppView(value: unknown, visibility?: ViewVisibility): AppView {
  if (value !== "agent" && value !== "deepresearch" && value !== "modeling" && value !== "configuration"
    && value !== "skills" && value !== "files" && value !== "terminal") return "home"
  if (visibility && isVisibilityView(value) && !visibility[value]) return "home"
  return value
}

const VISIBILITY_CACHE_KEY = "vh-visibility"

export function parseVisibility(value: unknown): ViewVisibility | null {
  if (!value || typeof value !== "object") return null
  const {agent, deepresearch, modeling, configuration} = value as Record<string, unknown>
  if (typeof agent !== "boolean" || typeof deepresearch !== "boolean"
    || typeof modeling !== "boolean" || typeof configuration !== "boolean") return null
  return {agent, deepresearch, modeling, configuration}
}

export function loadVisibilityCache(): ViewVisibility | null {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(VISIBILITY_CACHE_KEY) ?? "null")
    return parseVisibility(stored)
  } catch {
    return null
  }
}

export function saveVisibilityCache(visibility: ViewVisibility) {
  try {
    localStorage.setItem(VISIBILITY_CACHE_KEY, JSON.stringify(visibility))
  } catch {
    // 仅用于首屏避免闪烁，写入失败时仍以配置接口为准。
  }
}
