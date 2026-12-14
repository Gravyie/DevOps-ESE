# ADR-0001: Event-driven, per-resource drift detection with a scheduled safety net

**Status:** accepted

## Context
The simplest design runs `DetectStackDrift` on a schedule, for example nightly. Detection time then equals the schedule interval: a port opened at 09:00 is found at 00:00, after 15 hours of exposure. Running whole-stack detection every minute is slow (it is asynchronous and checks every resource) and throttled.

## Decision
- **Fast path:** EventBridge subscribes to CloudTrail "AWS API Call" events for the API calls listed in `src/plumb/watched_events.json`. For each call, the responder finds the owning stack by physical id (`DescribeStackResources`) and runs **`DetectStackResourceDrift` on that one resource**, which is synchronous and takes about a second.
- **Safety net:** a scheduled `DetectStackDrift` over every governed stack, every 6 hours by default. It catches anything the fast path missed: an API we do not watch, a dropped event, or drift that happened while Plumb was off.
- One JSON file lists the watched API calls. Both the Lambda and the EventBridge pattern (Terraform `jsondecode`) read it, so the two cannot disagree.

## Consequences
- Detection time is dominated by CloudTrail → EventBridge delivery. It is **measured** (MTTD), not assumed. Live in ap-south-1 we measured about **4–6 s** MTTD and about **6.5 s** from the console change to verified `IN_SYNC`.

## Observed in production (2026-12-14): why the safety net is not optional
The first injected change (SSH opened) happened about 2 minutes after the brand-new trail started logging. CloudTrail recorded it, but it **never reached EventBridge**: the rule matched 0 events. A catch-all debug rule confirmed that delivery started working a few minutes later. The drift stayed live until the scheduled scan ran. The scan found it (`source: scheduled-scan`), reverted it and verified `IN_SYNC`. Without the scan, the event-driven design would have silently missed a critical exposure.

Lesson for operators: after `plumb setup` on a fresh account, do one warm-up `plumb try` (or wait ~10 minutes) before relying on the fast path. `plumb setup` prints this tip.
- We depend on CloudTrail. `create_trail=true` creates a single-region, write-only management trail; the first copy of management events is free.
- Plumb's own fixes also appear in CloudTrail, which needs a loop guard (`events.ignore_reason`).
