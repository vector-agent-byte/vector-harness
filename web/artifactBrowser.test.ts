import test from "node:test"
import assert from "node:assert/strict"
import {taskApi, TaskHttpError} from "./src/features/tasks/api.ts"
import {collectDirs, countFiles, formatBytes} from "./src/features/artifacts/tree.ts"
import type {ArtifactNode} from "./src/features/tasks/api.ts"

const tree: ArtifactNode[] = [
    {
        name: "rounds", path: "D:/ws/auto-research/t1/rounds", type: "dir", children: [
            {
                name: "01-baseline", path: "D:/ws/auto-research/t1/rounds/01-baseline", type: "dir", children: [
                    {name: "train.py", path: "D:/ws/auto-research/t1/rounds/01-baseline/train.py", type: "file", size: 2048},
                    {name: "metrics.json", path: "D:/ws/auto-research/t1/rounds/01-baseline/metrics.json", type: "file", size: 120}
                ]
            },
            {
                name: "02-tuning", path: "D:/ws/auto-research/t1/rounds/02-tuning", type: "dir", children: [
                    {name: "model.pkl", path: "D:/ws/auto-research/t1/rounds/02-tuning/model.pkl", type: "file", size: 2_500_000}
                ]
            }
        ]
    },
    {name: "report.md", path: "D:/ws/auto-research/t1/report.md", type: "file", size: 10}
]

test("artifact tree requests the per-task endpoint for each research kind", async () => {
    const urls: string[] = []
    for (const kind of ["autoresearch", "deepresearch"] as const) {
        const api = taskApi(kind, async url => {
            urls.push(String(url))
            return Response.json({entries: tree})
        })
        const result = await api.artifactsTree("a1b2")
        assert.deepEqual(result.entries, tree)
        assert.equal(api.artifactsZipUrl("a1b2"), `/api/${kind}/tasks/a1b2/artifacts/zip`)
    }
    assert.deepEqual(urls, ["/api/autoresearch/tasks/a1b2/artifacts", "/api/deepresearch/tasks/a1b2/artifacts"])
})

test("artifact paths encode the task id and never hit a different task", () => {
    const api = taskApi("autoresearch", async () => Response.json({entries: []}))
    assert.equal(api.artifactsZipUrl("a b/c"), "/api/autoresearch/tasks/a%20b%2Fc/artifacts/zip")
})

test("missing artifact directories surface as not_found instead of an empty tree", async () => {
    const api = taskApi("deepresearch", async () => Response.json({error: "not_found"}, {status: 404}))
    await assert.rejects(api.artifactsTree("0".repeat(32)), error => error instanceof TaskHttpError && error.status === 404)
})

test("directory collection walks every level so expand-all covers nested rounds", () => {
    assert.deepEqual(collectDirs(tree), [
        "D:/ws/auto-research/t1/rounds",
        "D:/ws/auto-research/t1/rounds/01-baseline",
        "D:/ws/auto-research/t1/rounds/02-tuning"
    ])
    assert.deepEqual(collectDirs([]), [])
    const into: string[] = ["kept"]
    assert.equal(collectDirs(tree, into), into)
    assert.equal(into.length, 4)
})

test("file counts include nested rounds and ignore directories", () => {
    assert.equal(countFiles(tree), 4)
    assert.equal(countFiles([]), 0)
    assert.equal(countFiles([{name: "final", path: "/final", type: "dir", children: []}]), 0)
})

test("sizes render in the units the download list shows", () => {
    assert.equal(formatBytes(0), "0 B")
    assert.equal(formatBytes(1023), "1023 B")
    assert.equal(formatBytes(2048), "2.0 KB")
    assert.equal(formatBytes(120), "120 B")
    assert.equal(formatBytes(2_500_000), "2.4 MB")
})
