# cloud-migration-planner

Turn the spreadsheet every migration starts with — a server inventory CSV —
into a first-draft AWS migration wave plan: every workload classified with
the 6Rs (rehost, replatform, repurchase, refactor, retire, retain) with a
stated reason, grouped into dependency-ordered waves, with a heuristic EC2
instance suggestion per server.

It is a planning accelerator, not an oracle: the output is a Markdown plan
an architect reviews and overrules row by row, instead of a blank page.

Python 3.10+ standard library only. No AWS credentials, no API calls.

## Install

```bash
git clone https://github.com/tehlanirahul/cloud-migration-planner.git
cd cloud-migration-planner
pip install -e .
```

## Usage

```bash
cloud-migration-planner plan \
  --inventory examples/inventory.csv \
  --output wave-plan.md
```

Omit `--output` to print to stdout.

### Input

A CSV with a `hostname` column; everything else is optional but improves
the plan: `os`, `vcpus`, `ram_gb`, `disk_gb`, `application`, `criticality`
(low/medium/high/critical), and `dependencies` (semicolon-separated
hostnames). Common header variants (`Server Name`, `Memory GB`, ...) are
recognised.

### Sample output

```markdown
# Cloud Migration Wave Plan

Servers assessed: 10. Migration waves: 3.

## Strategy summary (6Rs)

| Strategy | Servers |
| --- | ---: |
| rehost | 5 |
| replatform | 2 |
| repurchase | 2 |
| retire | 1 |
...
## Wave 1 (5 servers)

| Hostname | Application | Strategy | Suggested instance | Reason |
| --- | --- | --- | --- | --- |
| db-orders-01 | PostgreSQL database | replatform | r7g.2xlarge band | Database workload; move to a managed service ... |
```

Dependencies always land in an earlier wave than the servers that need
them. Dependency cycles are detected, reported, and grouped into a final
wave so they can be broken deliberately. Retire/retain workloads are
listed separately with their reasons.

## How classification works

Transparent keyword/criticality heuristics, applied in order: retire
(low-criticality legacy/archive), repurchase (commodity apps with SaaS
equivalents), retain (platforms with no AWS equivalent, or highly critical
hubs that should move late), replatform (databases to managed services,
end-of-life operating systems upgraded in flight), refactor
(stateless/container-friendly), and rehost as the default. Instance
suggestions pick a family from the RAM:vCPU ratio (memory/compute/general)
and a size band from vCPU count — heuristic starting points to validate
against utilisation data, as the report itself states.

## Tests

```bash
python -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).
