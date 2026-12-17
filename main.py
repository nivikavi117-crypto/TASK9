"""Daily brief: weather + top 2 international and Indian news. Standard library only."""
import json
import os
import getpass
import html
import smtplib
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

CITY = os.getenv("CITY") or "Chennai"
NEWS_COUNT = 2
IST = timezone(timedelta(hours=5, minutes=30))

NEWS_FEEDS = {
    "International News": "https://news.google.com/rss/headlines/section/topic/WORLD?hl=en-IN&gl=IN&ceid=IN:en",
    "Indian News": "https://news.google.com/rss/headlines/section/topic/NATION?hl=en-IN&gl=IN&ceid=IN:en",
}


def fetch(url, retries=3):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 daily-brief"})
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.read()
        except OSError:
            if attempt == retries:
                raise
            time.sleep(attempt * 5)


def get_weather(city):
    query = urllib.parse.urlencode({"name": city, "count": 1})
    places = json.loads(fetch(f"https://geocoding-api.open-meteo.com/v1/search?{query}"))
    if not places.get("results"):
        raise ValueError(f"City not found: {city}")
    place = places["results"][0]
    query = urllib.parse.urlencode({
        "latitude": place["latitude"], "longitude": place["longitude"],
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,wind_gusts_10m,precipitation,weather_code",
        "hourly": "temperature_2m,precipitation_probability,precipitation,weather_code,wind_gusts_10m,uv_index",
        "daily": "precipitation_probability_max,precipitation_sum,uv_index_max,sunrise,sunset",
        "timezone": "auto", "forecast_days": 2,
    })
    data = json.loads(fetch(f"https://api.open-meteo.com/v1/forecast?{query}"))
    now, day, hourly = data["current"], data["daily"], data["hourly"]
    sky = {0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
           45: "Fog", 48: "Fog", 51: "Light drizzle", 53: "Drizzle", 55: "Dense drizzle",
           61: "Light rain", 63: "Rain", 65: "Heavy rain", 71: "Light snow", 73: "Snow",
           75: "Heavy snow", 80: "Rain showers", 81: "Rain showers", 82: "Heavy showers",
           95: "Thunderstorm", 96: "Thunderstorm with hail", 99: "Thunderstorm with hail"}
    start = next((i for i, stamp in enumerate(hourly["time"]) if stamp[:13] == now["time"][:13]), 0)
    hours = list(range(start, min(start + 12, len(hourly["time"]))))
    temps = [hourly["temperature_2m"][i] for i in hours]
    chances = [hourly["precipitation_probability"][i] or 0 for i in hours]
    gusts = [hourly["wind_gusts_10m"][i] for i in hours if hourly["wind_gusts_10m"][i] is not None]
    return [
        "[TABLE] Current Conditions",
        f"Sky: {sky.get(now['weather_code'], 'Cloudy')}",
        f"Temperature: {now['temperature_2m']} Â°C (feels like {now['apparent_temperature']} Â°C)",
        f"Humidity: {now['relative_humidity_2m']} %",
        f"Wind / Gusts: {now['wind_speed_10m']} / {now['wind_gusts_10m']} km/h",
        f"Precipitation: {now['precipitation']} mm",
        "[TABLE] Next 12 Hours",
        f"Temperature Range: {min(temps)} to {max(temps)} Â°C" if temps else "Temperature Range: unavailable",
        f"Rain Chance (Peak): {max(chances)} %" if chances else "Rain Chance (Peak): unavailable",
        f"Rain Total: {sum(hourly['precipitation'][i] or 0 for i in hours):.1f} mm",
        f"Thunderstorm: {'Forecast' if any(hourly['weather_code'][i] >= 95 for i in hours) else 'Not forecast'}",
        f"Peak Gust: {max(gusts):g} km/h" if gusts else "Peak Gust: unavailable",
        f"Peak UV Index: {max((hourly['uv_index'][i] or 0) for i in hours):g}" if hours else "Peak UV Index: unavailable",
        f"Sunrise / Sunset: {day['sunrise'][0][11:16]} / {day['sunset'][0][11:16]}",
    ]


def get_news(url, count=NEWS_COUNT):
    items = ET.fromstring(fetch(url)).findall("./channel/item")[:count]
    if not items:
        raise ValueError("No news items found")
    result = []
    for item in items:
        title = item.findtext("title", "Untitled")
        link = item.findtext("link", "")
        description = html.unescape(item.findtext("description", ""))
        description = __import__("re").sub(r"<[^>]+>", " ", description)
        description = " ".join(description.split())
        if " - " in description:
            description = description.rsplit(" - ", 1)[0]
        result.append(f"[{title}]({link}) â€” {description[:240]}" if description else f"[{title}]({link})")
    return result


def send_email(report):
    """Email the brief using a Gmail app password supplied in the terminal."""
    if not sys.stdin.isatty():
        return

    gmail = input("Gmail address: ").strip()
    recipient = input("Email recipient: ").strip()
    password = getpass.getpass("Gmail App Password: ").strip()
    if not gmail or not recipient or not password:
        print("Email not sent: all three email details are required.")
        return

    message = EmailMessage()
    message["Subject"] = f"Daily Brief - {datetime.now(IST):%d %b %Y}"
    message["From"] = gmail
    message["To"] = recipient
    message.set_content(report)
    message.add_alternative(format_html_email(report), subtype="html")

    with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as server:
        server.starttls()
        server.login(gmail, password)
        server.send_message(message)
    print(f"Daily brief emailed to {recipient}.")


def format_html_email(report):
    """Turn the brief into a clean, phone-friendly HTML email."""
    lines = report.splitlines()
    title = lines[0].removeprefix("# ") if lines else "Daily Brief"
    sections = []
    current_title = None
    current_items = []
    for line in lines[1:]:
        if line.startswith("## "):
            if current_title:
                sections.append((current_title, current_items))
            current_title, current_items = line[3:], []
        elif line.startswith("- ") and current_title:
            current_items.append(line[2:])
    if current_title:
        sections.append((current_title, current_items))

    blocks = []
    for heading, items in sections:
        if heading == "Quick Summary":
            continue
        rows = []
        subsection = None
        for item in items:
            if item.startswith("[TABLE] "):
                subsection = item[8:]
                rows.append(f'<tr><th align="left" style="padding:8px 10px;background:#e9edf2;color:#344054;font-size:12px;font-weight:600">{html.escape(subsection)}</th></tr>')
                continue
            if item.startswith("[") and "](" in item:
                split_at = item.index("](")
                close_at = item.index(")", split_at)
                label = html.escape(item[1:split_at])
                url = html.escape(item[split_at + 2:close_at], quote=True)
                description = html.escape(item[close_at + 1:].lstrip(" â€”"))
                content = (f'<a href="{url}" style="color:#155eef;text-decoration:none;font-weight:600">{label}</a>'
                           + (f'<div style="font-size:11px;line-height:1.45;color:#667085;margin-top:4px">{description}</div>' if description else ""))
            elif ": " in item:
                label, value = item.split(": ", 1)
                content = (f'<table role="presentation" width="100%" cellspacing="0" cellpadding="9" '
                           f'style="border-collapse:collapse;border-bottom:1px solid #e5e7eb"><tr>'
                           f'<td style="width:38%;color:#475467">{html.escape(label)}</td>'
                           f'<td style="color:#101828">{html.escape(value)}</td></tr></table>')
            else:
                content = html.escape(item)
            rows.append(f'<tr><td style="padding:10px 12px;border-bottom:1px solid #e5e7eb;color:#344054">{content}</td></tr>')
        display_heading = heading
        if heading.startswith("Weather:"):
            display_heading = "Weather Forecast"
        elif heading == "International News":
            display_heading = "Top 2 International News"
        elif heading == "Indian News":
            display_heading = "Top 2 Indian News"
        blocks.append(
            f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" '
            f'style="border:1px solid #d0d5dd;border-radius:6px;border-collapse:separate;margin:0 0 16px">'
            f'<tr><th align="left" style="padding:11px 12px;background:#f2f4f7;color:#344054;font-size:14px">'
            f'{html.escape(display_heading)}</th></tr>{"".join(rows)}</table>'
        )
    return (
        '<!doctype html><html><body style="margin:0;background:#ffffff;font-family:Arial,sans-serif;color:#101828">'
        '<div style="max-width:420px;margin:24px auto;padding:0 14px">'
        f'<h2 style="font-size:16px;font-weight:600;margin:0 0 18px;color:#123b68">Daily Weather &amp; News Briefing: {html.escape(CITY)} ({datetime.now(IST):%d %b %Y})</h2>'
        f'{"".join(blocks)}'
        '<p style="font-size:12px;color:#667085;margin-top:20px">Daily Weather &amp; News Brief</p>'
        '</div></body></html>'
    )


def main():
    sections = {f"Weather: {CITY}": lambda: get_weather(CITY)}
    for name, url in NEWS_FEEDS.items():
        sections[name] = lambda url=url: get_news(url)

    title = f"Daily Brief - {datetime.now(IST):%d %b %Y, %I:%M %p} IST"
    results = []
    failed = False

    for heading, getter in sections.items():
        try:
            items = getter()
        except Exception as error:  # one failed source must not stop the others
            failed = True
            items = [f"Unavailable: {error}"]
        results.append((heading, items))

    weather_summary = "Weather details unavailable"
    news_summary = []
    for heading, items in results:
        if heading.startswith("Weather:"):
            sky_line = next((item for item in items if item.startswith("Sky:")), None)
            temp_line = next((item for item in items if item.startswith("Temperature:")), None)
            weather_summary = (f"- Weather: {sky_line or 'Sky unavailable'}; "
                               f"{temp_line or 'temperature unavailable'}")
        elif items:
            news_summary.extend(item.split("](", 1)[0].lstrip("[") for item in items[:NEWS_COUNT])

    report = [f"# {title}", "", "## Quick Summary", weather_summary,
              "- News: " + ("; ".join(news_summary) if news_summary else "No headlines available")]
    for heading, items in results:
        report.extend(["", f"## {heading}"])
        report.extend(f"- {line}" for line in items)

    text = "\n".join(report)
    print(text)

    try:
        send_email(text)
    except Exception as error:
        print(f"Could not send email: {error}", file=sys.stderr)

    summary_file = os.getenv("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as file:
            file.write(text + "\n")

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
