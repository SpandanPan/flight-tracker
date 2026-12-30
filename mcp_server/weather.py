"""weather_at_airport: the INTERNET tool. Calls Open-Meteo (free, no API key) for the airport's coordinates."""
import httpx

from airports import AIRPORTS, check_airport
from problems import ToolProblem

URL = "https://api.open-meteo.com/v1/forecast"
DAILY = "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"
OUTLOOK_DAYS = 3

# WMO weather codes (the numbers Open-Meteo returns) -> words
CODES = {
    0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "rime fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "heavy freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "heavy freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains", 80: "light rain showers", 81: "rain showers",
    82: "violent rain showers", 85: "light snow showers", 86: "heavy snow showers", 95: "thunderstorm",
    96: "thunderstorm with hail", 97: "heavy thunderstorm", 99: "thunderstorm with heavy hail",
}


def fetch_json(url: str, params: dict) -> dict:
    """The only function that touches the network (tests replace it with a fake)."""
    try:
        response = httpx.get(url, params=params, timeout=10.0)
    except httpx.TimeoutException:
        raise ToolProblem("The weather service timed out. Try once more; if it fails again, tell the user and continue without weather.")
    except httpx.HTTPError as e:
        raise ToolProblem(f"The weather service could not be reached ({type(e).__name__}). Try once more; if it fails again, tell the user and continue without weather.")
    if response.status_code != 200:
        raise ToolProblem(f"The weather service answered HTTP {response.status_code}. Try once more; if it fails again, tell the user and continue without weather.")
    return response.json()


def weather_at_airport(airport: str, trip_date: str = "") -> dict:
    code = check_airport(airport)
    city, lat, lon = AIRPORTS[code]
    data = fetch_json(URL, {"latitude": lat, "longitude": lon, "daily": DAILY, "timezone": "auto", "forecast_days": 16})
    daily = data.get("daily") or {}
    dates = daily.get("time") or []
    if not dates:
        raise ToolProblem("The weather service returned no forecast for this airport. Try once more; if it fails again, tell the user.")

    def day(i: int) -> dict:
        low, high = daily["temperature_2m_min"][i], daily["temperature_2m_max"][i]
        rain = daily["precipitation_probability_max"][i]
        words = CODES.get(daily["weather_code"][i], "unknown conditions")
        text = f"{dates[i]}: {words}, {round(low)}-{round(high)} °C, rain chance {rain}%"
        return {"date": dates[i], "conditions": words, "temp_min_c": low, "temp_max_c": high, "rain_chance_pct": rain, "summary": text}

    if trip_date:
        wanted = trip_date.strip()
        if wanted not in dates:
            raise ToolProblem(
                f"No forecast for {wanted}. The weather service only covers {dates[0]} to {dates[-1]}. "
                "Pass a date in that range, or leave the date out to get the next 3 days. If the trip is further away, tell the user the forecast is not available yet."
            )
        days = [day(dates.index(wanted))]
    else:
        days = [day(i) for i in range(min(OUTLOOK_DAYS, len(dates)))]
    return {"airport": code, "city": city, "days": days, "source": "open-meteo.com"}
