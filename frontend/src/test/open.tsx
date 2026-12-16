import { render } from '@testing-library/react';
import { MemoryRouter } from 'react-router';

import { App } from '../App';

export const open = (path: string) =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
