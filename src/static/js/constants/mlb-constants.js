import statusConfig from '../../../config/game-status-config.json' with { type: 'json' };

export { default as MLB_TEAM_NAME_MAP } from './mlb-teams.json' with { type: 'json' };

// Match the display scheduler's precedence and active fallback for new statuses.
export function gamePhase(game) {
  const status = (game.status || '').toLowerCase();
  const matches = (patterns) => patterns.some((word) => status.includes(word));
  if (matches(statusConfig.activeGameStatuses)) return 'active';
  if (matches(statusConfig.scheduledGameStatuses)) return 'scheduled';
  if (matches(statusConfig.finalGameStatuses)) return 'final';
  return 'active';
}
