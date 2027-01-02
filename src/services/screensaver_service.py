"""
Screensaver service for fetching and processing team news articles.
Handles RSS feed parsing with pluggable parsers for different sources.
"""

import json
import os
import random
import re
import time
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from io import BytesIO
from urllib.parse import urljoin

import feedparser
import requests

FRESHNESS_WINDOW = timedelta(days=7)


class ScreensaverService:
    """Service for managing team-based screensaver content."""

    def __init__(self, config_path=None):
        """Initialize the screensaver service with RSS feed configuration."""
        if config_path is None:
            # Default to the config file in the same directory structure
            current_dir = os.path.dirname(os.path.abspath(__file__))
            config_path = os.path.join(
                os.path.dirname(current_dir), "config", "team-rss-feeds.json"
            )

        self.config_path = config_path
        self.rss_feeds = self._load_rss_config()
        self.parsers = {}
        self._register_parsers()

    def _load_rss_config(self):
        """Load RSS feed configuration from JSON file."""
        try:
            with open(self.config_path) as f:
                return json.load(f)
        except (FileNotFoundError, json.JSONDecodeError) as e:
            print(f"Warning: Could not load RSS config from {self.config_path}: {e}")
            return {}

    def _register_parsers(self):
        """Register RSS parsers for different feed sources."""
        # For now, we'll use a simple approach since we only have the proxy RSS
        # Future parsers can be added here as we expand to other sources
        pass

    def get_team_rss_url(self, team_name, league="mlb", feed_type="news"):
        """Get RSS URL for a specific team and feed type."""
        league_feeds = self.rss_feeds.get(league, {})
        team_config = league_feeds.get(team_name)
        if team_config is None:
            return None
        # Support nested format: { "news": "url", "photos": "url" }
        if isinstance(team_config, dict):
            return team_config.get(feed_type)
        # Legacy flat format: plain URL string (treat as news)
        if feed_type == "news":
            return team_config
        return None

    def get_favorite_team_rss_url(self, favorite_teams, league="mlb", feed_type="news"):
        """Get RSS URL for the first favorite team that has a configured feed."""
        if not favorite_teams:
            return None, None

        # Handle both string and array formats for favorite teams
        if isinstance(favorite_teams, str):
            favorite_teams = [favorite_teams]
        elif not isinstance(favorite_teams, list):
            return None, None

        # Try to find RSS feed for the first favorite team
        for team in favorite_teams:
            rss_url = self.get_team_rss_url(team, league, feed_type)
            if rss_url:
                return rss_url, team

        return None, None

    def fetch_article(self, team_name, league="mlb", feed_type="news"):
        """Fetch a random article for the specified team."""
        rss_url = self.get_team_rss_url(team_name, league, feed_type)

        if not rss_url:
            return self._create_error_response(
                f"No RSS feed configured for {team_name}"
            )

        return self._fetch_article_from_rss(rss_url, team_name, feed_type)

    def fetch_article_for_favorites(
        self, favorite_teams, league="mlb", feed_type="news"
    ):
        """Fetch article for the first available favorite team."""
        rss_url, team_name = self.get_favorite_team_rss_url(
            favorite_teams, league, feed_type
        )

        if not rss_url:
            return self._create_error_response(
                "No RSS feed configured for favorite teams"
            )

        return self._fetch_article_from_rss(rss_url, team_name, feed_type)

    def _fetch_article_from_rss(self, rss_url, team_name, feed_type="news"):
        """Fetch and parse article from RSS feed with timeout protection."""
        try:
            # Parse the RSS feed with timeout protection
            feed = self._parse_feed_with_timeout(rss_url, timeout=10)

            if not feed or not feed.entries:
                return self._create_error_response(f"No articles found for {team_name}")

            now = datetime.now(UTC)
            candidates = [
                entry
                for entry in feed.entries
                if self._extract_image_url(entry)
                and (feed_type != "photos" or self._is_landscape_image(entry))
            ]
            recent = [entry for entry in candidates if self._is_recent(entry, now)]
            # AP can refresh successfully with the same last game all winter.
            # Decline those photos so the existing news fallback gets a turn.
            if feed_type == "photos" and not recent:
                return self._create_error_response(
                    f"No recent landscape photos for {team_name}"
                )
            if not candidates:
                return self._create_error_response(
                    f"No illustrated articles for {team_name}"
                )

            # Prefer this week's news, keeping slower team feeds usable.
            selected_article = random.choice((recent or candidates)[:10])

            # Process the article data
            return self._process_article(selected_article, team_name, feed_type)

        except Exception as e:
            return self._create_error_response(
                f"Error fetching article for {team_name}: {str(e)}"
            )

    @staticmethod
    def _is_recent(entry, now):
        try:
            published = parsedate_to_datetime(entry.get("published", ""))
            if published.tzinfo is None:
                published = published.replace(tzinfo=UTC)
            return now - FRESHNESS_WINDOW <= published <= now
        except (TypeError, ValueError, OverflowError):
            return False

    def _parse_feed_with_timeout(self, rss_url, timeout=10):
        """Apply the timeout to network I/O, then parse the downloaded XML locally."""
        try:
            deadline = time.monotonic() + timeout
            with requests.get(
                rss_url, stream=True, timeout=min(timeout, 4)
            ) as response:
                response.raise_for_status()
                xml = BytesIO()
                # Check elapsed time between reads, even if data keeps trickling in.
                while chunk := response.raw.read1(65536, decode_content=True):
                    if time.monotonic() >= deadline:
                        return None
                    xml.write(chunk)
                xml.seek(0)
                return feedparser.parse(xml)
        except requests.RequestException:
            return None

    def _is_landscape_image(self, article):
        """Check if article's media_content image is landscape orientation.

        Returns True if width >= height, or if dimensions are not available
        (don't filter what we can't measure).
        """
        if hasattr(article, "media_content"):
            for media in article.media_content:
                width = media.get("width")
                height = media.get("height")
                if width and height:
                    try:
                        return int(width) >= int(height)
                    except (ValueError, TypeError):
                        pass
        # No dimensions available — don't filter
        return True

    def _process_article(self, article, team_name, feed_type="news"):
        """Process and format article data."""
        # Extract article information
        title = article.get("title", f"{team_name} News")
        description = article.get("summary", "")
        published = article.get("published", "")

        # Parse and format the published date
        published_date = self._format_published_date(published)

        # Extract image URL
        image_url = self._extract_image_url(article)

        # Clean up the description and title
        description = self._clean_html_content(description, max_length=200)
        title = self._clean_html_content(title)

        # Format image URL for display
        if image_url:
            image_url = self._format_image_url(image_url)

        return {
            "title": title,
            "description": description,
            "published": published_date,
            "image_url": image_url,
            "link": article.get("link", ""),
            "team": team_name,
            "type": "screensaver",
            "feed_source": feed_type,
        }

    def _format_published_date(self, published):
        """Format the published date for display."""
        if not published:
            return datetime.now().strftime("%B %d, %Y")

        try:
            published_dt = parsedate_to_datetime(published)
            return published_dt.strftime("%B %d, %Y")
        except Exception as e:
            print(f"Could not parse date: {published}, error: {e}")
            return published

    def _extract_image_url(self, article):
        """Extract image URL from article content."""

        image_url = None

        # Look for enclosures first (this RSS format uses enclosure tags)
        if hasattr(article, "enclosures") and article.enclosures:
            for enclosure in article.enclosures:
                if enclosure.get("type", "").startswith("image/"):
                    image_url = enclosure.get("href") or enclosure.get("url")
                    break

        # Look for media content as backup
        if not image_url and hasattr(article, "media_content"):
            for media in article.media_content:
                if (
                    media.get("type", "").startswith("image/")
                    or media.get("medium") == "image"
                ):
                    image_url = media.get("url")
                    break

        # Look for images in the content if no media found
        if not image_url and hasattr(article, "content"):
            content = article.content[0].get("value", "") if article.content else ""
            img_match = re.search(r'<img[^>]+src=["\']([^"\']+)["\'][^>]*>', content)
            if img_match:
                image_url = img_match.group(1)

        # If still no image, look in summary
        if not image_url and hasattr(article, "summary"):
            summary = article.get("summary", "")
            img_match = re.search(r'<img[^>]+src=["\']([^"\']+)["\'][^>]*>', summary)
            if img_match:
                image_url = img_match.group(1)

        return image_url

    def _format_image_url(self, image_url):
        """Format image URL for proper display dimensions."""

        # For relative URLs, only resolve against Seattle Times
        # (other sources provide absolute URLs)
        if image_url and not image_url.startswith("http"):
            image_url = urljoin("https://www.seattletimes.com", image_url)

        # Modify Seattle Times image URLs to request 800x480 size
        if image_url and "seattletimes.com" in image_url:
            target_dimensions = "800x480"  # Full screen dimensions

            if "?d=" in image_url:
                image_url = re.sub(r"\?d=\d+x\d+", f"?d={target_dimensions}", image_url)
            else:
                separator = "&" if "?" in image_url else "?"
                image_url = f"{image_url}{separator}d={target_dimensions}"

        return image_url

    def _clean_html_content(self, content, max_length=None):
        """Clean HTML tags from content and optionally truncate."""

        if not content:
            return ""

        # Remove HTML tags
        content = re.sub(r"<[^>]+>", "", content).strip()

        # Truncate if too long
        if max_length and len(content) > max_length:
            content = content[:max_length] + "..."

        return content

    def _create_error_response(self, error_message):
        """Create a standardized error response."""
        return {
            "error": error_message,
            "title": "Unable to load news",
            "description": "News content is temporarily unavailable.",
            "published": datetime.now().strftime("%B %d, %Y"),
            "image_url": None,
            "type": "screensaver",
        }
