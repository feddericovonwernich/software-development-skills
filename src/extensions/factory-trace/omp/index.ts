// The OMP registration: installs the harness-neutral core on OMP's extension API (ADR-028).
import type { ExtensionAPI } from '@oh-my-pi/pi-coding-agent';
import { installFactory } from '../core';
import { ompHost } from './host';

export default function (pi: ExtensionAPI) {
  installFactory(ompHost(pi));
}
