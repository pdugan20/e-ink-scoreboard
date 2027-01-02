import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { setupAutosave } from '@/settings-save.js';

const ok = { ok: true, json: async () => ({ status: 'ok' }) };
let toast, stop;
function select(value) {
  const control = document.querySelector('select');
  control.value = value;
  control.dispatchEvent(new Event('change', { bubbles: true }));
}
const request = (n) => fetch.mock.calls[n][1];

beforeEach(() => {
  window.sessionStorage.clear();
  document.body.innerHTML = `<form id="settings-form">
    <select name="timezone"><option>America/Denver</option><option>America/Chicago</option></select>
    <input type="checkbox" name="favorite_teams" value="San Diego Padres" checked />
    <input type="checkbox" name="eink_optimized_contrast" />
  </form>`;
  vi.useFakeTimers();
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(ok));
  toast = vi.fn();
  stop = setupAutosave(document.querySelector('form'), '', toast);
});

afterEach(() => {
  stop();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it('sends only changed fields and handles an empty team list', async () => {
  document.querySelector('[name=favorite_teams]').click();
  document.querySelector('[name=eink_optimized_contrast]').click();
  await vi.advanceTimersByTimeAsync(301);
  expect(JSON.parse(request(0).body)).toEqual({
    favorite_teams: [],
    eink_optimized_contrast: true,
  });
});

it('orders autosaves and drops stale success messages', async () => {
  let finish;
  fetch.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      })
  );
  select('America/Denver');
  await vi.advanceTimersByTimeAsync(301);
  select('America/Chicago');
  await vi.advanceTimersByTimeAsync(301);
  expect(fetch).toHaveBeenCalledTimes(1);
  finish(ok);
  await vi.advanceTimersByTimeAsync(1);
  expect(JSON.parse(request(1).body)).toEqual({ timezone: 'America/Chicago' });
  expect(toast).toHaveBeenCalledTimes(1);
});

it('flushes pending edits as a keepalive request on pagehide', async () => {
  select('America/Chicago');
  window.dispatchEvent(new Event('pagehide'));
  expect(request(0).keepalive).toBe(true);
  expect(JSON.parse(request(0).body)).toEqual({ timezone: 'America/Chicago' });
  await vi.advanceTimersByTimeAsync(301);
  expect(fetch).toHaveBeenCalledTimes(1);
});

it('preserves an earlier pending field while leaving the page', async () => {
  fetch.mockImplementationOnce(() => new Promise(() => {}));
  document.querySelector('[name=favorite_teams]').click();
  await vi.advanceTimersByTimeAsync(301);
  select('America/Chicago');
  window.dispatchEvent(new Event('pagehide'));
  expect(JSON.parse(request(1).body)).toEqual({
    favorite_teams: [],
    timezone: 'America/Chicago',
  });
  const edit = (n) => request(n).headers['X-Settings-Edit'];
  expect(edit(1)).toEqual(edit(0).replace('/1', '/2'));
});

it('starts a keepalive save before a tab can disappear', async () => {
  select('America/Chicago');
  await vi.advanceTimersByTimeAsync(0);
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(request(0).keepalive).toBe(true);
});

it('reissues an unacknowledged save with the same id on page exit', async () => {
  fetch.mockImplementationOnce(() => new Promise(() => {}));
  select('America/Chicago');
  await vi.advanceTimersByTimeAsync(301);
  window.dispatchEvent(new Event('pagehide'));
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(request(1)).toEqual(request(0));
});

it('keeps ordering across settings reloads', async () => {
  select('America/Denver');
  await vi.advanceTimersByTimeAsync(301);
  stop();
  stop = setupAutosave(document.querySelector('form'), '', toast);
  select('America/Chicago');
  await vi.advanceTimersByTimeAsync(301);
  const edit = (n) => request(n).headers['X-Settings-Edit'].split('/');
  expect(edit(1)[0]).toBe(edit(0)[0]);
  expect(Number(edit(1)[1])).toBeGreaterThan(Number(edit(0)[1]));
});

it('advances the shared revision after back navigation restores an older document', async () => {
  select('America/Denver');
  await vi.advanceTimersByTimeAsync(1);
  const page = request(0).headers['X-Settings-Edit'].split('/')[0];
  window.sessionStorage.setItem('scoreboard-edit', page + '/2');
  window.dispatchEvent(new Event('pageshow'));
  select('America/Chicago');
  await vi.advanceTimersByTimeAsync(1);
  expect(request(1).headers['X-Settings-Edit']).toBe(page + '/3');
});

it('does not rewind the stored counter when retrying an older save', async () => {
  fetch.mockImplementationOnce(() => new Promise(() => {}));
  select('America/Denver');
  await vi.advanceTimersByTimeAsync(1);
  const first = request(0).headers['X-Settings-Edit'];
  const next = first.replace('/1', '/2');
  window.sessionStorage.setItem('scoreboard-edit', next);
  window.dispatchEvent(new Event('pagehide'));
  expect(request(1).headers['X-Settings-Edit']).toBe(first);
  expect(window.sessionStorage.getItem('scoreboard-edit')).toBe(next);
});

it('starts an independent sequence when a tab copies an active settings page', async () => {
  select('America/Denver');
  await vi.advanceTimersByTimeAsync(1);
  const storage = { ...window.sessionStorage };
  const other = document.querySelector('form').cloneNode(true);
  const closeOther = setupAutosave(other, '', vi.fn());
  try {
    const zone = other.querySelector('select');
    zone.value = 'America/Chicago';
    zone.dispatchEvent(new Event('change', { bubbles: true }));
    await vi.advanceTimersByTimeAsync(1);
    window.sessionStorage.clear();
    Object.entries(storage).forEach(([key, value]) =>
      window.sessionStorage.setItem(key, value)
    );
    select('America/Chicago');
    await vi.advanceTimersByTimeAsync(1);
    const id = (index) =>
      request(index).headers['X-Settings-Edit'].split('/')[0];
    expect(id(2)).toBe(id(0));
    expect(id(1)).not.toBe(id(0));
  } finally {
    closeOther();
  }
});

it('reads a navigation handoff delivered after the pageshow event', async () => {
  select('America/Denver');
  await vi.advanceTimersByTimeAsync(1);
  const page = request(0).headers['X-Settings-Edit'].split('/')[0];
  window.dispatchEvent(new Event('pageshow'));
  window.sessionStorage.setItem('scoreboard-edit', page + '/2');
  select('America/Chicago');
  await vi.advanceTimersByTimeAsync(1);
  expect(request(1).headers['X-Settings-Edit']).toBe(page + '/3');
});
