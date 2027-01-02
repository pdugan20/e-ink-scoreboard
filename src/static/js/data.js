/* global AbortController, clearTimeout */

// Data loading and management
import { renderGames, updateHeaderTitle } from './renderer.js';

import { gamePhase } from './constants/mlb-constants.js';

// Test data will be loaded from files
let mlbTestData = [];
let mlbScheduledData = [];
let mlbEmptyData = [];
let mlbAllFinalData = [];
let nflTestData = [];
let cfbTestData = [];

// Load test data from files
export async function loadTestData() {
  try {
    const [
      mlbResponse,
      mlbScheduledResponse,
      mlbEmptyResponse,
      mlbAllFinalResponse,
      nflResponse,
      cfbResponse,
    ] = await Promise.all([
      fetch('/static/test-data/mlb.json'),
      fetch('/static/test-data/mlb-scheduled.json'),
      fetch('/static/test-data/mlb-empty.json'),
      fetch('/static/test-data/mlb-all-final.json'),
      fetch('/static/test-data/nfl.json'),
      fetch('/static/test-data/cfb.json'),
    ]);

    mlbTestData = await mlbResponse.json();
    mlbScheduledData = await mlbScheduledResponse.json();
    mlbEmptyData = await mlbEmptyResponse.json();
    mlbAllFinalData = await mlbAllFinalResponse.json();
    nflTestData = await nflResponse.json();
    cfbTestData = await cfbResponse.json();
  } catch {
    // Skip over error
  }
}

export function loadMLBData() {
  // Set fake date for test mode (Saturday, August 16 at 4:30 PM ET)
  window.testDate = new Date('2025-08-16T16:30:00-04:00');
  updateHeaderTitle('MLB');
  renderGames(mlbTestData);
}

export function loadMLBScheduledData() {
  window.testDate = new Date('2025-08-16T11:00:00-04:00');
  updateHeaderTitle('MLB');
  renderGames(mlbScheduledData);
}

export function loadMLBEmptyData() {
  window.testDate = new Date('2025-02-10T12:00:00-05:00');
  updateHeaderTitle('MLB');
  renderGames(mlbEmptyData);
}

export function loadMLBAllFinalData() {
  window.testDate = new Date('2025-08-16T23:30:00-04:00');
  updateHeaderTitle('MLB');
  renderGames(mlbAllFinalData, 'mlb', true);
}

export function loadNFLData() {
  window.testDate = new Date('2025-10-12T16:00:00-04:00');
  updateHeaderTitle('NFL');
  renderGames(nflTestData, 'nfl');
}

export function loadCFBData() {
  window.testDate = new Date('2025-10-11T15:00:00-04:00');
  updateHeaderTitle('CFB');
  renderGames(cfbTestData, 'cfb');
}

function showLoadError(message) {
  const error = document.createElement('div');
  error.className = 'score-error';
  error.textContent = message;
  document.getElementById('games').replaceChildren(error);
}

function isCompleteGame(game) {
  if (
    !['status', 'home_team', 'away_team'].every(
      (key) => typeof game?.[key] === 'string' && game[key].trim()
    )
  )
    return false;
  return (
    gamePhase(game) === 'scheduled' ||
    [game.away_score, game.home_score].every((score) =>
      /^\d+$/.test(String(score))
    )
  );
}

export async function fetchLiveData() {
  window.testDate = null;
  const league = 'MLB';
  let timeoutId;

  try {
    // Try to fetch from API with longer timeout for slow Pi
    // Use AbortController if available (modern browsers)
    const fetchOptions = {};

    if (typeof AbortController !== 'undefined') {
      const controller = new AbortController();
      timeoutId = setTimeout(() => controller.abort(), 15000); // 15 second timeout
      fetchOptions.signal = controller.signal;
    }

    const response = await fetch(`/api/scores/${league}`, fetchOptions);

    if (response.ok) {
      const responseData = await response.json();

      // Handle both wrapped and raw response formats
      const games = Array.isArray(responseData)
        ? responseData
        : responseData.games;
      if (!Array.isArray(games) || !games.every(isCompleteGame)) {
        throw new Error('Incomplete scoreboard');
      }
      const allGamesFinal = responseData.all_games_final || false;

      updateHeaderTitle(league);
      await renderGames(games, league.toLowerCase(), allGamesFinal);
    } else {
      // Show error message
      console.error('API returned error:', response.status);
      updateHeaderTitle('Error Loading Scores');
      showLoadError(`Failed to load scores (HTTP ${response.status})`);
    }
  } catch (error) {
    console.error('Error fetching scores:', error);
    updateHeaderTitle('Connection Error');
    showLoadError('Unable to connect to API server');
  } finally {
    if (timeoutId) clearTimeout(timeoutId);
  }
}

export async function loadScreensaverData(feedType) {
  try {
    const league = 'mlb';
    const url = feedType
      ? `/api/screensaver/${league}?feed_type=${feedType}`
      : `/api/screensaver/${league}`;
    const response = await fetch(url);
    if (response.ok) {
      const data = await response.json();
      if (!data?.title || !data.image_url) throw new Error('No current story');
      const source = data.feed_source || feedType || 'unknown';
      const headerTitle = data.team
        ? `${data.team} ${source === 'photos' ? 'Photos' : 'News'}`
        : 'Team News';
      updateHeaderTitle(headerTitle);
      const { renderScreensaver } = await import('./renderer.js');
      renderScreensaver(data);
      console.log(`Loaded screensaver (${source}):`, data.title);
      return;
    }
  } catch (error) {
    console.log('Screensaver unavailable:', error);
  }
  updateHeaderTitle('Team News');
  showLoadError('No story available for this preview.');
}
