"""
Sports scores API endpoints for fetching live game data.
"""

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

logger = logging.getLogger(__name__)

MLB_API_BASE = "https://statsapi.mlb.com/api/v1"
NFL_API_BASE = "https://site.api.espn.com/apis/site/v2/sports/football/nfl"


def fetch_mlb_standings():
    """Fetch current MLB standings"""
    try:
        # Use current year for standings
        current_year = datetime.now().year
        url = f"{MLB_API_BASE}/standings?leagueId=103,104&season={current_year}"
        response = requests.get(url, timeout=10)
        response.raise_for_status()
        data = response.json()

        standings = {}
        for record in data.get("records", []):
            for team in record.get("teamRecords", []):
                team_name = team.get("team", {}).get("name", "")
                wins = team.get("wins", 0)
                losses = team.get("losses", 0)
                standings[team_name] = f"{wins}-{losses}"

        return standings
    except Exception as e:
        logger.error(f"Error fetching MLB standings: {e}")
        return {}


def _schedule(url, key):
    response = requests.get(url, timeout=10)
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict) or not isinstance(data.get(key), list):
        raise requests.RequestException(f"Missing schedule field: {key}")
    return data[key]


def _set_start_time(card, timestamp):
    # Keep the existing ET label for older clients. New displays can use the
    # underlying instant, even when the venue and display observe different DST.
    try:
        start = datetime.fromisoformat(timestamp)
        if start.tzinfo is None:
            return
    except (ValueError, TypeError):
        return
    card["start_time"] = timestamp
    card["status"] = start.astimezone(ZoneInfo("America/New_York")).strftime(
        "%-I:%M %p ET"
    )


def _parse_games(events, parse, limit=None):
    games = []
    for event in events:
        try:
            card = parse(event)
            if not all(
                isinstance(card[key], str) and card[key].strip()
                for key in ("home_team", "away_team", "status")
            ):
                raise ValueError("Missing team or status")
            if not all(
                str(card[key]).isascii() and str(card[key]).isdigit()
                for key in ("home_score", "away_score")
            ):
                raise ValueError("Invalid score")
            games.append(card)
            if limit and len(games) == limit:
                break
        except (KeyError, IndexError, AttributeError, TypeError, ValueError) as error:
            logger.warning("Skipping incomplete event: %s", error)
    if events and not games:
        raise requests.RequestException("Schedule contained no usable games")
    return games


def fetch_mlb_games():
    games, _ = fetch_mlb_schedule()
    return games


def fetch_mlb_schedule():
    """Fetch today's schedule. A real empty day is distinct from an outage."""
    today = datetime.now().strftime("%Y-%m-%d")
    url = f"{MLB_API_BASE}/schedule/games/?sportId=1&date={today}&hydrate=linescore"
    dates = _schedule(url, "dates")
    events = []
    invalid_day = False
    for day in dates:
        if not isinstance(day, dict) or not isinstance(day.get("games"), list):
            invalid_day = True
            continue
        events.extend(day["games"])
    if invalid_day and not events:
        raise requests.RequestException("Invalid MLB schedule")
    standings = fetch_mlb_standings() if events else {}
    games = _parse_games(events, lambda event: _mlb_card(event, standings))
    return games, not invalid_day and len(games) == len(events)


def _mlb_card(game, standings):
    away, home = game["teams"]["away"], game["teams"]["home"]
    away_team, home_team = away["team"]["name"], home["team"]["name"]
    status = game["status"]["detailedState"]
    venue = (game.get("venue") or {}).get("name")
    if venue and venue == venue.upper():
        venue = venue.title()
        for word in ("At", "Of", "The"):
            venue = venue.replace(f" {word} ", f" {word.lower()} ")

    # A scheduled game can omit the score. Never invent a live or final zero.
    default = (
        None
        if status.startswith(("In Progress", "Final", "Game Over", "Completed"))
        else 0
    )
    card = {
        "away_team": away_team,
        "home_team": home_team,
        "away_score": away.get("score", default),
        "home_score": home.get("score", default),
        "away_record": standings.get(away_team, ""),
        "home_record": standings.get(home_team, ""),
        "status": status,
        "venue": venue or None,
    }
    if "In Progress" in status:
        linescore = game.get("linescore") or {}
        inning = linescore.get("currentInningOrdinal")
        state = linescore.get("inningState")
        card["status"] = f"{state} {inning}" if inning and state else "In Progress"
        offense = linescore.get("offense") or {}
        card["bases"] = {
            base: offense.get(base) is not None for base in ("first", "second", "third")
        }
        card["outs"] = linescore.get("outs", 0)
    elif status in ("Scheduled", "Pre-Game"):
        card["status"] = "Scheduled"
        _set_start_time(card, game.get("gameDate"))
    return card


def fetch_nfl_games():
    """Fetch the first six usable games for the current week."""
    events = _schedule(f"{NFL_API_BASE}/scoreboard", "events")
    return _parse_games(events, _nfl_card, limit=6)


def _nfl_card(event):
    competition = event["competitions"][0]
    teams = {team["homeAway"]: team for team in competition["competitors"]}
    away, home = teams["away"], teams["home"]
    status = event.get("status") or competition["status"]
    detail = status["type"]["description"]
    default = 0 if detail == "Scheduled" else None
    card = {
        "away_team": away["team"]["displayName"],
        "home_team": home["team"]["displayName"],
        "away_score": int(away.get("score", default)),
        "home_score": int(home.get("score", default)),
        "status": detail,
    }
    if detail == "In Progress":
        clock = competition.get("status") or status
        card["status"] = f"Q{clock.get('period', 0)} {clock.get('displayClock', '')}"
    elif detail == "Scheduled":
        _set_start_time(card, event.get("date"))
    return card
