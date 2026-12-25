"""freehand-dsh command line interface (stdlib argparse, no dependencies)."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from . import ctl
from . import market as market_mod
from . import paths, vendor


def _render(template: str, values: dict) -> str:
    text = template
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", str(value))
    return text


def render_home_config(force: bool = False) -> Path:
    """Materialize the HOME layer patch (global default) from the preset.

    Only-if-missing unless ``force``: user edits survive.
    """
    target = paths.home_config_path()
    if target.exists() and not force:
        return target
    template = (paths.presets_dir() / "home.patch.yml").read_text()
    values = {
        "PNPM_BIN": paths.pnpm_bin(),
        "MARKET_INDEX_URL": paths.market_index_url(),
        "METER_PLUGIN": paths.repo_root() / "plugins" / "meter" / "index.js",
        "COMPACT_PLUGIN": paths.repo_root() / "plugins" / "compact" / "index.js",
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(_render(template, values))
    return target


CONTRACT_BEGIN = "<!-- freehand-dsh:begin (managed by freehand-dsh init; edit freely) -->"
CONTRACT_END = "<!-- freehand-dsh:end -->"


def init_project(directory: Path, force: bool = False) -> Path:
    """Scaffold the project layer (.dsh/) in ``directory``.

    Every file is only-if-missing unless ``force`` (tracked-file friendly:
    user edits and promotions survive). The layer contract is appended to
    the project's ``AGENTS.md`` as a managed block — dsh loads AGENTS.md
    through its standard workspace-instruction chain, so every session sees
    the contract.
    """
    dsh = Path(directory) / ".dsh"
    dsh.mkdir(parents=True, exist_ok=True)
    files = {
        "cordis.patch.yml": (paths.presets_dir() / "project.patch.yml").read_text(),
        "package.json": (paths.presets_dir() / "project.package.json").read_text(),
        ".npmrc": f"registry={paths.market_registry_base()}\n",
    }
    for name, content in files.items():
        target = dsh / name
        if target.exists() and not force:
            continue
        target.write_text(content)
    (dsh / "skills").mkdir(exist_ok=True)

    agents = Path(directory) / "AGENTS.md"
    contract = (paths.presets_dir() / "AGENTS.md").read_text().rstrip("\n")
    if agents.exists():
        existing = agents.read_text()
        if CONTRACT_BEGIN not in existing and not force:
            with open(agents, "a") as fh:
                fh.write(f"\n{CONTRACT_BEGIN}\n{contract}\n{CONTRACT_END}\n")
        elif force and CONTRACT_BEGIN in existing:
            start = existing.index(CONTRACT_BEGIN)
            end = existing.index(CONTRACT_END) + len(CONTRACT_END)
            agents.write_text(existing[:start] + f"{CONTRACT_BEGIN}\n{contract}\n{CONTRACT_END}" + existing[end:])
    else:
        agents.write_text(f"{CONTRACT_BEGIN}\n{contract}\n{CONTRACT_END}\n")

    gitignore = Path(directory) / ".gitignore"
    needed = [line for line in (".dsh/state/", ".dsh/node_modules/") if line]
    if gitignore.exists():
        existing = gitignore.read_text().splitlines()
        missing = [line for line in needed if line not in existing]
        if missing:
            with open(gitignore, "a") as fh:
                fh.write(("\n" if existing and existing[-1] != "" else "") + "\n".join(missing) + "\n")
    else:
        gitignore.write_text("\n".join(needed) + "\n")
    return dsh


def cmd_doctor(args) -> int:
    checks = []

    def check(name: str, ok: bool, detail: str = "") -> bool:
        checks.append((name, ok, detail))
        status = "OK " if ok else "FAIL"
        print(f"[{status}] {name}" + (f" — {detail}" if detail else ""))
        return ok

    # node / dsh vendor
    node_missing = not paths.node_bin().exists()
    dsh_missing = not paths.dsh_bin().exists()
    if node_missing or dsh_missing:
        print("[..  ] vendor: installing node + dsh + pnpm (pinned)")
        try:
            vendor.ensure_vendor()
        except Exception as exc:
            print(f"[FAIL] vendor install: {exc}", file=sys.stderr)
            return 1
    check("node", paths.node_bin().exists(), str(paths.node_bin()))
    check("dsh", paths.dsh_bin().exists(), str(paths.dsh_bin()))
    check("pnpm", paths.pnpm_bin().exists(), str(paths.pnpm_bin()))

    # HOME config
    home = paths.home_config_path()
    home_ok = home.exists()
    check("home config", home_ok, str(home) + ("" if home_ok else " (run: freehand-dsh init)"))
    if home_ok:
        text = home.read_text()
        pnpm_ok = str(paths.pnpm_bin()) in text
        check("home config pnpmCommand", pnpm_ok, "re-render: freehand-dsh init --refresh")
        for name in ("meter", "compact"):
            plugin = paths.repo_root() / "plugins" / name / "index.js"
            check(f"{name} plugin file", plugin.exists(), str(plugin))
            check(f"{name} plugin referenced", str(plugin) in text,
                  "re-render: freehand-dsh init --refresh")
        for leftover in ("{{PNPM_BIN}}", "{{MARKET_INDEX_URL}}",
                         "{{METER_PLUGIN}}", "{{COMPACT_PLUGIN}}"):
            if leftover in text:
                check("home config placeholders", False, leftover)
                break

    # market reachability (warning-only)
    import urllib.request

    index_url = paths.market_index_url()
    try:
        with urllib.request.urlopen(index_url, timeout=3) as resp:
            resp.read(64)
        check("market index", True, index_url)
    except Exception as exc:
        print(f"[warn] market index unreachable: {index_url} ({exc})")
        print("       start it with: freehand-dsh market serve")

    # credentials (warning-only)
    for var in ("ZAI_TOKEN", "DEEPSEEK_API_KEY"):
        if os.environ.get(var):
            check(f"env {var}", True, "present")
            break
    else:
        print("[warn] no ZAI_TOKEN / DEEPSEEK_API_KEY in environment — sessions cannot run")

    return 0 if all(ok for _, ok, _ in checks) else 1


def cmd_init(args) -> int:
    try:
        vendor.ensure_vendor()
    except Exception as exc:
        print(f"[FAIL] vendor: {exc}", file=sys.stderr)
        return 1
    home = render_home_config(force=args.refresh)
    print(f"HOME config: {home}")
    project = init_project(Path(args.project).resolve(), force=args.refresh)
    print(f"project layer: {project}")
    return 0


def cmd_root(args) -> int:
    try:
        vendor.ensure_vendor()
    except Exception as exc:
        print(f"[FAIL] vendor: {exc}", file=sys.stderr)
        return 1
    home = render_home_config(force=False)
    if not home.exists():
        print("[FAIL] home config could not be rendered", file=sys.stderr)
        return 1
    command = [
        str(paths.dsh_bin()),
        "--profile", paths.root_profile_name(),
        "--patch", str(paths.root_overlay_path()),
    ]
    if args.dsh_args:
        command += args.dsh_args
    env = paths.root_env()
    print(
        f"root: {' '.join(command)}\n"
        f"  DSH_HOME={env['DSH_HOME']}\n"
        f"  HOME config={env['FREEHAND_DSH_HOME_CONFIG']}",
        file=sys.stderr, flush=True,
    )
    os.execvpe(command[0], command, env)
    return 1  # unreachable


def cmd_market(args) -> int:
    if args.action == "serve":
        market_mod.serve(paths.market_dir(), args.port)
        return 0
    if args.action == "publish":
        market_mod.publish(Path(args.pkg), paths.market_dir(), paths.market_registry_base())
        print(f"published {args.pkg} -> {paths.market_dir()}")
        return 0
    return 1


def cmd_status(args) -> int:
    try:
        info = ctl.status()
    except (ConnectionError, RuntimeError) as exc:
        print(f"root router unavailable: {exc}", file=sys.stderr)
        return 1
    print(f"pid {info.get('pid')} · live {info.get('liveSessions')} / known "
          f"{info.get('knownSessions')} sessions")
    print(f"  DSH_HOME  {info.get('dshHome')}")
    print(f"  HOME cfg  {info.get('homeConfig')}")
    print(f"  sock      {info.get('sock')}")
    return 0


def cmd_sessions(args) -> int:
    try:
        items = ctl.sessions()
    except (ConnectionError, RuntimeError) as exc:
        print(f"root router unavailable: {exc}", file=sys.stderr)
        return 1
    if not items:
        print("no sessions")
        return 0
    width = max(len(s["sessionId"]) for s in items)
    for s in items:
        print(f"{s['sessionId']:{width}}  {s.get('state', '?'):6}  "
              f"{(s.get('title') or '')[:48]!s:50}  {s.get('cwd', '')}")
    return 0


def cmd_ctl_new(args) -> int:
    cwd = str(Path(args.cwd).resolve())
    session_id = ctl.new_session(cwd)
    print(session_id)
    return 0


def cmd_ctl_send(args) -> int:
    result = ctl.send(args.session, args.text, timeout=args.timeout)
    for call in result.get("toolCalls", []):
        print(f"[tool] {call.get('title')} {json.dumps(call.get('rawInput'))[:160]}",
              file=sys.stderr)
    print(result.get("reply", ""))
    return 0


def cmd_ctl_close(args) -> int:
    ctl.close_session(args.session)
    print(f"closed {args.session}")
    return 0


def cmd_ctl_logs(args) -> int:
    result = ctl.logs(args.session, tail=args.tail)
    for line in result.get("lines", []):
        print(line)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="freehand-dsh",
        description="Isolated extensible dsh sessions with a FreeHand-style default.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor", help="deploy/verify the vendor stand and config")
    doctor.set_defaults(func=cmd_doctor)

    init = sub.add_parser("init", help="render HOME config + scaffold .dsh/ in a project")
    init.add_argument("--project", default=".", help="project directory (default: cwd)")
    init.add_argument("--refresh", action="store_true",
                      help="re-render templates (overwrites tracked-file edits)")
    init.set_defaults(func=cmd_init)

    root = sub.add_parser("root", help="exec the root router dsh (ACP on stdio)")
    root.add_argument("dsh_args", nargs="*", help="extra args passed to dsh")
    root.set_defaults(func=cmd_root)

    market = sub.add_parser("market", help="local plugin market")
    market_sub = market.add_subparsers(dest="action", required=True)
    serve = market_sub.add_parser("serve", help="serve index.json + npm registry")
    serve.add_argument("--port", type=int, default=None)
    serve.set_defaults(func=cmd_market)
    market_pub = market_sub.add_parser("publish", help="publish a plugin package dir")
    market_pub.add_argument("pkg")
    market_pub.set_defaults(func=cmd_market)

    status = sub.add_parser("status", help="root router status (via control socket)")
    status.set_defaults(func=cmd_status)
    sessions = sub.add_parser("sessions", help="list sessions known to the root router")
    sessions.set_defaults(func=cmd_sessions)
    ctl_new = sub.add_parser("new", help="create a session (prints its id)")
    ctl_new.add_argument("--cwd", default=".", help="project directory for the session")
    ctl_new.set_defaults(func=cmd_ctl_new)
    ctl_send = sub.add_parser("send", help="send one prompt to a live session")
    ctl_send.add_argument("session", help="session id")
    ctl_send.add_argument("text", help="prompt text")
    ctl_send.add_argument("--timeout", type=float, default=900)
    ctl_send.set_defaults(func=cmd_ctl_send)
    ctl_close = sub.add_parser("close", help="close a live session")
    ctl_close.add_argument("session", help="session id")
    ctl_close.set_defaults(func=cmd_ctl_close)
    ctl_logs = sub.add_parser("logs", help="tail a session child's stderr log")
    ctl_logs.add_argument("session", help="session id")
    ctl_logs.add_argument("--tail", type=int, default=40)
    ctl_logs.set_defaults(func=cmd_ctl_logs)

    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "port", None) is None:
        args.port = paths.market_port()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
