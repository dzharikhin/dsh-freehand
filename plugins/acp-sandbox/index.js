/**
 * acp-sandbox: the dsh-freehand session router + control socket.
 *
 * Mounted by the project's root patch (launch: `dsh acp --patch .dsh/root.patch.yml`
 * from the project root), this plugin replaces the stock ACP bridge row (`acp`).
 * Every session/new spawns a dedicated child dsh process:
 *   - its own profile (sess-XXXXXXXX), seeded from the shipped `acp` template,
 *     under DSH_HOME = <clone>/state — the clone's gitignored state dir, so a
 *     plugin installed inside one session is invisible to every other session
 *     (isolation by process boundary) and nothing outside the clone is written;
 *   - `--patch <user home patch>` then `--patch <clone>/cordis.patch.yml`
 *     (later wins: the FreeHand preset + project rows override the user's
 *     machine-wide rows), each only when the file exists — the user's home
 *     patch is read-only.
 *
 * Two front-ends drive the same router:
 *   - ACP v1 on stdio (AgentDock, test drivers): `initialize` is relayed from
 *     a real dsh child (the pilot); session traffic is routed to the owning
 *     child; `session/load` (rejected by dsh) is translated into spawning a
 *     child and issuing `session/resume`; permission requests are re-issued
 *     upstream with a distinct id.
 *   - an HTTP JSON API on a per-project unix socket for CLI automation
 *     (curl --unix-socket …): status, sessions list/new/resume/send/close,
 *     child log tails. The socket path is written to <clone>/state/root.sock.
 *
 * No session may dead-end in this router: `session/load` for a session that
 * is already live here is idempotent (the live session is returned, not an
 * error); a child that dies without session/close is dropped from the live
 * map, so reload respawns it from the durable store; closing always wins,
 * killing an unresponsive child. A prompt that outruns PROMPT_TIMEOUT (30
 * min default, FREEHAND_PROMPT_TIMEOUT_MS to override) only abandons the
 * reply — the child keeps working, its late response is logged, and the
 * session stays reachable.
 *
 * All repo paths resolve from this file's own location (import.meta.url):
 * the router always serves the clone it was loaded from.
 */
import { spawn } from 'node:child_process'
import { createServer } from 'node:http'
import { createInterface } from 'node:readline'
import { createHash, randomUUID } from 'node:crypto'
import { appendFileSync, createWriteStream, existsSync, mkdirSync, readFileSync, realpathSync, rmSync, unlinkSync, watch, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

export const name = 'acp-sandbox'

/** The clone this plugin was loaded from (<project>/.dsh): plugins/x → repo root. */
const REPO_ROOT = dirname(dirname(dirname(fileURLToPath(import.meta.url))))
/** The project the clone lives in — the default cwd for new sessions. */
const PROJECT_ROOT = dirname(REPO_ROOT)
const STATE_DIR = join(REPO_ROOT, 'state')
const LOG_DIR = join(STATE_DIR, 'logs', 'sandbox-children')
const REGISTRY_PATH = join(STATE_DIR, 'sandbox-registry.json')
/** The clone's own patch: the FreeHand preset + the project layer rows. */
const PROJECT_PATCH = join(REPO_ROOT, 'cordis.patch.yml')
// The root process boots with the user's native dsh home; its home layer
// (providers, default model — the user's machine-wide rows) is passed to
// every child BEFORE the project patch, so preset/project rows win.
const USER_HOME_PATCH = join(process.env.DSH_HOME ?? join(homedir(), '.dsh'), 'cordis.patch.yml')
// Per-project control socket, so several projects can run roots at once;
// FREEHAND_DSH_SOCK overrides (tests, exotic setups).
const SOCK_PATH = process.env.FREEHAND_DSH_SOCK
  ?? join(process.env.XDG_RUNTIME_DIR ?? '/tmp',
    `dsh-freehand-${createHash('sha1').update(realpathSync(REPO_ROOT)).digest('hex').slice(0, 8)}.sock`)
const SOCK_POINTER = join(STATE_DIR, 'root.sock')
// Promotion list: sessions append package NAMES (never YAML — the router
// generates the patch rows), one per line; `pnpm add` puts the code into
// the clone's node_modules first.
const PROMOTED_LIST = join(REPO_ROOT, 'promoted.txt')
const GENERATED_PATCH = join(STATE_DIR, 'promoted.generated.patch.yml')

/** Env-provided timeout in ms; garbage and non-positive values fall back. */
const positiveMsFromEnv = (name, fallback) => {
  const parsed = Number(process.env[name])
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback
}

const BOOT_TIMEOUT = 240_000
// CALL_TIMEOUT bounds routing calls (session/close etc.); a hung child
// must not pin a close forever — FREEHAND_CALL_TIMEOUT_MS to override.
const CALL_TIMEOUT = positiveMsFromEnv('FREEHAND_CALL_TIMEOUT_MS', 120_000)
// One agent turn (edits, builds, test runs) easily outruns a quarter hour.
// 30 min default; FREEHAND_PROMPT_TIMEOUT_MS overrides (ms, > 0). The
// timeout abandons the reply, never the session: the child keeps working,
// the late response is logged, session/load stays idempotent.
const PROMPT_TIMEOUT = positiveMsFromEnv('FREEHAND_PROMPT_TIMEOUT_MS', 1_800_000)

const logLine = (kind, data) => {
  try {
    appendFileSync(join(STATE_DIR, 'logs', 'sandbox-root.log'),
      JSON.stringify({ time: Date.now(), kind, data }) + '\n')
  } catch { /* logging must never break serving */ }
}

const dshEntry = () => process.argv[1]

/**
 * Regenerate the promotions overlay from promoted.txt. Every name actually
 * installed in the clone's node_modules becomes one insert row with an
 * absolute file URL (a relative path would anchor beside this generated
 * file, which lives in state/). Deterministic: sessions never write YAML —
 * a typo in a name is logged and skipped, not fatal.
 */
const promotedPatchFile = () => {
  mkdirSync(STATE_DIR, { recursive: true })
  const rows = []
  if (existsSync(PROMOTED_LIST)) {
    for (const raw of readFileSync(PROMOTED_LIST, 'utf8').split('\n')) {
      const line = raw.trim()
      if (!line || line.startsWith('#')) continue
      const name = !line.startsWith('@') && line.lastIndexOf('@') > 0
        ? line.slice(0, line.lastIndexOf('@'))
        : line
      const entry = join(REPO_ROOT, 'node_modules', name, 'lib', 'index.js')
      if (!existsSync(entry)) {
        logLine('promoted-missing', { name })
        continue
      }
      const id = `tool-${name}`.replace(/[^a-zA-Z0-9-]/g, '-')
      rows.push(`- insert:\n    - id: ${id}\n      name: ${pathToFileURL(entry).href}\n`)
    }
  }
  const body = rows.length === 0 ? '[]\n' : rows.join('')
  if (!existsSync(GENERATED_PATCH) || readFileSync(GENERATED_PATCH, 'utf8') !== body) {
    writeFileSync(GENERATED_PATCH, body)
    logLine('promoted-regenerated', { rows: rows.length })
  }
  return GENERATED_PATCH
}

/**
 * Child launch layout: the user's home patch first, the clone's own patch
 * (FreeHand preset + project rows) last — later overlays win. The generated
 * promotions overlay is always present, so every child watches it and HMR
 * delivers new promotions into running sessions.
 */
const layout = () => {
  const patches = []
  if (existsSync(USER_HOME_PATCH)) patches.push(USER_HOME_PATCH)
  if (existsSync(PROJECT_PATCH)) patches.push(PROJECT_PATCH)
  patches.push(promotedPatchFile())
  return { state: STATE_DIR, patches }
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
    this.onExit = () => {}
    this.dead = false
    this.proc.on('exit', (code, signal) => {
      this.dead = true
      for (const waiter of this.pending.values()) {
        clearTimeout(waiter.timer)
        waiter.reject(new Error(`acp-sandbox: child ${profile} exited`))
      }
      this.pending.clear()
      logLine('child-exit', { profile, code, signal })
      try { this.onExit(this) } catch { /* router cleanup must never break the child */ }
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
      } else {
        // Nobody waits for this response: the request timed out upstream
        // while the child kept working. The reply is dropped, the work is
        // not — log it so a run that actually finished is visible.
        logLine('late-response', { profile: this.profile, id: msg.id })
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
      this.pending.set(id, { resolve, timer, reject, method })
      this.send({ jsonrpc: '2.0', id, method, params: params ?? {} })
    })
  }

  respond(id, result) {
    this.send({ jsonrpc: '2.0', id, result })
  }

  stop() {
    if (this.dead) return
    try { this.proc.stdin.end() } catch { /* already closed */ }
    const proc = this.proc
    const killTimer = setTimeout(() => { try { proc.kill('SIGKILL') } catch { /* gone */ } }, 8_000)
    proc.once('exit', () => clearTimeout(killTimer))
  }
}

export function apply(ctx, config = {}) {
  mkdirSync(LOG_DIR, { recursive: true })

  // The promotions overlay exists from the moment the router boots (so every
  // child watches it), and promoted.txt changes regenerate it — dsh's HMR
  // then reloads the running sessions that watch the generated file.
  let promotedWatcher
  try {
    if (!existsSync(PROMOTED_LIST)) {
      writeFileSync(PROMOTED_LIST,
        '# Promoted plugins: one package name per line (npm name, optional @version).\n'
        + '# Run `pnpm add <name>@<version>` in .dsh first; the router wires the tool\n'
        + '# into every session (this file is watched live).\n')
    }
    promotedPatchFile()
    promotedWatcher = watch(PROMOTED_LIST, () => {
      try { promotedPatchFile() } catch { /* logged on write failure */ }
    })
  } catch { /* promotions are best effort */ }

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
    // Bounded even on a hung spawn: a load must never hang forever.
    const timer = setTimeout(() => {
      try { proc.kill('SIGKILL') } catch { /* gone */ }
      reject(new Error(`acp-sandbox: profile creation timed out: ${profile}`))
    }, BOOT_TIMEOUT)
    proc.on('exit', (code) => {
      clearTimeout(timer)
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
    child.onExit = (dead) => {
      // A child that died without session/close (crash, OOM kill, manual
      // kill) must not stay "active" forever: drop its session so a later
      // load can respawn it from the durable store.
      for (const [sid, entry] of children) {
        if (entry === dead) {
          children.delete(sid)
          logLine('session-dropped', { session: sid, profile: dead.profile })
        }
      }
    }
    return child
  }

  const ensurePilot = async () => {
    if (pilot !== undefined && !pilot.dead) return pilot
    pilot = undefined
    const profile = 'fh-pilot'
    if (!existsSync(join(STATE_DIR, 'profiles', profile))) await createProfile(profile, STATE_DIR)
    const candidate = wire(new Child(profile, STATE_DIR, layout().patches))
    try {
      pilotInitialize = await candidate.request('initialize', { protocolVersion: 1, clientCapabilities: {} }, BOOT_TIMEOUT)
    } catch (error) {
      candidate.stop()
      throw error
    }
    pilot = candidate
    logLine('pilot-ready', { profile })
    return pilot
  }

  // ----- core operations shared by both front-ends (throw on failure) -----

  const newSessionCore = async (params) => {
    const cwd = params?.cwd || PROJECT_ROOT
    if (typeof cwd !== 'string' || cwd.length === 0) {
      throw new Error('session/new requires a cwd (the project root)')
    }
    const profile = 'sess-' + randomUUID().slice(0, 8)
    const { state, patches } = layout()
    await createProfile(profile, state)
    const child = wire(new Child(profile, state, patches))
    let result
    try {
      await child.request('initialize', { protocolVersion: 1, clientCapabilities: {} }, BOOT_TIMEOUT)
      result = await child.request('session/new', { mcpServers: [], cwd, ...params }, BOOT_TIMEOUT)
      child.sessionId = result.sessionId
      children.set(result.sessionId, child)
    } catch (error) {
      // A half-booted child must not leak: stop it before failing the call.
      child.stop()
      throw error
    }
    registry.set(result.sessionId, { profile, cwd, dshHome: state })
    saveRegistry()
    logLine('session-new', { session: result.sessionId, profile, dshHome: state, patches })
    return result
  }

  const resumeSessionCore = async (params) => {
    const sessionId = params?.sessionId
    const live = children.get(sessionId)
    if (live !== undefined) {
      if (!live.dead) {
        // Idempotent load: the client is re-attaching to a session this
        // router already serves (a retry after a slow prompt, a re-opened
        // tab). Erroring here used to strand the client — the only way out
        // was a router restart; the live session is the answer.
        logLine('session-already-live', { session: sessionId, profile: live.profile })
        return { sessionId }
      }
      // Dead child the exit hook has not reached yet: drop it, respawn.
      children.delete(sessionId)
    }
    const entry = registry.get(sessionId)
    const cwd = entry !== undefined ? entry.cwd : (params?.cwd || PROJECT_ROOT)
    if (typeof cwd !== 'string' || cwd.length === 0) {
      throw new Error(`cannot resume ${sessionId}: no cwd known (registry miss)`)
    }
    const { state, patches } = layout()
    const profile = entry !== undefined ? entry.profile : 'sess-' + randomUUID().slice(0, 8)
    if (!existsSync(join(state, 'profiles', profile))) await createProfile(profile, state)
    const child = wire(new Child(profile, state, patches))
    let result
    try {
      await child.request('initialize', { protocolVersion: 1, clientCapabilities: {} }, BOOT_TIMEOUT)
      // session/load is translated to a fresh child plus session/resume.
      result = await child.request('session/resume', { mcpServers: [], ...params }, BOOT_TIMEOUT)
      child.sessionId = sessionId
      const previous = children.get(sessionId)
      children.set(sessionId, child)
      // A concurrent duplicate load raced us to the same session: the
      // loser's child would leak — stop it, the winner owns the session.
      if (previous !== undefined && previous !== child) previous.stop()
    } catch (error) {
      child.stop()
      throw error
    }
    if (entry === undefined) {
      registry.set(sessionId, { profile, cwd, dshHome: state })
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
    repoRoot: REPO_ROOT,
    projectRoot: PROJECT_ROOT,
    projectPatch: PROJECT_PATCH,
    userHomePatch: USER_HOME_PATCH,
    sock: SOCK_PATH,
    liveSessions: children.size,
    knownSessions: registry.size,
  })

  const closeSessionCore = async (sessionId) => {
    const child = children.get(sessionId)
    if (child === undefined) {
      throw new Error(`no live session: ${sessionId}`)
    }
    let result = {}
    try {
      result = await child.request('session/close', { sessionId }, CALL_TIMEOUT) ?? {}
    } catch (error) {
      // Unresponsive or dead child: the close still wins — session state
      // lives in the durable store, killing the process is safe recovery.
      logLine('session-close-forced', {
        session: sessionId,
        profile: child.profile,
        reason: String(error?.message ?? error),
      })
    }
    children.delete(sessionId)
    child.stop()
    logLine('session-closed', { session: sessionId })
    return result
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
    if (msg.method === 'session/prompt') {
      const entry = registry.get(params.sessionId)
      const first = (params.prompt ?? []).find((block) => block?.type === 'text')
      if (entry !== undefined && !entry.title && first?.text) {
        entry.title = String(first.text).slice(0, 60)
        saveRegistry()
      }
    }
    const timeout = msg.method === 'session/prompt' ? PROMPT_TIMEOUT : CALL_TIMEOUT
    let result
    let failure
    try {
      result = await child.request(msg.method, params, timeout)
    } catch (error) {
      failure = String(error?.message ?? error)
    }
    if (msg.method === 'session/close') {
      // Closing always wins, even for a gone or hung child: the session
      // state is durable, the process is disposable.
      children.delete(params.sessionId)
      child.stop()
      logLine('session-closed', { session: params.sessionId, ...(failure ? { forced: failure } : {}) })
      respond(msg.id, result ?? {})
      return
    }
    if (failure !== undefined) respondError(msg.id, `sandbox: ${failure}`)
    else respond(msg.id, result)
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
        try {
          mkdirSync(STATE_DIR, { recursive: true })
          writeFileSync(SOCK_POINTER, SOCK_PATH + '\n')
        } catch { /* pointer is best effort */ }
      })
      sockServer.on('error', (error) => {
        logLine('sock-error', { sock: SOCK_PATH, error: String(error) })
        sockServer = undefined
      })
    })
  }

  if (SOCK_PATH !== '') startControlSocket()

  const disposeAll = () => {
    const live = children.size
    for (const child of children.values()) child.stop()
    children.clear()
    if (pilot !== undefined) pilot.stop()
    try { promotedWatcher?.close() } catch { /* already closed */ }
    if (sockServer !== undefined) {
      try { sockServer.close() } catch { /* already closed */ }
      try { rmSync(SOCK_PATH, { force: true }) } catch { /* gone */ }
      try { rmSync(SOCK_POINTER, { force: true }) } catch { /* gone */ }
    }
    // Log the real live count (after clear it would always read 0).
    logLine('sandbox-exit', { children: live })
    return Promise.resolve()
  }
  // ctx.effect(fn) runs fn as the effect body; the RETURNED function is the
  // disposer — so the body only hands back the cleanup.
  ctx.effect(() => () => disposeAll(), 'acp-sandbox.children')
}
