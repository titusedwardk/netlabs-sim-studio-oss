"""Static program sent to python3 inside the PyHSS pod, with JSON on stdin.

This module is not imported by the desktop app. Template/API verification is
required on first deployment; API errors are reported without response bodies.
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from typing import Any


def main() -> None:
    """Process one stdin request against the local pod REST endpoint."""
    payload = json.load(sys.stdin)
    origin, records = payload["api_url"], payload["records"]
    imsi = records["auc"]["imsi"]

    def api(method: str, path: str, body: Any = None) -> Any:
        request = urllib.request.Request(origin + path, method=method,
                    data=json.dumps(body).encode() if body is not None else None,
                    headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code == 404 and method == "GET":
                return None
            raise RuntimeError("PyHSS HTTP request failed") from None

    routes = {"auc": "/auc/imsi/", "subscriber": "/subscriber/imsi/",
              "ims_subscriber": "/ims_subscriber/ims_subscriber_imsi/"}
    existing = {kind: api("GET", path + imsi) for kind, path in routes.items()}
    apns = api("GET", "/apn/list")
    if not isinstance(apns, list):
        raise RuntimeError("PyHSS APN list is not a list")
    existing["_apn_ids"] = {item["apn"]: item["apn_id"] for item in apns}
    if not payload["apply"]:
        print("NETLABS_JSON:" + json.dumps({"existing": existing}))
        return

    if "expected" in payload:
        expected = payload["expected"] or {}
        for kind in routes:
            current, before = existing[kind], expected.get(kind)
            if bool(current) != bool(before):
                raise RuntimeError("Subscriber changed since preview")
            keys = [key for key in records[kind] if not (kind == "auc" and key == "sqn")]
            if current and any(current.get(key) != before.get(key) for key in keys):
                raise RuntimeError("Subscriber changed since preview")

    # Read every record before the first write. Do not mistake network/auth
    # errors for absence; partial multi-record writes are never retried here.
    outcomes = {}
    ids = {}
    for name in ("internet", "ims"):
        apn = next((item for item in apns if item.get("apn") == name), None)
        if apn is None:
            apn = api("PUT", "/apn/", {"apn": name, "apn_ambr_dl": 0, "apn_ambr_ul": 0})
        ids[name] = apn["apn_id"]
    for kind in ("auc", "subscriber", "ims_subscriber"):
        desired = records[kind].copy()
        current = existing[kind]
        id_field = kind + "_id"
        if kind == "subscriber":
            desired.update(auc_id=existing["auc"]["auc_id"], default_apn=ids["internet"],
                           apn_list=f'{ids["internet"]},{ids["ims"]}')
        if kind == "auc" and current:
            desired.pop("sqn", None)  # Never reset a live sequence number.
        if current and all(current.get(key) == value for key, value in desired.items()):
            outcomes[kind] = "unchanged"
        elif current:
            api("PATCH", f"/{kind}/{current[id_field]}", desired)
            outcomes[kind] = "updated"
        else:
            created = api("PUT", f"/{kind}/", desired)
            if not isinstance(created, dict) or id_field not in created:
                raise RuntimeError("PyHSS did not return a new record ID")
            existing[kind] = created
            outcomes[kind] = "created"
    outcome = "created" if all(v == "created" for v in outcomes.values()) else (
        "unchanged" if all(v == "unchanged" for v in outcomes.values()) else "updated")
    print("NETLABS_JSON:" + json.dumps({"imsi": imsi, "outcome": outcome, "records": outcomes}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("PyHSS provisioning failed; verify the API template and inspect the target before retrying.", file=sys.stderr)
        sys.exit(1)
