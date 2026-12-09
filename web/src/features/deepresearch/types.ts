import type { TaskBase } from "../tasks/api.ts"
import type {LiveTool} from "../../types.ts"

export type ResearchTaskStatus = "pending" | "in_progress" | "completed" | "skipped" | "error" | "unknown"
export type ResearchTask = {id: string; index: number; title: string; description: string; status: ResearchTaskStatus}
export type ResearchSource = {title: string; url: string; inferred?: boolean}
export type ResearchTaskDetail = {queries: string[]; notePath: string | null; sources: ResearchSource[]; summary: string; inferred?: boolean; tools?: LiveTool[]}
export type ResearchRound = {index: number; question: string; report: string; initial: boolean}
export type ResearchSnapshot = TaskBase & {
  kind: "deepresearch"
  config: {topic: string; engine: string; directions?: number | null}
  topic: string
  tasks?: ResearchTask[]
  details?: Record<string, ResearchTaskDetail>
  report?: string
  rounds?: ResearchRound[]
  progress?: {done: number; total: number}
}
