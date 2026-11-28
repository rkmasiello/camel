# ========= Copyright 2023-2026 @ CAMEL-AI.org. All Rights Reserved. =========
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
# ========= Copyright 2023-2026 @ CAMEL-AI.org. All Rights Reserved. =========

import json
from unittest.mock import MagicMock, patch

import pytest
import requests

from camel.toolkits.dealport_toolkit import DealportToolkit

SAMPLE_UUID = "00b0ab0b-b28b-4f7a-8336-34cba7366bed"
SAMPLE_BBL = "1008350041"


def test_default_tools_gate_find_owner():
    toolkit = DealportToolkit(api_key="dp_live_test")
    names = [t.get_function_name() for t in toolkit.get_tools()]
    assert names == [
        "preview_companies",
        "search_companies",
        "search_buildings",
        "get_record",
    ]

    unlocked = DealportToolkit(
        api_key="dp_live_test", allow_paid_owner_lookup=True
    )
    assert "find_owner" in [
        t.get_function_name() for t in unlocked.get_tools()
    ]


def test_preview_companies_keyed():
    toolkit = DealportToolkit(api_key="dp_live_test")
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {"matching_count": 4158, "cost_usd": 0.0}
    with patch("requests.request", return_value=mock_resp) as mock_req:
        res = toolkit.preview_companies(state="oh", naics=["238220"])
    assert res["matching_count"] == 4158
    mock_req.assert_called_once()
    assert mock_req.call_args.kwargs["json"] == {
        "state": "OH",
        "naics": ["238220"],
    }


def test_preview_companies_keyless(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("DEALPORT_API_KEY", raising=False)
    monkeypatch.delenv("DP_API_KEY", raising=False)
    toolkit = DealportToolkit()
    inner = json.dumps({"matching_count": 10000})
    envelope = json.dumps(
        {"result": {"content": [{"type": "text", "text": inner}]}}
    )
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.text = f"event: message\ndata: {envelope}\n\n"
    with patch("requests.post", return_value=mock_resp) as mock_post:
        res = toolkit.preview_companies(state="TX")
    assert res == {"matching_count": 10000}
    mock_post.assert_called_once()


def test_search_and_record_validation():
    toolkit = DealportToolkit(api_key="dp_live_test")
    assert "error" in toolkit.get_record("../admin")
    assert "error" in toolkit.get_record("invalid")
    assert "error" in toolkit.find_owner(SAMPLE_UUID)
    assert "error" in toolkit.search_companies(limit=99)

    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {"data": {"bbl": SAMPLE_BBL}}
    with patch("requests.request", return_value=mock_resp):
        assert toolkit.get_record(SAMPLE_BBL) == {"data": {"bbl": SAMPLE_BBL}}


def test_http_error_masks_api_key():
    secret = "dp_live_secret_xyz"
    toolkit = DealportToolkit(api_key=secret)
    resp = MagicMock()
    resp.status_code = 401
    err = requests.exceptions.HTTPError("401 Unauthorized", response=resp)
    mock_resp = MagicMock()
    mock_resp.raise_for_status.side_effect = err
    with patch("requests.request", return_value=mock_resp):
        res = toolkit.search_companies(state="OH")
    assert res == {"error": "Dealport HTTP 401 error"}
    assert secret not in str(res)
