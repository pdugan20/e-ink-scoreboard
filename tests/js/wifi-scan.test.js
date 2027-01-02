import { afterEach, expect, it, vi } from 'vitest';
import { setupWifiScan } from '@/settings-wifi.js';

afterEach(() => vi.unstubAllGlobals());

it('keeps a cached network name intact from the list to the selection callback', async () => {
  document.body.innerHTML = `
    <button id="wifi-scan-btn"></button>
    <div id="wifi-networks"><div id="wifi-network-list"></div></div>`;
  const ssid = ' Café:Field\\2 ';
  const warning = 'Scan failed. Showing cached networks.';
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => ({
      ok: true,
      json: async () => ({
        networks: [{ ssid, active: true, signal: 75, security: 'Open' }],
        warning,
      }),
    }))
  );
  const open = vi.fn();
  const scan = setupWifiScan(open);
  await scan();
  const list = document.querySelector('#wifi-network-list');
  expect(list.textContent).toContain(warning);
  expect(list.querySelector('.wifi-ssid').textContent).toContain(ssid);
  list.querySelector('.wifi-item-active').click();
  expect(open).toHaveBeenCalledWith(ssid);
});
