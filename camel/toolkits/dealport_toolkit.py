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
import os
import re
from typing import Any, Literal
from urllib.parse import quote

import requests

from camel.logger import get_logger
from camel.toolkits.base import BaseToolkit
from camel.toolkits.function_tool import FunctionTool
from camel.utils import MCPServer, dependencies_required

logger = get_logger(__name__)

_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_BBL_RE = re.compile(r"^[1-5]\d{9}$")
_STATE_RE = re.compile(r"^[A-Za-z]{2}$")


@MCPServer()
class DealportToolkit(BaseToolkit):
    r"""A toolkit for querying Dealport's US private company, commercial
    building, Record, and owner intelligence APIs.

    Dealport (https://dealport.com) indexes 28M+ US private companies,
    commercial buildings, 50-state property parcels, and verified human
    principals backed by primary public filings.

    Attributes:
        api_key (Optional[str]): Workspace API key (`dp_live_...`). Resolved
            from `api_key`, `DEALPORT_API_KEY`, or `DP_API_KEY`. Optional for
            keyless `$0.00` `preview_companies` market sizing.
        base_url (str): Base URL for Dealport endpoints.
        allow_paid_owner_lookup (bool): Gate enabling `find_owner` (`$0.09`
            on hit, `$0.00` on miss). Defaults to `False`.
        timeout (Optional[float]): Request timeout in seconds.
    """

    @dependencies_required("requests")
    def __init__(
        self,
        api_key: str | None = None,
        base_url: str = "https://app.dealport.com",
        allow_paid_owner_lookup: bool = False,
        timeout: float | None = 30.0,
    ) -> None:
        r"""Initialize the DealportToolkit."""
        super().__init__(timeout=timeout)
        self.api_key = (
            api_key
            or os.environ.get("DEALPORT_API_KEY")
            or os.environ.get("DP_API_KEY")
        )
        self.base_url = base_url.rstrip("/")
        self.allow_paid_owner_lookup = allow_paid_owner_lookup

    def _require_key(self) -> str | None:
        if self.api_key and self.api_key.strip():
            return self.api_key.strip()
        return None

    def _request(
        self,
        method: str,
        endpoint: str,
        params: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        key = self._require_key()
        if not key:
            return {
                "error": (
                    "Dealport API key required. Set DEALPORT_API_KEY or "
                    "DP_API_KEY (new API Pro accounts start with a $5.00 "
                    "free balance on pay-as-you-go)."
                )
            }
        url = f"{self.base_url}{endpoint}"
        headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {key}",
        }
        clean_params = (
            {k: v for k, v in params.items() if v is not None}
            if params
            else None
        )
        clean_payload = (
            {k: v for k, v in payload.items() if v is not None}
            if payload
            else None
        )
        try:
            response = requests.request(
                method,
                url,
                headers=headers,
                params=clean_params,
                json=clean_payload,
                timeout=self.timeout,
            )
            response.raise_for_status()
            data = response.json()
            return data if isinstance(data, dict) else {"data": data}
        except requests.exceptions.RequestException as exc:
            status = getattr(
                getattr(exc, "response", None), "status_code", None
            )
            logger.error(f"Dealport request failed for {method} {endpoint}")
            return {
                "error": (
                    f"Dealport HTTP {status} error"
                    if status
                    else "Dealport request failed"
                )
            }
        except ValueError:
            return {"error": "Response is not valid JSON"}

    def preview_companies(
        self,
        state: str | None = None,
        naics: list[str] | None = None,
        q: str | None = None,
        min_revenue: float | None = None,
        max_revenue: float | None = None,
    ) -> dict[str, Any]:
        r"""Size a US private company market for `$0.00` and return the
        matching count plus up to 5 sample companies. Works with or without
        an API key.

        Args:
            state (Optional[str]): Two-letter US state code (e.g. `'OH'`).
            naics (Optional[List[str]]): NAICS prefixes or 6-digit codes.
            q (Optional[str]): Company name prefix filter.
            min_revenue (Optional[float]): Minimum annual revenue in USD.
            max_revenue (Optional[float]): Maximum annual revenue in USD.

        Returns:
            Dict[str, Any]: Matching count and sample company Records.
        """
        clean_state: str | None = None
        if state is not None:
            s = state.strip().upper()
            if not _STATE_RE.match(s):
                return {"error": "state must be a two-letter US state code"}
            clean_state = s
        clean_naics = (
            [c.strip() for c in naics if c and c.strip()] if naics else None
        )
        clean_q = q.strip() if q and q.strip() else None
        if not any(
            v is not None
            for v in (
                clean_state,
                clean_naics,
                clean_q,
                min_revenue,
                max_revenue,
            )
        ):
            return {
                "error": "Provide at least one filter (state, naics, or q)"
            }

        body: dict[str, Any] = {
            "state": clean_state,
            "naics": clean_naics,
            "q": clean_q,
            "min_revenue": min_revenue,
            "max_revenue": max_revenue,
        }
        if self._require_key():
            return self._request(
                "POST", "/api/v1/companies/preview", payload=body
            )

        clean_args = {k: v for k, v in body.items() if v is not None}
        try:
            response = requests.post(
                f"{self.base_url}/api/mcp",
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                },
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {
                        "name": "preview_companies",
                        "arguments": clean_args,
                    },
                },
                timeout=self.timeout,
            )
            response.raise_for_status()
            line = next(
                (
                    ln[6:]
                    for ln in response.text.splitlines()
                    if ln.startswith("data: ")
                ),
                response.text,
            )
            envelope = json.loads(line)
            text = envelope["result"]["content"][0]["text"]
            parsed = json.loads(text)
            return parsed if isinstance(parsed, dict) else {"data": parsed}
        except (
            requests.exceptions.RequestException,
            KeyError,
            IndexError,
            ValueError,
        ):
            return {"error": "Dealport keyless MCP preview failed"}

    def search_companies(
        self,
        state: str | None = None,
        naics: str | None = None,
        q: str | None = None,
        domain: str | None = None,
        limit: int = 10,
    ) -> dict[str, Any]:
        r"""Search 28M+ cited US private company Records (`$0.01` per new
        Record, `$0.00` on 30-day repeat reads).

        Args:
            state (Optional[str]): Two-letter US state code (e.g. `'OH'`).
            naics (Optional[str]): Comma-separated NAICS prefixes or codes.
            q (Optional[str]): Company name prefix filter.
            domain (Optional[str]): Company website domain (e.g. `'acme.com'`).
            limit (int): Page size from 1 to 50 (default: `10`).

        Returns:
            Dict[str, Any]: Cited company Records and pagination cursor.
        """
        clean_state: str | None = None
        if state is not None:
            s = state.strip().upper()
            if not _STATE_RE.match(s):
                return {"error": "state must be a two-letter US state code"}
            clean_state = s
        if limit < 1 or limit > 50:
            return {"error": "limit must be between 1 and 50"}
        if not any(v for v in (clean_state, naics, q, domain)):
            return {
                "error": (
                    "Provide at least one filter (state, naics, q, or domain)"
                )
            }
        return self._request(
            "GET",
            "/api/v1/companies",
            params={
                "state": clean_state,
                "naics": naics.strip() if naics else None,
                "q": q.strip() if q else None,
                "domain": domain.strip() if domain else None,
                "limit": limit,
            },
        )

    def search_buildings(
        self,
        borough: Literal["MN", "BK", "QN", "BX", "SI"] | None = None,
        q: str | None = None,
        min_units: int | None = None,
        limit: int = 10,
    ) -> dict[str, Any]:
        r"""Search NYC commercial and multifamily building Records (`$0.01`
        per new Record, `$0.00` on 30-day repeat reads).

        Args:
            borough (Optional[Literal['MN', 'BK', 'QN', 'BX', 'SI']]): NYC
                borough code.
            q (Optional[str]): Address or building query.
            min_units (Optional[int]): Minimum unit count.
            limit (int): Page size from 1 to 50 (default: `10`).

        Returns:
            Dict[str, Any]: Page of cited NYC building Records.
        """
        if limit < 1 or limit > 50:
            return {"error": "limit must be between 1 and 50"}
        if borough is None and not q and min_units is None:
            return {
                "error": (
                    "Provide at least one filter (borough, q, or min_units)"
                )
            }
        return self._request(
            "GET",
            "/api/v1/buildings",
            params={
                "borough": borough,
                "q": q.strip() if q else None,
                "min_units": min_units,
                "limit": limit,
            },
        )

    def get_record(self, record_id: str) -> dict[str, Any]:
        r"""Open a cited Dealport company Record (UUID) or NYC building
        Record (10-digit BBL) (`$0.01`, `$0.00` on 30-day repeat reads).

        Args:
            record_id (str): Company UUID or 10-digit NYC BBL.

        Returns:
            Dict[str, Any]: Full cited Record payload.
        """
        cleaned = record_id.strip()
        if not (_UUID_RE.match(cleaned) or _BBL_RE.match(cleaned)):
            return {
                "error": "record_id must be a company UUID or 10-digit NYC BBL"
            }
        safe_id = quote(cleaned, safe="-")
        return self._request("GET", f"/api/v1/records/{safe_id}")

    def find_owner(
        self, company_id: str, person: str | None = None
    ) -> dict[str, Any]:
        r"""Resolve verified human owner contact details for a company UUID
        (`$0.09` on hit, `$0.00` on miss; requires
        `allow_paid_owner_lookup=True`).

        Args:
            company_id (str): Dealport company UUID.
            person (Optional[str]): Optional full name of a listed principal.

        Returns:
            Dict[str, Any]: Verified owner contact payload or error dict.
        """
        if not self.allow_paid_owner_lookup:
            return {
                "error": (
                    "find_owner is disabled by default; initialize "
                    "DealportToolkit(allow_paid_owner_lookup=True) to enable."
                )
            }
        cleaned = company_id.strip()
        if not _UUID_RE.match(cleaned):
            return {
                "error": "company_id must be a valid Dealport company UUID"
            }
        return self._request(
            "POST",
            "/api/v1/owners",
            payload={
                "company_id": cleaned,
                "person": person.strip()
                if person and person.strip()
                else None,
            },
        )

    def get_tools(self) -> list[FunctionTool]:
        r"""Return the list of FunctionTool objects in the toolkit."""
        tools = [
            FunctionTool(self.preview_companies),
            FunctionTool(self.search_companies),
            FunctionTool(self.search_buildings),
            FunctionTool(self.get_record),
        ]
        if self.allow_paid_owner_lookup:
            tools.append(FunctionTool(self.find_owner))
        return tools
