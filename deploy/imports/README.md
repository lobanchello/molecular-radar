# Trusted local manifests
Place only reviewed operator manifests here. This directory is mounted read-only
into the worker at /app/imports. Set RADAR_PIPELINE_MANIFEST=/app/imports/manifest.json
in the root .env if needed. No manifest is imported by default. Synthetic
examples are not production evidence. Local files are ignored by Git.
