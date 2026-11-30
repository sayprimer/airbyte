# Copyright (c) 2026 Airbyte, Inc., all rights reserved.

#
# Primer additions to source-linkedin-ads: tracking_parameters, ad_campaign_group_analytics and the
# analytics_pivot_start_date config key. See PRIMER.md.
#

import re
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import pytest
import yaml
from freezegun import freeze_time

from airbyte_cdk.sources.declarative.parsers.manifest_reference_resolver import ManifestReferenceResolver

from .conftest import UPSTREAM_STREAMS_LEFT_OUT, find_stream, get_source, load_json_file


# Matched without a query string so the same mock serves the all-status and the ACTIVE-only campaign searches;
# the tests that care about the status filter read it back from requests_mock.request_history.
CAMPAIGNS_URL = "https://api.linkedin.com/rest/adAccounts/1/adCampaigns"
ALL_STATUSES = "ACTIVE,PAUSED,ARCHIVED,COMPLETED,CANCELED,DRAFT,PENDING_DELETION,REMOVED"
TRACKING_URL = re.compile(r"https://api\.linkedin\.com/rest/adTrackingParameters/.*")

CONFIG = {
    "start_date": "2021-01-01",
    "analytics_pivot_start_date": "2021-02-01",
    "account_ids": [1],
    "credentials": {"auth_method": "access_token", "access_token": "access_token"},
}
CONFIG_WITHOUT_PIVOT_START = {k: v for k, v in CONFIG.items() if k != "analytics_pivot_start_date"}

# The nine audience-pivot streams that partition over active_campaigns and start at analytics_pivot_start_date.
PIVOT_STREAMS = [
    "ad_impression_device_analytics",
    "ad_member_company_analytics",
    "ad_member_company_size_analytics",
    "ad_member_country_analytics",
    "ad_member_industry_analytics",
    "ad_member_job_function_analytics",
    "ad_member_job_title_analytics",
    "ad_member_region_analytics",
    "ad_member_seniority_analytics",
]


def _mock_parents(requests_mock):
    requests_mock.get("https://api.linkedin.com/rest/adAccounts", json={"elements": [{"id": 1}]})
    requests_mock.get(CAMPAIGNS_URL, json={"elements": [{"id": 1111, "lastModified": "2021-01-15"}]})


def _read_all(stream):
    return [record.data for partition in stream.generate_partitions() for record in partition.read()]


def _campaign_searches(requests_mock):
    return [unquote(parse_qs(urlparse(r.url).query)["search"][0]) for r in requests_mock.request_history if "adCampaigns" in r.url]


def test_tracking_parameters_reads_one_record_per_campaign(requests_mock):
    _mock_parents(requests_mock)
    requests_mock.get(TRACKING_URL, json=load_json_file("responses/tracking_parameters/response_1.json"))

    # generate_partitions() may only run once per stream instance, so slices and records come from the same pass.
    partitions = list(find_stream("tracking_parameters", CONFIG).generate_partitions())
    assert [p.to_slice() for p in partitions] == [{"campaign_id": 1111, "parent_slice": {"account_id": 1, "parent_slice": {}}}]

    records = [record.data for partition in partitions for record in partition.read()]
    assert len(records) == 1
    assert records[0]["sponsoredCampaign"] == "urn:li:sponsoredCampaign:1111"
    assert records[0]["dynamicValueParameters"] == {"utm_campaign": "CAMPAIGN_NAME", "utm_id": "CAMPAIGN_GROUP_ID"}
    assert records[0]["customValueParameters"] == {"utm_medium": "paid", "utm_source": "linkedin"}

    tracking_request = next(r for r in requests_mock.request_history if "adTrackingParameters" in r.url)
    assert unquote(tracking_request.url).endswith("adTrackingParameters/(adEntity:(sponsoredCampaign:urn:li:sponsoredCampaign:1111))")


def test_tracking_parameters_skips_campaigns_without_parameters(requests_mock):
    # LinkedIn answers 404 for a campaign that has no tracking parameters; it is not an error.
    _mock_parents(requests_mock)
    requests_mock.get(TRACKING_URL, status_code=404, json={"message": "Not found"})

    assert _read_all(find_stream("tracking_parameters", CONFIG)) == []


@freeze_time("2021-03-01")
def test_campaign_group_analytics_partitions_per_account_from_pivot_start_date(requests_mock):
    _mock_parents(requests_mock)

    stream = find_stream("ad_campaign_group_analytics", CONFIG)
    assert [p.to_slice() for p in stream.generate_partitions()] == [
        {"account_id": 1, "start_time": "2021-02-01", "end_time": "2021-03-01", "parent_slice": {}},
    ]


@freeze_time("2021-03-01")
def test_campaign_group_analytics_reads_group_grain_rows(requests_mock):
    _mock_parents(requests_mock)
    requests_mock.get(
        "https://api.linkedin.com/rest/adAnalytics",
        json=load_json_file("responses/ad_campaign_group_analytics/response_1.json"),
    )

    records = _read_all(find_stream("ad_campaign_group_analytics", CONFIG))

    assert [(r["string_of_pivot_values"], r["end_date"]) for r in records] == [
        ("urn:li:sponsoredCampaignGroup:806349894", "2021-02-01"),
        ("urn:li:sponsoredCampaignGroup:806349894", "2021-02-02"),
    ]
    assert records[0]["sponsoredCampaignGroup"] == "806349894"
    assert records[0]["pivot"] == "CAMPAIGN_GROUP"
    assert records[0]["approximateMemberReach"] == 5467
    assert "sponsoredCampaign" not in records[0]

    analytics_request = unquote(next(r.url for r in requests_mock.request_history if "adAnalytics" in r.url))
    assert "pivot=(value:CAMPAIGN_GROUP)" in analytics_request
    assert "accounts=List(urn:li:sponsoredAccount:1)" in analytics_request
    assert "campaigns=" not in analytics_request


@freeze_time("2021-03-01")
@pytest.mark.parametrize("stream_name", PIVOT_STREAMS)
def test_member_pivot_streams_start_at_analytics_pivot_start_date(requests_mock, stream_name):
    _mock_parents(requests_mock)

    with_key = find_stream(stream_name, CONFIG)
    assert [p.to_slice()["start_time"] for p in with_key.generate_partitions()] == ["2021-02-01"]

    without_key = find_stream(stream_name, CONFIG_WITHOUT_PIVOT_START)
    assert [p.to_slice()["start_time"] for p in without_key.generate_partitions()] == ["2021-01-01", "2021-01-31"]


@freeze_time("2021-03-01")
def test_campaign_analytics_ignores_analytics_pivot_start_date(requests_mock):
    # The stock per-campaign stream keeps reading from start_date; only the pivot streams use the new key.
    _mock_parents(requests_mock)

    stream = find_stream("ad_campaign_analytics", CONFIG)
    assert [p.to_slice()["start_time"] for p in stream.generate_partitions()] == ["2021-01-01", "2021-01-31"]


@freeze_time("2021-03-01")
@pytest.mark.parametrize("stream_name", PIVOT_STREAMS)
def test_member_pivot_streams_only_read_active_campaigns_by_default(requests_mock, stream_name):
    _mock_parents(requests_mock)

    list(find_stream(stream_name, CONFIG).generate_partitions())
    assert _campaign_searches(requests_mock) == ["(status:(values:List(ACTIVE)))"]


@freeze_time("2021-03-01")
def test_member_pivot_campaign_statuses_come_from_config(requests_mock):
    _mock_parents(requests_mock)

    config = {**CONFIG, "analytics_pivot_campaign_statuses": ["ACTIVE", "PAUSED"]}
    list(find_stream("ad_impression_device_analytics", config).generate_partitions())
    assert _campaign_searches(requests_mock) == ["(status:(values:List(ACTIVE,PAUSED)))"]


@freeze_time("2021-03-01")
def test_stock_streams_keep_reading_every_campaign_status(requests_mock):
    _mock_parents(requests_mock)

    list(find_stream("ad_campaign_analytics", CONFIG).generate_partitions())
    list(find_stream("tracking_parameters", CONFIG).generate_partitions())
    assert _campaign_searches(requests_mock) == [f"(status:(values:List({ALL_STATUSES})))"] * 2


@freeze_time("2021-03-01")
def test_impression_device_analytics_batches_only_active_campaigns(requests_mock):
    # Upstream 6.0.0 groups up to 50 campaigns per /adAnalytics call for this stream; Primer's status filter still
    # decides which campaigns go into the groups.
    requests_mock.get("https://api.linkedin.com/rest/adAccounts", json={"elements": [{"id": 1}]})
    requests_mock.get(
        CAMPAIGNS_URL,
        json={"elements": [{"id": 1111, "lastModified": "2021-01-15"}, {"id": 2222, "lastModified": "2021-01-15"}]},
    )
    requests_mock.get("https://api.linkedin.com/rest/adAnalytics", json={"elements": []})

    stream = find_stream("ad_impression_device_analytics", CONFIG)
    partitions = list(stream.generate_partitions())
    assert [p.to_slice()["campaign_id"] for p in partitions] == [[1111, 2222]]
    assert _campaign_searches(requests_mock) == ["(status:(values:List(ACTIVE)))"]

    list(partitions[0].read())
    analytics_request = unquote(next(r.url for r in requests_mock.request_history if "adAnalytics" in r.url))
    assert "campaigns=List(urn:li:sponsoredCampaign:1111,urn:li:sponsoredCampaign:2222)" in analytics_request


def test_campaign_group_analytics_keeps_per_account_state():
    # It inherits ad_campaign_analytics' cursor, which upstream switched to a global cursor for its grouped
    # partitions. This stream is not grouped, so it keeps one cursor per account.
    manifest = yaml.safe_load((Path(__file__).parent.parent / "manifest.yaml").read_text())
    streams = {s["name"]: s for s in ManifestReferenceResolver().preprocess_manifest(manifest)["streams"]}

    assert streams["ad_campaign_analytics"]["incremental_sync"]["global_substream_cursor"] is True
    group = streams["ad_campaign_group_analytics"]
    assert group["incremental_sync"]["global_substream_cursor"] is False
    assert group["retriever"]["partition_router"]["type"] == "SubstreamPartitionRouter"
    assert group["retriever"]["partition_router"]["parent_stream_configs"][0]["partition_field"] == "account_id"


def test_upstream_streams_left_out_of_the_build():
    # Connections that auto-propagate schema changes would switch on every stream a connector upgrade adds, and
    # organizations fails the sync with a 403 without r_organization_admin. Their definitions stay, so re-adding is one line.
    names = {stream.name for stream in get_source(CONFIG).streams(config=CONFIG)}
    assert names.isdisjoint(UPSTREAM_STREAMS_LEFT_OUT)
    manifest = yaml.safe_load((Path(__file__).parent.parent / "manifest.yaml").read_text())
    assert set(UPSTREAM_STREAMS_LEFT_OUT) <= set(manifest["definitions"]["streams"])


@freeze_time("2021-08-01")
def test_campaign_group_analytics_window_keeps_reach(requests_mock):
    # LinkedIn returns approximateMemberReach only when the requested dateRange is at most 91 days (verified
    # 2026-09-14). The stream inherits ad_campaign_analytics' P30D step; a wider step would silently null reach.
    manifest = yaml.safe_load((Path(__file__).parent.parent / "manifest.yaml").read_text())
    streams = {s["name"]: s for s in ManifestReferenceResolver().preprocess_manifest(manifest)["streams"]}
    assert streams["ad_campaign_group_analytics"]["incremental_sync"]["step"] == "P30D"

    _mock_parents(requests_mock)
    slices = [p.to_slice() for p in find_stream("ad_campaign_group_analytics", CONFIG_WITHOUT_PIVOT_START).generate_partitions()]
    assert len(slices) > 1
    for s in slices:
        days = (date.fromisoformat(s["end_time"]) - date.fromisoformat(s["start_time"])).days + 1
        assert days <= 91, s
