# Demo runbook

Everything needed to present Plumb: what to set up, what to open, what to show, what to say, and what to do if something breaks. About 12 minutes plus questions.

**The one-line pitch:** *"Plumb keeps AWS CloudFormation stacks matching Git. When someone changes something by hand, it notices within seconds, then undoes it, asks you, or tells you, depending on how risky the change is."*

---

## 1. The day before

```bash
cd ~/Documents/Projects/DevOps_ESE && git pull
unset AWS_PROFILE                # the demo account (970061059718) is the default profile
plumb --version                 # plumb 1.0.0 (installed with pipx, works from any folder)
plumb status                    # payments-api matches Git, nothing needs you
plumb try open-ssh              # ends with "Fixed in Ns"
```

- If `plumb` is missing: `pipx install git+https://github.com/Gravyie/DevOps-ESE`.
- Optional, for a live email alert: `plumb setup --email you@example.com -y`, then click the confirmation link AWS sends you.
- Rehearse once, end to end, with the person who will speak each part (section 4).

## 2. Fifteen minutes before: open these

**Terminal: 3 tabs**, each starting with `cd ~/Documents/Projects/DevOps_ESE && unset AWS_PROFILE` (the demo account, 970061059718, is the default profile).

| Tab | Run | Leave it |
|---|---|---|
| 1 | `make serve-site` | serving the website on http://127.0.0.1:8000 |
| 2 | `plumb ui` | serving the web view on http://127.0.0.1:8710 |
| 3 | `plumb status`, then `plumb try open-ssh` (warm-up) | for the live commands |

Make the terminal font large (⌘+ a few times).

**Browser: tabs in this order** (left to right = order of the talk):

1. **Website**: http://127.0.0.1:8000
2. **AWS diagram**: http://127.0.0.1:8000/docs/architecture.html (the official-icons diagram is at the top)
3. **Plumb web view**: http://127.0.0.1:8710
4. **AWS console, EC2 Security Groups**: https://ap-south-1.console.aws.amazon.com/ec2/home?region=ap-south-1#SecurityGroup:groupId=sg-0b2757bbccf95f5e7 (the example stack's security group). Log in beforehand.
5. **AWS console, CloudFormation stack**: https://ap-south-1.console.aws.amazon.com/cloudformation/home?region=ap-south-1#/stacks (open `payments-api`, then the **Stack info** and **Drifts** tabs)
6. **AWS console, CloudWatch dashboard**: https://ap-south-1.console.aws.amazon.com/cloudwatch/home?region=ap-south-1#dashboards/dashboard/plumb-overview
7. **GitHub Actions**: https://github.com/Gravyie/DevOps-ESE/actions
8. **GitHub repo**: https://github.com/Gravyie/DevOps-ESE

Optional console tabs for questions (all region ap-south-1):
- CloudTrail **Event history**
- EventBridge **Rules**: `plumb-api-changes`, `plumb-config-compliance`, `plumb-scheduled-scan`
- Lambda: `plumb-drift-responder`, `plumb-compliance-responder`
- Config **Rules**: `plumb-restricted-ssh`, `plumb-s3-public-access`, `plumb-s3-versioning`, `plumb-required-tags`
- DynamoDB table `plumb-ledger`, **Explore items**
- Systems Manager, **Automation** executions

**Screen layout for the live part:** the browser on the left (web view or console), the terminal on the right.

## 3. If something breaks

| Problem | Do this |
|---|---|
| No internet, or AWS is down | Tab 2: stop it, run `plumb ui --demo`. Same screens, made-up data, labelled DEMO. Say so. |
| `plumb try` waits a long time | CloudTrail can be slow after a quiet period. Run `plumb check` (compares everything now). The warm-up in section 2 prevents this. |
| The console change isn't undone in ~15 s | Show `plumb status` in tab 3 and explain the 6-hourly full check; run `plumb check`. |
| `plumb` errors about credentials, or shows the wrong account | `unset AWS_PROFILE` in that tab; the first line of `plumb status` shows the account (970061059718). |
| Website tab doesn't load | `make serve-site` again in tab 1, or open `docs/` on GitHub (tab 8). |

---

## 4. The presentation

Speakers: **A** = platform & delivery, **B** = detection & observability, **C** = engine & tool (see [For reviewers](uc10.md)).

### 4.1 The problem (1 min). A, browser tab 1 (website, top)

> "Our infrastructure is defined in Git as CloudFormation templates and deployed through a pipeline. But anyone with console access can change it by hand: open SSH 'for a minute', bump a setting during an outage. Then three things are wrong. It may be unsafe. Git is no longer the truth. And nobody notices, because CloudFormation only detects drift when someone asks, and never fixes it."

Scroll to **"Three things go wrong"** and **"What Plumb does, every time"** (the five steps).

### 4.2 The architecture (2 min). B, tab 2 (AWS diagram)

Follow the numbered circles on the diagram:

1. **Red, 1:** an engineer changes the security group by hand.
2. **Orange, 2-3:** CloudTrail records the API call; EventBridge passes it to our Lambda within seconds.
3. **Blue, 4:** the Lambda asks CloudFormation drift detection: what's different from the template in Git?
4. **Green, 5:** our rules say undo, so it makes the smallest fix (one firewall rule).
5. **Blue, 4 again:** it asks CloudFormation again, and only says "fixed" when it really matches.
6. **Grey, 6:** every step goes to DynamoDB, CloudWatch metrics and SNS.

Then point at the two other paths:
- **Blue left:** the legitimate way in. Git → GitHub Actions with a human approval → OIDC, no stored keys.
- **Purple bottom:** a resource that's in no stack. AWS Config catches it, and an SSM Automation runbook fixes it.

> "Every service has one job. No servers: nothing runs unless something changes, so it costs under a dollar a day."

### 4.3 Live: someone opens SSH in the console (3 min). C, tabs 4 + 3, then 3 (web view)

This is the moment of the demo. Do it **by hand in the real AWS console**, the way a real engineer would:

1. Tab 4 (the security group): **Inbound rules → Edit inbound rules → Add rule → Type: SSH, Source: Anywhere-IPv4 (0.0.0.0/0) → Save rules.**
   > "I'm the engineer at 2 a.m. who opens SSH to the internet."
2. Switch to tab 3 (web view). Within about 5-10 seconds a new row appears: **"Port 22 (SSH) was opened to the whole internet → Fixed in Ns"**. Click it to show **Git vs live** and every step, with times.
3. Back to tab 4 and refresh: the rule is gone.
   > "It removed only that one rule. Nothing else on the security group was touched. And it didn't trust its own fix: it asked CloudFormation again before calling it fixed."

Backup if the console is slow: `plumb try open-ssh` in terminal tab 3 does the same thing and prints each step as it happens.

### 4.4 Live: a change that might be on purpose (2 min). C, terminal tab 3 + web view

```bash
plumb try rate-limit
```

> "Not every change is a mistake. During an outage someone might raise a rate limit on purpose. Plumb doesn't undo that by itself."

In the web view the headline turns into **"1 change needs you"**, with a card showing **In Git 250 · Live 100000**. Then either:
- click **Undo: match Git**, then refresh: it's back to 250; or
- click **Keep it, I'll update Git**: "Plumb leaves it alone for 72 hours so the team can put the new value in Git. Git stays the source of truth."

Optional, in the terminal: `plumb history` and `plumb show <id>` show the same thing in plain words.

### 4.4b Optional: a resource in no stack (start it early, it takes ~3 min). B

Start it **at the beginning of 4.3**, in terminal tab 3, so it is done by the time you get to it:

```bash
plumb try rogue-sg
```

> "This security group was made by hand and belongs to no stack, so there is no template to compare with. AWS Config's 'no SSH open' rule flags it, Plumb starts an AWS-owned runbook in Systems Manager, and the runbook closes the port. Config then checks again and confirms."

Tested: Config flagged it after 46 s, the runbook started 1 s later, and Config confirmed it safe at 2 min 42 s. Show the purple path on the diagram, and **Systems Manager → Automation** in the console (execution `AWS-DisablePublicAccessForSecurityGroup`, status Success).

### 4.5 It's a real tool (1.5 min). A, terminal tab 3 + website "Install"

```bash
plumb --help
plumb status
```

> "Anyone can install it. `pipx install` from our repo gives you the `plumb` command. `plumb setup` deploys everything with Terraform, but shows the plan and asks first. `plumb watch <stack>` protects any stack: it adds a tag, and that tag is also the IAM permission, so Plumb can only change stacks you opted in. `plumb uninstall` removes everything and checks nothing is left."

Mention the test on a stack Plumb had never seen: `team-web`, RDP opened by hand, undone in 5 s.

### 4.6 Engineering quality (1.5 min). B, tabs 7, 6 and 5

- **Tab 7, GitHub Actions:**
  - **ci** runs on every push: unit tests, Terraform validate, cfn-lint, a cfn-guard policy gate that must *reject* a bad template, a check that the package installs cleanly, and a secret scan.
  - Open a **cd** run: the human approval, OIDC with no keys, the change-set preview, and the final step that fails the deploy if drift detection doesn't say `IN_SYNC`.
- **Tab 6, CloudWatch dashboard `plumb-overview`:** time to notice and time to fix, measured on every incident, plus the 3 alarms.
- **Tab 5, CloudFormation `payments-api` → Drifts:** "IN_SYNC: matches the template."

### 4.7 Wrap-up (30 s). C, website "Built to be trusted"

> "It only touches stacks you opt in. It never fights your deploys. Every fix is checked. It stops if something keeps changing a resource back. Report-only mode is one command. And it found 9 real bugs when we ran it against a real account, which are documented in the evidence log."

---

## 5. Viva: likely questions

- **Why not just run drift detection on a schedule?** Detection would take as long as the interval (hours). Events give seconds. The schedule remains as a safety net, and it did catch a missed event on our first install (ADR-0001).
- **Why not redeploy the template to fix drift?** CloudFormation compares with its last deployment, not with the live resource, so redeploying an unchanged template does nothing (ADR-0004).
- **What stops Plumb fighting a deploy, or itself?** Three guards:
  - a loop guard: it ignores changes made by CloudFormation and by its own roles;
  - a lock per resource;
  - a circuit breaker: after 3 fixes in 10 minutes it stops and asks a person.
- **What if Plumb is wrong?** `plumb autofix off` gives report-only mode. If it can't read the switch, it assumes off. Changes that might be on purpose always wait for a person.
- **How is it secured?**
  - No keys anywhere: roles for the Lambdas, OIDC for GitHub.
  - Writes only on resources carrying the watch tag.
  - The web view listens on localhost only, with Origin and Host checks.
- **Why both AWS Config and drift detection?** Drift detection answers "does it match Git?". Config answers "is it safe?", including for resources in no stack. Each resource has exactly one fixer (ADR-0002).
- **What does it cost?** Nothing runs unless something changes. Under $1 per day. `plumb uninstall` checks that nothing is left.
- **What about the root account keys?** This is a sandbox account for the demo. In production you'd use IAM Identity Center. Plumb itself only uses roles.
- **What did running it for real teach you?** Nine bugs unit tests couldn't find; see the evidence log. Most recently, our own CD pipeline dropped a stack tag that Terraform had set, because two tools were writing the same tags. Fixed by declaring the same tags in both places.

## 6. After the exam

```bash
plumb uninstall          # removes everything in AWS and checks that nothing is left
```
Then on GitHub, delete the repo variable `PLUMB_DEPLOY_ENABLED`. In AWS, delete the root access keys.
