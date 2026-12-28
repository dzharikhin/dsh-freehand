#!/usr/bin/env node
/**
 * Integration test for the acp-sandbox router (plugins/acp-sandbox).
 *
 * Copies the plugin and a stub dsh child (acp-sandbox.loader.mjs) into a
 * temp sandbox, boots the router as a child process and drives it over
 * its ACP stdio front-end. Every scenario is a failure mode that used to
 * dead-end the client — the router must always leave a way out:
 *
 *   run A  idempotent session/load · child death mid-prompt drops the
 *          session (no zombie) · reload respawns · session/close wins
 *          against a hung child (forced) · clean shutdown reports the
 *          real live-session count
 *   run B  prompt timeout does not strand the session: the late reply is
 *          logged, the live session is returned on reload, prompts keep
 *          working
 *   run C  concurrent duplicate loads do not break the session · a dead
 *          pilot respawns on the next initialize
 *
 * Run: node tests/acp-sandbox.test.mjs  (node >= 18, no dependencies).
 * Exits non-zero on failure; each run gets its own sandbox, so the log
 * assertions are exact. The children need `node` on PATH (shebang).
 */
import { spawn } from 'node:child_process'
import { chmodSync, cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { createInterface } from 'node:readline'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const REPO = dirname(dirname(fileURLToPath(import.meta.url)))
const PLUGIN = join(REPO, 'plugins', 'acp-sandbox', 'index.js')
const LOADER = join(REPO, 'tests', 'acp-sandbox.loader.mjs')

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const text = (s) => [{ type: 'text', text: s }]

class AssertionError extends Error {}

const assert = (condition, message) => {
  if (!condition) throw new AssertionError(message)
}

/** One router process with its own temp sandbox + request plumbing. */
const startRouter = async (env) => {
  const sandbox = mkdtempSync(join(tmpdir(), 'acp-sandbox-test-'))
  mkdirSync(join(sandbox, 'plugins', 'acp-sandbox'), { recursive: true })
  cpSync(PLUGIN, join(sandbox, 'plugins', 'acp-sandbox', 'index.js'))
  cpSync(LOADER, join(sandbox, 'loader.mjs'))
  chmodSync(join(sandbox, 'loader.mjs'), 0o755)
  mkdirSync(join(sandbox, 'fake-home'), { recursive: true })
  writeFileSync(join(sandbox, 'stub.json'), '{}')

  const router = spawn(process.execPath, [join(sandbox, 'loader.mjs')], {
    env: {
      ...process.env,
      DSH_HOME: join(sandbox, 'fake-home'),
      FREEHAND_DSH_SOCK: '', // stdio front-end only; no control socket
      ...env,
    },
    stdio: ['pipe', 'pipe', 'pipe'],
  })
  const stderr = []
  router.stderr.on('data', (chunk) => stderr.push(String(chunk)))
  const exitPromise = new Promise((resolve) => router.once('exit', () => resolve()))

  const pending = new Map()
  let nextId = 1
  const rl = createInterface({ input: router.stdout })
  rl.on('line', (line) => {
    line = line.trim()
    if (line.length === 0) return
    let msg
    try { msg = JSON.parse(line) } catch { return }
    const waiter = pending.get(msg?.id)
    if (waiter !== undefined && (msg.result !== undefined || msg.error !== undefined)) {
      pending.delete(msg.id)
      clearTimeout(waiter.timer)
      waiter.resolve(msg)
    }
  })

  /** Send a request; resolves with the whole response object. */
  const call = (method, params) => new Promise((resolve, reject) => {
    const id = nextId++
    const timer = setTimeout(() => {
      pending.delete(id)
      reject(new Error(`no answer to ${method} within 20 s`))
    }, 20_000)
    pending.set(id, { resolve, timer })
    router.stdin.write(JSON.stringify({ jsonrpc: '2.0', id, method, params: params ?? {} }) + '\n')
  })

  const ok = async (method, params) => {
    const msg = await call(method, params)
    if (msg.error !== undefined) {
      throw new AssertionError(`${method} failed: ${msg.error.message}`)
    }
    return msg.result
  }
  const fails = async (method, params, fragment) => {
    const msg = await call(method, params)
    if (msg.error === undefined) {
      throw new AssertionError(`${method} unexpectedly succeeded`)
    }
    assert(
      String(msg.error.message).includes(fragment),
      `${method} error "${msg.error.message}" does not contain "${fragment}"`,
    )
    return msg.error
  }

  const setStub = (mode) => writeFileSync(join(sandbox, 'stub.json'), JSON.stringify(mode))
  const rootLog = () => {
    try {
      return readFileSync(join(sandbox, 'state', 'logs', 'sandbox-root.log'), 'utf8')
    } catch { return '' }
  }
  const countLog = (kind) =>
    rootLog().split('\n').filter((line) => line.includes(`"kind":"${kind}"`)).length

  /** Stop the router, snapshot its log, remove the sandbox. Idempotent. */
  const stop = async () => {
    if (stopped) return { log: '', stderr: '' }
    stopped = true
    router.stdin.end()
    const exited = await Promise.race([exitPromise.then(() => true), sleep(5_000).then(() => false)])
    if (!exited) router.kill('SIGKILL')
    await exitPromise
    const snapshot = { log: rootLog(), stderr: stderr.join('') }
    rmSync(sandbox, { recursive: true, force: true })
    return snapshot
  }
  let stopped = false

  return { call, ok, fails, setStub, rootLog, countLog, stop, sandbox }
}

const runA = async () => {
  // CALL_TIMEOUT shrunk so a hung close fails fast; everything else is
  // instantaneous in the stub, so it never bites elsewhere.
  const r = await startRouter({ FREEHAND_CALL_TIMEOUT_MS: '300' })
  let after
  try {
    await r.ok('initialize')
    const { sessionId } = await r.ok('session/new', { cwd: r.sandbox })

    // Deadlock #1: loading a live session must be idempotent, not an error.
    const again = await r.ok('session/load', { sessionId })
    assert(again.sessionId === sessionId, 'idempotent load lost the sessionId')
    const list = await r.ok('session/list')
    const mine = list.sessions.find((s) => s.sessionId === sessionId)
    assert(mine?.state === 'live', 'the loaded session is not live')

    // Deadlock #2: a child that dies mid-prompt (no session/close) must be
    // dropped — prompts fail cleanly instead of hanging, reload respawns.
    r.setStub({ prompt: 'die' })
    await r.fails('session/prompt', { sessionId, prompt: text('go') }, 'exited')
    await r.fails('session/prompt', { sessionId, prompt: text('go') }, 'no live session')
    assert(r.countLog('session-dropped') === 1, 'no session-dropped after child death')
    r.setStub({})
    await r.ok('session/load', { sessionId })
    await r.ok('session/prompt', { sessionId, prompt: text('alive again') })

    // Deadlock #3: closing must win against a hung child (forced kill).
    r.setStub({ close: 'hang' })
    const closed = await r.ok('session/close', { sessionId })
    assert(closed !== undefined, 'forced close returned nothing')
    assert(r.rootLog().includes('forced'), 'forced close was not logged')
    r.setStub({})
    await r.ok('session/load', { sessionId })
    await r.ok('session/prompt', { sessionId, prompt: text('after forced close') })
  } finally {
    after = await r.stop()
  }
  // Clean shutdown: one sandbox-exit, the real live count, no stderr.
  assert(after.stderr === '', `router stderr: ${after.stderr}`)
  assert((after.log.match(/"kind":"sandbox-exit"/g) ?? []).length === 1, 'sandbox-exit not logged once')
  assert(after.log.includes('"children":1'), 'sandbox-exit lost the live count')
}

const runB = async () => {
  // Prompt timeout shrunk to 250 ms; the stub answers after 800 ms.
  const r = await startRouter({ FREEHAND_PROMPT_TIMEOUT_MS: '250' })
  let after
  try {
    await r.ok('initialize')
    const { sessionId } = await r.ok('session/new', { cwd: r.sandbox })

    // Deadlock #4 (the reported one): a prompt that outruns the timeout
    // must not strand the session. The reply is abandoned, the child is
    // not killed; the late response is logged, the session stays usable.
    r.setStub({ prompt: 'delay:800' })
    await r.fails('session/prompt', { sessionId, prompt: text('slow') }, 'timed out')
    await sleep(1_200)
    assert(r.countLog('late-response') === 1, 'the late response was not logged')
    const reattached = await r.ok('session/load', { sessionId })
    assert(reattached.sessionId === sessionId, 'reattach lost the sessionId')
    r.setStub({})
    await r.ok('session/prompt', { sessionId, prompt: text('still works') })
  } finally {
    after = await r.stop()
  }
  assert(after.stderr === '', `router stderr: ${after.stderr}`)
}

const runC = async () => {
  const r = await startRouter({})
  let after
  try {
    await r.ok('initialize')

    // Deadlock #5: two concurrent loads of the same (registry-miss)
    // session — both spawn, the loser must be stopped, the winner serves.
    const raceId = 'ext-race-session'
    r.setStub({ resume: 'delay:400' })
    const [first, second] = await Promise.all([
      r.call('session/load', { sessionId: raceId, cwd: r.sandbox }),
      r.call('session/load', { sessionId: raceId, cwd: r.sandbox }),
    ])
    for (const msg of [first, second]) {
      assert(msg.error === undefined, `concurrent load failed: ${msg.error?.message}`)
    }
    r.setStub({})
    await r.ok('session/prompt', { sessionId: raceId, prompt: text('winner answers') })
    assert(r.countLog('session-resume') === 2, 'both loads should have spawned a child')

    // Deadlock #6: a pilot that died must respawn on the next initialize.
    r.setStub({ pilot: 'die' })
    await sleep(600)
    r.setStub({})
    const hello = await r.ok('initialize')
    assert(hello !== undefined, 're-initialize after pilot death failed')
    assert(r.countLog('pilot-ready') === 2, 'the dead pilot was not respawned')
    await r.ok('session/prompt', { sessionId: raceId, prompt: text('router still sane') })
  } finally {
    after = await r.stop()
  }
  assert(after.stderr === '', `router stderr: ${after.stderr}`)
}

const runs = [
  ['A: live-session lifecycle', runA],
  ['B: prompt timeout', runB],
  ['C: races and pilot', runC],
]
let failures = 0
for (const [label, run] of runs) {
  try {
    await run()
    console.log(`PASS run ${label}`)
  } catch (error) {
    failures += 1
    console.error(`FAIL run ${label}: ${error.message}`)
  }
}
process.exit(failures === 0 ? 0 : 1)
