from __future__ import annotations

import sys
from pathlib import Path


PROJECT_ROOT = Path(
    __file__
).resolve().parents[1]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(
        0,
        str(PROJECT_ROOT),
    )


from backend.brain.channels import website_location


def require(label, condition):
    if not condition:
        raise AssertionError(label)


def main():
    result = {
        "property": {
            "id":
                "11111111-1111-1111-1111-111111111111",

            "reference_number":
                "APEX-BRAIN-0001",

            "title":
                "Modern apartment",

            "latitude":
                25.0801234,

            "longitude":
                55.1405678,

            **website_location._osm_urls(
                25.0801234,
                55.1405678,
            ),
        }
    }

    payload = website_location.build_ui_payload(
        result
    )

    require(
        "property_location payload",
        payload["kind"]
        == "property_location",
    )

    card = payload["cards"][0]

    require(
        "Google map preview",
        "google.com/maps"
        in card["embed_url"],
    )

    require(
        "Google exact-location link",
        "api=1"
        in card["open_url"]
        and "25.0801234"
        in card["open_url"]
        and "55.1405678"
        in card["open_url"],
    )

    js_path = (
        PROJECT_ROOT
        / "backend"
        / "static"
        / "js"
        / "tenant_brain.js"
    )

    js = js_path.read_text(
        encoding="utf-8"
    )

    require(
        "live ui payload must not be media-only",
        (
            "d.ui_payload.kind === 'property_media'"
            not in js
        ),
    )

    require(
        "history ui payload must not be media-only",
        (
            "message.metadata?.ui_payload?.kind ==="
            not in js
        ),
    )

    require(
        "location renderer exists",
        "brain-location-map-link"
        in js,
    )

    print("")
    print("PASS")
    print(
        "A11 Google map render regression passed."
    )


if __name__ == "__main__":
    main()
