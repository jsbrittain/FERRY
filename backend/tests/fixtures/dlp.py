"""Minimal output fixtures for the release-policy tests.

The blocked payload is generated in code rather than committed as a binary: the
ELF header is the whole point of the test, and a text definition is reviewable.
"""

ADVISORY_OUTPUT = b"email\nalice@example.org\n"


def blocked_payload() -> bytes:
    """A minimal ELF header: enough for the executable-content rule."""
    return b"\x7fELF" + b"\x00" * 32
