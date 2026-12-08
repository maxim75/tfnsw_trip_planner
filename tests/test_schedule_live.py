"""Live check of the streaming GTFS schedule download (skipped without ``TFNSW_API_KEY``)."""

import os
import zipfile

import pytest

from tfnsw_trip_planner import APIError, TripPlannerClient

API_KEY = os.environ.get("TFNSW_API_KEY")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not API_KEY, reason="set TFNSW_API_KEY to run live API tests"),
]


def test_download_smallest_schedule(tmp_path):
    with TripPlannerClient(api_key=API_KEY) as client:
        try:
            out = client.download_schedule("lightrail/innerwest", tmp_path / "lr.zip")
        except APIError as exc:
            if exc.status_code in (401, 403, 429):
                pytest.skip(f"not authorised or rate limited for schedule download ({exc})")
            raise
    assert out is not None
    assert out.size > 0
    assert zipfile.is_zipfile(out.path)
    assert [p.name for p in tmp_path.iterdir()] == ["lr.zip"]
