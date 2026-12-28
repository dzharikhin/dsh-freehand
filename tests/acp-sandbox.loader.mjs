#!/usr/bin/env node
/**
 * Test double for the acp-sandbox integration test (copy next to the
 * plugin into a temp sandbox, then run).
 *
 * Two roles, told apart by argv:
 *   - `--profile` present → a stub dsh ACP child: speaks just enough
 *     JSON-RPC for the router (initialize / session/new / session/resume /
 *     session/prompt / session/close, `--dump-config` for profile
 *     creation). Its misbehavior is driven live by `stub.json` beside it:
 *     { "prompt": "ok" | "hang" | "die" | "delay:<ms>",
 *       "resume": "ok" | "delay:<ms>",
 *       "close":  "ok" | "hang",
 *       "pilot":  "ok" | "die" }
 *   - no `--profile` → the router host: loads the plugin, wires the
 *     minimal ctx it needs, exits (running disposers) when stdin ends —
 *     the same lifecycle contract the real dsh root gives the plugin.
 *
 * The stub exits with its stdin, like the real dsh root does, so a
 * `child.stop()` (stdin end) always terminates a hung stub.
 */
import { createInterface } from 'node:readline'
import { readFileSync } from 'node:fs'
import { dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))

const control = () => {
  try { return JSON.parse(readFileSync(`${here}/stub.json`, 'utf8')) } catch { return {} }
}

const respond = (id, result) =>
  process.stdout.write(JSON.stringify({ jsonrpc: '2.0', id, result }) + '\n')

if (process.argv.includes('--profile')) {
  if (process.argv.includes('--dump-config')) {
    process.stdout.write('{}\n')
    process.exit(0)
  }
  // Pilot death on demand (polled, so an already-running pilot dies too):
  // a dead pilot must not pin initialize forever.
  const pilotWatch = setInterval(() => {
    if (control().pilot === 'die' && process.argv[3] === 'fh-pilot') process.exit(0)
  }, 100)
  pilotWatch.unref()
  let counter = 0
  const rl = createInterface({ input: process.stdin })
  rl.on('line', (line) => {
    line = line.trim()
    if (line.length === 0) return
    let msg
    try { msg = JSON.parse(line) } catch { return }
    if (msg?.method === undefined || msg?.id === undefined) return
    const behavior = control()
    if (msg.method === 'initialize') {
      respond(msg.id, { protocolVersion: 1, stub: true })
    } else if (msg.method === 'session/new') {
      counter += 1
      respond(msg.id, { sessionId: `stub-session-${counter}` })
    } else if (msg.method === 'session/resume') {
      const delay = Number(String(behavior.resume ?? 'ok').split(':')[1] ?? 0)
      setTimeout(() => respond(msg.id, { sessionId: msg.params?.sessionId, resumed: true }), delay)
    } else if (msg.method === 'session/prompt') {
      const prompt = behavior.prompt ?? 'ok'
      if (prompt === 'hang') return
      if (prompt === 'die') process.exit(0)
      const delay = prompt.startsWith('delay:') ? Number(prompt.slice(6)) : 0
      setTimeout(() => respond(msg.id, { ok: true }), delay)
    } else if (msg.method === 'session/close') {
      if ((behavior.close ?? 'ok') === 'ok') respond(msg.id, {})
    }
  })
  rl.on('close', () => process.exit(0))
} else {
  const plugin = await import('./plugins/acp-sandbox/index.js')
  const disposers = []
  plugin.apply({ effect: (fn) => { disposers.push(fn()) } }, {})
  process.stdin.on('end', async () => {
    try { for (const dispose of disposers) await dispose() } catch { /* best effort */ }
    process.exit(0)
  })
}
