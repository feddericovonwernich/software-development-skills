// A Claude Code transcript as the core's session branch (ADR-029). Claude Code appends one JSON entry per
// line; each conversational entry names its parent, so the active branch is the chain that ends at the last
// entry. Subagent (sidechain) and meta entries are not the lane's conversation.
import { readFileSync } from 'node:fs';
import type { Entry } from '../core';

type Raw = { type?: unknown; uuid?: unknown; parentUuid?: unknown; isSidechain?: unknown; isMeta?: unknown;
  message?: { role?: unknown; content?: unknown } };

// A content part as the core names it: a tool call is a `toolCall`.
function part(raw: unknown) {
  const value = raw && typeof raw === 'object' ? raw as { type?: unknown; text?: unknown } : {};
  const type = value.type === 'tool_use' ? 'toolCall' : typeof value.type === 'string' ? value.type : 'unknown';
  return typeof value.text === 'string' ? { type, text: value.text } : { type };
}

function message(entry: Raw): Entry | undefined {
  const { type, message } = entry;
  if ((type !== 'user' && type !== 'assistant') || message?.role !== type || entry.isSidechain === true ||
      entry.isMeta === true || typeof entry.uuid !== 'string') return;
  const content = typeof message.content === 'string' ? message.content
    : Array.isArray(message.content) ? message.content.map(part) : undefined;
  if (content === undefined) return;
  // Claude Code returns tool results in user entries; the core does not count them as the user's.
  const role = type === 'user' && Array.isArray(content) && content.length > 0 &&
    content.every(item => item.type === 'tool_result') ? 'toolResult' : type;
  return { type: 'message', id: entry.uuid, message: { role, content } };
}

// The messages on the transcript's active branch, oldest first; none when there is no transcript yet.
export function branch(file: string | undefined): Entry[] {
  if (!file) return [];
  let text: string;
  try { text = readFileSync(file, 'utf8'); } catch { return []; }
  const entries = new Map<string, Raw>();
  let last: string | undefined;
  for (const line of text.split('\n')) {
    let entry: Raw;
    try { entry = JSON.parse(line); } catch { continue; }
    if (!entry || typeof entry !== 'object' || typeof entry.uuid !== 'string' || entry.isSidechain === true) continue;
    entries.set(entry.uuid, entry);
    last = entry.uuid;
  }
  const chain: Entry[] = [];
  const seen = new Set<string>();
  for (let at = last; at && !seen.has(at); at = entries.get(at)?.parentUuid as string | undefined) {
    seen.add(at);
    const entry = entries.get(at);
    if (!entry) break;
    const found = message(entry);
    if (found) chain.push(found);
  }
  return chain.reverse();
}
