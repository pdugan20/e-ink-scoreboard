import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { FEATURE_FLAGS } from '@/config.js';
import { renderGames } from '@/renderer/game-renderer.js';

vi.mock('@/config.js', async (importOriginal) => ({
  ...(await importOriginal()),
  screensaverMode: 'after_last_game',
}));

const game = (status, away_team = 'Boston Red Sox') => ({
  status,
  away_team,
  home_team: 'New York Yankees',
  away_score: 2,
  home_score: 1,
});

const cards = () => [...document.querySelectorAll('.game-pill')];
const clock = () => document.querySelector('#current-time').textContent;

beforeEach(() => {
  document.body.innerHTML = `<main id="display">
    <header id="header"><h1 id="header-title"></h1><span id="current-time"></span></header>
    <div id="games"></div></main>`;
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue({ ok: true, json: async () => ({}) })
  );
});

afterEach(() => {
  FEATURE_FLAGS.SHOW_SCREENSAVER = true;
  vi.unstubAllGlobals();
});

describe('postgame and empty schedules', () => {
  it.each(['empty', 'offline', 'unavailable'])(
    'keeps the final score when the feed is %s',
    async (reason) => {
      if (reason === 'offline') fetch.mockRejectedValue(new Error('Offline'));
      if (reason === 'unavailable') fetch.mockResolvedValue({ ok: false });
      await renderGames([game('Final')], 'mlb', true);
      await vi.waitFor(() => expect(cards()).toHaveLength(1), { timeout: 200 });
      expect(cards()[0].textContent).toContain('Final');
      expect(document.querySelector('.no-games-message')).toBeNull();
    }
  );

  it('honors the legacy off flag even in after-last-game mode', async () => {
    FEATURE_FLAGS.SHOW_SCREENSAVER = false;
    await renderGames([], 'mlb');
    expect(fetch).not.toHaveBeenCalled();
    expect(document.querySelector('.no-games-message')).toBeTruthy();
    await renderGames([game('Final')], 'mlb', true);
    expect(fetch).not.toHaveBeenCalled();
    expect(cards()).toHaveLength(1);
  });

  it('still displays an eligible postgame story', async () => {
    fetch.mockResolvedValue({
      ok: true,
      json: async () => ({ title: 'Series recap', image_url: '/photo.jpg' }),
    });
    await renderGames([game('Final')], 'mlb', true);
    await vi.waitFor(() =>
      expect(document.querySelector('.article-title')?.textContent).toBe(
        'Series recap'
      )
    );
    expect(cards()).toHaveLength(0);
  });
});

it('keeps a live game visible when fifteen scheduled favorites fill the grid', () => {
  const slate = [
    game('Top 2nd'),
    ...Array.from({ length: 15 }, () => game('7:05 PM ET', 'Seattle Mariners')),
  ];
  renderGames(slate);
  expect(cards()).toHaveLength(15);
  expect(cards().some((card) => card.textContent.includes('Red Sox'))).toBe(
    true
  );
  expect(clock()).toContain('Last update');
});

it.each([
  'Instant Replay',
  'Pitching Change',
  'Completed',
  'Postponed',
  'Cancelled',
])('does not announce first pitch during or after %s', (status) => {
  renderGames([game(status), game('7:05 PM ET')]);
  expect(clock()).toContain('Last update');
});

it('marks completed games as final', () => {
  renderGames([game('Completed')]);
  expect(document.querySelector('.losing-score')?.textContent).toBe('1');
  expect(document.querySelector('.final-diamond-png')).toBeTruthy();
});

it('keeps a scheduled favorite alongside visible live games', () => {
  const slate = [
    ...Array.from({ length: 15 }, () => game('Top 2nd')),
    game('7:05 PM ET', 'Seattle Mariners'),
  ];
  renderGames(slate);
  expect(cards()[0].textContent).toContain('Mariners');
});

it('falls back to scores before the screenshot timeout when a story stalls', async () => {
  vi.useFakeTimers();
  try {
    fetch.mockImplementation(
      (_url, options) =>
        new Promise((_resolve, reject) => {
          options?.signal?.addEventListener('abort', () =>
            reject(new Error('Timed out'))
          );
        })
    );
    const render = renderGames([game('Final')], 'mlb', true);
    await vi.advanceTimersByTimeAsync(15000);
    expect(cards()).toHaveLength(1);
    await render;
  } finally {
    vi.useRealTimers();
  }
});
