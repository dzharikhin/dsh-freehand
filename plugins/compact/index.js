/**
 * freehand-compact: the model decides when to compress its own context.
 *
 * FreeHand's model manages its context by editing its transcript file; dsh
 * sessions are append-only logs, so this tool exposes the harness's manual
 * compaction seam (the same machinery as the human `/compact` command) to
 * the model. With `compaction-basic: {auto: false}` the decision is entirely
 * the model's: nothing compacts until it calls this tool.
 */
export const name = 'freehand-compact'

export const inject = ['tools', 'compaction']

export function apply(ctx) {
  ctx.tools.register({
    name: 'compact',
    description:
      'Rewrite your context into a summary: condenses the older conversation '
      + 'history into a checkpoint and keeps only recent messages. Call this '
      + 'when you judge your context too heavy or cluttered — the decision is '
      + 'yours. Takes no arguments.',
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
      try {
        const result = await ctx.compaction.compactNow(
          exec.agent, exec.signal, 'freehand-compact',
        )
        if (result === null) return 'No compactable history yet.'
        return `Compacted ${result.shadowedSeqs.length} history items `
          + `(~${result.shadowedTokenCount} tokens). Your older context is now a summary; `
          + 'continue the task from the messages that follow.'
      } catch (error) {
        if (exec.signal.aborted) return 'Compaction cancelled.'
        const message = String(error?.message ?? error)
        if (/busy/i.test(message)) {
          return 'Compaction is unavailable: another compaction is active or the agent is not idle. Try again later.'
        }
        if (/summary/i.test(message)) {
          return 'Compaction could not produce a useful summary; nothing was replaced.'
        }
        throw error
      }
    },
  })
}
