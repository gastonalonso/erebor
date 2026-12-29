/**
 * The link to Aven, the user's task manager. `aven_link.py` in the checkout
 * does the work for both engines, so there is one copy of its rules.
 */

import { execFile } from 'node:child_process';
import { join } from 'node:path';

import { UsageError } from './core.ts';
import { AVEN_OFF, type Setup } from './plan.ts';
import type { AvenReport, IdeasReport, RunResult } from './types.ts';
import { childEnv } from './vault-files.ts';

function call<Answer>(
  setup: Setup,
  action: 'read' | 'ideas' | 'write',
  request: object,
): Promise<Answer> {
  const script = join(setup.repoDir, 'aven_link.py');
  const input = JSON.stringify({ config: setup.config, ...request });
  return new Promise((resolve, reject) => {
    const child = execFile(
      'python3',
      [script, action],
      { env: childEnv() },
      (error, stdout, stderr) => {
        if (!error) return resolve(JSON.parse(stdout));
        const reason = stderr.trim() || error.message;
        reject(new UsageError(`The Aven link failed: ${reason}`));
      },
    );
    // A script that never started says so in the callback.
    child.stdin?.on('error', () => undefined);
    child.stdin?.end(input);
  });
}

/** What the prompt says about the user's tasks. */
export async function readTasks(setup: Setup): Promise<string> {
  if (!setup.config.aven?.enabled) return AVEN_OFF;
  return call<string>(setup, 'read', {});
}

/** Move the inbox's ideas to Aven; null when there are none, or it is off. */
export async function fileIdeas(setup: Setup): Promise<IdeasReport | null> {
  if (!setup.config.aven?.enabled) return null;
  return call<IdeasReport | null>(setup, 'ideas', {});
}

// By now the run has done its work, so a broken link must not lose it. The
// script saves the proposals before it applies any.
function failedReport(result: RunResult, error: unknown): AvenReport {
  const { tasks = [], task_notes: notes = [] } = result;
  return {
    added: [],
    noted: [],
    duplicates: 0,
    rejected: [],
    errors: [error instanceof Error ? error.message : String(error)],
    pending: Math.max(tasks.length + notes.length, 1),
  };
}

/** Add the tasks and notes the run proposed; null when Aven is off. */
export async function writeTasks(
  setup: Setup,
  result: RunResult,
): Promise<AvenReport | null> {
  if (!setup.config.aven?.enabled) return null;
  try {
    return await call<AvenReport>(setup, 'write', { result });
  } catch (error) {
    return failedReport(result, error);
  }
}
