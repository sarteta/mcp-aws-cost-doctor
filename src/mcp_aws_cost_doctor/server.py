"""MCP server exposing AWS cost-doctor tools.

Uses the FastMCP server pattern. Tools are read-only by construction —
they map to scanner functions that only call boto3 describe_*.
"""
from __future__ import annotations

import json
from typing import Any

try:
    from mcp.server.fastmcp import FastMCP
except ImportError as exc:  # pragma: no cover
    raise SystemExit(
        "mcp-server is not installed. `pip install 'mcp[cli]'`"
    ) from exc

from .scanners import (
    Finding,
    list_orphaned_ebs,
    list_unused_eips,
    list_old_snapshots,
    summarize,
)


def _client(service: str, region: str):
    """Build a boto3 client. AWS credentials picked up from env / profile."""
    import boto3
    return boto3.client(service, region_name=region)


mcp = FastMCP("aws-cost-doctor")


@mcp.tool()
def list_orphaned_ebs_tool(region: str = "us-east-1") -> dict[str, Any]:
    """List unattached EBS volumes that are billing without being mounted.

    Args:
        region: AWS region to scan (default: us-east-1)
    """
    findings = list_orphaned_ebs(_client("ec2", region))
    return summarize(findings)


@mcp.tool()
def list_unused_eips_tool(region: str = "us-east-1") -> dict[str, Any]:
    """List Elastic IPs allocated but not associated to any resource.

    Each unused EIP costs $0.005/hour (~$3.65/month).

    Args:
        region: AWS region to scan
    """
    findings = list_unused_eips(_client("ec2", region))
    return summarize(findings)


@mcp.tool()
def list_old_snapshots_tool(region: str = "us-east-1", min_age_days: int = 90) -> dict[str, Any]:
    """List EBS snapshots older than `min_age_days` whose source volume is gone.

    Args:
        region: AWS region to scan
        min_age_days: minimum age threshold in days (default 90)
    """
    import boto3
    ec2 = boto3.resource("ec2", region_name=region)  # high-level for owner filter
    client = _client("ec2", region)
    findings = list_old_snapshots(client, min_age_days=min_age_days)
    return summarize(findings)


@mcp.tool()
def summarize_findings_tool(region: str = "us-east-1") -> dict[str, Any]:
    """Run all scanners on a region and return a single ranked summary.

    Use this when the agent should give the user a one-shot cost audit
    rather than calling each tool separately.

    Args:
        region: AWS region to scan
    """
    client = _client("ec2", region)
    all_findings: list[Finding] = []
    all_findings.extend(list_orphaned_ebs(client))
    all_findings.extend(list_unused_eips(client))
    all_findings.extend(list_old_snapshots(client))
    return summarize(all_findings)


if __name__ == "__main__":
    mcp.run()
