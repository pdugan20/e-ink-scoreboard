// New schedules carry an absolute start time. Legacy fixtures only give
// a wall-clock time on the current Eastern calendar day.
import { displayTimezone, TIMEZONES } from '../config.js';

const eastern = new Intl.DateTimeFormat('en-US', {
  timeZone: TIMEZONES.EASTERN,
  year: 'numeric',
  month: 'numeric',
  day: 'numeric',
  hour: 'numeric',
  minute: 'numeric',
  hourCycle: 'h23',
});

function easternParts(date) {
  return Object.fromEntries(
    eastern.formatToParts(date).map(({ type, value }) => [type, Number(value)])
  );
}

export function gameStart({ start_time, status }) {
  if (start_time) {
    const start = Date.parse(start_time);
    if (Number.isFinite(start)) return start;
  }

  const match = status?.trim().match(/^(\d{1,2}):(\d{2})\s*([AP]M)\s+ET$/i);
  if (!match) return null;
  const day = easternParts(window.testDate || new Date());
  const hour =
    (Number(match[1]) % 12) + (match[3].toUpperCase() === 'PM' ? 12 : 0);
  const target = Date.UTC(
    day.year,
    day.month - 1,
    day.day,
    hour,
    Number(match[2])
  );
  // Compute the offset at the game time, including daylight saving changes.
  let instant = target;
  for (let i = 0; i < 2; i++) {
    const local = easternParts(instant);
    const observed = Date.UTC(
      local.year,
      local.month - 1,
      local.day,
      local.hour,
      local.minute
    );
    instant += target - observed;
    if (observed === target) break;
  }
  return instant;
}

export function formatClock(instant) {
  const format = (timeZone) =>
    new Date(instant)
      .toLocaleTimeString('en-US', {
        timeZone,
        hour: 'numeric',
        minute: '2-digit',
        hour12: true,
      })
      .replace(/\s+/g, ' ');
  try {
    return format(displayTimezone);
  } catch (error) {
    if (!(error instanceof RangeError)) throw error;
    // Older installations allowed invalid time zone names.
    return format(TIMEZONES.EASTERN);
  }
}
