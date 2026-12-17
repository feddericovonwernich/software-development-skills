// The core's public surface: the one thing a registration may import (ADR-028).
export { installFactory } from './factory';
export { inToolSpan, installTraceExport } from './export';
export type * from './host';
