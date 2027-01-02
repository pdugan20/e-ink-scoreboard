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

export function setupWifi(token, notify) {
  const button = node('connect-btn');
  let selection;
  let connecting = false;
  let statusRequest = 0;

  async function loadStatus() {
    const request = ++statusRequest;
    const status = node('status');
    try {
      const response = await fetch('/api/wifi/status');
      const data = await response.json();
      if (request !== statusRequest) return;
      if (!response.ok || data.error) {
        status.textContent = data.error || 'Could not load WiFi status';
        node('scan-btn').hidden = data.error === 'nmcli not available';
        return;
      }
      node('scan-btn').hidden = false;
      if (!data.connected) {
        status.innerHTML =
          '<p class="setting-description"><span class="status-dot"></span> Not connected to WiFi</p>';
        return;
      }
      status.innerHTML = `<div class="status-grid">
        <div class="status-item"><span class="status-label">Network</span>
          <span class="status-value"><span class="status-dot active"></span></span></div>
        <div class="status-item"><span class="status-label">IP Address</span>
          <span class="status-value"></span></div></div>`;
      const [name, address] = status.querySelectorAll('.status-value');
      name.append(data.network);
      address.textContent = data.ip_address || 'Unknown';
    } catch {
      if (request === statusRequest)
        status.textContent = 'Could not load WiFi status';
    }
  }

  function open(ssid) {
    selection = { ssid };
    node('connect-ssid').textContent = ssid;
    node('connect-password').value = '';
    node('connect-dialog').style.display = 'block';
    node('connect-password').focus();
    button.disabled = connecting;
    button.textContent = connecting ? 'Connecting...' : 'Connect';
  }

  function close() {
    selection = null;
    node('connect-dialog').style.display = 'none';
    node('connect-password').value = '';
  }

  async function connect() {
    const selected = selection;
    if (!selected || connecting) return;
    connecting = true;
    button.disabled = true;
    button.textContent = 'Connecting...';
    try {
      const response = await fetch('/api/wifi/connect', {
        method: 'POST',
        signal: AbortSignal.timeout(40000),
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': token },
        body: JSON.stringify({
          ssid: selected.ssid,
          password: node('connect-password').value,
        }),
      });
      const data = await response.json();
      const connected =
        response.ok && data.status === 'ok' && data.ssid === selected.ssid;
      if (connected) loadStatus();
      if (selection !== selected) return;
      if (connected) {
        notify('Connected to ' + selected.ssid, 'success');
        close();
      } else {
        notify(data.error || 'Connection failed', 'error');
      }
    } catch {
      if (selection === selected) notify('Network error', 'error');
    } finally {
      connecting = false;
      button.disabled = false;
      button.textContent = 'Connect';
    }
  }

  const scan = setupWifiScan(open);
  node('cancel-btn').addEventListener('click', close);
  button.addEventListener('click', connect);
  loadStatus();
  return { open, close, connect, scan };
}
