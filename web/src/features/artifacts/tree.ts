import type {ArtifactNode} from "../tasks/api.ts"

export function formatBytes(size: number): string {
    if (size < 1024) return `${size} B`
    if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
    return `${(size / 1024 / 1024).toFixed(1)} MB`
}

export function collectDirs(nodes: ArtifactNode[], into: string[] = []): string[] {
    for (const node of nodes) {
        if (node.type !== "dir") continue
        into.push(node.path)
        collectDirs(node.children ?? [], into)
    }
    return into
}

export function countFiles(nodes: ArtifactNode[]): number {
    return nodes.reduce((total, node) => total + (node.type === "file" ? 1 : countFiles(node.children ?? [])), 0)
}
