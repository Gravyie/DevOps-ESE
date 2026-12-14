# Demo script (about 8 minutes) and viva notes

## Before the presentation (10 minutes ahead)

```bash
export AWS_PROFILE=main
plumb status              # payments-api matches Git, nothing needs you
plumb autofix on
plumb try open-ssh        # warm-up: confirms CloudTrail → Plumb is flowing (should say Fixed in seconds)
plumb ui                  # leave the browser tab open on http://127.0.0.1:8710
```

Fallback if the network or AWS fails: `plumb ui --demo` (made-up data, same screens, labelled DEMO).

## 1. The problem (1 min). Speak, no screen.

"Our infrastructure is defined in Git. But anyone with console access can change it by hand: open SSH 'for a minute', bump a setting during an outage. Then Git is wrong, it may be unsafe, and nobody knows. CloudFormation can detect this, but only when someone asks, and it never fixes it. Plumb notices in seconds, compares with Git, and undoes it, asks you, or tells you, depending on how risky the change is."

## 2. Install story (1 min). Show the docs site, Getting started.

"It's a real tool: `pipx install`, then `plumb setup` deploys it with Terraform. It shows the plan and asks first. `plumb watch <stack>` opts a stack in. That tag is also the IAM permission. `plumb uninstall` removes everything and checks nothing is left."

## 3. Risky change, fixed automatically (2 min). Terminal + web view side by side.

```bash
plumb try open-ssh
```

Point at each line as it appears: *You opened SSH → Plumb noticed (about 5 s) → rule says risky → removed only that rule → checked again: matches Git.* In the web view: a new "Fixed in Ns" row; click it to show Git vs live and every step.

"Note the last step: Plumb doesn't trust its own fix. It asks CloudFormation again, and only then says Fixed."

## 4. A change that might be on purpose (2 min)

```bash
plumb try rate-limit
```

The web view headline changes to "1 change needs you". Show the card: *In Git 250, Live 100000*, and why Plumb didn't touch it (could be an emergency fix). Click **Undo: match Git** (or **Keep it** and explain the 72-hour rule).

## 5. Safety rules outside stacks (1 min, optional, takes minutes)

```bash
plumb try rogue-sg        # a hand-made security group in no stack, SSH open
```

"No template to compare with, so AWS Config's rule catches it, and an AWS runbook in Systems Manager closes the port. Every resource has exactly one fixer, so they never fight."

## 6. Engineering (1 min). Docs site: Architecture, Rules, Evidence.

The architecture diagram; rules as a file in Git; the CI/CD pipeline with OIDC and approval; measured timings; the bugs found by running it for real.

## Viva: likely questions

- **Why not just run drift detection on a schedule?** Detection time would equal the interval (hours). Events give seconds; the schedule remains as the safety net, and it did catch a missed event on our first install (ADR-0001).
- **Why not redeploy the template to fix drift?** CloudFormation compares with its last deployment, not the live resource, so an unchanged template is a no-op (ADR-0004).
- **What stops Plumb fighting a deploy, or itself?** Loop guard (ignores CloudFormation and its own roles), per-resource lock, circuit breaker after 3 fixes in 10 minutes.
- **What if Plumb is wrong?** `plumb autofix off` (report only); it fails safe to off if it can't read the switch; possibly-intentional changes always wait for a person.
- **How is it secured?** No keys anywhere (roles + OIDC); writes only on resources carrying the watch tag; web view on localhost with Origin/Host checks.
- **Why both Config and drift detection?** Drift answers "does it match Git?"; Config answers "is it safe?", including for resources in no stack. One writer per resource (ADR-0002).
- **Cost?** Nothing runs unless something changes; under $1 per demo day; `plumb uninstall` verifies cleanup.
- **The root account keys?** A sandbox account for the demo. In production you'd use IAM Identity Center; Plumb itself uses only roles.

## After the exam

```bash
plumb uninstall           # then delete the PLUMB_DEPLOY_ENABLED repo variable
```
