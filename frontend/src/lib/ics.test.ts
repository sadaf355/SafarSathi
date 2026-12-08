import { describe, expect, it } from 'vitest';
import { buildTripIcs, escapeIcsText, foldIcsLine, formatIcsDateTime, icsFilename } from '@/lib/ics';
import type { ItineraryNodeData, Trip } from '@/types';

function makeNode(overrides: Partial<ItineraryNodeData> = {}): ItineraryNodeData {
  return {
    id: 'node-1',
    category: 'flight',
    label: 'BOM → DEL',
    title: 'Mumbai → Delhi',
    subtitle: 'IndiGo 6E-3014',
    location: 'Mumbai (BOM)',
    scheduledTime: '12 Sep · 06:30–08:45',
    provider: 'IndiGo',
    confirmation: '6E-3014',
    cost: 6800,
    cancellationPolicy: 'Refundable',
    refundable: true,
    riskLevel: 10,
    dependencyCount: 1,
    status: 'healthy',
    day: 1,
    icon: 'plane',
    scheduledStart: '2025-09-12T06:30:00',
    scheduledEnd: '2025-09-12T08:45:00',
    ...overrides,
  };
}

function makeTrip(nodes: ItineraryNodeData[]): Trip {
  return {
    id: 'trip-ladakh-2025',
    name: "Aisha's Ladakh Expedition",
    travelerName: 'Aisha Khan',
    route: 'Mumbai → Delhi → Leh',
    origin: 'Mumbai',
    destination: 'Leh',
    startDate: '12 Sep 2025',
    endDate: '16 Sep 2025',
    nodes,
    edges: [],
    tripValue: 42800,
    healthScore: 87,
    status: 'operational',
    days: [],
  };
}

describe('ics export', () => {
  it('escapes RFC 5545 special characters and newlines', () => {
    expect(escapeIcsText('Hotel; Leh, Ladakh\\India\nCheck-in: 14:00\r\nRoom 2')).toBe(
      'Hotel\\; Leh\\, Ladakh\\\\India\\nCheck-in: 14:00\\nRoom 2'
    );
  });

  it('folds lines exceeding 75 octets using CRLF + single space', () => {
    const longLine = `SUMMARY:${'A'.repeat(100)}`;
    const folded = foldIcsLine(longLine);
    const segments = folded.split('\r\n ');
    expect(segments.length).toBeGreaterThan(1);
    expect(new TextEncoder().encode(segments[0]).length).toBeLessThanOrEqual(75);
    expect(segments.join('')).toBe(longLine);
  });

  it('formats naive and offset-aware ISO timestamps into the target time zone', () => {
    expect(formatIcsDateTime('2025-09-12T06:30:00', 'Asia/Kolkata')).toEqual({
      param: ';TZID=Asia/Kolkata',
      value: '20250912T063000',
    });

    // 06:30 UTC == 12:00 IST (+05:30)
    expect(formatIcsDateTime('2025-09-12T06:30:00Z', 'Asia/Kolkata')).toEqual({
      param: ';TZID=Asia/Kolkata',
      value: '20250912T120000',
    });

    // Explicit +05:30 offset converted to UTC
    expect(formatIcsDateTime('2025-09-12T12:00:00+05:30', 'UTC')).toEqual({
      param: '',
      value: '20250912T063000Z',
    });
  });

  it('uses current post-recovery actual times when present and skips connection nodes', () => {
    const trip = makeTrip([
      makeNode({
        id: 'bom-del',
        title: 'Mumbai → Delhi',
        scheduledStart: '2025-09-12T06:30:00',
        scheduledEnd: '2025-09-12T08:45:00',
      }),
      makeNode({
        id: 'del-connection',
        category: 'connection',
        title: 'Delhi Connection',
        scheduledStart: '2025-09-12T08:45:00',
        scheduledEnd: '2025-09-12T08:45:00',
      }),
      makeNode({
        id: 'del-leh',
        title: 'Delhi → Leh (Rebooked)',
        status: 'recovered',
        scheduledStart: '2025-09-12T10:15:00',
        scheduledEnd: '2025-09-12T11:30:00',
        actualStart: '2025-09-12T13:30:00',
        actualEnd: '2025-09-12T14:45:00',
      }),
      makeNode({
        id: 'grand-dragon',
        category: 'hotel',
        title: 'Grand Dragon; Leh, Ladakh',
        location: 'Leh, Ladakh\\IN',
        subtitle: 'Check-in; Mountain View\nIncludes breakfast',
        scheduledStart: '2025-09-12T15:00:00',
        scheduledEnd: '2025-09-16T11:00:00',
      }),
    ]);

    const ics = buildTripIcs(trip, {
      timeZone: 'Asia/Kolkata',
      generatedAt: new Date('2025-09-10T00:00:00Z'),
    });

    expect(ics.endsWith('\r\n')).toBe(true);
    expect(ics).toContain('BEGIN:VTIMEZONE\r\nTZID:Asia/Kolkata');
    expect(ics).toContain('DTSTAMP:20250910T000000Z');
    // Connection node excluded; 3 bookings included
    expect(ics.match(/BEGIN:VEVENT/g)).toHaveLength(3);
    expect(ics).not.toContain('UID:del-connection@safarsathi.app');

    // Rebooked flight uses current (post-recovery) actualStart/actualEnd times
    expect(ics).toContain('DTSTART;TZID=Asia/Kolkata:20250912T133000');
    expect(ics).toContain('DTEND;TZID=Asia/Kolkata:20250912T144500');

    // Escaped special characters in summary, location, description
    expect(ics).toContain('SUMMARY:Grand Dragon\\; Leh\\, Ladakh');
    expect(ics).toContain('LOCATION:Leh\\, Ladakh\\\\IN');
    expect(ics).toContain('DESCRIPTION:Check-in\\; Mountain View\\nIncludes breakfast');
  });

  it('builds a clean filename slug', () => {
    expect(icsFilename({ name: "Aisha's Ladakh Expedition" })).toBe('aisha-s-ladakh-expedition.ics');
    expect(icsFilename({ name: '' })).toBe('safarsathi-trip.ics');
  });
});
