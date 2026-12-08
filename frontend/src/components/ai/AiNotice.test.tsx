import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { AiNotice } from './AiNotice';

describe('AiNotice', () => {
  it('says why the answer is not AI-written', () => {
    render(<AiNotice notice="Today's AI limit has been reached; answering with built-in reasoning." />);
    expect(screen.getByRole('status')).toHaveTextContent(/AI limit has been reached/);
  });

  it.each([undefined, null, ''])('renders nothing for %p', (notice) => {
    const { container } = render(<AiNotice notice={notice as string | null | undefined} />);
    expect(container).toBeEmptyDOMElement();
  });
});
