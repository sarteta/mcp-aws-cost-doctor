"""Test scanners against moto-mocked AWS — no real account needed."""
import os
from unittest.mock import MagicMock

import pytest

from mcp_aws_cost_doctor.scanners import (
    list_orphaned_ebs,
    list_unused_eips,
    summarize,
    Finding,
)


@pytest.fixture
def mock_ec2():
    """Build a mock boto3 ec2 client backed by moto."""
    boto3 = pytest.importorskip("boto3")
    moto = pytest.importorskip("moto")
    from moto import mock_aws

    with mock_aws():
        # set fake creds so boto3 accepts the client build
        os.environ["AWS_ACCESS_KEY_ID"] = "test"
        os.environ["AWS_SECRET_ACCESS_KEY"] = "test"
        os.environ["AWS_DEFAULT_REGION"] = "us-east-1"
        client = boto3.client("ec2", region_name="us-east-1")
        yield client


def test_orphaned_ebs_detects_unattached_volume(mock_ec2):
    # Create one attached + one unattached volume
    v1 = mock_ec2.create_volume(AvailabilityZone="us-east-1a", Size=50, VolumeType="gp3")
    # Note: moto creates volumes in 'available' state — they are unattached
    findings = list_orphaned_ebs(mock_ec2)
    assert len(findings) == 1
    f = findings[0]
    assert f.type == "ebs_orphan"
    assert f.resource_id == v1["VolumeId"]
    assert f.region == "us-east-1"
    assert f.est_monthly_usd > 0
    assert "delete" in f.action.lower()


def test_unused_eips_detects_unassociated(mock_ec2):
    eip = mock_ec2.allocate_address(Domain="vpc")
    findings = list_unused_eips(mock_ec2)
    assert len(findings) == 1
    f = findings[0]
    assert f.type == "eip_unused"
    assert f.region == "us-east-1"
    # Unused EIP costs ~$3.65/month at $0.005/hour
    assert 3.0 < f.est_monthly_usd < 5.0


def test_summarize_groups_by_type():
    findings = [
        Finding(type="ebs_orphan", resource_id="vol-1", region="us-east-1",
                est_monthly_usd=8.0, action="delete", detail={}),
        Finding(type="ebs_orphan", resource_id="vol-2", region="us-east-1",
                est_monthly_usd=4.0, action="delete", detail={}),
        Finding(type="eip_unused", resource_id="1.2.3.4", region="us-east-1",
                est_monthly_usd=3.65, action="release", detail={}),
    ]
    summary = summarize(findings)
    assert summary["total_findings"] == 3
    assert summary["total_est_monthly_usd"] == 15.65
    assert summary["breakdown"]["ebs_orphan"]["count"] == 2
    assert summary["breakdown"]["ebs_orphan"]["est_monthly_usd"] == 12.0
    assert summary["breakdown"]["eip_unused"]["count"] == 1


def test_summarize_empty_findings():
    summary = summarize([])
    assert summary["total_findings"] == 0
    assert summary["total_est_monthly_usd"] == 0
    assert summary["breakdown"] == {}
