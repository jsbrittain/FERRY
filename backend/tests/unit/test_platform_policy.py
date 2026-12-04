import pytest

from app.core.config import settings
from app.execution.platform_policy import (
    allowed_platforms,
    candidate_platforms,
    native_platform,
    normalize_arch,
    normalize_platform,
    qemu_assets,
)


class TestPlatformNormalization:
    @pytest.mark.parametrize(
        "value,expected",
        [
            ("aarch64", "arm64"),
            ("arm64", "arm64"),
            ("x86_64", "amd64"),
            ("amd64", "amd64"),
            ("i686", "386"),
        ],
    )
    def test_arch_aliases(self, value, expected):
        assert normalize_arch(value) == expected

    def test_normalizes_variant_away(self):
        assert normalize_platform("linux/arm64/v8") == "linux/arm64"

    def test_native_platform_uses_linux(self):
        assert native_platform(architecture="aarch64") == "linux/arm64"
        assert native_platform(architecture="x86_64") == "linux/amd64"


class TestPlatformPolicy:
    def test_default_policy_allows_native_and_emulated(self):
        assert "linux/arm64" in allowed_platforms("linux/arm64")
        assert "linux/amd64" in allowed_platforms("linux/arm64")

    def test_opt_out_allows_only_native(self, monkeypatch):
        monkeypatch.setattr(settings, "execution_emulation_enabled", False)
        assert allowed_platforms("linux/arm64") == ["linux/arm64"]

    def test_auto_prefers_native(self):
        assert candidate_platforms("linux/arm64", "auto")[0] == "linux/arm64"

    def test_explicit_platform_is_the_only_candidate(self):
        assert candidate_platforms("linux/arm64", "linux/amd64") == ["linux/amd64"]

    def test_native_request_does_not_include_emulation(self):
        assert candidate_platforms("linux/arm64", "native") == ["linux/arm64"]

    def test_qemu_assets_are_defined_for_amd64(self):
        assets = qemu_assets("linux/amd64")
        assert assets.binary.endswith("qemu-x86_64-static")
        assert assets.binfmt_config.endswith("qemu-x86_64.conf")
        assert assets.handler == "qemu-x86_64"

    def test_qemu_assets_reject_unconfigured_platform(self):
        with pytest.raises(ValueError, match="not configured"):
            qemu_assets("linux/riscv64")
