import statusConfig from '../../../config/game-status-config.json' with { type: 'json' };

// MLB-specific constants

// MLB team name mapping (API names to display names)
export const MLB_TEAM_NAME_MAP = {
  'Arizona Diamondbacks': 'D-backs',
  'Atlanta Braves': 'Braves',
  'Baltimore Orioles': 'Orioles',
  'Boston Red Sox': 'Red Sox',
  'Chicago Cubs': 'Cubs',
  'Chicago White Sox': 'White Sox',
  'Cincinnati Reds': 'Reds',
  'Cleveland Guardians': 'Guardians',
  'Colorado Rockies': 'Rockies',
  'Detroit Tigers': 'Tigers',
  'Houston Astros': 'Astros',
  'Kansas City Royals': 'Royals',
  'Los Angeles Angels': 'Angels',
  'Los Angeles Dodgers': 'Dodgers',
  'Miami Marlins': 'Marlins',
  'Milwaukee Brewers': 'Brewers',
  'Minnesota Twins': 'Twins',
  'New York Mets': 'Mets',
  'New York Yankees': 'Yankees',
  Athletics: 'Athletics',
  'Philadelphia Phillies': 'Phillies',
  'Pittsburgh Pirates': 'Pirates',
  'San Diego Padres': 'Padres',
  'San Francisco Giants': 'Giants',
  'Seattle Mariners': 'Mariners',
  'St. Louis Cardinals': 'Cardinals',
  'Tampa Bay Rays': 'Rays',
  'Texas Rangers': 'Rangers',
  'Toronto Blue Jays': 'Blue Jays',
  'Washington Nationals': 'Nationals',
};

// Match the display scheduler's precedence and active fallback for new statuses.
export function gamePhase(game) {
  const status = (game.status || '').toLowerCase();
  const matches = (patterns) => patterns.some((word) => status.includes(word));
  if (matches(statusConfig.activeGameStatuses)) return 'active';
  if (matches(statusConfig.scheduledGameStatuses)) return 'scheduled';
  if (matches(statusConfig.finalGameStatuses)) return 'final';
  return 'active';
}
