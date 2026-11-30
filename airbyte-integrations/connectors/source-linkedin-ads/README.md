# LinkedIn Ads source connector

This directory contains the manifest-only connector for `source-linkedin-ads`.
This _manifest-only_ connector is not a Python package on its own, as it runs inside of the base `source-declarative-manifest` image.

For information about how to configure and use this connector within Airbyte, see [the connector's full documentation](https://docs.airbyte.com/integrations/sources/linkedin-ads).

## Local development

We recommend using the Connector Builder to edit this connector.
Using either Airbyte Cloud or your local Airbyte OSS instance, navigate to the **Builder** tab and select **Import a YAML**.
Then select the connector's `manifest.yaml` file to load the connector into the Builder. You're now ready to make changes to the connector!

If you prefer to develop locally, you can follow the instructions below.

### Building the docker image

You can build any manifest-only connector with `airbyte-ci`:

1. Install [`airbyte-ci`](https://github.com/airbytehq/airbyte/blob/master/airbyte-ci/connectors/pipelines/README.md)
2. Run the following command to build the docker image:

```bash
airbyte-ci connectors --name=source-linkedin-ads build
```

An image will be available on your host with the tag `airbyte/source-linkedin-ads:dev`.

### Creating credentials

**If you are a community contributor**, follow the instructions in the [documentation](https://docs.airbyte.com/integrations/sources/linkedin-ads)
to generate the necessary credentials. Then create a file `secrets/config.json` conforming to the `spec` object in the connector's `manifest.yaml` file.
Note that any directory named `secrets` is gitignored across the entire Airbyte repo, so there is no danger of accidentally checking in sensitive information.

### Running as a docker container

Then run any of the standard source connector commands:

```bash
docker run --rm airbyte/source-linkedin-ads:dev spec
docker run --rm -v $(pwd)/secrets:/secrets airbyte/source-linkedin-ads:dev check --config /secrets/config.json
docker run --rm -v $(pwd)/secrets:/secrets airbyte/source-linkedin-ads:dev discover --config /secrets/config.json
docker run --rm -v $(pwd)/secrets:/secrets -v $(pwd)/integration_tests:/integration_tests airbyte/source-linkedin-ads:dev read --config /secrets/config.json --catalog /integration_tests/configured_catalog.json
```

### Running the CI test suite

You can run our full test suite locally using [`airbyte-ci`](https://github.com/airbytehq/airbyte/blob/master/airbyte-ci/connectors/pipelines/README.md):

```bash
airbyte-ci connectors --name=source-linkedin-ads test
```

## Publishing a new version of the connector

If you want to contribute changes to `source-linkedin-ads`, here's how you can do that:
1. Make your changes locally, or load the connector's manifest into Connector Builder and make changes there.
2. Make sure your changes are passing our test suite with `airbyte-ci connectors --name=source-linkedin-ads test`
3. Bump the connector version (please follow [semantic versioning for connectors](https://docs.airbyte.com/contributing-to-airbyte/resources/pull-requests-handbook/#semantic-versioning-for-connectors)):
    - bump the `dockerImageTag` value in in `metadata.yaml`
4. Make sure the connector documentation and its changelog is up to date (`docs/integrations/sources/linkedin-ads.md`).
5. Create a Pull Request: use [our PR naming conventions](https://docs.airbyte.com/contributing-to-airbyte/resources/pull-requests-handbook/#pull-request-title-convention).
6. Pat yourself on the back for being an awesome contributor.
7. Someone from Airbyte will take a look at your PR and iterate with you to merge it into master.
8. Once your PR is merged, the new version of the connector will be automatically published to Docker Hub and our connector registry.

## Primer additions

Primer runs this connector from its own image, not the public registry. This branch is upstream
`source-linkedin-ads` 5.6.4 (commit `69739ebc`, the `custom-linkedin-ads-v1.7.0-1` branch) plus:

- `Linkedin-Version` 202609 on every request, instead of upstream 5.6.4's 202601, which LinkedIn retires on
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
