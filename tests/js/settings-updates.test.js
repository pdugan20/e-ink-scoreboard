import { readFileSync } from 'node:fs';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { setupUpdates } from '@/settings-updates.js';

const template = readFileSync('src/templates/settings.html', 'utf8');
const node = (id) => document.getElementById('update-' + id);
const before = 'a'.repeat(40);
const target = 'b'.repeat(40);
const response = (data, ok = true) => ({ ok, json: async () => data });
const status = (running, disk = running) =>
  response({
    running_revision: running,
    current_revision: disk,
    latest_revision: target,
    current_commit: disk.slice(0, 7),
    update_available: running !== target,
    restart_pending: running !== disk,
    commits_behind: disk === target ? 0 : 1,
  });
let notify, reload;
beforeEach(async () => {
  document.body.innerHTML = template.slice(
    template.indexOf('<!-- Software Update -->'),
    template.indexOf('<!-- WiFi Management -->')
  );
  vi.useFakeTimers();
  vi.stubGlobal('confirm', () => true);
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(status(before)));
  notify = vi.fn();
  reload = vi.fn();
  setupUpdates('', notify, reload);
  await vi.advanceTimersByTimeAsync(1);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it.each(['disconnect', 'accepted'])(
  'waits for the requested running revision after %s',
  async (mode) => {
    if (mode === 'disconnect') fetch.mockRejectedValueOnce(new TypeError());
    else
      fetch.mockResolvedValueOnce(
        response({ status: 'restarting', target_revision: target })
      );
    fetch
      .mockResolvedValueOnce(status(before, target))
      .mockResolvedValueOnce(status('c'.repeat(40)))
      .mockResolvedValueOnce(status(target));
    node('apply-btn').click();
    await vi.advanceTimersByTimeAsync(6100);
    expect(notify).not.toHaveBeenCalled();
    expect(reload).not.toHaveBeenCalled();
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({
      target_revision: target,
    });
    await vi.advanceTimersByTimeAsync(4100);
    expect(notify).toHaveBeenCalledExactlyOnceWith(
      expect.any(String),
      'success'
    );
    expect(reload).toHaveBeenCalledTimes(1);
  }
);

it('recovers the controls on timeout without reporting success', async () => {
  fetch.mockRejectedValue(new TypeError());
  node('apply-btn').click();
  await vi.runAllTimersAsync();
  expect(notify).toHaveBeenCalledExactlyOnceWith(expect.any(String), 'error');
  expect(node('check-btn').disabled).toBe(false);
  expect(node('progress').style.display).toBe('none');
  expect(reload).not.toHaveBeenCalled();
});

it('does not leave a stale update available after a failed check', async () => {
  fetch.mockResolvedValueOnce(
    response({ error: 'Could not fetch updates' }, false)
  );
  node('check-btn').click();
  await vi.advanceTimersByTimeAsync(1);
  expect(node('status').textContent).toContain('Could not fetch updates');
  expect(node('apply-btn').style.display).toBe('none');
});

it('shows a failed install immediately and does not poll', async () => {
  fetch.mockResolvedValueOnce(
    response({ error: 'Run the local upgrade script' }, false)
  );
  node('apply-btn').click();
  await vi.runAllTimersAsync();
  expect(node('status').textContent).toContain('Run the local upgrade script');
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(reload).not.toHaveBeenCalled();
});
