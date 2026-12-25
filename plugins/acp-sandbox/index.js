/**
 * acp-sandbox: the freehand-dsh ACP session router + control socket.
 *
 * This plugin replaces the stock ACP bridge row (`acp`). Every session/new
 * spawns a dedicated child dsh process:
 *   - its own profile (sess-XXXXXXXX), seeded from the shipped `acp` profile,
 *     under DSH_HOME = <cwd>/.dsh/state — project-local runtime state, so a
 *     plugin installed inside one session is invisible to every other session
 *     (isolation by process boundary) and the user's own ~/.dsh is untouched;
 *   - `--patch <HOME config>` then `--patch <cwd>/.dsh/cordis.patch.yml`
 *     (later wins: project overrides the global default), each only when the
 *     file exists — the HOME config is read-only-friendly.
 *
 * Two front-ends drive the same router:
 *   - ACP v1 on stdio (AgentDock, test drivers): `initialize` is relayed from
 *     a real dsh child (the pilot); session traffic is routed to the owning
 *     child; `session/load` (rejected by dsh) is translated into spawning a
 *     child and issuing `session/resume`; permission requests are re-issued
 *     upstream with a distinct id.
 *   - an HTTP JSON API on a unix socket (`FREEHAND_DSH_SOCK`, set by the
 *     `freehand-dsh root` launcher) for the `freehand-dsh` CLI: status,
 *     sessions list/new/resume/send/close, child log tails. `send` returns
 *     the turn's reply and tool calls.
 *
 * session/list is served from this process's persisted registry (each project
 * keeps its own session store under .dsh/state, so no single child can list
 * them all).
 */
import { spawn } from 'node:child_process'
import { createServer } from 'node:http'
import { createInterface } from 'node:readline'
import { randomUUID } from 'node:crypto'
import { appendFileSync, createWriteStream, existsSync, mkdirSync, readFileSync, rmSync, unlinkSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'

export const name = 'acp-sandbox'

const ROOT_DSH_HOME = process.env.DSH_HOME ?? join(homedir(), '.dsh')
// The seed profile carries the FreeHand preset; the router passes its patch
// to every child as the first overlay. The root process's own home layer
// (~/.dsh/cordis.patch.yml — providers, default model, the user's machine
// preferences) is passed right after it, so user configuration wins over
// the preset. The project patch, when present, is last and wins over both.
const SEED_PROFILE = process.env.FREEHAND_DSH_SEED_PROFILE ?? 'dsh-freehand'
const SEED_PATCH = join(ROOT_DSH_HOME, 'profiles', SEED_PROFILE, 'cordis.patch.yml')
const USER_HOME_PATCH = join(ROOT_DSH_HOME, 'cordis.patch.yml')
const SOCK_PATH = process.env.FREEHAND_DSH_SOCK ?? ''
const REGISTRY_PATH = join(ROOT_DSH_HOME, 'sandbox-registry.json')
const LOG_DIR = join(ROOT_DSH_HOME, 'logs', 'sandbox-children')

const BOOT_TIMEOUT = 240_000
const CALL_TIMEOUT = 120_000
const PROMPT_TIMEOUT = 900_000

const logLine = (kind, data) => {
  try {
    appendFileSync(join(ROOT_DSH_HOME, 'logs', 'sandbox-root.log'),
      JSON.stringify({ time: Date.now(), kind, data }) + '\n')
  } catch { /* logging must never break serving */ }
}

const dshEntry = () => process.argv[1]

/** Child launch layout for one project directory. */
const projectLayout = (cwd) => {
  const state = join(cwd, '.dsh', 'state')
  const patches = []
  if (existsSync(SEED_PATCH)) patches.push(SEED_PATCH)
  if (existsSync(USER_HOME_PATCH)) patches.push(USER_HOME_PATCH)
  const project = join(cwd, '.dsh', 'cordis.patch.yml')
  if (existsSync(project)) patches.push(project)
  return { state, patches }
}

class Child {
  /** One dsh ACP child process owning exactly one session. */
  constructor(profile, dshHome, patches) {
    this.profile = profile
    this.dshHome = dshHome
    this.patches = patches
    this.stderr = createWriteStream(join(LOG_DIR, `${profile}.log`), { flags: 'a' })
    const args = ['--profile', profile]
    for (const patch of patches) args.push('--patch', patch)
    this.proc = spawn(dshEntry(), args, {
      env: {
        ...process.env,
        DSH_HOME: dshHome,
        // FreeHand: no sandbox, no approval prompts — the boundary is drawn
        // around the session, not inside it.
        DSH_PERMISSION_MODE: 'danger-full-access',
      },
      stdio: ['pipe', 'pipe', 'pipe'],
    })
    this.proc.stderr.pipe(this.stderr)
    this.nextId = 1
    this.pending = new Map()
    this.sessionId = undefined
    this.recorders = []
    this.onNotification = () => {}
    this.onRequest = () => {}
    this.dead = false
    this.proc.on('exit', () => {
      this.dead = true
      for (const waiter of this.pending.values()) {
        clearTimeout(waiter.timer)
        waiter.reject(new Error(`acp-sandbox: child ${profile} exited`))
      }
      this.pending.clear()
      logLine('child-exit', { profile })
    })
    const rl = createInterface({ input: this.proc.stdout })
    rl.on('line', (line) => this.handleLine(line))
  }

  handleLine(line) {
    line = line.trim()
    if (!line) return
    let msg
    try { msg = JSON.parse(line) } catch { return }
    if ('id' in msg && ('result' in msg || 'error' in msg)) {
      const waiter = this.pending.get(msg.id)
      if (waiter !== undefined) {
        this.pending.delete(msg.id)
        clearTimeout(waiter.timer)
        if ('error' in msg) waiter.reject(new Error(String(msg.error?.message ?? msg.error)))
        else waiter.resolve(msg.result)
      }
      return
    }
    if ('id' in msg && 'method' in msg) {
      this.onRequest(this, msg)
      return
    }
    for (const recorder of this.recorders) recorder(msg)
    this.onNotification(this, msg)
  }

  send(obj) {
    if (!this.dead) this.proc.stdin.write(JSON.stringify(obj) + '\n')
  }

  request(method, params, timeout = CALL_TIMEOUT) {
    return new Promise((resolve, reject) => {
      if (this.dead) {
        reject(new Error(`acp-sandbox: child ${this.profile} is gone`))
        return
      }
      const id = this.nextId++
      const timer = setTimeout(() => {
        this.pending.delete(id)
        reject(new Error(`acp-sandbox: child ${this.profile}: ${method} timed out`))
      }, timeout)
      this.pending.set(id, { resolve, timer, reject })
      this.send({ jsonrpc: '2.0', id, method, params: params ?? {} })
    })
  }

  respond(id, result) {
    this.send({ jsonrpc: '2.0', id, result })
  }

  stop() {
    try { this.proc.stdin.end() } catch { /* already closed */ }
    const proc = this.proc
    const killTimer = setTimeout(() => { try { proc.kill('SIGKILL') } catch { /* gone */ } }, 8_000)
    proc.once('exit', () => clearTimeout(killTimer))
  }
}

export function apply(ctx, config = {}) {
  mkdirSync(LOG_DIR, { recursive: true })

  const children = new Map()       // sessionId -> Child
  const registry = new Map()       // sessionId -> { profile, cwd, dshHome, title? }
  const upstreamPending = new Map() // our request id -> { child, childId }
  let upstreamId = 1_000_000
  let pilot = undefined
  let pilotInitialize = undefined

  const loadRegistry = () => {
    try {
      for (const [sid, entry] of Object.entries(JSON.parse(readFileSync(REGISTRY_PATH, 'utf8')))) {
        registry.set(sid, entry)
      }
    } catch { /* absent or unreadable state starts empty */ }
  }
  const saveRegistry = () => {
    try { writeFileSync(REGISTRY_PATH, JSON.stringify(Object.fromEntries(registry), null, 1)) } catch { /* best effort */ }
  }
  loadRegistry()

  const writeUpstream = (obj) => { process.stdout.write(JSON.stringify(obj) + '\n') }
  const respond = (id, result) => writeUpstream({ jsonrpc: '2.0', id, result })
  const respondError = (id, message) =>
    writeUpstream({ jsonrpc: '2.0', id, error: { code: -32603, message } })

  const createProfile = (profile, dshHome) => new Promise((resolve, reject) => {
    mkdirSync(dshHome, { recursive: true })
    const proc = spawn(dshEntry(), ['--profile', profile, '--from-default-profile', 'acp', '--dump-config'], {
      env: { ...process.env, DSH_HOME: dshHome },
      stdio: ['ignore', 'ignore', 'pipe'],
    })
    let err = ''
    proc.stderr.on('data', (chunk) => { err += String(chunk) })
    proc.on('exit', (code) => {
      if (code === 0) resolve()
      else reject(new Error(`acp-sandbox: profile creation failed: ${err.slice(0, 300)}`))
    })
  })

  const wire = (child) => {
    child.onNotification = (_child, msg) => writeUpstream(msg)
    child.onRequest = (owner, msg) => {
      upstreamId += 1
      const id = upstreamId
      upstreamPending.set(id, { child: owner, childId: msg.id })
      logLine('forward-request', { profile: owner.profile, method: msg.method })
      writeUpstream({ ...msg, id })
    }
    return child
  }

  const ensurePilot = async () => {
    if (pilot !== undefined) return pilot
    const profile = 'fh-pilot'
    const patches = existsSync(SEED_PATCH) ? [SEED_PATCH] : []
    if (!existsSync(join(ROOT_DSH_HOME, 'profiles', profile))) await createProfile(profile, ROOT_DSH_HOME)
    pilot = wire(new Child(profile, ROOT_DSH_HOME, patches))
    pilotInitialize = await pilot.request('initialize', { protocolVersion: 1, clientCapabilities: {} }, BOOT_TIMEOUT)
    logLine('pilot-ready', { profile })
    return pilot
  }

  // ----- core operations shared by both front-ends (throw on failure) -----

  const newSessionCore = async (params) => {
    const cwd = params?.cwd
    if (typeof cwd !== 'string' || cwd.length === 0) {
      throw new Error('session/new requires a cwd (the project root)')
    }
    const profile = 'sess-' + randomUUID().slice(0, 8)
    const layout = projectLayout(cwd)
    await createProfile(profile, layout.state)
    const child = wire(new Child(profile, layout.state, layout.patches))
    await child.request('initialize', { protocolVersion: 1, clientCapabilities: {} }, BOOT_TIMEOUT)
    const result = await child.request('session/new', { mcpServers: [], ...params }, BOOT_TIMEOUT)
    const sessionId = result.sessionId
    child.sessionId = sessionId
    children.set(sessionId, child)
    registry.set(sessionId, { profile, cwd, dshHome: layout.state })
    saveRegistry()
    logLine('session-new', { session: sessionId, profile, dshHome: layout.state, patches: layout.patches })
    return result
  }

  const resumeSessionCore = async (params) => {
    const sessionId = params?.sessionId
    if (children.has(sessionId)) {
      throw new Error(`session is already active: ${sessionId}`)
    }
    const entry = registry.get(sessionId)
    const cwd = entry !== undefined ? entry.cwd : params?.cwd
    if (typeof cwd !== 'string' || cwd.length === 0) {
      throw new Error(`cannot resume ${sessionId}: no cwd known (registry miss)`)
    }
    const layout = projectLayout(cwd)
    const profile = entry !== undefined ? entry.profile : 'sess-' + randomUUID().slice(0, 8)
    if (!existsSync(join(layout.state, 'profiles', profile))) await createProfile(profile, layout.state)
    const child = wire(new Child(profile, layout.state, layout.patches))
    await child.request('initialize', { protocolVersion: 1, clientCapabilities: {} }, BOOT_TIMEOUT)
    // session/load is translated to a fresh child plus session/resume.
    const result = await child.request('session/resume', { mcpServers: [], ...params }, BOOT_TIMEOUT)
    child.sessionId = sessionId
    children.set(sessionId, child)
    if (entry === undefined) {
      registry.set(sessionId, { profile, cwd, dshHome: layout.state })
      saveRegistry()
    }
    logLine('session-resume', { session: sessionId, profile })
    return result
  }

  const listSessionsCore = () => {
    const liveIds = new Set(children.keys())
    return {
      sessions: [...registry.entries()].map(([sessionId, entry]) => ({
        sessionId,
        title: entry.title ?? `session ${sessionId.slice(0, 8)}`,
        cwd: entry.cwd,
        state: liveIds.has(sessionId) ? 'live' : 'closed',
      })),
    }
  }

  const statusCore = () => ({
    pid: process.pid,
    dshHome: ROOT_DSH_HOME,
    seedProfile: SEED_PROFILE,
    seedPatch: SEED_PATCH,
    userHomePatch: USER_HOME_PATCH,
    sock: SOCK_PATH || null,
    liveSessions: children.size,
    knownSessions: registry.size,
  })

  const closeSessionCore = async (sessionId) => {
    const child = children.get(sessionId)
    if (child === undefined) {
      throw new Error(`no live session: ${sessionId}`)
    }
    const result = await child.request('session/close', { sessionId }, CALL_TIMEOUT)
    children.delete(sessionId)
    child.stop()
    logLine('session-closed', { session: sessionId })
    return result ?? {}
  }

  const sendCore = async (sessionId, text) => {
    const child = children.get(sessionId)
    if (child === undefined) {
      throw new Error(`no live session: ${sessionId} (resume it first)`)
    }
    const recorder = { texts: [], toolCalls: [] }
    const record = (msg) => {
      const update = msg?.params?.update
      if (update === undefined) return
      if (update.sessionUpdate === 'assistant_message') {
        for (const block of update.content ?? []) {
          if (block?.type === 'text') recorder.texts.push(block.text ?? '')
        }
      } else if (update.sessionUpdate === 'agent_message_chunk'
          && typeof update.content === 'object' && update.content?.type === 'text') {
        recorder.texts.push(update.content.text ?? '')
      } else if (update.sessionUpdate === 'tool_call') {
        recorder.toolCalls.push({
          title: update.title,
          rawInput: update.rawInput,
        })
      }
    }
    child.recorders.push(record)
    try {
      await child.request('session/prompt', {
        sessionId,
        prompt: [{ type: 'text', text }],
      }, PROMPT_TIMEOUT)
    } finally {
      child.recorders.splice(child.recorders.indexOf(record), 1)
    }
    if (!registry.get(sessionId)?.title) {
      const entry = registry.get(sessionId)
      if (entry !== undefined) {
        entry.title = String(text).slice(0, 60)
        saveRegistry()
      }
    }
    return {
      sessionId,
      reply: recorder.texts.join(''),
      toolCalls: recorder.toolCalls,
    }
  }

  const logsCore = (sessionId, tail = 40) => {
    const child = children.get(sessionId)
    const profile = child !== undefined
      ? child.profile
      : registry.get(sessionId)?.profile
    if (profile === undefined) throw new Error(`unknown session: ${sessionId}`)
    const path = join(LOG_DIR, `${profile}.log`)
    try {
      const lines = readFileSync(path, 'utf8').split('\n').filter((line) => line.length > 0)
      return { sessionId, profile, lines: lines.slice(-tail) }
    } catch {
      return { sessionId, profile, lines: [] }
    }
  }

  // ----- ACP front-end (stdio) -----

  const run = (handler, msg) => {
    handler(msg).catch((error) => {
      respondError(msg.id, `sandbox: ${String(error?.message ?? error)}`)
    })
  }

  const handleInitialize = async (msg) => {
    await ensurePilot()
    respond(msg.id, pilotInitialize)
  }

  const handleSessionNew = async (msg) => {
    respond(msg.id, await newSessionCore(msg.params))
  }

  const handleSessionResume = async (msg) => {
    respond(msg.id, await resumeSessionCore(msg.params))
  }

  const handleSessionList = async (msg) => {
    respond(msg.id, listSessionsCore())
  }

  const forwardSession = async (msg) => {
    const params = msg.params ?? {}
    const child = children.get(params.sessionId)
    if (child === undefined) {
      respondError(msg.id, `sandbox: no live session: ${params.sessionId}`)
      return
    }
    if (msg.method === 'session/prompt' && !registry.get(params.sessionId)?.title) {
      const entry = registry.get(params.sessionId)
      const first = (params.prompt ?? []).find((block) => block?.type === 'text')
      if (first?.text) {
        entry.title = String(first.text).slice(0, 60)
        saveRegistry()
      }
    }
    const timeout = msg.method === 'session/prompt' ? PROMPT_TIMEOUT : CALL_TIMEOUT
    const result = await child.request(msg.method, params, timeout)
    respond(msg.id, result)
    if (msg.method === 'session/close') {
      children.delete(params.sessionId)
      child.stop()
      logLine('session-closed', { session: params.sessionId })
    }
  }

  const forwardNotification = (msg) => {
    const child = children.get(msg.params?.sessionId)
    if (child !== undefined) child.send(msg)
  }

  const dispatch = (msg) => {
    if ('id' in msg && ('result' in msg || 'error' in msg)) {
      const waiter = upstreamPending.get(msg.id)
      if (waiter !== undefined) {
        upstreamPending.delete(msg.id)
        const answer = 'result' in msg ? msg.result : { outcome: { outcome: 'cancelled' } }
        waiter.child.respond(waiter.childId, answer)
      }
      return
    }
    const method = msg.method
    if (method === 'initialize') { run(handleInitialize, msg); return }
    if (method === 'authenticate') { respond(msg.id, {}); return }
    if (method === 'session/new') { run(handleSessionNew, msg); return }
    if (method === 'session/load' || method === 'session/resume') { run(handleSessionResume, msg); return }
    if (method === 'session/list') { run(handleSessionList, msg); return }
    if (typeof method === 'string' && method.startsWith('session/')) {
      if ('id' in msg) run(forwardSession, msg)
      else forwardNotification(msg)
      return
    }
    if ('id' in msg) respondError(msg.id, `sandbox: method not found: ${method}`)
  }

  const rl = createInterface({ input: process.stdin })
  rl.on('line', (line) => {
    line = line.trim()
    if (!line) return
    let msg
    try { msg = JSON.parse(line) } catch { return }
    try { dispatch(msg) } catch (error) {
      if ('id' in msg) respondError(msg.id, `sandbox: ${String(error?.message ?? error)}`)
    }
  })

  // ----- control socket front-end (CLI) -----

  let sockServer = undefined
  const startControlSocket = () => {
    const readBody = (req) => new Promise((resolve, reject) => {
      const chunks = []
      req.on('data', (chunk) => chunks.push(chunk))
      req.on('end', () => resolve(Buffer.concat(chunks).toString('utf8')))
      req.on('error', reject)
    })

    const json = (res, code, payload) => {
      const body = JSON.stringify(payload)
      res.writeHead(code, { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(body) })
      res.end(body)
    }

    const handler = async (req, res) => {
      const url = new URL(req.url ?? '/', 'http://localhost')
      try {
        if (req.method === 'GET' && url.pathname === '/status') {
          json(res, 200, statusCore())
          return
        }
        if (req.method === 'GET' && url.pathname === '/sessions') {
          json(res, 200, listSessionsCore())
          return
        }
        if (req.method === 'GET' && url.pathname === '/sessions/logs') {
          const sessionId = url.searchParams.get('sessionId') ?? ''
          const tail = Number(url.searchParams.get('tail') ?? 40)
          json(res, 200, logsCore(sessionId, Number.isFinite(tail) ? tail : 40))
          return
        }
        if (req.method === 'POST') {
          const body = (await readBody(req)).trim()
          const params = body.length > 0 ? JSON.parse(body) : {}
          if (url.pathname === '/sessions/new') {
            json(res, 200, await newSessionCore(params))
            return
          }
          if (url.pathname === '/sessions/resume') {
            json(res, 200, await resumeSessionCore(params))
            return
          }
          if (url.pathname === '/sessions/send') {
            json(res, 200, await sendCore(params.sessionId, params.text))
            return
          }
          if (url.pathname === '/sessions/close') {
            json(res, 200, await closeSessionCore(params.sessionId))
            return
          }
        }
        json(res, 404, { error: `no such route: ${req.method} ${url.pathname}` })
      } catch (error) {
        json(res, 500, { error: String(error?.message ?? error) })
      }
    }

    sockServer = createServer((req, res) => {
      handler(req, res).catch(() => {
        try { json(res, 500, { error: 'request failed' }) } catch { /* already sent */ }
      })
    })

    // A live socket owned by a healthy root stays; a stale one is replaced.
    const probe = spawn(process.execPath, ['-e',
      `const n=require('net');const s=n.connect(${JSON.stringify(SOCK_PATH)});s.on('connect',()=>process.exit(0));s.on('error',()=>process.exit(1));setTimeout(()=>process.exit(1),500)`,
    ], { stdio: 'ignore' })
    probe.on('exit', (code) => {
      if (code === 0) {
        logLine('sock-busy', { sock: SOCK_PATH })
        sockServer.close()
        sockServer = undefined
        return
      }
      try { unlinkSync(SOCK_PATH) } catch { /* nothing to remove */ }
      sockServer.listen(SOCK_PATH, () => {
        logLine('sock-listening', { sock: SOCK_PATH })
      })
      sockServer.on('error', (error) => {
        logLine('sock-error', { sock: SOCK_PATH, error: String(error) })
        sockServer = undefined
      })
    })
  }

  if (SOCK_PATH !== '') startControlSocket()

  const disposeAll = () => {
    for (const child of children.values()) child.stop()
    children.clear()
    if (pilot !== undefined) pilot.stop()
    if (sockServer !== undefined) {
      try { sockServer.close() } catch { /* already closed */ }
      try { rmSync(SOCK_PATH, { force: true }) } catch { /* gone */ }
    }
    logLine('sandbox-exit', { children: children.size })
    return Promise.resolve()
  }
  // ctx.effect(fn) runs fn as the effect body; the RETURNED function is the
  // disposer — so the body only hands back the cleanup.
  ctx.effect(() => () => disposeAll(), 'acp-sandbox.children')
}
