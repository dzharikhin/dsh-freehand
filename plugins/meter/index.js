/**
 * freehand-meter: the FreeHand meter line.
 *
 * Before every model step the session's context receives one durable line —
 * turn/step, context pressure, accumulated tokens (with the cached share),
 * and elapsed time — so the model can manage its own context (FreeHand:
 * "after every turn it also sees its own meter"). The line is information,
 * not an instruction; this plugin never makes loop decisions.
 *
 * Token accounting accumulates from the session log's assistant/message
 * usage records (a session projection); context pressure comes from the
 * dsh-token-meter service. Cost is not reported yet: dsh exposes no public
 * route-pricing API (priceSurface is internal).
 *
 * The projection's stateSchema must be a zod type; zod itself is resolved
 * from the running dsh installation (the plugin file lives outside any
 * node_modules tree that carries @deepseek packages).
 */
import { realpath } from 'node:fs/promises'
import { randomUUID } from 'node:crypto'
import { dirname, join } from 'node:path'
import { pathToFileURL } from 'node:url'

export const name = 'dsh-freehand-meter'

export const inject = ['agents', 'sessionProjections', 'tokenMeter']

const fmtK = (tokens) => {
  const value = Number(tokens)
  if (!Number.isFinite(value)) return '?'
  if (value >= 1000) return `${(value / 1000).toFixed(1)}k`
  return String(value)
}

const fmtElapsed = (ms) => {
  const total = Math.max(0, Math.floor(ms / 1000))
  const minutes = Math.floor(total / 60)
  const seconds = total % 60
  if (minutes <= 0) return `${seconds}s`
  if (minutes < 60) return `${minutes}m${seconds.toString().padStart(2, '0')}s`
  return `${Math.floor(minutes / 60)}h${(minutes % 60).toString().padStart(2, '0')}m`
}

/** node_modules root of the running dsh installation. */
const dshNodeModules = async () => {
  const bin = await realpath(process.argv[1])
  return dirname(dirname(dirname(dirname(bin))))
}

const importZod = async () => {
  const root = await dshNodeModules()
  return import(pathToFileURL(join(root, 'zod', 'index.js')).href)
}

export async function apply(ctx) {
  const { z } = await importZod()

  const stateSchema = z.object({
    firstTime: z.number().nullable(),
    inputTokens: z.number(),
    outputTokens: z.number(),
    cacheReadTokens: z.number(),
    cacheWriteTokens: z.number(),
  })

  const projection = ctx.sessionProjections.register({
    key: 'freehandMeter',
    stateVersion: 1,
    stateSchema,
    init: () => ({
      firstTime: null,
      inputTokens: 0,
      outputTokens: 0,
      cacheReadTokens: 0,
      cacheWriteTokens: 0,
    }),
    apply: (state, event) => {
      const time = typeof event.time === 'number' ? event.time : null
      if (event.type === 'assistant/message') {
        const usage = event.data?.usage
        if (usage === undefined) {
          return state.firstTime === null && time !== null ? { ...state, firstTime: time } : state
        }
        return {
          firstTime: state.firstTime ?? time,
          inputTokens: state.inputTokens + Number(usage.inputTokens ?? 0),
          outputTokens: state.outputTokens + Number(usage.outputTokens ?? 0),
          cacheReadTokens: state.cacheReadTokens + Number(usage.cacheReadTokens ?? 0),
          cacheWriteTokens: state.cacheWriteTokens + Number(usage.cacheWriteTokens ?? 0),
        }
      }
      return state.firstTime === null && time !== null ? { ...state, firstTime: time } : state
    },
  })

  const renderLine = async (agent, turn, step) => {
    const handle = await projection
    const state = handle.stateOf(agent.session)
    let pressure = ''
    try {
      const { pressureTokens, contextWindow } = ctx.tokenMeter.contextPressure(agent.session)
      if (Number.isFinite(Number(pressureTokens))) {
        const window = contextWindow !== undefined && Number.isFinite(Number(contextWindow))
          ? `/${fmtK(contextWindow)}`
          : ''
        pressure = ` · context ${fmtK(pressureTokens)}${window} tok`
      }
    } catch { /* pressure is best-effort */ }
    const cached = state.cacheReadTokens + state.cacheWriteTokens
    const usage = ` · session in ${fmtK(state.inputTokens)}+${fmtK(cached)}cache out ${fmtK(state.outputTokens)}`
    const elapsed = state.firstTime !== null ? fmtElapsed(Date.now() - state.firstTime) : '0s'
    return `[meter] turn ${turn} step ${step}${pressure}${usage} · elapsed ${elapsed}`
  }

  ctx.on('agent/pre-step', async ({ agent, turn, step, signal }, next) => {
    const decision = await next()
    if (decision.kind === 'reject' || signal.aborted) return decision
    let text
    try {
      text = await renderLine(agent, turn, step)
    } catch (error) {
      console.error(`[dsh-freehand-meter] render failed: ${error?.stack ?? String(error)}`)
    }
    if (text === undefined) return decision
    // The line rides the request only (it is not durable session history);
    // stderr makes it observable through `freehand-dsh logs`.
    console.error(`[dsh-freehand-meter] ${text}`)
    return {
      ...decision,
      messages: [
        ...decision.messages,
        Object.freeze({
          role: 'user',
          id: randomUUID(),
          source: { kind: 'freehand-meter' },
          content: [{ type: 'text', text }],
        }),
      ],
    }
  })
}
