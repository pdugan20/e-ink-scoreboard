// Game rendering and display logic
import {
  favoriteTeams,
  currentTheme,
  LEAGUES,
  FEATURE_FLAGS,
  screensaverMode,
  SCREENSAVER_MODES,
} from '../config.js';
import { formatClock, gameStart } from '../utils/game-time.js';
import { gamePhase } from '../constants/mlb-constants.js';
import {
  mapApiTeamName,
  getTeamLogo,
  generateGradientBackground,
  formatGameStatus,
} from '../utils/teams.js';
import { generateBaseballDiamondComponent } from '../diamond.js';
import { themeManager } from '../theme-manager.js';
import { updateCurrentTime, updateTimeForGameStart } from './time-renderer.js';
import {
  tryShowScreensaver,
  showNoGamesMessage,
} from './screensaver-renderer.js';

// Helper function to check if a team is in the favorite teams list
function isFavoriteTeam(teamName, league) {
  const favoriteTeamList = favoriteTeams[league];

  if (!favoriteTeamList) {
    return false;
  }

  // Handle both string and array formats
  if (Array.isArray(favoriteTeamList)) {
    return favoriteTeamList.includes(teamName);
  } else {
    return favoriteTeamList === teamName;
  }
}

let latestRender = 0;

export async function renderGames(
  games,
  league = LEAGUES.MLB,
  allGamesFinal = false
) {
  const render = ++latestRender;
  const container = document.getElementById('games');
  const display = document.getElementById('display');
  const header = document.getElementById('header');

  container.innerHTML = '';

  // Restore header if it was hidden (from screensaver mode)
  if (header) {
    header.style.display = '';
  }

  // Remove screensaver mode class
  display.classList.remove('screensaver-mode');

  // Apply e-ink optimized contrast only for default theme
  if (FEATURE_FLAGS.EINK_OPTIMIZED_CONTRAST && currentTheme === 'default') {
    document.body.classList.add('eink-optimized');
  } else {
    document.body.classList.remove('eink-optimized');
  }

  // Initialize theme manager
  themeManager.setTheme(currentTheme);

  const canShowStory =
    FEATURE_FLAGS.SHOW_SCREENSAVER !== false &&
    screensaverMode !== SCREENSAVER_MODES.OFF &&
    (!games?.length ||
      (allGamesFinal && screensaverMode === SCREENSAVER_MODES.AFTER_LAST_GAME));
  if (canShowStory) {
    const shown = await tryShowScreensaver(
      league,
      () => render === latestRender
    );
    if (shown || render !== latestRender) return;
  }
  if (!games?.length) {
    showNoGamesMessage();
    return;
  }

  const limit = display.classList.contains('expanded') ? 30 : 15;
  const sorted = sortGamesByFavorite(games, league);
  const displayGames = sorted.slice(0, limit);
  const isLive = (game) => gamePhase(game) === 'active';
  // Preserve favorite order unless it hides all the live games.
  if (sorted.length > limit && !displayGames.some(isLive)) {
    const live = sorted.find(isLive);
    if (live) displayGames[limit - 1] = live;
  }

  if (games.every((game) => gamePhase(game) === 'scheduled')) {
    updateTimeForGameStart(games);
  } else {
    updateCurrentTime();
  }

  displayGames.forEach((game) => {
    const gameEl = document.createElement('div');
    gameEl.className = 'game-pill';

    // Map API team names to short names for logos/colors
    const awayTeamMapped = mapApiTeamName(game.away_team, league);
    const homeTeamMapped = mapApiTeamName(game.home_team, league);

    // Check if this game has any favorite team
    const hasFavoriteTeam =
      isFavoriteTeam(game.away_team, league) ||
      isFavoriteTeam(game.home_team, league);

    // Apply dynamic colors based on theme
    const shouldApplyDynamicColors =
      themeManager.shouldUseDynamicColors(hasFavoriteTeam);

    if (shouldApplyDynamicColors) {
      const gradientBg = generateGradientBackground(
        awayTeamMapped,
        homeTeamMapped,
        league
      );
      gameEl.style.background = gradientBg;
      gameEl.classList.add('dynamic-colors');

      // Update CSS variables for diamond colors when dynamic colors are applied
      gameEl.style.setProperty(
        '--diamond-base-filled-dynamic',
        'var(--color-white-90)'
      );
      gameEl.style.setProperty(
        '--diamond-base-empty-dynamic',
        'var(--color-white-30)'
      );
    }

    // Add theme class
    const themeClass = themeManager.getThemeClass();
    if (themeClass) {
      gameEl.classList.add(themeClass);
    }

    // Use secondary logos when dynamic colors are applied to this game (use mapped names)
    const showLogos = themeManager.shouldShowLogos();
    const awayLogo = showLogos
      ? getTeamLogo(awayTeamMapped, league, shouldApplyDynamicColors)
      : null;
    const homeLogo = showLogos
      ? getTeamLogo(homeTeamMapped, league, shouldApplyDynamicColors)
      : null;

    // Check game status and scores
    const phase = gamePhase(game);
    const isFinal =
      phase === 'final' && !/postponed|cancelled/i.test(game.status);
    const isScheduled = phase === 'scheduled';
    const start = isScheduled ? gameStart(game) : null;
    const awayScore = parseInt(game.away_score);
    const homeScore = parseInt(game.home_score);
    const awayLosing = isFinal && awayScore < homeScore;
    const homeLosing = isFinal && homeScore < awayScore;

    gameEl.innerHTML = `
            <div class="matchup">
                <div class="teams-and-scores">
                    <div class="team-row">
                        <div class="team-info">
                            ${
                              awayLogo
                                ? `<img src="${awayLogo}" alt="${awayTeamMapped}" class="team-logo">`
                                : ''
                            }
                            <div class="team-details">
                                <div class="team-name">${awayTeamMapped} ${
                                  FEATURE_FLAGS.SHOW_STANDINGS &&
                                  game.away_record
                                    ? `<span class="team-record">${game.away_record}</span>`
                                    : ''
                                }</div>
                            </div>
                        </div>
                        ${
                          isScheduled
                            ? '<div class="score-placeholder"></div>'
                            : `<div class="score${
                                awayLosing ? ' losing-score' : ''
                              }">${game.away_score}</div>`
                        }
                    </div>
                    <div class="team-row">
                        <div class="team-info">
                            ${
                              homeLogo
                                ? `<img src="${homeLogo}" alt="${homeTeamMapped}" class="team-logo">`
                                : ''
                            }
                            <div class="team-details">
                                <div class="team-name">${homeTeamMapped} ${
                                  FEATURE_FLAGS.SHOW_STANDINGS &&
                                  game.home_record
                                    ? `<span class="team-record">${game.home_record}</span>`
                                    : ''
                                }</div>
                            </div>
                        </div>
                        ${
                          isScheduled
                            ? '<div class="score-placeholder"></div>'
                            : `<div class="score${
                                homeLosing ? ' losing-score' : ''
                              }">${game.home_score}</div>`
                        }
                    </div>
                </div>
                ${generateBaseballDiamondComponent(
                  game,
                  themeManager.shouldUseDynamicDiamond(
                    shouldApplyDynamicColors
                  ),
                  isFinal
                    ? 'Final'
                    : start !== null
                      ? formatClock(start)
                      : formatGameStatus(game.status)
                )}
            </div>
        `;

    container.appendChild(gameEl);
  });
}

export function sortGamesByFavorite(games, league) {
  // Sort games to prioritize favorite teams
  return [...games].sort((a, b) => {
    const aHasFavorite =
      isFavoriteTeam(a.away_team, league) ||
      isFavoriteTeam(a.home_team, league);
    const bHasFavorite =
      isFavoriteTeam(b.away_team, league) ||
      isFavoriteTeam(b.home_team, league);

    if (aHasFavorite && !bHasFavorite) return -1;
    if (!aHasFavorite && bHasFavorite) return 1;
    return 0;
  });
}
