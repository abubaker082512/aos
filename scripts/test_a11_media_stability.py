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


from backend.brain import agent_runtime
from backend.brain.channels import website_media


def require(
    label,
    condition,
):
    if not condition:
        raise AssertionError(
            label
        )


def main():
    result = {
        "properties": [
            {
                "id":
                    "11111111-1111-1111-1111-111111111111",

                "reference_number":
                    "APEX-BRAIN-0001",

                "title":
                    "Modern 2 Bedroom Apartment for Rent in Dubai Marina",

                "media": [
                    {
                        "media_type":
                            "IMAGE",

                        "url":
                            "/media/example/image.jpg",
                    },
                    {
                        "media_type":
                            "VIDEO",

                        "url":
                            "/media/example/video.mp4",
                    },
                ],

                "media_count":
                    2,
            }
        ],

        "media_count":
            2,

        "returned_count":
            1,

        "requested_media_type":
            None,
    }

    fallback = agent_runtime._grounded_action_reply(
        action_name=
            agent_runtime.ACTION_MEDIA,
        tool_result=
            result,
    )

    require(
        "media fallback must be non-empty",
        bool(
            fallback
        ),
    )

    require(
        "media fallback must not claim no media",
        "no media"
        not in fallback.lower(),
    )

    payload = website_media.build_ui_payload(
        result,
        kind="property_media",
    )

    require(
        "one media card",
        payload["count"]
        == 1,
    )

    require(
        "all media preserved",
        len(
            payload["cards"][0]["media"]
        )
        == 2,
    )

    require(
        "generic media response",
        "available media"
        in website_media.media_reply(
            result
        ).lower(),
    )

    state = {
        "_system": {
            "last_shown_property_ids": [
                "11111111-1111-1111-1111-111111111111"
            ],
            "focused_property_id":
                "11111111-1111-1111-1111-111111111111",
        }
    }

    require(
        "remembered media property id",
        website_media.last_property_ids(
            state
        )
        == [
            "11111111-1111-1111-1111-111111111111"
        ],
    )

    print("")
    print("PASS")
    print(
        "A11 media stability regression passed."
    )


if __name__ == "__main__":
    main()
