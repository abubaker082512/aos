from __future__ import annotations

from typing import Any

import httpx


TOOL_NAME = "utility.weather"
TOOL_VERSION = "open-meteo-v1"

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
WEATHER_URL = "https://api.open-meteo.com/v1/forecast"


class WeatherToolError(RuntimeError):
    pass


WEATHER_CODES = {
    0: "clear sky",
    1: "mainly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "fog",
    48: "rime fog",
    51: "light drizzle",
    53: "drizzle",
    55: "dense drizzle",
    61: "light rain",
    63: "rain",
    65: "heavy rain",
    71: "light snow",
    73: "snow",
    75: "heavy snow",
    80: "rain showers",
    81: "rain showers",
    82: "heavy rain showers",
    95: "thunderstorm",
    96: "thunderstorm with hail",
    99: "thunderstorm with hail",
}


def current_weather(
    location: str,
) -> dict[str, Any]:
    clean_location = str(
        location or ""
    ).strip()

    if not clean_location:
        raise WeatherToolError(
            "location_required"
        )

    try:
        with httpx.Client(
            timeout=12.0,
            headers={
                "User-Agent":
                    "AgentOS/2H-A11"
            },
        ) as client:
            geo_response = client.get(
                GEOCODE_URL,
                params={
                    "name":
                        clean_location,
                    "count":
                        1,
                    "language":
                        "en",
                    "format":
                        "json",
                },
            )
            geo_response.raise_for_status()

            geo = geo_response.json()
            results = (
                geo.get(
                    "results"
                )
                or []
            )

            if not results:
                raise WeatherToolError(
                    "location_not_found"
                )

            place = results[0]

            weather_response = client.get(
                WEATHER_URL,
                params={
                    "latitude":
                        place["latitude"],
                    "longitude":
                        place["longitude"],
                    "current":
                        (
                            "temperature_2m,"
                            "apparent_temperature,"
                            "relative_humidity_2m,"
                            "weather_code,"
                            "wind_speed_10m"
                        ),
                    "timezone":
                        "auto",
                },
            )
            weather_response.raise_for_status()

            payload = weather_response.json()
            current = (
                payload.get(
                    "current"
                )
                or {}
            )

    except WeatherToolError:
        raise

    except Exception as exc:
        raise WeatherToolError(
            "weather_provider_unreachable"
        ) from exc

    code = int(
        current.get(
            "weather_code"
        )
        or 0
    )

    return {
        "tool":
            TOOL_NAME,

        "version":
            TOOL_VERSION,

        "location": {
            "name":
                place.get(
                    "name"
                ),

            "admin1":
                place.get(
                    "admin1"
                ),

            "country":
                place.get(
                    "country"
                ),

            "timezone":
                payload.get(
                    "timezone"
                ),
        },

        "current": {
            "temperature_c":
                current.get(
                    "temperature_2m"
                ),

            "feels_like_c":
                current.get(
                    "apparent_temperature"
                ),

            "humidity_percent":
                current.get(
                    "relative_humidity_2m"
                ),

            "wind_speed_kmh":
                current.get(
                    "wind_speed_10m"
                ),

            "weather_code":
                code,

            "condition":
                WEATHER_CODES.get(
                    code,
                    "current conditions",
                ),

            "observed_at":
                current.get(
                    "time"
                ),
        },
    }
