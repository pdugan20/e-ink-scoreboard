// Each open form has its own sequence. A final keepalive request can arrive
// before the save that was already in flight when the page closed.
export function setupAutosave(form, token, notify) {
  const page = Array.from(
    window.crypto.getRandomValues(new Uint8Array(16)),
    (byte) => byte.toString(16).padStart(2, '0')
  ).join('');
  let revision = 0;
  let pending = {};
  let active = null;
  let timer;

  function changed({ target }) {
    const key = target.name;
    if (key === 'favorite_teams') {
      pending[key] = new window.FormData(form).getAll(key);
    } else if (target.type === 'checkbox') {
      pending[key] = target.checked;
    } else {
      pending[key] =
        key === 'refresh_interval' ? Number(target.value) : target.value;
    }
    window.clearTimeout(timer);
    timer = window.setTimeout(() => flush(), 300);
  }

  async function flush(leaving = false) {
    window.clearTimeout(timer);
    timer = null;
    if ((!leaving && active) || !Object.keys(pending).length) return;
    const edits = { ...active, ...pending };
    active = edits;
    pending = {};
    const number = ++revision;
    try {
      const response = await fetch('/api/config', {
        method: 'POST',
        keepalive: true,
        headers: {
          'Content-Type': 'application/json',
          'X-CSRF-Token': token,
          'X-Settings-Edit': `${page}/${number}`,
        },
        body: JSON.stringify(edits),
      });
      const result = await response.json();
      if (!response.ok || result.status !== 'ok')
        throw new Error(result.error || 'Settings could not be saved');
      if (active === edits && !Object.keys(pending).length)
        notify('Settings saved', 'success');
    } catch {
      if (active === edits) {
        const newer = Object.keys(pending).length;
        pending = { ...edits, ...pending };
        if (!newer) {
          active = null;
          notify('Settings could not be saved', 'error');
          return;
        }
      }
    } finally {
      if (active === edits) {
        active = null;
        if (timer === null && Object.keys(pending).length) flush();
      }
    }
  }

  const leaving = () => flush(true);
  form.addEventListener('change', changed);
  window.addEventListener('pagehide', leaving);
  return () => {
    window.clearTimeout(timer);
    form.removeEventListener('change', changed);
    window.removeEventListener('pagehide', leaving);
  };
}
