// Screensaver rendering logic
import { updateHeaderTitle, updateCurrentTime } from './time-renderer.js';

export function renderScreensaver(articleData) {
  const container = document.getElementById('games');
  const display = document.getElementById('display');
  const header = document.getElementById('header');

  // Clear existing content
  container.innerHTML = '';

  // Hide the header completely for edge-to-edge display
  if (header) {
    header.style.display = 'none';
  }

  // Remove any existing screensaver styles
  display.classList.remove('screensaver-mode');

  // Create screensaver container that fills the entire display
  const screensaverEl = document.createElement('div');
  screensaverEl.className = 'screensaver-container';

  // Set background image if available
  if (articleData.image_url) {
    // Preload the image first to ensure it's loaded before setting as background
    /* global Image */
    const img = new Image();
    img.onload = function () {
      screensaverEl.style.backgroundImage = `url(${articleData.image_url})`;
      screensaverEl.style.backgroundSize = 'cover';
      screensaverEl.style.backgroundPosition = 'center';
      screensaverEl.style.backgroundRepeat = 'no-repeat';
      // Mark as loaded for screenshot worker
      screensaverEl.setAttribute('data-image-loaded', 'true');
      console.log('Screensaver background image loaded');
    };
    img.onerror = function () {
      console.error('Failed to load screensaver image:', articleData.image_url);
      // Fallback to gradient on error
      screensaverEl.style.background =
        'linear-gradient(135deg, #005C5C 0%, #007777 100%)';
      screensaverEl.setAttribute('data-image-loaded', 'true');
    };
    // Start loading the image
    img.src = articleData.image_url;
  } else {
    // Fallback gradient background
    screensaverEl.style.background =
      'linear-gradient(135deg, #005C5C 0%, #007777 100%)';
    screensaverEl.setAttribute('data-image-loaded', 'true');
  }

  // Add gradient overlay
  const gradientOverlay = document.createElement('div');
  gradientOverlay.className = 'gradient-overlay';

  // Create content container
  const contentEl = document.createElement('div');
  contentEl.className = 'screensaver-content';

  // Article title
  const titleEl = document.createElement('h2');
  titleEl.className = 'article-title';
  titleEl.textContent = articleData.title || 'Team News';

  // Published date
  const dateEl = document.createElement('div');
  dateEl.className = 'article-date';
  dateEl.textContent = articleData.published || '';

  // Article description
  const descriptionEl = document.createElement('p');
  descriptionEl.className = 'article-description';
  descriptionEl.textContent = articleData.description || '';

  // Assemble the content
  contentEl.appendChild(titleEl);
  if (dateEl.textContent) {
    contentEl.appendChild(dateEl);
  }
  if (descriptionEl.textContent) {
    contentEl.appendChild(descriptionEl);
  }

  // Add everything to the screensaver container
  screensaverEl.appendChild(gradientOverlay);
  screensaverEl.appendChild(contentEl);

  // Add to the main container
  container.appendChild(screensaverEl);

  // Add screensaver mode class to display
  display.classList.add('screensaver-mode');

  console.log('Rendered screensaver with article:', articleData.title);
}

export async function tryShowScreensaver(
  league = 'mlb',
  isCurrent = () => true
) {
  // Leave time for the capture worker to see the fallback screen.
  const controller = new window.AbortController();
  const timeout = window.setTimeout(() => controller.abort(), 12000);
  try {
    const response = await fetch(`/api/screensaver/${league}`, {
      signal: controller.signal,
    });
    if (response.ok) {
      const data = await response.json();

      // Only show screensaver if we actually got article data (not empty response)
      if (isCurrent() && data && data.title && data.image_url) {
        // Update header title based on the team
        const headerTitle = data.team ? `${data.team} News` : 'Team News';
        updateHeaderTitle(headerTitle);
        renderScreensaver(data);
        return true;
      }
    }
  } catch (error) {
    console.log('Screensaver not available:', error);
  } finally {
    window.clearTimeout(timeout);
  }
  return false;
}

export function showNoGamesMessage() {
  const container = document.getElementById('games');
  const noGamesEl = document.createElement('div');
  noGamesEl.className = 'no-games-message';
  noGamesEl.textContent = 'There are no games scheduled for today';
  container.appendChild(noGamesEl);
  updateCurrentTime(''); // Empty string to hide the time text entirely
}
