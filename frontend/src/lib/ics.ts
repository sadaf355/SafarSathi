import type { ItineraryNodeData, Trip } from '@/types';

const DEFAULT_TIMEZONE = 'Asia/Kolkata';
const NAIVE_ISO_RE = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?$/;
const HAS_OFFSET_RE = /(?:Z|[+-]\d{2}:?\d{2})$/i;

export interface IcsExportOptions {
  timeZone?: string;
  generatedAt?: Date;
}

/** Escapes text values per RFC 5545 Section 3.3.11. */
export function escapeIcsText(value: string): string {
  return value
    .replace(/\\/g, '\\\\')
    .replace(/\r\n|\r|\n/g, '\\n')
    .replace(/;/g, '\\;')
    .replace(/,/g, '\\,');
}

/** Folds a single content line at 75 UTF-8 octets per RFC 5545 Section 3.1. */
export function foldIcsLine(line: string): string {
  const encoder = new TextEncoder();
  if (encoder.encode(line).length <= 75) return line;

  const chunks: string[] = [];
  let current = '';
  let currentBytes = 0;

  for (const ch of line) {
    const chBytes = encoder.encode(ch).length;
    const limit = chunks.length === 0 ? 75 : 74; // continuation lines have a leading space
    if (currentBytes + chBytes > limit && current.length > 0) {
      chunks.push(current);
      current = ch;
      currentBytes = chBytes;
    } else {
      current += ch;
      currentBytes += chBytes;
    }
  }
  if (current.length > 0) chunks.push(current);
  return chunks.join('\r\n ');
}

function formatUtcStamp(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return (
    `${date.getUTCFullYear()}${pad(date.getUTCMonth() + 1)}${pad(date.getUTCDate())}` +
    `T${pad(date.getUTCHours())}${pad(date.getUTCMinutes())}${pad(date.getUTCSeconds())}Z`
  );
}

function formatInTimeZone(date: Date, timeZone: string): string {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(date);

  const byType = new Map(parts.map((p) => [p.type, p.value]));
  return (
    `${byType.get('year')}${byType.get('month')}${byType.get('day')}` +
    `T${byType.get('hour')}${byType.get('minute')}${byType.get('second')}`
  );
}

export function formatIcsDateTime(
  iso: string,
  timeZone = DEFAULT_TIMEZONE
): { param: string; value: string } | null {
  const trimmed = iso.trim();
  if (!trimmed) return null;

  if (HAS_OFFSET_RE.test(trimmed)) {
    const parsed = new Date(trimmed);
    if (Number.isNaN(parsed.getTime())) return null;
    if (timeZone.toUpperCase() === 'UTC') {
      return { param: '', value: formatUtcStamp(parsed) };
    }
    return { param: `;TZID=${timeZone}`, value: formatInTimeZone(parsed, timeZone) };
  }

  const match = trimmed.match(NAIVE_ISO_RE);
  if (!match) return null;
  const [, year, month, day, hour, minute, second = '00'] = match;
  const localStamp = `${year}${month}${day}T${hour}${minute}${second}`;
  if (timeZone.toUpperCase() === 'UTC') {
    return { param: '', value: `${localStamp}Z` };
  }
  return { param: `;TZID=${timeZone}`, value: localStamp };
}

/** Returns the node's current start/end ISO strings, preferring post-recovery / actual times. */
export function currentBookingTimes(node: ItineraryNodeData): { start: string; end: string } | null {
  const start = node.actualStart || node.scheduledStart;
  const end = node.actualEnd || node.scheduledEnd;
  if (!start || !end) return null;
  return { start, end };
}

function buildDescription(node: ItineraryNodeData): string {
  const lines = [
    node.subtitle,
    node.provider ? `Provider: ${node.provider}` : '',
    node.confirmation ? `Confirmation: ${node.confirmation}` : '',
    `Status: ${node.status}`,
  ].filter(Boolean);
  return lines.join('\n');
}

export function icsFilename(trip: Pick<Trip, 'name'>): string {
  const slug = trip.name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');
  return `${slug || 'safarsathi-trip'}.ics`;
}

/** Builds an RFC 5545 .ics calendar string with one VEVENT per bookable itinerary node. */
export function buildTripIcs(trip: Trip, options: IcsExportOptions = {}): string {
  const timeZone = options.timeZone ?? DEFAULT_TIMEZONE;
  const dtStamp = formatUtcStamp(options.generatedAt ?? new Date());

  const lines: string[] = [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//SafarSathi//Itinerary Export//EN',
    'CALSCALE:GREGORIAN',
    'METHOD:PUBLISH',
    `X-WR-CALNAME:${escapeIcsText(trip.name || 'SafarSathi Itinerary')}`,
    `X-WR-TIMEZONE:${escapeIcsText(timeZone)}`,
  ];

  if (timeZone === 'Asia/Kolkata') {
    lines.push(
      'BEGIN:VTIMEZONE',
      'TZID:Asia/Kolkata',
      'BEGIN:STANDARD',
      'DTSTART:19700101T000000',
      'TZOFFSETFROM:+0530',
      'TZOFFSETTO:+0530',
      'TZNAME:IST',
      'END:STANDARD',
      'END:VTIMEZONE'
    );
  }

  for (const node of trip.nodes) {
    if (node.category === 'connection') continue;
    const times = currentBookingTimes(node);
    if (!times) continue;

    const dtStart = formatIcsDateTime(times.start, timeZone);
    const dtEnd = formatIcsDateTime(times.end, timeZone);
    if (!dtStart || !dtEnd) continue;

    lines.push(
      'BEGIN:VEVENT',
      `UID:${escapeIcsText(node.id)}@safarsathi.app`,
      `DTSTAMP:${dtStamp}`,
      `DTSTART${dtStart.param}:${dtStart.value}`,
      `DTEND${dtEnd.param}:${dtEnd.value}`,
      `SUMMARY:${escapeIcsText(node.title)}`
    );

    if (node.location) {
      lines.push(`LOCATION:${escapeIcsText(node.location)}`);
    }

    const description = buildDescription(node);
    if (description) {
      lines.push(`DESCRIPTION:${escapeIcsText(description)}`);
    }

    lines.push(
      `STATUS:${node.status === 'cancelled' ? 'CANCELLED' : 'CONFIRMED'}`,
      'END:VEVENT'
    );
  }

  lines.push('END:VCALENDAR');
  return lines.map(foldIcsLine).join('\r\n') + '\r\n';
}

export function downloadTripIcs(trip: Trip, options: IcsExportOptions = {}): string {
  const content = buildTripIcs(trip, options);
  const filename = icsFilename(trip);
  const blob = new Blob([content], { type: 'text/calendar;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
  return filename;
}
