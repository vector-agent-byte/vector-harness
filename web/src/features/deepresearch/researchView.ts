import type {ResearchSnapshot} from "./types.ts"

export type ResearchViewTask = Pick<ResearchSnapshot, "id" | "status" | "report" | "rounds">
export type ResearchViewTab = "report" | "process" | "artifacts" | "logs"
export type ResearchViewState = {id: string | null; tab: ResearchViewTab; pending?: boolean}

export function hasResearchReport(task: ResearchViewTask | null): boolean {
    return Boolean(task?.report?.trim()) || Boolean(task?.rounds?.some(round => round.report.trim()))
}

export function resolveResearchView(previous: ResearchViewState, task: ResearchViewTask | null, detailReady = true): ResearchViewState {
    if (previous.id !== (task?.id ?? null) || previous.pending && (detailReady || task?.status !== "completed")) {
        if (task?.status === "completed" && !detailReady) return {id: task.id, tab: "process", pending: true}
        return {id: task?.id ?? null, tab: task?.status === "completed" && hasResearchReport(task) ? "report" : "process"}
    }
    if (previous.tab === "report" && !hasResearchReport(task)) return {...previous, tab: "process"}
    return previous
}
