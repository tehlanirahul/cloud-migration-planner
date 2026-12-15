"""Inventory parsing, 6Rs classification, wave grouping, and reporting.

The heuristics here produce a defensible *first draft* of a migration plan
from the spreadsheet every migration starts with. Every classification
carries its reason so an architect can overrule it in review.
"""

from __future__ import annotations

import csv
import re
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path

STRATEGIES = ("rehost", "replatform", "repurchase", "refactor", "retire", "retain")

_REPURCHASE_HINTS = ("exchange", "sharepoint", "crm", "helpdesk", "ticketing", "email server")
_DATABASE_HINTS = ("oracle", "sql server", "mysql", "postgres", "sap hana", "database", "db2")
_LEGACY_OS_HINTS = ("windows server 2008", "windows server 2012", "rhel 6", "centos 6", "ubuntu 14")
_RETAIN_OS_HINTS = ("mainframe", "aix", "solaris", "hp-ux", "as/400")
_RETIRE_HINTS = ("legacy", "archive", "decommission", "old report", "reporting archive")
_REFACTOR_HINTS = ("microservice", "api gateway", "stateless", "container")


@dataclass
class Server:
    """One row of the server inventory."""

    hostname: str
    os: str = ""
    vcpus: float = 0.0
    ram_gb: float = 0.0
    disk_gb: float = 0.0
    application: str = ""
    criticality: str = "medium"
    dependencies: list[str] = field(default_factory=list)


@dataclass
class ClassifiedServer:
    server: Server
    strategy: str
    reason: str
    instance_suggestion: str


def _normalise_header(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", header.lower())


_HEADER_ALIASES = {
    "hostname": {"hostname", "host", "server", "servername", "name"},
    "os": {"os", "operatingsystem", "platform"},
    "vcpus": {"vcpus", "vcpu", "cpus", "cores", "cpu"},
    "ram_gb": {"ramgb", "ram", "memorygb", "memory"},
    "disk_gb": {"diskgb", "disk", "storagegb", "storage"},
    "application": {"application", "app", "workload", "service"},
    "criticality": {"criticality", "priority", "tier"},
    "dependencies": {"dependencies", "depends", "dependson"},
}


def _to_float(value: str | None) -> float:
    if not value:
        return 0.0
    cleaned = re.sub(r"[^0-9.]", "", value)
    return float(cleaned) if cleaned not in {"", "."} else 0.0


def load_inventory(path: str | Path) -> list[Server]:
    """Load a server inventory CSV. Only ``hostname`` is required."""
    servers: list[Server] = []
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("Inventory CSV has no header row")
        mapping: dict[str, str] = {}
        for header in reader.fieldnames:
            key = _normalise_header(header)
            for field_name, aliases in _HEADER_ALIASES.items():
                if key in aliases:
                    mapping.setdefault(field_name, header)
        if "hostname" not in mapping:
            raise ValueError(
                f"Inventory CSV needs a hostname column. Found headers: {reader.fieldnames}"
            )

        def cell(row: dict, field_name: str) -> str:
            header = mapping.get(field_name)
            return (row.get(header) or "").strip() if header else ""

        for row in reader:
            hostname = cell(row, "hostname")
            if not hostname:
                continue
            deps = [d.strip() for d in cell(row, "dependencies").split(";") if d.strip()]
            servers.append(Server(
                hostname=hostname,
                os=cell(row, "os"),
                vcpus=_to_float(cell(row, "vcpus")),
                ram_gb=_to_float(cell(row, "ram_gb")),
                disk_gb=_to_float(cell(row, "disk_gb")),
                application=cell(row, "application"),
                criticality=(cell(row, "criticality") or "medium").lower(),
                dependencies=deps,
            ))
    if not servers:
        raise ValueError("Inventory CSV contained no servers")
    return servers


def classify(server: Server) -> tuple[str, str]:
    """Classify one workload with the 6Rs heuristic. Returns (strategy, reason)."""
    app = server.application.lower()
    os_name = server.os.lower()
    criticality = server.criticality.lower()

    if criticality in {"retire", "decommission"} or (
        criticality == "low" and any(h in app for h in _RETIRE_HINTS)
    ):
        return "retire", "Low criticality legacy/archive workload; confirm no consumers, then switch off instead of migrating."
    if any(h in app for h in _REPURCHASE_HINTS):
        return "repurchase", "Commodity application with mature SaaS equivalents; replace rather than rehost."
    if any(h in os_name for h in _RETAIN_OS_HINTS):
        return "retain", "Platform has no direct AWS equivalent; keep on-premises for now and revisit with a dedicated modernisation path."
    if "sap hana" in app:
        return "replatform", "SAP HANA database; replatform onto certified EC2 instance types with HANA-optimised storage layout, or RISE with SAP where that fits."
    if any(h in app for h in _DATABASE_HINTS):
        return "replatform", "Database workload; move to a managed service (e.g. RDS/Aurora) to drop undifferentiated operations."
    if any(h in os_name for h in _LEGACY_OS_HINTS):
        return "replatform", "Operating system is end-of-life; upgrade the OS as part of the move instead of lifting it as-is."
    if any(h in app for h in _REFACTOR_HINTS):
        return "refactor", "Stateless/container-friendly workload; candidate for containers or serverless rather than a VM lift."
    if criticality in {"critical", "high"} and len(server.dependencies) >= 3:
        return "retain", "Highly critical with many dependencies; migrate late, after its dependency chain has proven the landing zone."
    return "rehost", "No strong signal for another strategy; lift-and-shift first, optimise after cutover."


def suggest_instance(server: Server) -> str:
    """Suggest an EC2 family/size band from vCPU and RAM. Heuristic only."""
    if server.vcpus <= 0 and server.ram_gb <= 0:
        return "size unknown — collect vCPU/RAM before planning"
    ratio = (server.ram_gb / server.vcpus) if server.vcpus else 4.0
    linux = "windows" not in server.os.lower()
    if ratio >= 8:
        family = "r7g" if linux else "r6i"      # memory optimised
    elif ratio <= 2:
        family = "c7g" if linux else "c6i"      # compute optimised
    else:
        family = "m7g" if linux else "m6i"      # general purpose
    vcpus = server.vcpus or 2
    if vcpus <= 2:
        size = "large"
    elif vcpus <= 4:
        size = "xlarge"
    elif vcpus <= 8:
        size = "2xlarge"
    elif vcpus <= 16:
        size = "4xlarge"
    elif vcpus <= 32:
        size = "8xlarge"
    else:
        size = "16xlarge"
    return f"{family}.{size} band"


def classify_all(servers: list[Server]) -> list[ClassifiedServer]:
    return [
        ClassifiedServer(s, *classify(s), suggest_instance(s)) for s in servers
    ]


def plan_waves(
    classified: list[ClassifiedServer],
) -> tuple[list[list[ClassifiedServer]], list[str]]:
    """Group migrating servers into dependency-ordered waves.

    A server lands in a wave strictly after the waves of the servers it
    depends on (dependencies migrate first). Retire/retain workloads are
    excluded from waves. Returns (waves, cycle_hostnames); servers caught
    in a dependency cycle are placed together in a final wave and reported.
    """
    migrating = {c.server.hostname: c for c in classified
                 if c.strategy not in {"retire", "retain"}}
    # Edges only count when the dependency is itself migrating.
    deps = {
        host: [d for d in c.server.dependencies if d in migrating]
        for host, c in migrating.items()
    }
    indegree = {host: len(ds) for host, ds in deps.items()}
    dependents: dict[str, list[str]] = defaultdict(list)
    for host, ds in deps.items():
        for dep in ds:
            dependents[dep].append(host)

    waves: list[list[ClassifiedServer]] = []
    ready = deque(sorted(h for h, deg in indegree.items() if deg == 0))
    placed: set[str] = set()
    while ready:
        wave_hosts = sorted(ready)
        ready.clear()
        waves.append([migrating[h] for h in wave_hosts])
        for host in wave_hosts:
            placed.add(host)
            for dependent in dependents[host]:
                indegree[dependent] -= 1
                if indegree[dependent] == 0:
                    ready.append(dependent)
    cycle = sorted(set(migrating) - placed)
    if cycle:
        waves.append([migrating[h] for h in cycle])
    return waves, cycle


def render_plan(classified: list[ClassifiedServer]) -> str:
    """Render the Markdown migration wave plan."""
    waves, cycle = plan_waves(classified)
    counts = Counter(c.strategy for c in classified)
    lines = [
        "# Cloud Migration Wave Plan",
        "",
        f"Servers assessed: {len(classified)}. "
        f"Migration waves: {len(waves)}.",
        "",
        "## Strategy summary (6Rs)",
        "",
        "| Strategy | Servers |",
        "| --- | ---: |",
    ]
    for strategy in STRATEGIES:
        if counts.get(strategy):
            lines.append(f"| {strategy} | {counts[strategy]} |")
    lines.append("")

    for index, wave in enumerate(waves, start=1):
        lines += [f"## Wave {index} ({len(wave)} servers)", "",
                  "| Hostname | Application | Strategy | Suggested instance | Reason |",
                  "| --- | --- | --- | --- | --- |"]
        for item in wave:
            s = item.server
            lines.append(
                f"| {s.hostname} | {s.application or '—'} | {item.strategy} | "
                f"{item.instance_suggestion} | {item.reason} |"
            )
        lines.append("")

    excluded = [c for c in classified if c.strategy in {"retire", "retain"}]
    if excluded:
        lines += ["## Not migrating in this plan", "",
                  "| Hostname | Application | Strategy | Reason |",
                  "| --- | --- | --- | --- |"]
        for item in excluded:
            s = item.server
            lines.append(
                f"| {s.hostname} | {s.application or '—'} | {item.strategy} | {item.reason} |"
            )
        lines.append("")

    if cycle:
        lines += [
            "## Dependency cycles",
            "",
            "These servers depend on each other in a cycle and were placed "
            "together in the final wave. Break the cycle (or migrate them as "
            "one unit) before committing to dates: "
            + ", ".join(f"`{h}`" for h in cycle) + ".",
            "",
        ]

    lines += [
        "> Instance suggestions are heuristic size bands from vCPU/RAM ratios, "
        "not right-sizing. Validate against utilisation data and current EC2 "
        "instance availability in the target region before committing. "
        "6Rs classifications are a first draft for architect review — every "
        "row states its reason so it can be overruled.",
        "",
    ]
    return "\n".join(lines).rstrip() + "\n"
