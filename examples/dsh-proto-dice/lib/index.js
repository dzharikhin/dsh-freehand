// dsh-proto-dice: one model-facing tool for the freehand-dsh market.
import { defineTool } from '@deepseek-ai/dsh-tools'

export const inject = ['tools']

export function apply(ctx) {
  ctx.tools.register(defineTool({
    name: 'dice_roll',
    description: 'Roll dice and report the individual rolls and their total.',
    parameters: {
      count: { type: 'integer', description: 'How many dice to roll (1-10, default 1).' },
      sides: { type: 'integer', description: 'Sides per die (2-100, default 6).' },
    },
    output: {
      schema: { type: 'string' },
      render: (_args, value) => [{ type: 'text', text: String(value) }],
    },
    async execute(args) {
      const count = Math.min(10, Math.max(1, Number(args.count ?? 1)))
      const sides = Math.min(100, Math.max(2, Number(args.sides ?? 6)))
      const rolls = Array.from({ length: count }, () => 1 + Math.floor(Math.random() * sides))
      return `rolls=[${rolls.join(',')}] total=${rolls.reduce((a, b) => a + b, 0)} (d${sides})`
    },
  }))
}
