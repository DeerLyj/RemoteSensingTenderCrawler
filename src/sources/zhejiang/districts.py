"""District name/code mapping for Zhejiang source."""

from __future__ import annotations

from typing import Any

from .client import ZhejiangProcurementClient


def resolve_district_codes(
    client: ZhejiangProcurementClient,
    names: list[str],
) -> list[str]:
    """Resolve city/county names or codes; unmatched names are not invented."""

    wanted = {name.strip() for name in names if name.strip()}
    if not wanted:
        return []
    if all(name.isdigit() for name in wanted):
        return list(wanted)

    found: list[str] = []
    pending: list[dict[str, Any]] = client.list_districts()
    while pending:
        item = pending.pop(0)
        candidates = {
            str(item.get(key) or "").strip()
            for key in ("name", "fullName", "nameBone", "code")
        }
        if wanted & candidates and item.get("code"):
            found.append(str(item["code"]))
            wanted -= candidates
            continue
        if item.get("id") and item.get("code"):
            pending.extend(client.list_districts(item["id"]))
    return found
