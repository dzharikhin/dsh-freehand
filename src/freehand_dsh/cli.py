"""freehand-dsh command line interface (stdlib argparse, no dependencies)."""

import argparse
import os
import subprocess
import sys
from pathlib import Path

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
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(_render(template, values))
    return target


def init_project(directory: Path, force: bool = False) -> Path:
    """Scaffold the project layer (.dsh/) in ``directory``.

    Every file is only-if-missing unless ``force`` (tracked-file friendly:
    user edits and promotions survive).
    """
    dsh = Path(directory) / ".dsh"
    dsh.mkdir(parents=True, exist_ok=True)
    files = {
        "AGENTS.md": _render(
            (paths.presets_dir() / "AGENTS.md").read_text(),
            {"HOME_CONFIG": paths.home_config_path()},
        ),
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
        for leftover in ("{{PNPM_BIN}}", "{{MARKET_INDEX_URL}}"):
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

    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "port", None) is None:
        args.port = paths.market_port()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
