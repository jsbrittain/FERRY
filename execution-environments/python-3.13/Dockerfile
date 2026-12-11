# The patch version is pinned: a floating minor tag silently changes the
# interpreter under the same environment name.
FROM python:3.13.18-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

# Preinstalled analysis packages are pinned in requirements.txt, not resolved
# at build time. Update both together and bump the image tag in manifest.yaml.
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && \
    rm -f /tmp/requirements.txt && \
    mkdir -p /analysis /data /work /output && chmod 777 /output && \
    chown nobody:nogroup /work
