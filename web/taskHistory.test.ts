import assert from "node:assert/strict"
import test from "node:test"
import {taskProperties, taskTitle} from "./src/features/tasks/history.ts"
import type {ResearchSnapshot} from "./src/features/deepresearch/types.ts"
import type {ModelSnapshot} from "./src/features/autoresearch/types.ts"

test("research properties describe the target instance and its saved configuration", () => {
    const task: ResearchSnapshot = {id: "research-target", kind: "deepresearch", status: "completed", updated_at: 1700000000,
        config: {topic: "Saved topic", engine: "advanced"}, topic: "Research target", progress: {done: 2, total: 3}, report: "Report"}
    const properties = Object.fromEntries(taskProperties(task))
    assert.equal(taskTitle(task), "Research target")
    assert.equal(properties["实例 ID"], task.id)
    assert.equal(properties["类型"], "deep-research")
    assert.equal(properties["状态"], "已完成")
    assert.equal(properties["研究引擎"], "高级研究")
    assert.equal(properties["任务进度"], "2 / 3")
    assert.equal(properties["研究报告"], "已生成")
    assert.equal(properties["更新时间"], new Date(task.updated_at * 1000).toLocaleString("zh-CN"))
    assert.equal(taskTitle({...task, topic: ""}), "Saved topic")
})

test("research properties advertise a report whenever one exists, including a running follow-up", () => {
    const task: ResearchSnapshot = {id: "running-research", kind: "deepresearch", status: "running", updated_at: 0,
        config: {topic: "Research", engine: "advanced"}, report: "Intermediate planning text"}
    assert.equal(Object.fromEntries(taskProperties(task))["研究报告"], "已生成")
    const pending: ResearchSnapshot = {...task, report: undefined,
        rounds: [{index: 0, question: "", report: "# 上一轮报告", initial: true},
            {index: 1, question: "补充", report: "", initial: false}]}
    assert.equal(Object.fromEntries(taskProperties(pending))["研究报告"], "已生成")
    const missing: ResearchSnapshot = {...task, report: undefined}
    assert.equal(Object.fromEntries(taskProperties(missing))["研究报告"], "研究中")
    assert.equal(Object.fromEntries(taskProperties({...missing, status: "error"}))["研究报告"], "未生成")
})

test("model properties show saved inputs without inventing results or timestamps", () => {
    const task: ModelSnapshot = {id: "model-target", kind: "autoresearch", status: "idle", updated_at: 0,
        config: {name: "Model target", description: "Predict", dataPath: "data/train.csv", target: "label", task: "classification",
            metric: "auc", threshold: 0.9, split: "random", timeColumn: "", testRatio: 20, maxSteps: 5, hours: 2, parallel: 1,
            strategy: "auto", algorithms: [], constraints: ""}}
    const properties = Object.fromEntries(taskProperties(task))
    assert.equal(taskTitle(task), "Model target")
    assert.equal(properties["类型"], "auto-research")
    assert.equal(properties["数据路径"], "data/train.csv")
    assert.equal(properties["目标列"], "label")
    assert.equal(properties["评估指标"], "auc")
    assert.equal(properties["实验数量"], "0")
    assert.equal(properties["更新时间"], "—")
    assert.equal(properties["创建时间"], undefined)
    assert.equal(properties["耗时"], undefined)
})
