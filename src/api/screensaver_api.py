"""
Screensaver API endpoints for fetching team news content.
"""

import logging

from services.screensaver_service import ScreensaverService

from . import config_api

logger = logging.getLogger(__name__)


def get_favorite_teams_from_config():
    """Parse the JavaScript config file to extract favorite teams"""
    try:
        with open(config_api.JS_CONFIG_PATH) as source:
            return config_api.parse_favorites(source.read())
    except Exception as e:
        logger.error(f"Error parsing favorite teams from config: {e}")
        return {}


def get_screensaver_data(league, feed_type="news"):
    """Fetch screensaver article for favorite team in specified league."""
    try:
        # Get favorite teams from the JavaScript config file
        favorite_teams_config = get_favorite_teams_from_config()
        favorite_teams = favorite_teams_config.get(league.lower(), [])

        if not favorite_teams:
            return {}

        # Fetch article for the favorite team
        article_data = ScreensaverService().fetch_article_for_favorites(
            favorite_teams, league.lower(), feed_type
        )

        return article_data

    except Exception as e:
        logger.error(f"Error fetching screensaver data for {league}: {e}")
        return {"error": str(e)}


def get_screensaver_data_with_fallback(league, feed_type="news"):
    """Fetch screensaver data with fallback between feed sources.

    - "both": try photos first (more visual), fall back to news
    - "news" or "photos": try preferred, fall back to the other
    - If both fail, return the error response
    """
    if feed_type == "both":
        order = ["photos", "news"]
    elif feed_type == "photos":
        order = ["photos", "news"]
    else:
        order = ["news", "photos"]

    for source in order:
        result = get_screensaver_data(league, source)
        # Success if we got actual article data (title + image)
        if result and result.get("title") and result.get("image_url"):
            return result

    # Both failed — return whatever the last attempt returned
    return result
