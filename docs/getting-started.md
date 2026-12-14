# Getting started

You need about **10 minutes** and:

- an AWS account you are allowed to change (a sandbox account is ideal), with credentials set up for the AWS CLI. Check with `aws sts get-caller-identity`.
- **Terraform** 1.6 or newer. On macOS: `brew install hashicorp/tap/terraform`. Elsewhere: [download it](https://developer.hashicorp.com/terraform/install).
- **Python** 3.10 or newer, and **pipx** (`brew install pipx`, or `python3 -m pip install --user pipx`).

## 1. Install the `plumb` command

```bash
pipx install git+https://github.com/Gravyie/DevOps-ESE
plumb --help
```

This installs only a command on your laptop. Nothing has happened in AWS yet.

## 2. Install Plumb in your AWS account

```bash
plumb setup --region ap-south-1 --example
```

`plumb setup` shows you a Terraform plan (about 50 resources) and asks before it applies anything. It takes about 3 minutes.

- `--example` also creates a small **example stack** (`payments-api`: a VPC, a security group, a bucket and a setting) so you can try Plumb without touching your own stacks. All of it is free-tier.
- `--email you@example.com` sends alerts to that address. AWS emails you a confirmation link first.
- If your account already has an AWS Config recorder or a CloudTrail trail, `setup` notices and reuses them.

Everything Plumb creates is named `plumb-*`, and everything is removed by `plumb uninstall`.

## 3. See it work

```bash
plumb status            # is everything matching Git?
plumb try open-ssh      # open SSH to the whole internet on the example stack…
```

`plumb try` makes the change with your credentials, as if you had clicked in the AWS console. Plumb is not told about it. Then it prints what Plumb does:

```text
05:35:10  You: Open port 22 (SSH) to the whole internet on the example security group.
05:35:12  Plumb: Noticed the change and compared it with Git.
05:35:12  Plumb: Rule net.ingress: risky, so undo automatically.
05:35:13  Plumb: Removed the extra rule (tcp/22 from 0.0.0.0/0).
05:35:13  Plumb: Checked again: it matches Git.

✓ Fixed  Plumb put it back 3s after the change, and checked that it matches Git.
```

Try a change that might be on purpose:

```bash
plumb try rate-limit    # Plumb does NOT undo this one: it asks you
plumb status            # shows it under "Needs you" with a short id, e.g. 56d5
plumb show 56d5         # Git vs live, who did it, every step
plumb undo 56d5         # put it back… or: plumb keep 56d5
```

> **A fresh install needs ~10 minutes to warm up.** CloudTrail can take a few minutes after a new trail is created before it delivers events. Until then Plumb still catches changes with its regular full comparison (every 6 hours, or right now with `plumb check`).

## 4. The web view

```bash
plumb ui                # opens http://127.0.0.1:8710
```

It shows the same information as the CLI: what needs you, what happened, what is watched, and the rules. It also has buttons for undo, keep, auto-fix and "try it". It runs only on your machine, with your credentials.

Want a tour without an AWS account? `plumb ui --demo` uses made-up data.

## 5. Protect your own stack

```bash
plumb watch my-stack
```

This adds the tag `plumb:governed=true` to the stack. CloudFormation copies stack tags onto every resource in the stack. From then on:

- Plumb notices changes made by hand to those resources within seconds.
- Plumb's AWS role is allowed to change them (the tag is the permission, see [Safety](safety.md)).
- `plumb unwatch my-stack` removes the tag and the permission.

Start with auto-fix **off** if you want to see what Plumb would do before it does anything:

```bash
plumb autofix off       # only record and report
plumb autofix on        # undo risky changes automatically
```

## 6. Remove everything

```bash
plumb uninstall
```

This destroys everything Plumb created (including the example stack), then checks that nothing named `plumb-*` is left that could cost money. Your own stacks are not touched.

**Next:** [How it works](how-it-works.md) · [Rules](rules.md) · [Commands](commands.md)
