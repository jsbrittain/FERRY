from pydantic import field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    postgres_db: str = "ferry"
    postgres_user: str = "ferry"
    postgres_password: str
    postgres_host: str = "localhost"
    postgres_port: int = 5432

    redis_password: str
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_db: int = 0

    # Database connection pool. Sized for the ASGI threadpool, not SQLAlchemy's
    # defaults. The pool timeout is short on purpose: an exhausted pool should
    # fail in seconds with a 503, not stall every request for half a minute.
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_timeout: int = 5

    secret_key: str

    public_url: str = "https://localhost"
    admin_email: str = "admin@ferry.local"
    admin_password: str = "admin"
    session_ttl_seconds: int = 86400
    max_session_ttl_seconds: int = 604800
    # Idle sessions are discarded after this long without a request. The
    # absolute cap remains max_session_ttl_seconds.
    session_idle_seconds: int = 3600
    secure_cookie: bool | None = None
    rate_limit_max_attempts: int = 10
    rate_limit_window_seconds: int = 300
    # Per-user limit for bundle uploads. Coarse: it bounds repeated extraction
    # attempts, not normal file editing.
    upload_rate_limit_max: int = 60
    upload_rate_limit_window_seconds: int = 3600
    # Mutating requests must carry this header. The frontend sends it; the
    # login endpoint is exempt because no session exists yet.
    csrf_header_name: str = "X-FERRY-CSRF"
    csrf_header_value: str = "1"

    @property
    def cookie_secure(self) -> bool:
        """Whether session cookies require TLS.

        An explicit SECURE_COOKIE wins; otherwise it follows PUBLIC_URL, so an
        HTTPS installation is secure by default and a local HTTP development
        installation still works.
        """
        if self.secure_cookie is not None:
            return self.secure_cookie
        return self.public_url.startswith("https://")

    @field_validator("secret_key")
    @classmethod
    def validate_secret_key(cls, v: str) -> str:
        if len(v) < 32:
            raise ValueError(
                "SECRET_KEY must be at least 32 characters. "
                "Generate one with: openssl rand -base64 32"
            )
        return v

    @field_validator("public_url")
    @classmethod
    def validate_public_url(cls, v: str) -> str:
        if not v.startswith(("http://", "https://")):
            raise ValueError("PUBLIC_URL must start with http:// or https://")
        return v.rstrip("/")

    auto_register_resources: bool = True
    resource_manifest_dir: str = ""
    auto_register_environments: bool = True
    environment_manifest_dir: str = ""
    example_analysis_dir: str = ""
    template_dir: str = ""
    output_dir: str = "/var/lib/ferry/outputs"
    # New work is not started below this free-space floor. The health endpoint
    # reports a degraded state and the worker leaves queued work pending.
    min_free_disk_gb: int = 5
    # Per-execution scratch. The host provisioner creates a quota-limited XFS
    # directory; the worker only mounts it.
    execution_scratch_enabled: bool = True
    scratch_dir: str = "/var/lib/ferry/scratch"
    scratch_socket: str = "/run/ferry/storage.sock"
    execution_disk_limit_mb: int = 2048
    max_execution_disk_mb: int = 6144
    max_build_image_mb: int = 10240
    scratch_orphan_grace_hours: int = 24
    # Foreign-architecture images are emulated by default. A host can opt out
    # when it only wants native images; in that case a non-native image fails
    # at build time with an actionable message. The target is the platform
    # FERRY falls back to when an image has no host-native variant.
    execution_emulation_enabled: bool = True
    execution_emulation_platform: str = "linux/amd64"
    execution_emulation_qemu_binary: str = "/usr/bin/qemu-x86_64-static"
    execution_emulation_binfmt_dir: str = "/usr/libexec/qemu-binfmt"
    execution_emulation_binfmt_config: str = "/usr/lib/binfmt.d/qemu-x86_64.conf"
    # Working output directories are removed this many days after release or
    # rejection. Release packages are retained separately.
    gc_output_retention_days: int = 30
    # Unreferenced output/staging directories are collected after this grace
    # period, avoiding a race with a just-created in-flight directory.
    gc_orphan_grace_hours: int = 24
    # BuildKit cache is not tied to any execution image record, so it is
    # reclaimed by age during GC. Zero disables the prune.
    gc_build_cache_retention_hours: int = 168
    # A build may start only with this much free space beyond the admission
    # floor: transient build storage is several times the finished image size,
    # and it is bounded by detection while the build runs.
    build_headroom_gb: int = 3
    analysis_bundle_root: str = ""
    bundle_store_dir: str = "/var/lib/ferry/bundles"
    data_root: str = "/read-only-data"
    host_data_root: str = ""
    host_resource_manifest_dir: str = ""

    ollama_base_url: str = "http://ollama:11434"
    ollama_model: str = "llama3.2"
    ollama_timeout_seconds: int = 120
    # Ollama derives its thread count from the CPUs visible inside the
    # container.  Inside a VM that count does not reflect the CPU actually
    # available to the guest, and ggml throughput collapses at high thread
    # counts (measured: 128 tok/s at 4 threads, 0.5 tok/s at 8).  Pin the
    # thread count explicitly so review latency never depends on how many
    # vCPUs the current execution backend happens to expose.
    ollama_num_threads: int = 4
    # Keep the model resident between reviews.  The default of 0 forces a
    # full reload for every review, which is charged against the timeout.
    ollama_keep_alive: str = "5m"

    image_registry_prefix: str = "ferry/builds"

    # Build sandbox. Builds run on the host Docker daemon by default; point
    # BUILD_DOCKER_HOST at a dedicated daemon to quarantine them. The network
    # mode names the network a build may use (a restricted proxy network, or
    # "none"); it is not, by itself, an egress allowlist. Resource limits apply
    # to container-based builds (Nextflow); the Docker SDK does not expose them
    # for `docker build`.
    build_docker_host: str = ""
    build_network_mode: str = "bridge"
    build_mem_limit: str = "8g"
    build_cpu_limit: float = 4.0
    build_pids_limit: int = 2048
    build_headroom_check: bool = True

    release_dir: str = "/var/lib/ferry/releases"
    log_level: str = "INFO"

    execution_mem_limit: str = "4g"
    execution_cpu_limit: float = 2.0
    execution_pids_limit: int = 256
    # Workflow execution (Nextflow) runs a daemon plus one container per task.
    # Measured: ~92 baseline PIDs + ~28 per task container.
    execution_workflow_pids_limit: int = 2048
    max_output_size_mb: int = 1024

    email_enabled: bool = False
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_tls: bool = True
    smtp_from: str = "noreply@example.org"
    smtp_from_name: str = "FERRY"

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+psycopg2://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
