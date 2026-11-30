# Primer additions to source-linkedin-ads

Upstream replaced this connector's README.md with a symlink to the shared template
(`../_shared/README-declarative-sources.md`, upstream commit 8ccae5c6e7), so Primer's notes live here.

Primer runs this connector from its own image, not the public registry. This branch is upstream
`source-linkedin-ads` 5.6.4 (commit `69739ebc`, the `custom-linkedin-ads-v1.7.0-1` branch) plus:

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

Stream and field selection for Primer's connections lives in the platform repo
(`services/ad-adapter/ad-campaigns-stats/airbyteHelpers.ts`); a stream defined here but not selected there is
never synced. Tests: `unit_tests/test_primer_streams.py` (run with the rest of `unit_tests/`). After changing a
stream or schema here, regenerate the platform's schema snapshot
(`common/etl/airbyte/connectors/source-linkedin-ads/snapshot_stream_schemas.py`, from this image's `discover`
output) so ad-adapter's CI check of selected fields stays true.

Build and publish (no `airbyte-ci` needed; the base image tag comes from `metadata.yaml`):

```bash
BASE=docker.io/airbyte/source-declarative-manifest:7.9.2
printf 'FROM %s\nCOPY --chown=airbyte:airbyte manifest.yaml components.py /airbyte/integration_code/source_declarative_manifest/\nCOPY --chown=airbyte:airbyte manifest.yaml /airbyte/integration_code/manifest.yaml\n' "$BASE" > /tmp/Dockerfile.primer
docker build --platform linux/amd64 -f /tmp/Dockerfile.primer -t airbyte/source-linkedin-ads:dev .
docker run --rm airbyte/source-linkedin-ads:dev spec
docker run --rm -v "$PWD/secrets:/secrets" airbyte/source-linkedin-ads:dev discover --config /secrets/config.json
```

Tag as `407964406633.dkr.ecr.us-west-1.amazonaws.com/airbyte/source-linkedin-ads:5.6.4-<git sha of this branch>`,
push, then set it as the default version of the `custom-linkedin-ads` source definition in Airbyte (staging first).
Leave `dockerImageTag` in `metadata.yaml` alone; the ECR tag carries the fork SHA. Do not rebase onto stock 6.0.x
without checking `dmp_segments`, which 6.0.x dropped and Primer depends on.
