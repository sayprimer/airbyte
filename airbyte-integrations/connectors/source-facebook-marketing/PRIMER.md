# Primer additions to source-facebook-marketing

Primer runs this connector from its own image. This branch is upstream `source-facebook-marketing` 7.0.0
(upstream master `4197a7a9d1`, 2026-12-10) plus one commit: 12 entity-config fields that the stock schemas lack,
added to `schemas/ad_sets.json`, `schemas/ads.json` and `schemas/campaigns.json` (AUD-3180, "Section D").
The connector requests exactly the fields in the configured schema, so adding them there is what makes them fetchable.

- `ad_sets`: `daily_min_spend_target`, `lifetime_min_spend_target`, `daily_spend_cap`, `lifetime_spend_cap`,
  `attribution_spec`, `destination_type`, `is_dynamic_creative`, `optimization_goal`, `pacing_type`, `billing_event`
- `ads`: `destination_type`, `url_tags`, `tracking_url_template`
- `campaigns`: `url_tags`

Stream and field selection lives in the platform repo (`services/ad-adapter/ad-campaigns-stats/airbyteHelpers.ts`).
A field is requested from Meta only when a connection selects it, so the image alone changes nothing.

Build (no `airbyte-ci` needed; the base image comes from `metadata.yaml`), from this directory:

```bash
BASE=$(yq '.data.connectorBuildOptions.baseImage' metadata.yaml)
docker build --platform linux/amd64 -f ../../../docker-images/Dockerfile.python-connector \
  --build-arg BASE_IMAGE="$BASE" --build-arg CONNECTOR_NAME=source-facebook-marketing \
  -t airbyte/source-facebook-marketing:dev .
docker run --rm airbyte/source-facebook-marketing:dev spec
docker run --rm -v "$PWD/secrets:/secrets" airbyte/source-facebook-marketing:dev discover --config /secrets/config.json
```

`dockerImageTag` in `metadata.yaml` is `<upstream version>-primer.<n>`; raise `<n>` for each Primer change on the same
upstream version and reset it to 1 after moving to a newer upstream. Tag the image as
`407964406633.dkr.ecr.<region>.amazonaws.com/airbyte/source-facebook-marketing:<dockerImageTag>-<git sha of this branch>`,
push, then set it as the default version of the `custom-facebook-marketing` source definition (staging first).
Before moving to a newer upstream, check that the three schema files still carry these fields.
