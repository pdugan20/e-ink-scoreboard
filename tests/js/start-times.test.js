import { beforeEach, afterEach, expect, it, vi } from 'vitest';
import { renderGames } from '@/renderer/game-renderer.js';

const zone = vi.hoisted(() => ({ name: 'America/Phoenix' }));
vi.mock('@/config.js', async (original) => ({
  ...(await original()),
  get displayTimezone() {
    return zone.name;
  },
}));

const game = {
  status: '7:05 PM ET',
  home_team: 'Seattle Mariners',
  away_team: 'Boston Red Sox',
  venue: 'T-Mobile Park',
};
const header = () => document.querySelector('#current-time').textContent;
const cards = () => document.querySelector('#games').textContent;

beforeEach(() => {
  document.body.innerHTML =
    '<main id="display"><header id="header"><span id="current-time"></span></header><div id="games"></div></main>';
  window.testDate = new Date('2026-08-08T17:00:00Z');
  zone.name = 'America/Phoenix';
});
afterEach(() => {
  delete window.testDate;
});

it.each([
  ['America/Phoenix', '4:05 PM'],
  ['America/Anchorage', '3:05 PM'],
  ['Pacific/Honolulu', '1:05 PM'],
  ['Europe/London', '12:05 AM'],
  ['America/Los_Angeles', '4:05 PM'],
])(
  'converts legacy ET fixtures in %s on both the card and header',
  async (name, expected) => {
    zone.name = name;
    await renderGames([game]);
    expect(header()).toBe('Games start at ' + expected);
    expect(cards()).toContain(expected);
  }
);

it('uses winter offsets on the game date even if the client clock is in summer', async () => {
  await renderGames([{ ...game, start_time: '2026-02-26T00:05:00Z' }]);
  expect(header()).toBe('Games start at 5:05 PM');
  expect(cards()).toContain('5:05 PM');
});

it('orders the schedule by instant across midnight', async () => {
  zone.name = 'America/Los_Angeles';
  await renderGames([
    { ...game, status: '12:10 AM ET', start_time: '2026-08-09T04:10:00Z' },
    { ...game, status: '11:45 PM ET', start_time: '2026-08-09T03:45:00Z' },
  ]);
  expect(header()).toBe('Games start at 8:45 PM');
  expect(cards()).toContain('9:10 PM');
});

it('keeps a working clock when upgrading from an invalid saved zone', async () => {
  zone.name = 'America/Seattle';
  await renderGames([
    { ...game, status: 'Final', home_score: 1, away_score: 2 },
  ]);
  expect(header()).toBe('Last update at 1:00 PM');
});

it('accepts padded legacy ET labels', async () => {
  await renderGames([{ ...game, status: ' 7:05 PM ET ' }]);
  expect(header()).toBe('Games start at 4:05 PM');
  expect(cards()).toContain('4:05 PM');
});
