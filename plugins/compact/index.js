/**
 * freehand-compact: the model decides when to compress its own context.
 *
 * FreeHand's model manages its context by editing its transcript file; dsh
 * sessions are append-only logs, so this tool exposes the harness's manual
 * compaction seam (the same machinery as the human `/compact` command) to
 * the model. With `compaction-basic: {auto: false}` the decision is entirely
 * the model's: nothing compacts until it calls this tool.
 *
 * Compaction is an idle-session operation — it cannot run inside the tool
 * call (the agent is mid-turn). The tool only records the request; the
 * plugin executes it on the agent's next transition to idle and reports the
 * outcome to the child's stderr (observable through `freehand-dsh logs`).
 */
export const name = 'dsh-freehand-compact'

export const inject = ['tools', 'compaction', 'agents']

export function apply(ctx) {
  const pending = new Set()
  const compactionAbort = new AbortController()

  ctx.tools.register({
    name: 'compact',
    description:
      'Rewrite your context into a summary: condenses the older conversation '
      + 'history into a checkpoint and keeps only recent messages. Call this '
      + 'once when you judge your context too heavy or cluttered — the '
      + 'decision is yours. Takes no arguments. The compaction itself runs '
      + 'when this turn finishes; its outcome is reported in the session log.',
    parameters: {
      type: 'object',
      properties: {},
    },
    output: {
      schema: { type: 'string' },
      render: (_args, value) => [{ type: 'text', text: String(value) }],
    },
    async execute(_args, exec) {
      if (exec.agent === undefined) {
        throw new Error('compact: no agent in this execution')
      }
      pending.add(exec.agent)
      return 'Compaction scheduled: your older context will be condensed into '
        + 'a summary as soon as this turn finishes.'
    },
  })

  ctx.on('agent/status', (payload) => {
    try {
      const agent = payload?.agent ?? payload
      const status = payload?.status
      if (status !== 'idle' || !pending.has(agent)) return
      pending.delete(agent)
      console.error('[dsh-freehand-compact] running compaction on idle agent')
      ctx.compaction.compactNow(agent, compactionAbort.signal, 'freehand-compact')
        .then((result) => {
          if (result === null) {
            console.error('[dsh-freehand-compact] no compactable history yet')
            return
          }
          console.error(`[dsh-freehand-compact] Compacted ${result.shadowedSeqs.length} `
            + `history items (~${result.shadowedTokenCount} tokens)`)
        })
        .catch((error) => {
          console.error(`[dsh-freehand-compact] compaction failed: ${String(error?.message ?? error)}`)
        })
    } catch (error) {
      console.error(`[dsh-freehand-compact] status handling failed: ${String(error?.message ?? error)}`)
    }
  })

  // ctx.effect(fn) runs fn as the effect body; the RETURNED function is the
  // disposer — aborting any still-running compaction at plugin unload.
  ctx.effect(() => () => {
    pending.clear()
    compactionAbort.abort()
  }, 'freehand-compact.pending')
}
