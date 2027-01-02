import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { fetchLiveData, loadScreensaverData } from '@/data.js';

beforeEach(() => {
  document.body.innerHTML =
    '<main id="display"><header id="header"><h1 id="header-title"></h1><span id="current-time"></span></header><div id="games"></div></main>';
  vi.stubGlobal('fetch', vi.fn());
});

afterEach(() => vi.unstubAllGlobals());

it.each(['http', 'connection', 'malformed', 'incomplete'])(
  'marks %s failures so capture leaves the panel alone',
  async (reason) => {
    if (reason === 'connection') fetch.mockRejectedValue(new Error('offline'));
    else
      fetch.mockResolvedValue({
        ok: reason !== 'http',
        status: 503,
        json: async () =>
          reason === 'incomplete' ? { games: [{ status: 'Final' }] } : {},
      });
    await fetchLiveData();
    expect(document.querySelector('#games .score-error')).toBeTruthy();
    expect(document.querySelector('.no-games-message, .game-pill')).toBeNull();
  }
);

it('does not present a missing preview article as a story', async () => {
  fetch.mockResolvedValue({ ok: true, json: async () => ({}) });
  await loadScreensaverData();
  expect(document.querySelector('.screensaver-container')).toBeNull();
  expect(document.querySelector('.score-error')).toBeTruthy();
});

it('rejects missing live scores but accepts a real zero', async () => {
  const game = {
    home_team: 'Seattle Mariners',
    away_team: 'Boston Red Sox',
    status: 'Top 2nd',
    away_score: 0,
  };
  fetch.mockResolvedValue({ ok: true, json: async () => ({ games: [game] }) });
  await fetchLiveData();
  expect(document.querySelector('.score-error')).toBeTruthy();
  game.home_score = 0;
  await fetchLiveData();
  expect(document.querySelector('.game-pill .score').textContent).toBe('0');
});
