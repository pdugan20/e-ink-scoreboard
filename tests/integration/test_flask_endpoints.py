"""
Integration tests for Flask API endpoints.

Tests the full request/response cycle through the Flask app.
"""

import os
import sys
from datetime import datetime

import pytest
from freezegun import freeze_time

# Add src to path for imports
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../src"))

from dev_server import app  # noqa: E402


@pytest.fixture
def client():
    """Create a Flask test client"""
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


@pytest.mark.integration
class TestMLBScoresEndpoint:
    """Integration tests for /api/scores/MLB endpoint"""

    def test_mlb_scores_success(self, client, requests_mock):
        """Test successful MLB scores fetch"""
        # Arrange
        current_year = datetime.now().year
        requests_mock.get(
            f"https://statsapi.mlb.com/api/v1/standings?leagueId=103,104&season={current_year}",
            json={"records": []},
        )

        today = datetime.now().strftime("%Y-%m-%d")
        requests_mock.get(
            f"https://statsapi.mlb.com/api/v1/schedule/games/?sportId=1&date={today}&hydrate=linescore",
            json={
                "dates": [
                    {
                        "games": [
                            {
                                "teams": {
                                    "away": {
                                        "team": {"name": "New York Yankees"},
                                        "score": 5,
                                    },
                                    "home": {
                                        "team": {"name": "Boston Red Sox"},
                                        "score": 3,
                                    },
                                },
                                "status": {"detailedState": "Final"},
                                "linescore": {},
                                "venue": {"name": "Fenway Park"},
                            }
                        ]
                    }
                ]
            },
        )

        # Act
        response = client.get("/api/scores/MLB")

        # Assert
        assert response.status_code == 200
        data = response.get_json()
        assert isinstance(data, dict)
        assert "games" in data
        assert "all_games_final" in data
        assert len(data["games"]) == 1
        assert data["games"][0]["away_team"] == "New York Yankees"
        assert data["games"][0]["home_team"] == "Boston Red Sox"

    def test_mlb_scores_api_error(self, client, requests_mock):
        """Test MLB scores when API fails"""
        # Arrange
        current_year = datetime.now().year
        requests_mock.get(
            f"https://statsapi.mlb.com/api/v1/standings?leagueId=103,104&season={current_year}",
            json={"records": []},
        )
        today = datetime.now().strftime("%Y-%m-%d")
        schedule = requests_mock.get(
            f"https://statsapi.mlb.com/api/v1/schedule/games/?sportId=1&date={today}&hydrate=linescore",
            status_code=503,
        )

        response = client.get("/api/scores/MLB")
        assert schedule.called

        # Assert
        assert response.status_code == 503
        data = response.get_json()
        assert data["error"]
        assert data["games"] == []
        assert data["all_games_final"] is False


@pytest.mark.integration
class TestNFLScoresEndpoint:
    """Integration tests for /api/scores/NFL endpoint"""

    def test_nfl_scores_success(self, client, requests_mock):
        """Test successful NFL scores fetch"""
        # Arrange
        requests_mock.get(
            "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard",
            json={
                "events": [
                    {
                        "date": "2024-09-15T13:00:00Z",
                        "status": {"type": {"description": "Final"}},
                        "competitions": [
                            {
                                "competitors": [
                                    {
                                        "homeAway": "home",
                                        "team": {"displayName": "Buffalo Bills"},
                                        "score": "21",
                                    },
                                    {
                                        "homeAway": "away",
                                        "team": {"displayName": "Kansas City Chiefs"},
                                        "score": "17",
                                    },
                                ],
                                "status": {},
                            }
                        ],
                    }
                ]
            },
        )

        # Act
        response = client.get("/api/scores/NFL")

        # Assert
        assert response.status_code == 200
        data = response.get_json()
        assert isinstance(data, dict)
        assert "games" in data
        assert len(data["games"]) == 1
        assert data["games"][0]["home_team"] == "Buffalo Bills"
        assert data["games"][0]["away_team"] == "Kansas City Chiefs"

    def test_nfl_scores_api_error(self, client, requests_mock):
        """Test NFL scores when API fails"""
        # Arrange
        requests_mock.get(
            "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard",
            status_code=503,
        )

        # Act
        response = client.get("/api/scores/NFL")

        # Assert
        assert response.status_code == 503
        data = response.get_json()
        assert data["error"]
        assert data["games"] == []
        assert data["all_games_final"] is False


@pytest.mark.integration
class TestInvalidLeagueEndpoint:
    """Integration tests for invalid league"""

    def test_invalid_league(self, client):
        """Test request for invalid league"""
        # Act
        response = client.get("/api/scores/NBA")

        # Assert
        assert response.status_code == 400
        data = response.get_json()
        assert "error" in data
        assert data["error"] == "Invalid league"


@pytest.mark.integration
class TestScreensaverEndpoint:
    """Integration tests for /api/screensaver/<league> endpoint"""

    def test_screensaver_no_favorite_teams(self, client, monkeypatch):
        """Test screensaver when no favorite teams configured"""
        monkeypatch.setattr(
            "api.screensaver_api.get_favorite_teams_from_config", lambda: {}
        )
        before = list(sys.path)
        response = client.get("/api/screensaver/mlb")

        # Assert
        assert response.status_code == 200
        assert response.get_json() == {}
        assert sys.path == before

    def test_screensaver_invalid_league(self, client):
        """Test screensaver with league not in config"""
        # Act
        response = client.get("/api/screensaver/nba")

        # Assert
        assert response.status_code == 200
        assert response.get_json() == {}


@pytest.mark.integration
class TestRootEndpoint:
    """Integration tests for / endpoint"""

    def test_root_endpoint_returns_html(self, client):
        """Test that root endpoint returns HTML"""
        # Act
        response = client.get("/")

        # Assert
        assert response.status_code == 200
        assert response.content_type.startswith("text/html")


@pytest.mark.integration
class TestDisplayEndpoint:
    """Integration tests for /display endpoint"""

    @pytest.mark.parametrize(
        ("path", "mime"),
        [
            ("/assets/logos/leagues/mlb.png", "image/png"),
            ("/config/game-status-config.json", "application/json"),
            ("/static/test-data/mlb-all-final.json", "application/json"),
        ],
    )
    def test_imported_app_serves_display_assets(self, client, path, mime):
        with client.get(path) as response:
            assert response.status_code == 200
            assert response.mimetype == mime
            assert response.data

    def test_display_endpoint_returns_html(self, client):
        """Test that display endpoint returns HTML"""
        # Act
        response = client.get("/display")

        # Assert
        assert response.status_code == 200
        assert response.content_type.startswith("text/html")


@pytest.mark.integration
@pytest.mark.parametrize("mode", ["both", "photos"])
@freeze_time("2027-01-02 12:00:00")
def test_offseason_photos_fall_back_to_fresh_news(client, monkeypatch, mode):
    import feedparser

    def feed(_service, url, timeout):
        photo = "newsroom.ap.org" in url
        date = (
            "Sun, 27 Sep 2026 22:26:33 GMT"
            if photo
            else "Fri, 01 Jan 2027 06:00:00 GMT"
        )
        return feedparser.parse(f"""<rss version="2.0"><channel><item>
            <title>Mariners</title><pubDate>{date}</pubDate>
            <enclosure type="image/jpeg" url="https://example.com/item.jpg"/>
        </item></channel></rss>""")

    monkeypatch.setattr(
        "api.screensaver_api.get_favorite_teams_from_config",
        lambda: {"mlb": ["Seattle Mariners"]},
    )
    monkeypatch.setattr(
        "services.screensaver_service.ScreensaverService._parse_feed_with_timeout", feed
    )
    data = client.get(f"/api/screensaver/mlb?feed_type={mode}").get_json()
    assert data["feed_source"] == "news"
    assert data["published"] == "January 01, 2027"


@pytest.mark.integration
@pytest.mark.parametrize("body", [{}, {"dates": None}, {"dates": [{"games": [{}]}]}])
def test_invalid_slate_is_not_a_no_game_day(client, requests_mock, body):
    requests_mock.get("https://statsapi.mlb.com/api/v1/standings", json={"records": []})
    requests_mock.get("https://statsapi.mlb.com/api/v1/schedule/games/", json=body)
    assert client.get("/api/scores/MLB").status_code == 503


@pytest.mark.integration
@pytest.mark.parametrize("missing", ["team", "score"])
def test_incomplete_slate_never_declares_final(
    client, requests_mock, mock_mlb_api_response, missing
):
    import copy

    from display.game_checker import GameChecker

    games = mock_mlb_api_response["dates"][0]["games"]
    live = copy.deepcopy(games[0])
    live["status"]["detailedState"] = "In Progress"
    del live["teams"]["home"][missing]
    games.append(live)
    requests_mock.get("https://statsapi.mlb.com/api/v1/standings", json={"records": []})
    requests_mock.get(
        "https://statsapi.mlb.com/api/v1/schedule/games/", json=mock_mlb_api_response
    )
    result = client.get("/api/scores/MLB").get_json()
    assert [game["status"] for game in result["games"]] == ["Final"]
    assert result["all_games_final"] is False
    requests_mock.get("http://localhost/api/scores/MLB", json=result)
    assert (
        GameChecker("http://localhost/display").get_game_state()["all_games_final"]
        is False
    )
