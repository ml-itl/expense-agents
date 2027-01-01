# Hermes, with its official plugin that sends traces to Langfuse.

# Hermes changes daily: test again before changing the version.
FROM nousresearch/hermes-agent:v1.1.3@sha256:321d1f195d57d4662b7a3677216017ee38ca0fd461e5a01ac2ccb5cac0545527

# The commit in the plugin catalog of this version of Hermes, and the package that it asks for.
ADD https://github.com/NousResearch/hermes-official-plugins.git#94a700a16def7531a5f92044072a291b80978129:langfuse \
    /opt/hermes/plugins/langfuse
# Without its pyproject.toml, or Hermes warns at every start that it did not install the package itself.
RUN --mount=from=ghcr.io/astral-sh/uv:0.14,source=/uv,target=/bin/uv \
    uv pip install --no-cache --python /opt/hermes/.venv/bin/python langfuse==4.15.2 \
    && rm /opt/hermes/plugins/langfuse/pyproject.toml
