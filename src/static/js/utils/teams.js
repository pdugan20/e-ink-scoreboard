// Team helper functions
import { LEAGUES, COLOR_TYPES, TIMEZONE_ABBREVIATIONS } from '../config.js';
import { MLB_TEAM_NAME_MAP } from '../constants/mlb-constants.js';
import { mlbTeamLogos } from '../constants/mlb-logos.js';
import {
  mlbUseWhiteLogos,
  mlbWhiteLogoOverrides,
} from '../constants/mlb-secondary-logos.js';
import { mlbTeamColors } from '../constants/mlb-colors.js';
import { getBestGradientColors } from './gradient-color-optimizer.js';

// Map API team names to our internal team names
export function mapApiTeamName(apiTeamName, league = LEAGUES.MLB) {
  if (league === LEAGUES.MLB) {
    return MLB_TEAM_NAME_MAP[apiTeamName] || apiTeamName;
  }
  return apiTeamName;
}

// Helper functions
export function getTeamLogo(
  teamName,
  league = LEAGUES.MLB,
  useDynamicLogo = false
) {
  if (league === LEAGUES.MLB) {
    // Check for white logo when dynamic colors are enabled
    if (
      useDynamicLogo &&
      mlbUseWhiteLogos &&
      mlbUseWhiteLogos.includes(teamName)
    ) {
      // Check for special filename override, otherwise use same filename as regular logo
      const logoFilename =
        mlbWhiteLogoOverrides[teamName] || mlbTeamLogos[teamName];
      if (logoFilename) {
        return `/assets/logos/mlb-white/${logoFilename}.png`;
      }
    }
    // Use default logo
    if (mlbTeamLogos[teamName]) {
      return `/assets/logos/mlb/${mlbTeamLogos[teamName]}.png`;
    }
  }
  return null;
}

export function getTeamColor(
  teamName,
  league = LEAGUES.MLB,
  colorType = COLOR_TYPES.PRIMARY
) {
  if (league === LEAGUES.MLB && mlbTeamColors[teamName]) {
    return (
      mlbTeamColors[teamName][colorType] || mlbTeamColors[teamName].primary
    );
  }
  return 'var(--color-gray-600)'; // Default gray fallback
}

export function generateGradientBackground(
  awayTeam,
  homeTeam,
  league = LEAGUES.MLB
) {
  if (league !== LEAGUES.MLB) {
    // For non-MLB leagues, fall back to primary colors
    const awayColor = getTeamColor(awayTeam, league, COLOR_TYPES.PRIMARY);
    const homeColor = getTeamColor(homeTeam, league, COLOR_TYPES.PRIMARY);
    return `linear-gradient(105deg, ${awayColor}E6 0%, ${awayColor}E6 25%, ${homeColor}E6 75%, ${homeColor}E6 100%)`;
  }

  // Get team color objects
  const awayTeamColors = mlbTeamColors[awayTeam];
  const homeTeamColors = mlbTeamColors[homeTeam];

  if (!awayTeamColors || !homeTeamColors) {
    // Fallback if team colors not found
    const awayColor = getTeamColor(awayTeam, league, COLOR_TYPES.PRIMARY);
    const homeColor = getTeamColor(homeTeam, league, COLOR_TYPES.PRIMARY);
    return `linear-gradient(105deg, ${awayColor}E6 0%, ${awayColor}E6 25%, ${homeColor}E6 75%, ${homeColor}E6 100%)`;
  }

  // Use dynamic optimization to get best colors
  const optimizedColors = getBestGradientColors(awayTeamColors, homeTeamColors);

  // Diagonal gradient with 15 degree angle, colors blend in the center
  // Away team on left, home team on right (matching the display order)
  // Adding 90% opacity to lighten the colors slightly
  return `linear-gradient(105deg, ${optimizedColors.team1Color}E6 0%, ${optimizedColors.team1Color}E6 25%, ${optimizedColors.team2Color}E6 75%, ${optimizedColors.team2Color}E6 100%)`;
}

export function getTimezoneAbbreviation(timezone) {
  return TIMEZONE_ABBREVIATIONS[timezone] || timezone.split('/').pop();
}

export function formatGameStatus(status) {
  // Clean up long status messages for better display
  const lowerStatus = status.toLowerCase();

  if (lowerStatus.includes('manager challenge')) {
    return 'Challenge';
  }

  if (lowerStatus.includes('instant replay')) {
    return 'Replay';
  }

  if (
    lowerStatus.includes('rain delay') ||
    lowerStatus.includes('weather delay')
  ) {
    return 'Delay';
  }

  if (lowerStatus.includes('commercial break')) {
    return 'Break';
  }

  if (lowerStatus.includes('pitching change')) {
    return 'Sub';
  }

  // Add other status cleanups as needed
  return status;
}
