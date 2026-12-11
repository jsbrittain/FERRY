FROM mambaorg/micromamba:2.8.1@sha256:fb18405d6004af757a38ec498a078240b4fd5549146990a484c28bb7e78aace4

USER root
RUN mkdir -p /analysis /data /work /output && chmod 777 /output && \
    chown nobody:nogroup /work
ENV PATH="/opt/conda/bin:${PATH}"
USER $MAMBA_USER
