"""freehand-dsh command line: doctor, market, control plane (stdlib only).

Setup is intentionally NOT here: scripts/setup.sh and
scripts/project-init.sh mirror the manual instructions in README.md, and
plain `dsh --profile freehand-dsh-root` is the launch command.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import ctl
from . import market as market_mod
from . import paths, vendor


def cmd_doctor(args) -> int:
    checks = []

    def check(name: str, ok: bool, detail: str = "") -> bool:
        checks.append((name, ok, detail))
        status = "OK " if ok else "FAIL"
        print(f"[{status}] {name}" + (f" — {detail}" if detail else ""))
        return ok

    # dsh availability: user's PATH first, then the test/vendor fallback.
    if args.vendor and not paths.dsh_bin().exists():
        print("[..  ] vendor: installing pinned node + dsh + pnpm")
        vendor.install_node()
        vendor.install_dsh()
    dsh_on_path = bool(subprocess.run(["which", "dsh"], capture_output=True).stdout)
    if not dsh_on_path and paths.dsh_bin().exists():
        check("dsh", True, f"vendored: {paths.dsh_bin()} (not on PATH)")
    else:
        check("dsh", dsh_on_path, "on PATH" if dsh_on_path else
              "not on PATH — install dsh or run: freehand-dsh doctor --vendor")

    dsh_home = Path(os.environ.get("DSH_HOME") or str(Path.home() / ".dsh"))
    profiles = dsh_home / "profiles"
    for name in (paths.ROOT_PROFILE, paths.SEED_PROFILE):
        profile_dir = profiles / name
        patch = profile_dir / "cordis.patch.yml"
        check(f"profile {name}", patch.exists(), str(patch))
        if patch.exists():
            link = profile_dir / "plugins"
            check(f"profile {name} plugins link",
                  link.is_symlink() and (link / "acp-sandbox" / "index.js").exists(),
                  str(link))
            text = patch.read_text()
            for plugin in ("meter", "compact"):
                if name == paths.ROOT_PROFILE or f"plugins/{plugin}" not in text:
                    continue
                check(f"{name} references {plugin}", f"plugins/{plugin}/index.js" in text)
    pnpm = os.environ.get("FREEHAND_DSH_PNPM") or shutil.which("pnpm")
    check("pnpm", bool(pnpm), str(pnpm or "not found"))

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
    print(f"  seed      {info.get('seedProfile')} ({info.get('seedPatch')})")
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
        description="Auxiliary CLI for the freehand-dsh dsh profiles. "
                    "Sessions themselves run as plain `dsh --profile ...`.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor", help="verify the freehand-dsh setup")
    doctor.add_argument("--vendor", action="store_true",
                        help="install a pinned node+dsh into the state dir first "
                             "(for machines without dsh; used by the test stand)")
    doctor.set_defaults(func=cmd_doctor)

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
