import type {ResearchSnapshot} from "../deepresearch/types.ts"
import type {ModelSnapshot} from "../autoresearch/types.ts"
import {hasResearchReport} from "../deepresearch/researchView.ts"

export type HistoryTask = ResearchSnapshot | ModelSnapshot

export function taskTitle(task: HistoryTask): string {
    return task.kind === "deepresearch" ? task.topic || task.config.topic || "无标题研究" : task.config.name || "未命名建模任务"
}

export function taskProperties(task: HistoryTask): [string, string][] {
    const statuses = {idle: "等待开始", running: "运行中", completed: "已完成", stopped: "已停止", error: "执行失败", interrupted: "执行中断"}
    const common: [string, string][] = [
        ["名称", taskTitle(task)],
        ["实例 ID", task.id],
        ["类型", task.kind === "deepresearch" ? "deep-research" : "auto-research"],
        ["状态", statuses[task.status]],
        ["更新时间", task.updated_at ? new Date(task.updated_at * 1000).toLocaleString("zh-CN") : "—"],
    ]
    if (task.kind === "deepresearch") return [...common,
        ["研究引擎", task.config.engine === "advanced" ? "高级研究" : task.config.engine === "standard" ? "标准研究" : task.config.engine || "—"],
        ["任务进度", `${task.progress?.done ?? 0} / ${task.progress?.total ?? 0}`],
        ["研究报告", hasResearchReport(task) ? "已生成" : task.status === "running" ? "研究中" : "未生成"],
    ]
    return [...common,
        ["建模目标", task.config.description || "—"],
        ["数据路径", task.config.dataPath || "—"],
        ["目标列", task.config.target || "—"],
        ["任务类型", task.config.task || "—"],
        ["评估指标", task.config.metric || "—"],
        ["目标值", String(task.config.threshold)],
        ["探索算法", task.config.algorithms.join(" / ") || "自动选择"],
        ["预算", `${task.config.maxSteps} 步 / ${task.config.hours} 小时 / 每轮 ${task.config.parallel} 个候选`],
        ["实验数量", String(task.experiments?.length ?? 0)],
    ]
}
