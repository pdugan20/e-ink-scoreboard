export function setupUpdates(
  token,
  notify,
  reload = () => window.location.reload()
) {
  const node = (id) => document.getElementById('update-' + id);
  const check = node('check-btn');
  const apply = node('apply-btn');
  const status = node('status');
  const progress = node('progress');
  let target;

  async function readStatus(cached = false) {
    const response = await fetch(
      '/api/update/status' + (cached ? '?cached=true' : ''),
      {
        cache: 'no-store',
        signal: AbortSignal.timeout(cached ? 5000 : 45000),
      }
    );
    const data = await response.json();
    if (
      !response.ok ||
      !data.running_revision ||
      !data.current_revision ||
      !data.latest_revision ||
      typeof data.update_available !== 'boolean'
    ) {
      throw new Error(data.error || 'Could not verify the installed version.');
    }
    return data;
  }

  function failed(message) {
    target = null;
    status.textContent = message;
    progress.style.display = 'none';
    apply.style.display = 'none';
    apply.disabled = false;
    apply.textContent = 'Update Now';
    check.disabled = false;
    notify(message, 'error');
  }

  async function refresh() {
    check.disabled = true;
    apply.style.display = 'none';
    status.textContent = 'Checking for updates...';
    try {
      const data = await readStatus();
      target = data.update_available ? data.latest_revision : null;
      if (data.restart_pending) {
        status.textContent =
          'The server is still running an earlier version. Run the update again to finish.';
      } else {
        const date = data.current_date ? ' (' + data.current_date + ')' : '';
        const count = data.commits_behind;
        const summary = target
          ? `${count} update${count === 1 ? '' : 's'} available`
          : 'Up to date';
        status.textContent = `Version ${data.current_commit}${date} · ${summary}`;
      }
      if (target) apply.style.display = 'inline-block';
      check.disabled = false;
    } catch (error) {
      failed(error.message || 'Could not check for updates.');
    }
  }

  async function update() {
    if (
      !target ||
      check.disabled ||
      !confirm(
        'Apply software update? Services will restart and the page will reload.'
      )
    )
      return;
    const requested = target;
    apply.disabled = check.disabled = true;
    apply.textContent = 'Updating...';
    progress.style.display = 'block';

    let response;
    try {
      response = await fetch('/api/update/apply', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': token },
        body: JSON.stringify({ target_revision: requested }),
        signal: AbortSignal.timeout(360000),
      });
    } catch {
      // A successful restart can close the HTTP connection before it replies.
    }
    if (response && !response.ok) {
      const data = await response.json().catch(() => ({}));
      return failed(data.error || 'Could not apply the update.');
    }

    // A live web server can still be running the previous code. Poll in
    // sequence so two slow replies cannot report different outcomes.
    for (let attempt = 0; attempt < 30; attempt++) {
      await new Promise((resolve) => setTimeout(resolve, 3000));
      let data;
      try {
        data = await readStatus(true);
      } catch {
        continue;
      }
      if (
        data.running_revision === requested &&
        data.current_revision === requested
      ) {
        notify('Update complete. Reloading...', 'success');
        setTimeout(reload, 1000);
        return;
      }
    }
    failed('Could not confirm the update. Check the version again.');
  }

  check.addEventListener('click', refresh);
  apply.addEventListener('click', update);
  refresh();
}
