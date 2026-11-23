import type {ModelConfig} from "./config.ts"
import type {ModelOptionKey, ModelOptions, ModelTemplate} from "./types.ts"

export function fieldChoices(options: ModelOptions | null, key: ModelOptionKey, config: ModelConfig | null): string[] {
    if (!options || !config) return []
    if (key === "metric") return options.fields.metric?.enumByTask?.[config.task] ?? options.enums.metricByTask?.[config.task] ?? options.fields.metric?.enum ?? options.enums.metric
    if (key === "algorithms") return options.fields.algorithms?.items?.enum ?? options.enums.algorithms
    return options.fields[key]?.enum ?? options.enums[key]
}

export function fieldInputProps(options: ModelOptions | null, key: keyof ModelConfig, config: ModelConfig | null) {
    const field = options?.fields[key]
    const conditions = field?.requiredWhen
    return {
        required: field?.required === true || !!conditions && Object.entries(conditions).every(([name, value]) => config?.[name as keyof ModelConfig] === value),
        min: field?.minimum,
        max: key === "threshold" && config ? options?.fields.threshold?.maximumByMetric?.[config.metric] ?? field?.maximum : field?.maximum,
        step: field?.type === "integer" ? 1 : field?.type === "number" ? "any" : undefined,
        maxLength: field?.maxLength,
    }
}

export function taskDraft(config: ModelConfig, task: string, options: ModelOptions): ModelConfig {
    return {
        ...config,
        task,
        metric: fieldChoices(options, "metric", {...config, task})[0] ?? options.defaults.metric,
        threshold: options.fields.threshold?.defaultByTask?.[task] ?? options.defaults.threshold,
    }
}

export function applyServerDefaults(config: ModelConfig | null, defaults: ModelConfig, edited: ReadonlySet<keyof ModelConfig>): ModelConfig {
    const draft = {...defaults, ...(config ? Object.fromEntries([...edited].map(key => [key, config[key]])) : {})}
    return {...draft, algorithms: [...draft.algorithms]}
}

type ModelDraftState = {
    config: ModelConfig | null
    options: ModelOptions | null
    status: "loading" | "ready" | "error"
    error: string
    edited: ReadonlySet<keyof ModelConfig>
}

type ModelDraftAction =
    | {type: "loading"}
    | {type: "loaded"; options: ModelOptions}
    | {type: "failed"; error: string}
    | {type: "change"; key: keyof ModelConfig; value: ModelConfig[keyof ModelConfig]}
    | {type: "task"; task: string}
    | {type: "template"; template: ModelTemplate}
    | {type: "reset"; source?: ModelConfig}

export const initialModelDraft: ModelDraftState = {
    config: null, options: null, status: "loading", error: "", edited: new Set(),
}

export function canSubmitModelDraft(state: ModelDraftState): boolean {
    return state.status === "ready" && state.options !== null && state.config !== null
}

export function modelDraftReducer(state: ModelDraftState, action: ModelDraftAction): ModelDraftState {
    switch (action.type) {
        case "loading":
            return {...state, status: "loading", error: ""}
        case "failed":
            return {...state, status: "error", error: action.error}
        case "loaded":
            return {...state, status: "ready", error: "", options: action.options,
                config: applyServerDefaults(state.config, action.options.defaults, state.edited)}
        case "reset": {
            const source = action.source
            return {...state,
                config: source ? {...source, name: source.name + " · 继续探索", algorithms: [...source.algorithms]} : state.options ? applyServerDefaults(null, state.options.defaults, new Set()) : null,
                edited: new Set(source ? Object.keys(source) as (keyof ModelConfig)[] : []),
            }
        }
    }
    if (!state.config || !state.options) return state
    const edited = new Set(state.edited)
    if (action.type === "change") {
        edited.add(action.key)
        return {...state, config: {...state.config, [action.key]: action.value}, edited}
    }
    for (const key of ["task", "metric", "threshold"] as const) edited.add(key)
    if (action.type === "task") return {...state, config: taskDraft(state.config, action.task, state.options), edited}
    const template = action.template
    const task = fieldChoices(state.options, "task", state.config).includes(template.task) ? template.task : state.options.defaults.task
    const config = taskDraft(state.config, task, state.options)
    config.description = template.description
    edited.add("description")
    if (fieldChoices(state.options, "metric", config).includes(template.metric)) config.metric = template.metric
    if (template.split && fieldChoices(state.options, "split", config).includes(template.split)) {
        config.split = template.split
        edited.add("split")
    }
    return {...state, config, edited}
}
