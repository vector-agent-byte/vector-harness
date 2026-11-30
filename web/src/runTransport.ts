type Release = () => void

export class RunConnections {
  private locks: LockManager | undefined
  private limit: number

  constructor(locks?: LockManager, limit = 3) {
    this.locks = locks
    this.limit = limit
  }

  async acquire(): Promise<Release | null> {
    if (this.locks) {
      for (let slot = 0; slot < this.limit; slot++) {
        const release = await new Promise<Release | null>(resolve => {
          void this.locks!.request(`vector-run-observation-${slot}`, {ifAvailable: true}, lock => {
            if (!lock) {
              resolve(null)
              return
            }
            return new Promise<void>(unlock => resolve(unlock))
          }).catch(() => resolve(null))
        })
        if (release) return release
      }
      return null
    }
    return null
  }
}

const connections = new RunConnections(globalThis.navigator?.locks)

export async function runRequest(url: string, init: RequestInit, transport: typeof fetch = fetch, pool = connections): Promise<Response> {
  const release = await pool.acquire()
  if (!release) {
    const headers = new Headers(init.headers)
    headers.set("Prefer", "respond-async")
    return transport(url, {...init, headers})
  }
  try {
    const response = await transport(url, init)
    if (!response.ok || !response.body || !response.headers.get("Content-Type")?.startsWith("text/event-stream")) {
      release()
      return response
    }
    const reader = response.body.getReader()
    const body = new ReadableStream<Uint8Array>({
      async pull(controller) {
        try {
          const {done, value} = await reader.read()
          if (done) {
            release()
            controller.close()
          } else controller.enqueue(value)
        } catch (error) {
          release()
          controller.error(error)
        }
      },
      async cancel(reason) {
        release()
        await reader.cancel(reason)
      },
    })
    return new Response(body, {status: response.status, statusText: response.statusText, headers: response.headers})
  } catch (error) {
    release()
    throw error
  }
}
