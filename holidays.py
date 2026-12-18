import json
from datetime import date

import requests

cache_file = "holidays_cache.json"
url = "https://date.nager.at/api/v3/PublicHolidays/{year}/RU"
timeout = 5


def _read_cache():
    try:
        with open(cache_file, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _write_cache(cache):
    try:
        with open(cache_file, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


def get_holidays(year, refresh=False):
    cache = _read_cache()
    key = str(year)

    if key not in cache or refresh:
        try:
            response = requests.get(url.format(year=year), timeout=timeout)
            response.raise_for_status()
            cache[key] = [{"date": i["date"], "localName": i["localName"]}
                          for i in response.json()]
            _write_cache(cache)
        except (requests.RequestException, ValueError, KeyError):
            pass  # сети нет — работаем из того, что есть в кэше

    result = []
    for item in cache.get(key, []):
        try:
            result.append({"date": date.fromisoformat(item["date"]),
                           "localName": item["localName"]})
        except (ValueError, KeyError):
            continue
    result.sort(key=lambda h: h["date"])
    return result