import { cleanup, configure } from '@testing-library/react';
import { afterEach, vi } from 'vitest';

// The Docker build runs these tests on a busy computer.
configure({ asyncUtilTimeout: 15_000 });

// jsdom does not implement modal dialogs yet.
HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
  this.open = true;
};
HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
  this.open = false;
};

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});
