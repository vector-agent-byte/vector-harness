export type ModelConfig = {
    name: string
    description: string
    dataPath: string
    target: string
    task: string
    metric: string
    threshold: number
    split: string
    timeColumn: string
    testRatio: number
    maxSteps: number
    hours: number
    parallel: number
    strategy: string
    algorithms: string[]
    constraints: string
}

export type Experiment = {
    id: number
    title: string
    score: number
    algorithm: string
    plan: string
    result: string
    code: string
    duration: string
    improvement?: number | null
    improved?: boolean
    isBest?: boolean
}
