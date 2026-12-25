// dsh-proto-dice: one model-facing tool for the freehand-dsh local market.
//
// Deliberately dependency-free: a plain tool object (JSON Schema parameters,
// like defineTool produces) so the plugin loads from any node_modules
// location — the project layer (.dsh/node_modules) has no access to dsh's
// own packages, so example plugins must not import @deepseek-ai/*.
export const inject = ['tools']

export function apply(ctx) {
  ctx.tools.register({
    name: 'dice_roll',
    description: 'Roll dice and report the individual rolls and their total.',
    parameters: {
      type: 'object',
      properties: {
        count: { type: 'integer', description: 'How many dice to roll (1-10, default 1).' },
        sides: { type: 'integer', description: 'Sides per die (2-100, default 6).' },
      },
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
  })
}
