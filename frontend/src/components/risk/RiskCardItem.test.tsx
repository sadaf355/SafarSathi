import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { RiskCardItem } from './RiskCardItem';
import type { RiskCardData } from '@/types';

const card: RiskCardData = {
  nodeId: 'n1', nodeLabel: 'Leh → Delhi', riskType: 'TIGHT CONNECTION RISK', riskLevel: 'medium', riskPercent: 52,
  buffer: '75 min', recommended: '90 min+', historicalRisk: 'Elevated', downstreamImpact: 1, recommendation: 'Leave earlier for the airport.',
};

describe('RiskCardItem', () => {
  it('shows the score, type and recommendation', () => {
    render(<ul><RiskCardItem card={card} /></ul>);
    expect(screen.getByText('Leh → Delhi')).toBeInTheDocument();
    expect(screen.getByText('TIGHT CONNECTION RISK')).toBeInTheDocument();
    expect(screen.getByText('52%')).toBeInTheDocument();
    expect(screen.getByText('Leave earlier for the airport.')).toBeInTheDocument();
  });

  it('shows the live signal only when one fed the score', () => {
    const { rerender } = render(<ul><RiskCardItem card={card} /></ul>);
    expect(screen.queryByText(/Live:/)).not.toBeInTheDocument();
    rerender(<ul><RiskCardItem card={{ ...card, liveSignal: 'Live: IXL departures averaging 60 min late (80% of 12 flights delayed 15+ min)' }} /></ul>);
    expect(screen.getByText(/Live: IXL departures averaging 60 min late/)).toBeInTheDocument();
    rerender(<ul><RiskCardItem card={{ ...card, liveSignal: null }} /></ul>);
    expect(screen.queryByText(/Live:/)).not.toBeInTheDocument();
  });
});
