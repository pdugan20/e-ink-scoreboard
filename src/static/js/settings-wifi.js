const node = (id) => document.getElementById('wifi-' + id);

export function setupWifiScan(open) {
  function text(className, value) {
    const span = document.createElement('span');
    span.className = className;
    span.textContent = value;
    return span;
  }

  function networkRow(net) {
    const row = document.createElement('div');
    row.className = net.active ? 'wifi-item wifi-item-active' : 'wifi-item';
    const name = text('wifi-ssid', net.ssid);
    if (net.active) name.prepend(text('status-dot active', ''), ' ');
    const bars = net.signal >= 70 ? '|||' : net.signal >= 40 ? '||' : '|';
    const meta = text('wifi-meta', '');
    meta.append(
      text('wifi-signal', `${bars} ${net.signal}%`),
      text('wifi-security', net.security)
    );
    row.append(name, meta);
    row.addEventListener('click', () => open(net.ssid));
    return row;
  }

  async function scan() {
    const scanButton = node('scan-btn');
    const list = node('network-list');
    scanButton.disabled = true;
    scanButton.textContent = 'Scanning...';
    try {
      const response = await fetch('/api/wifi/networks');
      const data = await response.json();
      if (!response.ok || data.error) {
        list.textContent = data.error || 'Scan failed';
      } else {
        list.replaceChildren(...data.networks.map(networkRow));
        if (data.warning)
          list.prepend(text('setting-description', data.warning));
        if (!data.networks.length) list.textContent = 'No networks found';
      }
    } catch {
      list.textContent = 'Scan failed';
    } finally {
      node('networks').style.display = 'block';
      scanButton.disabled = false;
      scanButton.textContent = 'Scan Networks';
    }
  }

  node('scan-btn').addEventListener('click', scan);
  return scan;
}
