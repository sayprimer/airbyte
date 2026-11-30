# Primer additions to source-linkedin-ads

Upstream replaced this connector's README.md with a symlink to the shared template
(`../_shared/README-declarative-sources.md`, upstream commit 8ccae5c6e7), so Primer's notes live here.

Primer runs this connector from its own image, not the public registry. This branch is upstream
`source-linkedin-ads` 6.2.13 (upstream master `f5cbf0fd54`, 2026-11-17) plus Primer's commits, ported from
`custom-linkedin-ads-v1.7.0-2` (upstream 5.6.4 plus the same commits):

- `dmp_segments`: the DMP segments stream (`/dmpSegments`, full refresh), which upstream does not have.

- `Linkedin-Version` 202609 on every request, instead of upstream's 202601, which LinkedIn retires on
  2027-01-15. An unmerged upstream branch makes the same change (`devin/1791774633-linkedin-ads-api-202609`).
  `unit_tests/test_source.py` checks every header.
- `tracking_parameters` — one record per campaign from `/adTrackingParameters`, full refresh. LinkedIn answers
  404 for a campaign with no parameters; that is ignored. Inherits the `campaigns` requester.
- `ad_campaign_group_analytics` — `/adAnalytics` at `pivot=CAMPAIGN_GROUP`, queried per **account** rather than
  per campaign so `approximateMemberReach` is deduped at campaign-group grain. Inherits `ad_campaign_analytics`.
- `analytics_pivot_start_date` (optional config key) — start date for the nine `ad_member_*` /
  `ad_impression_device_analytics` streams and the new campaign-group stream, falling back to `start_date`. Lets
  the pivot streams backfill a shorter window than the rest of the source.
- `analytics_pivot_campaign_statuses` (optional config key, default `["ACTIVE"]`) — the nine pivot streams
  partition over `active_campaigns`, a filtered copy of `campaigns`, instead of every campaign the account ever
  had. Each campaign costs each pivot stream one `/adAnalytics` call per sync, so this is what keeps the
  connector's adAnalytics budget (6 calls / 10 s) from being spent on archived campaigns. Widen it (e.g. add
  `PAUSED`) if late-attributed conversions on recently paused campaigns matter more than sync time.

Fitted to upstream 6.x: `dmp_segments` and `tracking_parameters` use `LinkedInAdsErrorHandler` like upstream's
streams; `ad_impression_device_analytics` keeps upstream's 50-campaign batching over `active_campaigns`;
`ad_campaign_group_analytics` sets `global_substream_cursor: false` so it keeps one cursor per account.

## Upstream streams left out

Upstream's `organizations` (6.2.0, `/organizationAcls`) and `videos` (6.1.0) stay defined in `manifest.yaml` but are
left out of its top-level `streams:` list. Connections that auto-propagate schema changes would switch on every
stream a connector upgrade adds. `organizations` needs the `r_organization_admin` scope, and without it
LinkedIn answers 403 and the whole sync fails. `videos` needs `r_organization_social` and adds a posts call and a
videos call per creative.

To re-add one later:
1. Confirm the LinkedIn app has the scope, or stop auto-propagating new streams so they stay off until selected.
2. Add `- $ref: "#/definitions/streams/<name>"` back to `streams:` in `manifest.yaml`, and its entry back to
   `integration_tests/configured_catalog.json` (`videos` also goes back into `empty_streams` in
   `acceptance-test-config.yml`).
3. Remove the name from `UPSTREAM_STREAMS_LEFT_OUT` in `unit_tests/conftest.py`, and point that stream's mock-server
   test back at `get_source`. Until then, those tests run against the manifest with the streams put back
   (`get_source_with_upstream_streams`).

Stream and field selection for Primer's connections lives in the platform repo
(`services/ad-adapter/ad-campaigns-stats/airbyteHelpers.ts`); a stream defined here but not selected there is
never synced. Tests: `unit_tests/test_primer_streams.py` (run with the rest of `unit_tests/`). After changing a
stream or schema here, regenerate the platform's schema snapshot
(`common/etl/airbyte/connectors/source-linkedin-ads/snapshot_stream_schemas.py`, from this image's `discover`
output) so ad-adapter's CI check of selected fields stays true.

Build and publish (no `airbyte-ci` needed; the base image tag comes from `metadata.yaml`):

```bash
BASE=docker.io/airbyte/source-declarative-manifest:7.49.0@sha256:349bbed19f7f62315db4f04d87e2b0b52f9fd4b1131d78d6a981db1681d627ad
printf 'FROM %s\nCOPY --chown=airbyte:airbyte manifest.yaml components.py /airbyte/integration_code/source_declarative_manifest/\nCOPY --chown=airbyte:airbyte manifest.yaml /airbyte/integration_code/manifest.yaml\n' "$BASE" > /tmp/Dockerfile.primer
docker build --platform linux/amd64 -f /tmp/Dockerfile.primer -t airbyte/source-linkedin-ads:dev .
docker run --rm airbyte/source-linkedin-ads:dev spec
docker run --rm -v "$PWD/secrets:/secrets" airbyte/source-linkedin-ads:dev discover --config /secrets/config.json
```

`dockerImageTag` in `metadata.yaml` is `<upstream version>-primer.<n>` (now `6.2.13-primer.1`). Upstream never
publishes a `-primer` tag (it uses plain versions, `-rc.<n>` and `-preview.<sha>`), so the two cannot collide.
Raise `<n>` for each Primer change on the same upstream version, and reset it to 1 after moving to a newer upstream.

Tag the image as `407964406633.dkr.ecr.us-west-1.amazonaws.com/airbyte/source-linkedin-ads:<dockerImageTag>-<git sha
of this branch>`, push, then set it as the default version of the `custom-linkedin-ads` source definition in
Airbyte (staging first). Before moving to a newer upstream, check that `dmp_segments` and the other Primer
streams above survive the merge, since upstream has none of them.
