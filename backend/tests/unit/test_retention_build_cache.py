from unittest.mock import MagicMock

from app.services.retention_service import prune_build_cache


def _client(reclaimed: int = 0):
    client = MagicMock()
    client.api.prune_builds.return_value = {"SpaceReclaimed": reclaimed}
    return client


class TestPruneBuildCache:
    def test_prunes_cache_older_than_the_window(self):
        client = _client(reclaimed=2 * 1024**3)

        reclaimed = prune_build_cache(client, 168)

        assert reclaimed == 2 * 1024**3
        client.api.prune_builds.assert_called_once_with(filters={"until": "168h"})

    def test_disabled_retention_does_not_touch_the_daemon(self):
        client = _client()

        assert prune_build_cache(client, 0) == 0
        client.api.prune_builds.assert_not_called()

    def test_missing_space_field_is_treated_as_zero(self):
        client = MagicMock()
        client.api.prune_builds.return_value = {}

        assert prune_build_cache(client, 24) == 0
