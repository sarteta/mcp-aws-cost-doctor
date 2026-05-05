"""End-to-end MCP tool invocation tests.

These exercise the FastMCP server's tool registration and dispatch —
they catch bugs that unit tests of the scanners would miss (e.g.
unused-but-broken placeholder code that only fires at runtime).
"""
import asyncio
import json
import os

import pytest


@pytest.fixture
def aws_with_waste():
    """Spin up moto AWS pre-seeded with a couple of cost leaks."""
    boto3 = pytest.importorskip("boto3")
    pytest.importorskip("moto")
    from moto import mock_aws

    with mock_aws():
        os.environ["AWS_ACCESS_KEY_ID"] = "test"
        os.environ["AWS_SECRET_ACCESS_KEY"] = "test"
        os.environ["AWS_DEFAULT_REGION"] = "us-east-1"
        ec2 = boto3.client("ec2", region_name="us-east-1")
        ec2.create_volume(AvailabilityZone="us-east-1a", Size=100, VolumeType="gp3")
        ec2.allocate_address(Domain="vpc")
        yield


def _extract_data(result):
    """FastMCP may return (list[TextContent], structured_dict) — pick the dict."""
    if isinstance(result, tuple) and len(result) == 2:
        # (content_list, structured_data)
        return result[1]
    # list of TextContent
    if isinstance(result, list) and result and hasattr(result[0], "text"):
        return json.loads(result[0].text)
    raise AssertionError(f"unexpected result shape: {type(result)}")


def test_summarize_findings_mcp_tool_returns_real_data(aws_with_waste):
    """Dispatch the MCP tool through FastMCP — catches wiring bugs."""
    from mcp_aws_cost_doctor.server import mcp

    result = asyncio.run(
        mcp.call_tool("summarize_findings_tool", {"region": "us-east-1"})
    )
    assert result, "tool returned empty result"
    data = _extract_data(result)
    assert "total_findings" in data
    assert "total_est_monthly_usd" in data
    assert "breakdown" in data
    # We seeded 1 EBS + 1 EIP — both detectable
    assert data["total_findings"] >= 2


def test_list_orphaned_ebs_mcp_tool_runs(aws_with_waste):
    from mcp_aws_cost_doctor.server import mcp

    result = asyncio.run(
        mcp.call_tool("list_orphaned_ebs_tool", {"region": "us-east-1"})
    )
    assert result


def test_list_unused_eips_mcp_tool_runs(aws_with_waste):
    from mcp_aws_cost_doctor.server import mcp

    result = asyncio.run(
        mcp.call_tool("list_unused_eips_tool", {"region": "us-east-1"})
    )
    assert result


def test_list_old_snapshots_mcp_tool_runs(aws_with_waste):
    """This specifically catches the 'placeholder code' bug we shipped."""
    from mcp_aws_cost_doctor.server import mcp

    result = asyncio.run(
        mcp.call_tool(
            "list_old_snapshots_tool",
            {"region": "us-east-1", "min_age_days": 90},
        )
    )
    assert result
