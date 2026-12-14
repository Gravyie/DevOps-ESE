"""plumb: keep your CloudFormation stacks matching Git.

Get started:
  plumb setup                 install Plumb in your AWS account (about 3 minutes)
  plumb watch <stack>         start protecting a CloudFormation stack
  plumb status                is everything matching Git? does anything need me?

Day to day:
  plumb history               what changed, who changed it, what Plumb did
  plumb show <id>             one change in detail: Git vs live, every step
  plumb undo <id>             put it back the way Git says
  plumb keep <id>             keep the change (then update Git within 72h)
  plumb check [stack]         compare everything with Git right now
  plumb autofix on|off        let Plumb undo risky changes by itself, or only report
  plumb ui                    open the web view on http://127.0.0.1:8710

Try it, and clean up:
  plumb try [scenario]        break the example stack on purpose and watch Plumb react
  plumb uninstall             remove Plumb and everything it created
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import datetime

from . import __version__, settings, view

# ── output helpers ──────────────────────────────────────────────────────────
TTY = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
C = {"g": "32", "y": "33", "r": "31", "b": "1", "d": "2", "o": "38;5;202"}


def c(code: str, s: str) -> str:
    return f"\033[{C[code]}m{s}\033[0m" if TTY else s


STATE_COLOR = {"fixed": "g", "needs-you": "y", "reported": "y", "working": "d", "off": "y", "problem": "r", "kept": "d"}
MARK = {"fixed": "✓", "needs-you": "!", "reported": "i", "working": "…", "off": "○", "problem": "✗", "kept": "–"}


def badge(i: dict) -> str:
    st = i["state"]
    return c(STATE_COLOR.get(st, "d"), f"{MARK.get(st, '·')} {i['state_label']}")


def die(msg: str, code: int = 1):
    print(c("r", "error: ") + msg, file=sys.stderr)
    sys.exit(code)


def ask(q: str) -> bool:
    try:
        return input(f"{q} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def connect(a):
    from .aws import NotInstalled, Plumb
    try:
        p = Plumb(region=a.region)
    except NotInstalled as e:
        die(str(e))
    except Exception as e:  # credentials, network
        die(f"Cannot reach AWS: {e}\n       Check your credentials (aws sts get-caller-identity) or AWS_PROFILE.")
    if not p.installed():
        die(f"Plumb is not installed in {p.account} / {p.region}. Run `plumb setup` (or pass --region).")
    return p


def header(p):
    af = c("g", "auto-fix ON") if p.autofix() else c("y", "auto-fix OFF (only reporting)")
    print(f"{c('o', 'plumb')} · account {p.account} · {p.region} · {af}\n")


# ── commands ────────────────────────────────────────────────────────────────
def cmd_setup(a):
    import boto3

    from . import installer
    region = settings.region(a.region)
    if not region:
        die("Pick a region: plumb setup --region ap-south-1")
    s = boto3.session.Session(region_name=region)
    try:
        who = s.client("sts").get_caller_identity()
    except Exception as e:
        die(f"No working AWS credentials: {e}")
    print(f"{c('o', 'plumb setup')}  account {who['Account']} · region {region} · as {who['Arn'].split(':')[-1]}\n")
    example = a.example
    if example is None and sys.stdin.isatty() and not (installer.workdir(who["Account"], region) / "infra" / "terraform.tfvars.json").exists():
        example = ask("Also create a small example stack to try Plumb on? (free tier: a VPC, a security group, a bucket, a setting)")

    def confirm(info):
        for n in info["notes"]:
            print("  " + c("d", n))
        print(f"  Terraform plan: {info['summary'] or 'see above'}")
        print(f"  Files and state: {info['workdir']}\n")
        return a.yes or info["summary"].startswith("No changes") or ask("Apply this?")

    print("  Preparing (terraform init + plan)…")
    try:
        r = installer.setup(s, email=a.email, example=example, autofix=None if a.autofix is None else a.autofix == "on",
                            github_repo=a.github_repo, confirm=confirm)
    except installer.SetupError as e:
        die(str(e))
    if not r["applied"]:
        print("Nothing changed.")
        return
    print(c("g", "\n✓ Plumb is installed.") + " Next:\n")
    if r["vars"].get("example_stack"):
        print("  plumb status              the example stack is already being watched")
        print("  plumb try open-ssh        break it on purpose and watch Plumb fix it")
    else:
        print("  plumb watch <your-stack>  start protecting one of your CloudFormation stacks")
    print("  plumb ui                  the web view\n")
    print(c("d", "  Tip: CloudTrail can take ~5-10 minutes after a fresh install before it delivers events."))
    print(c("d", "  Until then the regular full check (every 6h, or `plumb check`) still catches changes."))
    if a.email:
        print(c("d", f"  AWS sent a confirmation email to {a.email}. Click it to receive alerts."))


def cmd_uninstall(a):
    import boto3

    from . import installer
    region = settings.region(a.region)
    s = boto3.session.Session(region_name=region)

    def confirm(info):
        print(f"This removes Plumb and everything it created from {info['account']} / {info['region']},")
        print("including the example stack (if any) and Plumb's history of changes. Your own stacks are not touched,")
        print("but they keep their plumb:governed tag (harmless; `plumb unwatch` before uninstalling removes it).\n")
        return a.yes or ask("Uninstall?")

    try:
        r = installer.uninstall(s, confirm=confirm)
    except installer.SetupError as e:
        die(str(e))
    if not r["removed"]:
        return
    print()
    for g in r.get("cleaned", []):
        print(f"  deleted test security group {g}")
    if r["leftovers"]:
        print(c("r", "Some things are still there:"))
        for x in r["leftovers"]:
            print("  " + x)
        sys.exit(1)
    print(c("g", "✓ Uninstalled. Checked: no Plumb resources left that can cost money."))


def cmd_status(a):
    p = connect(a)
    header(p)
    stacks = p.watched()
    if not stacks:
        print("Not watching any stacks yet. Start with: plumb watch <stack-name>\n")
    for st in stacks:
        res = st.get("resources", [])
        drifted = [r for r in res if r["drift"] in ("MODIFIED", "DELETED")]
        if st["drift"] == "IN_SYNC" or (st["drift"] != "DRIFTED" and not drifted):
            line = c("g", "✓ ") + c("b", st["name"]) + f"  {len(res)} resources, all match Git"
        elif st["drift"] == "NOT_CHECKED":
            line = c("d", "○ ") + c("b", st["name"]) + "  not checked yet (plumb check)"
        else:
            line = c("y", "! ") + c("b", st["name"]) + f"  {len(drifted)} of {len(res)} resources differ from Git"
        when = c('d', f"(checked {view.ago(st['checked_at'])})") if st['checked_at'] else ''
        print(f"  {line}  {when}")
    inc = p.incidents()
    need = [i for i in inc if i["state"] in ("needs-you", "reported", "off", "problem")]
    if need:
        print(c("b", f"\nNeeds you ({len(need)})"))
        for i in need:
            print(f"  {c('b', i['short'])}  {i['what']}")
            print(f"        {i['where']} · {i['who']} · {view.ago(i['detected_at'])}")
            print(f"        {badge(i)}  {c('d', i['outcome'])}")
            print(f"        → plumb undo {i['short']}" + (f"   or   plumb keep {i['short']}" if i["can_keep"] else "") + "\n")
    else:
        print(c("g", "\nNothing needs you."))
    s = view.stats(inc)
    if s["changes_7d"]:
        fix = f", typically put back in {view.explain.duration(s['median_fix_ms'])}" if s["median_fix_ms"] else ""
        print(c("d", f"\nLast 7 days: {s['changes_7d']} changes caught, {s['auto_fixed_7d']} fixed automatically{fix}."))
    print(c("d", "More: plumb history · plumb ui"))


def cmd_history(a):
    p = connect(a)
    inc = p.incidents()
    if not a.all:
        inc = view.visible(inc)
    inc = inc[: a.n]
    if not inc:
        print("No changes recorded yet.")
        return
    for i in inc:
        when = datetime.fromtimestamp(i["detected_at"] / 1000).strftime("%b %d %H:%M")
        print(f"{c('d', when)}  {c('b', i['short'])}  {i['what']}")
        print(f"{' ' * 20}{c('d', i['where'] + ' · ' + i['who'])}")
        print(f"{' ' * 20}{badge(i)}  {c('d', i['outcome'])}\n")
    print(c("d", "Details: plumb show <id>"))


def cmd_show(a):
    p = connect(a)
    try:
        i = p.incident(a.id)
    except LookupError as e:
        die(str(e))
    print(c("b", i["what"]))
    print(f"{i['where']}  {c('d', '(' + (i.get('resource_type') or '') + ' ' + str(i.get('physical_id')) + ')')}")
    when = datetime.fromtimestamp((i.get("changed_at") or i["detected_at"]) / 1000).strftime("%Y-%m-%d %H:%M:%S")
    via = f" with {i['event_name']}" if i.get("event_name") else ""
    ip = f" from {i['source_ip']}" if i.get("source_ip") else ""
    if i["who"].startswith("found by"):  # no CloudTrail event: we know when Plumb found it, not who changed it
        print(f"{i['who'].capitalize()} at {when}\n")
    else:
        print(f"Changed by {i['who']}{via} at {when}{ip}\n")
    if i["diff"]:
        w = max(len(d["git"]) for d in i["diff"])
        w = min(max(w, 10), 48)
        print(f"  {c('d', 'In Git'.ljust(w))}   {c('d', 'Live now')}")
        for d in i["diff"]:
            print(f"  {d['git'][:w].ljust(w)}   {c('y', d['live'])}   {c('d', d['path'])}")
        print()
    if i.get("rule_id"):
        print(f"Rule {c('b', i['rule_id'])} ({i.get('severity')}): {i.get('why') or ''}\n")
    print(f"{badge(i)}  {i['outcome']}\n")
    print(c("b", "What happened"))
    for s in i["steps"]:
        t = datetime.fromtimestamp(s["t"] / 1000).strftime("%H:%M:%S") if s.get("t") else ""
        print(f"  {c('d', t)}  {s['text']}")
    if i.get("mttd_ms") is not None:
        took = f", put back after {view.explain.duration(i['mttr_ms'])}" if i.get("mttr_ms") is not None else ""
        print(c("d", f"\n  Noticed {view.explain.duration(i['mttd_ms'])} after the change{took}."))
    if i["can_undo"]:
        print(f"\n→ plumb undo {i['short']}" + (f"   or   plumb keep {i['short']}" if i["can_keep"] else ""))


def cmd_undo(a):
    p = connect(a)
    try:
        before = p.incident(a.id)
    except LookupError as e:
        die(str(e))
    if not before["can_undo"]:
        die(f"Nothing to undo: {before['outcome']}")
    print(f"Putting back: {before['what']} ({before['where']})…")
    try:
        i = p.undo(before["id"])
    except Exception as e:
        die(str(e))
    print(f"{badge(i)}  {i['outcome']}")


def cmd_keep(a):
    p = connect(a)
    try:
        before = p.incident(a.id)
    except LookupError as e:
        die(str(e))
    if not before["can_keep"]:
        die(f"Nothing to keep: {before['outcome']}")
    i = p.keep(before["id"], a.hours)
    print(f"{badge(i)}  {i['outcome']}")
    print(c("d", f"Plumb ignores {before['where']} for {a.hours}h. Put the new value in the template in Git before then."))


def cmd_check(a):
    p = connect(a)
    names = [a.stack] if a.stack else None
    print("Comparing " + (a.stack or "every watched stack") + " with Git (CloudFormation drift detection, ~30-60s)…")
    t0 = int(time.time() * 1000)
    try:
        r = p.check(names)
    except Exception as e:
        die(str(e))
    for st in r.get("stacks", []):
        ok = st["status"] == "IN_SYNC"
        print(("  " + c("g", "✓ ") if ok else "  " + c("y", "! ")) + c("b", st["stack"]) +
              ("  matches Git" if ok else f"  {st['drifted']} resource(s) differ from Git"))
    if not r.get("stacks"):
        print("  No watched stacks" + (f" named {a.stack}" if a.stack else "") + ". Use: plumb watch <stack>")
    new = [i for i in view.visible(p.incidents(50)) if i["detected_at"] >= t0 or i.get("updated_at", 0) >= t0]
    for i in new:
        print(f"\n  {c('b', i['short'])}  {i['what']}  ({i['where']})\n        {badge(i)}  {c('d', i['outcome'])}")


def cmd_autofix(a):
    p = connect(a)
    if a.state:
        p.set_autofix(a.state == "on")
    on = p.autofix()
    print("Auto-fix is " + (c("g", "ON") + ": risky changes are undone automatically; others are reported or wait for you."
                            if on else c("y", "OFF") + ": Plumb only records and reports changes. Nothing is undone without you."))


def cmd_watch(a, on=True):
    p = connect(a)
    if on:
        print(f"Tagging {a.stack} with {settings.TAG}=true (CloudFormation copies the tag to every resource in it)…")
    else:
        print(f"Removing the {settings.TAG} tag from {a.stack} (and from every resource in it)…")
    try:
        r = p.watch(a.stack, on)
    except Exception as e:
        die(str(e))
    if on:
        print(c("g", "✓ ") + (f"{a.stack} was already watched." if r == "unchanged" else f"Plumb now watches {a.stack}."))
        print(c("d", "  Changes made by hand are noticed within seconds. Running a first full comparison now…"))
        cmd_check(a)
    else:
        print(c("g", "✓ ") + f"Plumb no longer watches {a.stack}, and can no longer change its resources.")


def cmd_try(a):
    from . import scenarios
    if not a.scenario:
        print("Break the example stack on purpose, then watch what Plumb does:\n")
        for k, (what, expect) in scenarios.SCENARIOS.items():
            print(f"  plumb try {c('b', k.ljust(15))} {what}\n  {' ' * 25}{c('d', expect)}")
        return
    if a.scenario not in scenarios.SCENARIOS:
        die(f"Unknown scenario. Choose one of: {', '.join(scenarios.SCENARIOS)}")
    p = connect(a)
    ex = p.example()
    if not ex:
        die("There is no example stack. Create one with: plumb setup --example")
    what, expect = scenarios.SCENARIOS[a.scenario]
    t0 = int(time.time() * 1000)
    rid = scenarios.run(p.session, ex["outputs"], a.scenario)
    print(f"{c('d', datetime.now().strftime('%H:%M:%S'))}  You: {what}.")
    print(f"{' ' * 10}{c('d', 'Expected: ' + expect)}")
    if a.no_wait:
        return
    print(f"{' ' * 10}{c('d', 'Waiting for Plumb (Ctrl-C to stop watching; Plumb keeps working)…')}")
    shown, last = 0, None
    try:
        for i in scenarios.follow(p, rid, t0, timeout_s=420 if a.scenario == "rogue-sg" else 180):
            for s in i["steps"][shown:]:
                t = datetime.fromtimestamp(s["t"] / 1000).strftime("%H:%M:%S")
                print(f"{c('d', t)}  Plumb: {s['text']}")
            shown, last = len(i["steps"]), i
    except KeyboardInterrupt:
        print("\nStopped watching. See: plumb status")
        return
    if last is None:
        print(c("y", "\nPlumb has not reported anything yet. A fresh install's CloudTrail can take ~10 min to start;"))
        print(c("y", "run `plumb check` to compare right now, or look again with `plumb status`."))
        return
    print(f"\n{badge(last)}  {last['outcome']}")
    if last["state"] in ("needs-you", "reported", "off"):
        print(f"→ plumb undo {last['short']}" + (f"   or   plumb keep {last['short']}" if last["can_keep"] else ""))


def cmd_ui(a):
    from .console.server import serve
    serve(port=a.port, demo=a.demo, region=a.region, open_browser=not a.no_browser)


def cmd_report(a):
    p = connect(a)
    inc = view.visible(p.incidents(1000))
    out = a.out or f"plumb-report-{datetime.now():%Y%m%d-%H%M}.md"
    lines = [f"# Plumb report: {datetime.now():%Y-%m-%d %H:%M}", "",
             f"Account `{p.account}` · region `{p.region}` · {len(inc)} changes.",
             "Noticed = CloudTrail event time → Plumb opened the incident. "
             "Put back = change → CloudFormation confirms it matches Git again.", "",
             "| When | What | Where | Who | Result | Noticed | Put back |", "|---|---|---|---|---|---|---|"]
    for i in inc:
        lines.append(f"| {datetime.fromtimestamp(i['detected_at'] / 1000):%m-%d %H:%M} | {i['what']} | {i['where']} | {i['who']} "
                     f"| {i['state_label']} | {view.explain.duration(i.get('mttd_ms'))} | {view.explain.duration(i.get('mttr_ms'))} |")
    open(out, "w").write("\n".join(lines) + "\n")
    print(f"Wrote {out}")


# ── wiring ──────────────────────────────────────────────────────────────────
def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="plumb", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"plumb {__version__}")
    ap.add_argument("--region", help="AWS region of the Plumb install (default: from `plumb setup`, else your AWS config)")
    sub = ap.add_subparsers(dest="cmd", metavar="<command>")

    def add(name, fn, help_, **kw):
        sp = sub.add_parser(name, help=help_, description=help_, **kw)
        sp.set_defaults(fn=fn)
        return sp

    sp = add("setup", cmd_setup, "Install (or update) Plumb in your AWS account with Terraform.")
    sp.add_argument("--email", help="send alerts to this address (AWS emails you a confirmation link)")
    sp.add_argument("--example", dest="example", action="store_true", default=None, help="also create the example stack")
    sp.add_argument("--no-example", dest="example", action="store_false", help="do not create the example stack")
    sp.add_argument("--autofix", choices=["on", "off"], help="start with auto-fix on (default) or off")
    sp.add_argument("--github-repo", help="owner/repo allowed to deploy the example stack from GitHub Actions (OIDC)")
    sp.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
    sp = add("uninstall", cmd_uninstall, "Remove Plumb and everything it created, then check nothing is left.")
    sp.add_argument("-y", "--yes", action="store_true")

    add("status", cmd_status, "Is everything matching Git? Does anything need you?")
    sp = add("history", cmd_history, "Recent changes: what, where, who, and what Plumb did.")
    sp.add_argument("-n", type=int, default=15, help="how many (default 15)")
    sp.add_argument("--all", action="store_true", help="include internal records")
    sp = add("show", cmd_show, "One change in detail.")
    sp.add_argument("id", help="incident id (the 4 characters shown in lists are enough)")
    sp = add("undo", cmd_undo, "Put a resource back the way Git says.")
    sp.add_argument("id")
    sp = add("keep", cmd_keep, "Keep a change on purpose. Plumb ignores the resource while you update Git.")
    sp.add_argument("id")
    sp.add_argument("--hours", type=int, default=72)
    sp = add("check", cmd_check, "Compare watched stacks with Git right now (full drift detection).")
    sp.add_argument("stack", nargs="?")
    sp = add("autofix", cmd_autofix, "Show, or turn on/off, automatic undo of risky changes.")
    sp.add_argument("state", nargs="?", choices=["on", "off"])
    sp = add("watch", cmd_watch, "Start protecting a CloudFormation stack.")
    sp.add_argument("stack")
    sp = add("unwatch", lambda a: cmd_watch(a, on=False), "Stop protecting a stack.")
    sp.add_argument("stack")
    sp = add("try", cmd_try, "Break the example stack on purpose and watch Plumb react.")
    sp.add_argument("scenario", nargs="?")
    sp.add_argument("--no-wait", action="store_true", help="make the change and return")
    sp = add("ui", cmd_ui, "Open the web view (local only, http://127.0.0.1:8710).")
    sp.add_argument("--port", type=int, default=8710)
    sp.add_argument("--demo", action="store_true", help="made-up data, no AWS needed (for a tour or offline demo)")
    sp.add_argument("--no-browser", action="store_true")
    sp = add("report", cmd_report, "Write a Markdown report of recent changes and timings.")
    sp.add_argument("--out")
    return ap


def main(argv=None):
    ap = parser()
    a = ap.parse_args(argv)
    if not getattr(a, "fn", None):
        ap.print_help()
        return
    a.fn(a)


if __name__ == "__main__":
    main()
