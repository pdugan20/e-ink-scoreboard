// Time and header rendering logic
import { DAYS, MONTHS } from '../config.js';
import { formatClock, gameStart } from '../utils/game-time.js';

export function updateHeaderTitle(league) {
  const headerTitle = document.getElementById('header-title');
  const today = window.testDate || new Date();
  const dayName = DAYS[today.getDay()];
  const monthName = MONTHS[today.getMonth()];
  const dayOfMonth = today.getDate();

  if (headerTitle) {
    if (
      league === 'Mariners News' ||
      league === 'Team News' ||
      league.includes('News')
    ) {
      headerTitle.textContent = league;
    } else {
      headerTitle.textContent = `${league.toUpperCase()} Scores for ${dayName}, ${monthName} ${dayOfMonth}`;
    }
  }
}

export function updateCurrentTime(customText = null) {
  const currentTimeEl = document.getElementById('current-time');
  if (!currentTimeEl) return;

  const now = window.testDate || new Date();

  currentTimeEl.textContent =
    customText ?? `Last update at ${formatClock(now)}`;
}

export function updateTimeForGameStart(games) {
  const starts = games.map(gameStart).filter((start) => start !== null);
  updateCurrentTime(
    starts.length ? `Games start at ${formatClock(Math.min(...starts))}` : null
  );
}

export function updateSizeIndicator() {
  // Import targetWidth and targetHeight from controls.js when needed
  const targetWidth = window.targetWidth || 800;
  const targetHeight = window.targetHeight || 480;
  document.getElementById('size-indicator').textContent =
    `${targetWidth} x ${targetHeight}`;
}
