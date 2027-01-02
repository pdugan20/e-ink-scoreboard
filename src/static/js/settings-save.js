// Each tab keeps its sequence across reloads. A final keepalive request can arrive
// before the save that was already in flight when the page closed.
export function setupAutosave(form, token, notify) {
  let page = Array.from(
    window.crypto.getRandomValues(new Uint8Array(16)),
    (byte) => byte.toString(16).padStart(2, '0')
  ).join('');
  let revision = 0;
  const storageKey = 'scoreboard-edit';
  function advanceRevision() {
    // Back navigation can restore an older heap after a newer document saved.
    try {
      const saved = window.sessionStorage.getItem(storageKey);
      if (/^[a-f0-9]{32}\/[0-9]{1,10}$/.test(saved)) {
        const [id, counter] = saved.split('/');
        if (!revision) page = id;
        if (id === page) revision = Math.max(revision, Number(counter));
      }
    } catch {
      // Storage may be disabled. Preserve ordering within this page.
    }
    revision++;
    const edit = `${page}/${revision}`;
    try {
      window.sessionStorage.setItem(storageKey, edit);
    } catch {
      // Keep saving even if storage is disabled.
    }
    return edit;
  }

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
    if (active) {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => flush(), 300);
    } else {
      // Start the first save during the change event, even on an immediate close.
      window.queueMicrotask(() => flush());
    }
  }

  async function flush(leaving = false) {
    window.clearTimeout(timer);
    timer = null;
    const retry = leaving && active && !Object.keys(pending).length;
    if ((!leaving && active) || (!retry && !Object.keys(pending).length))
      return;
    const edits = { ...active, ...pending };
    active = edits;
    pending = {};
    const edit = retry ? `${page}/${revision}` : advanceRevision();
    try {
      const response = await fetch('/api/config', {
        method: 'POST',
        keepalive: true,
        headers: {
          'Content-Type': 'application/json',
          'X-CSRF-Token': token,
          'X-Settings-Edit': edit,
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
