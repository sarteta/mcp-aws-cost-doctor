"""Read-only AWS scanners used by the MCP tools.

Each scanner takes a boto3 session-like factory and returns a list of
findings. Scanners NEVER mutate the account — only describe_* calls.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, asdict
from typing import Any


@dataclass
class Finding:
    """A single cost-leak finding."""

    type: str
    resource_id: str
    region: str
    est_monthly_usd: float
    action: str
    detail: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# Pricing assumptions — published US-East-1 list prices, conservative.
# ---------------------------------------------------------------------------
EBS_GP3_PER_GB_MONTH = 0.08
EIP_HOURLY_UNUSED = 0.005   # AWS charges $0.005/h for unassociated EIP
HOURS_PER_MONTH = 730


def list_orphaned_ebs(client) -> list[Finding]:
    """Unattached EBS volumes — they bill but aren't mounted."""
    out: list[Finding] = []
    paginator = client.get_paginator("describe_volumes")
    for page in paginator.paginate(Filters=[{"Name": "status", "Values": ["available"]}]):
        for vol in page.get("Volumes", []):
            size = vol.get("Size", 0)
            est = round(size * EBS_GP3_PER_GB_MONTH, 2)
            out.append(Finding(
                type="ebs_orphan",
                resource_id=vol["VolumeId"],
                region=client.meta.region_name,
                est_monthly_usd=est,
                action=f"delete (unattached {vol.get('VolumeType','gp3')} volume, {size} GB)",
                detail={"size_gb": size, "volume_type": vol.get("VolumeType")},
            ))
    return out


def list_unused_eips(client) -> list[Finding]:
    """Elastic IPs allocated but not associated to any resource."""
    out: list[Finding] = []
    resp = client.describe_addresses()
    for addr in resp.get("Addresses", []):
        if addr.get("AssociationId"):
            continue
        est = round(EIP_HOURLY_UNUSED * HOURS_PER_MONTH, 2)
        out.append(Finding(
            type="eip_unused",
            resource_id=addr.get("PublicIp", addr.get("AllocationId", "?")),
            region=client.meta.region_name,
            est_monthly_usd=est,
            action="release Elastic IP (not associated)",
            detail={"allocation_id": addr.get("AllocationId")},
        ))
    return out


def list_old_snapshots(ec2_client, min_age_days: int = 90) -> list[Finding]:
    """EBS snapshots older than min_age_days whose source volume is gone.

    These are the classic 'orphan snapshots' — the volume was deleted long
    ago, the snapshot lingers and bills.
    """
    out: list[Finding] = []
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=min_age_days)
    # Get account id
    sts = ec2_client.meta.client.meta.partition  # placeholder for owner filter
    paginator = ec2_client.get_paginator("describe_snapshots")
    # Get this account's snapshots only (OwnerIds=['self'])
    for page in paginator.paginate(OwnerIds=["self"]):
        for snap in page.get("Snapshots", []):
            start = snap.get("StartTime")
            if not start or start > cutoff:
                continue
            # Check if source volume still exists
            vol_id = snap.get("VolumeId")
            if not vol_id or vol_id == "vol-ffffffff":
                continue
            try:
                ec2_client.describe_volumes(VolumeIds=[vol_id])
                continue  # volume still exists, snapshot has a parent
            except Exception:
                pass  # volume gone — orphan snapshot
            size = snap.get("VolumeSize", 0)
            # Snapshot pricing: $0.05/GB-month (standard tier)
            est = round(size * 0.05, 2)
            out.append(Finding(
                type="snapshot_orphan",
                resource_id=snap["SnapshotId"],
                region=ec2_client.meta.region_name,
                est_monthly_usd=est,
                action=f"delete orphan snapshot ({size} GB, parent volume gone)",
                detail={"size_gb": size, "age_days": (dt.datetime.now(dt.timezone.utc) - start).days},
            ))
    return out


def summarize(findings: list[Finding]) -> dict[str, Any]:
    """Group + total findings by type."""
    by_type: dict[str, list[Finding]] = {}
    total = 0.0
    for f in findings:
        by_type.setdefault(f.type, []).append(f)
        total += f.est_monthly_usd
    breakdown = {
        t: {"count": len(items), "est_monthly_usd": round(sum(i.est_monthly_usd for i in items), 2)}
        for t, items in by_type.items()
    }
    return {
        "total_findings": len(findings),
        "total_est_monthly_usd": round(total, 2),
        "breakdown": breakdown,
        "findings": [f.to_dict() for f in findings],
    }
