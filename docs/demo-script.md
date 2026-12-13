# Presentation & demo script (~12 min)

## Before you walk in (T-30 min)
- [ ] `aws sts get-caller-identity` works; region `ap-south-1`
- [ ] `make up` finished (allow 3–5 min). Then `make inject SCENARIO=open-ssh` once as a warm-up: confirms CloudTrail → EventBridge delivery is live.
- [ ] `make console` is open on the projector at http://127.0.0.1:8710. Zoom to 110%.
- [ ] Tabs open: AWS console (the security group page), CloudWatch dashboard (link in the console footer), GitHub Actions (a green run), `docs/diagrams/01-architecture.excalidraw` at excalidraw.com
- [ ] Fallback: if the network dies, run `make demo` (same UI, labelled DEMO DATA). Say so; never pass it off as live.

## 1. The problem (1 min). Speaker: A
"Engineers fix things in the console under pressure. The infrastructure no longer matches Git, often in a way that's insecure, and nobody knows. CloudFormation can *detect* drift but never fixes it. Config *flags* unsafe settings but doesn't know your code. Plumb joins them into one closed loop."

## 2. Architecture (2 min). Speaker: A
Walk `01-architecture` left to right: Git → CI gate → CloudFormation. Console change → CloudTrail → EventBridge → responders → targeted revert → verify → ledger, metrics and SNS. One sentence per service on *why* it is there.

## 3. Live demo (4 min). Speaker: B drives, C narrates
1. **Show plumb.** The console says "Everything is in plumb".
2. **Be the careless engineer.** In the AWS console, add an inbound rule `SSH 22 from 0.0.0.0/0` to `payments-api-api-sg`. Or run `make inject SCENARIO=open-ssh`.
3. **Wait (1–3 min) and narrate the loop** with `02-control-loop` while CloudTrail delivers the event.
4. The incident appears. Open it and show the **declared vs live diff**, the **actor and IP**, the **policy rule and why**, and the **timeline: detect → decide → act → verify `IN_SYNC`**. Refresh the AWS console tab: the rule is gone.
5. **Human-in-the-loop:** `make inject SCENARIO=rate-limit`, which lands as *Needs approval*. Explain why a runtime value is not auto-reverted (it may be a deliberate hot-fix). Click **Revert to Git** → confirm → watch it verify.
6. **Dry-run switch:** flip to Dry-run, inject again, and show the incident recorded but not reverted. Flip back.

## 4. Engineering depth (3 min). Speaker: C
- **Why not redeploy the stack?** It's a no-op: CloudFormation diffs against its last deploy, not live state (ADR-0004).
- **Single writer** with `03-drift-vs-compliance`: the two-thermostats problem (ADR-0002).
- **Loop guard, lock, circuit breaker:** what would go wrong without each one.
- **Measured numbers:** show `docs/evidence/report-*.md` from `make campaign` (MTTD/MTTR p50/p95) and the CloudWatch dashboard.

## 5. Delivery, security, cost (1 min). Speaker: A
CI: tests, lint, cfn-guard **with a negative test**, secret scan. CD: OIDC, no stored keys, change-set preview, post-deploy drift check. Least-privilege roles. Idle cost ≈ $0, and `make down` + `verify_teardown.sh` prove it.

## 6. Close (30 s)
"Git says what the infrastructure should be. Plumb makes sure that stays true, shows its evidence, and knows when to stop and ask a human."

---

## Viva questions to rehearse (SAA-C03 aligned)

**Why CloudTrail + EventBridge rather than just Config?**
Config tells you *what* is non-compliant. CloudTrail tells you *who* changed it, *when*, and from *where*. Config also can't tell whether a value matches Git. Only CloudFormation drift detection knows the declared state.

**What is drift, precisely?**
The difference between a resource's live properties and the properties in the template from the stack's last successful deploy. `DetectStackResourceDrift` returns both sides plus a property-level diff.

**Which drift can't CloudFormation see?**
Properties it doesn't track, resources not in any stack (that's why Config + SSM cover click-ops), and properties left at their defaults in the template.

**What happens if Plumb's Lambda is down when a change happens?**
EventBridge retries twice over up to an hour. After that, the 6-hour scheduled scan catches it. MTTD degrades; detection still happens.

**How do you stop Plumb fighting a legitimate automation?**
Three ways. A legitimate change goes through Git, so there's no drift. An exemption with an expiry covers maintenance windows. The circuit breaker escalates after 3 reverts in 10 minutes.

**Why is the rate-limit change not auto-reverted?**
Its policy action is `approve`. Runtime config is often changed deliberately during an incident, and blindly reverting could restart the outage. The policy lives in a reviewed JSON file, not in code.

**How is least privilege enforced?**
Separate roles per function. EC2 writes require the `plumb:governed=true` resource tag. S3/SSM writes are limited to the stack's name prefix. CD can only pass the CloudFormation service role, and only for one stack.

**Encryption?**
DynamoDB SSE, S3 default SSE plus a deny-non-TLS bucket policy on the trail bucket, CloudTrail log-file validation, and TLS for all AWS APIs.

**How would this scale to 100 accounts?**
AWS Organizations, Config aggregator, an organization trail, and an EventBridge cross-account bus. The responder assumes a role per account. The ledger gets a GSI on account and time.

**Why DynamoDB and not RDS?**
Key-value access, conditional writes for the lock, TTL for expiring locks and exemptions, on-demand pricing that costs nothing when idle, and no VPC or NAT needed.

**What did you measure?**
MTTD from CloudTrail `eventTime` to incident creation, and MTTR from change to verified `IN_SYNC`. Both are computed per incident, published as EMF metrics, and summarised p50/p95 by `plumbctl report`.
