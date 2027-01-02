import { readFileSync } from 'node:fs';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { setupWifi } from '@/settings-wifi.js';

const template = readFileSync('src/templates/settings.html', 'utf8');
const node = (id) => document.getElementById('wifi-' + id);
let finish, notify, controls;
const response = (data) => ({ ok: true, json: async () => data });
beforeEach(() => {
  document.body.innerHTML =
    '<div id="toast"></div>' +
    template.slice(
      template.indexOf('<!-- WiFi Management -->'),
      template.indexOf(
        '</section>',
        template.indexOf('<!-- WiFi Management -->')
      )
    ) +
    '</section>';
  vi.stubGlobal(
    'fetch',
    vi.fn(async (path) => {
      if (path.endsWith('connect'))
        return new Promise((resolve) => {
          finish = resolve;
        });
      if (path.endsWith('networks'))
        return response({
          networks: [
            { ssid: ' Café:Field\\Box ', signal: 83, security: 'Open' },
          ],
        });
      return response({ connected: false });
    })
  );
  notify = vi.fn();
  controls = setupWifi('', notify);
});
afterEach(() => vi.unstubAllGlobals());

it.each(['Field B', 'Field A'])(
  'ignores an earlier result after cancelling and opening %s',
  async (name) => {
    controls.open('Field A');
    const pending = controls.connect();
    controls.close();
    controls.open(name);
    expect(node('connect-btn').disabled).toBe(false);
    finish(response({ ssid: 'Field A', status: 'ok' }));
    await pending;
    expect(node('connect-dialog').style.display).toBe('block');
    expect(node('connect-ssid').textContent).toBe(name);
    expect(notify).not.toHaveBeenCalled();
  }
);

it('only closes the current selection on a confirmed connection', async () => {
  controls.open('Field A');
  const pending = controls.connect();
  finish(response({ ssid: 'Field A', status: 'ok' }));
  await pending;
  expect(node('connect-dialog').style.display).toBe('none');
  expect(notify).toHaveBeenCalledWith('Connected to Field A', 'success');
});

it('passes the exact label from a scan to the dialog and request', async () => {
  await controls.scan();
  document.querySelector('.wifi-item').click();
  expect(node('connect-ssid').textContent).toBe(' Café:Field\\Box ');
  const pending = controls.connect();
  expect(JSON.parse(fetch.mock.lastCall[1].body).ssid).toBe(
    ' Café:Field\\Box '
  );
  finish(response({ ssid: ' Café:Field\\Box ', status: 'ok' }));
  await pending;
});
