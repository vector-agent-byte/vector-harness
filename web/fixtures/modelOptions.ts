import type {ModelOptions} from "../src/features/autoresearch/types.ts"

export const serverOptions: ModelOptions = {
  defaults: {
    name: "server name", description: "server description", dataPath: "server.csv", target: "server target",
    task: "server-task", metric: "server-metric", threshold: 9, split: "server-random", timeColumn: "",
    testRatio: 31, maxSteps: 71, hours: 4.5, parallel: 5, strategy: "server-strategy",
    algorithms: ["server-algorithm"], constraints: "server constraint",
  },
  fields: {
    metric: {type: "string", enumByTask: {"server-task": ["first-metric", "second-metric"]}},
    threshold: {type: "number", minimum: -10, maximumByMetric: {"first-metric": 22}, defaultByTask: {"server-task": 12}},
    maxSteps: {type: "integer", minimum: 7, maximum: 83},
    hours: {type: "number", minimum: 0.25, maximum: 9.5},
    timeColumn: {type: "string", requiredWhen: {split: "server-split"}},
    algorithms: {type: "array", items: {type: "string", enum: ["server-algorithm"]}},
  },
  enums: {task: ["server-task"], metric: ["server-metric"], split: ["server-random", "server-split"], strategy: ["server-strategy"], algorithms: ["enum-algorithm"]},
  templates: [{id: "server-template", title: "Server scenario", detail: "Server presentation detail", description: "Server template description", task: "server-task", metric: "second-metric", split: "server-split"}],
}
