# The patch version is pinned: a floating minor tag silently changes the
# interpreter under the same environment name.
FROM python:3.14.10-slim

# Preinstalled analysis packages are pinned in requirements.txt, not resolved
# at build time. Update both together and bump the image tag in manifest.yaml.
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && \
    rm -f /tmp/requirements.txt && \
    mkdir -p /analysis /data /work /output && chmod 777 /output && \
    chown nobody:nogroup /work
