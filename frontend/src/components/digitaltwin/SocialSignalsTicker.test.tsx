import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { SocialSignalsTicker } from './SocialSignalsTicker';
import type * as api from '@/services/api';

const signal = (url: string | null): api.SocialSignal => ({
  id: 'mastodon-1', type: 'weather_warning', location: 'Leh', lat: 34.1, lng: 77.5, nodeIds: ['n1'], urgency: 'high',
  sentiment: -0.5, intensity: 0.7, text: 'Heavy snow, roads closed near Leh', minutesAgo: 5, source: 'mastodon', url,
} as unknown as api.SocialSignal);

const feed = (url: string | null) => ({ tripId: 't1', signals: [signal(url)], overallSentiment: -0.5, summary: 'x' } as unknown as api.SocialSignals);

describe('SocialSignalsTicker links', () => {
  it('renders a safe post link that opens without leaking the opener', () => {
    render(<SocialSignalsTicker tripId="t1" scenario={feed('https://mastodon.social/@a/1')} />);
    const link = screen.getByRole('link', { name: /post/i });
    expect(link).toHaveAttribute('href', 'https://mastodon.social/@a/1');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
  });

  it.each(['javascript:alert(document.cookie)', 'data:text/html,<script>1</script>', '//evil.example/x', null])(
    'never renders %s as a link, but still shows the report',
    (url) => {
      render(<SocialSignalsTicker tripId="t1" scenario={feed(url)} />);
      expect(screen.queryByRole('link')).not.toBeInTheDocument();
      expect(screen.getByText(/Heavy snow, roads closed near Leh/)).toBeInTheDocument();
    },
  );
});
