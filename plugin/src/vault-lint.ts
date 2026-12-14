/** Lists what in the vault needs tidying, for ingest runs and for me. */

import { casefold, compare, setDefault, shown } from './python.ts';
import {
  APPROVAL_CHECKED,
  APPROVAL_MISSING,
  APPROVAL_UNCHECKED,
  KNOWN_ADR_STATUSES,
  NON_DRAFT_STATUSES,
  type Note,
  adrPlace,
  approvalState,
  asList,
  printed,
  sectionBody,
} from './vault-notes.ts';
import type { Vault } from './vault.ts';

export const INTRO =
  'What needs tidying. The upkeep pass works through some of it after ' +
  'each run; the rest is for an interactive session.';
const CITED_SECTIONS = {
  Facts: 'fact',
  Decisions: 'decision',
  Constraints: 'constraint',
};
const SUPERSEDED = '~~';
const AGENT = 'agent';
const ARCHIVED = 'archived';
// How many notes a name or ticket shows up in before it earns its own note.
const RECURRING = 3;
const TEASER_LENGTH = 100;
const DRAFT_STALE_DAYS = 14;
const DAY_MS = 24 * 60 * 60 * 1000;
const ISO_DAY = /^(\d{4})-(\d{2})-(\d{2})$/;

function links(names: Iterable<string>): string {
  const sorted = [...names].sort(compare);
  return sorted.map((name) => `[[${name}]]`).join(', ');
}

function isStale(topic: Note): boolean {
  const promoted = topic.meta.get('promoted');
  if (!shown(promoted)) return true;
  return compare(printed(topic, 'last_updated', ''), shown(promoted)) > 0;
}

function archivedFirst(topic: Note): number {
  return topic.meta.get('status') === ARCHIVED ? 0 : 1;
}

/** Topics whose lasting knowledge isn't in the areas yet, archived first. */
export function needsPromotion(vault: Vault): Note[] {
  return vault.topics
    .filter(isStale)
    .sort(
      (one, other) =>
        archivedFirst(one) - archivedFirst(other) ||
        compare(one.name, other.name),
    );
}

function promotionLines(vault: Vault): string[] {
  return needsPromotion(vault).map(
    (topic) =>
      `- [[${topic.name}]] — ${printed(topic, 'status')} · updated ` +
      `${printed(topic, 'last_updated')} · promoted ` +
      (shown(topic.meta.get('promoted')) || 'never'),
  );
}

function isUnfiled(source: Note): boolean {
  const filed = [
    ...asList(source.meta.get('topics')),
    ...asList(source.meta.get('areas')),
  ];
  return filed.length === 0 && source.meta.get('source') !== AGENT;
}

function unfiled(vault: Vault): string[] {
  return vault.sources
    .filter(isUnfiled)
    .map(
      (source) => `- [[${source.name}]] — ${printed(source, 'title', '')}`,
    );
}

function missingSlugs(vault: Vault): string[] {
  const known = {
    topics: new Set(vault.topics.map((topic) => topic.name)),
    areas: new Set(vault.areas.map((area) => area.name)),
  };
  const notes = [
    ...vault.sources,
    ...vault.topics,
    ...vault.thoughts,
    ...vault.adrs,
  ];
  return notes.flatMap((note) =>
    Object.entries(known).flatMap(([field, names]) => {
      const named = new Set(asList(note.meta.get(field)));
      const missing = [...named].filter((slug) => !names.has(slug));
      const kind = field.slice(0, -1);
      return missing
        .sort(compare)
        .map((slug) => `- [[${note.name}]] names ${kind} \`${slug}\``);
    }),
  );
}

function brokenLinks(vault: Vault): string[] {
  const linkedFrom = new Map<string, Set<string>>();
  for (const note of vault.notes) {
    const broken = [...note.links].filter((target) => !vault.named.has(target));
    for (const target of broken) {
      setDefault(linkedFrom, target, new Set()).add(note.name);
    }
  }
  return [...linkedFrom.keys()]
    .sort(compare)
    .map(
      (target) =>
        `- \`${target}\` ← ${links(linkedFrom.get(target) ?? [])}`,
    );
}

function duplicates(vault: Vault): string[] {
  return [...vault.named.entries()]
    .filter(([, notes]) => notes.length > 1)
    .sort(([one], [other]) => compare(one, other))
    .map(
      ([name, notes]) =>
        `- \`${name}\`: ${notes.map((note) => note.path).join(', ')}`,
    );
}

function byCountThenName(counts: Map<string, number>) {
  return (one: string, other: string) =>
    (counts.get(other) ?? 0) - (counts.get(one) ?? 0) || compare(one, other);
}

function unknownPeople(vault: Vault): string[] {
  const counts = new Map<string, number>();
  for (const source of vault.sources) {
    const names = new Set(asList(source.meta.get('participants')));
    const unknown = [...names].filter(
      (name) => !vault.personNamed.has(casefold(name)),
    );
    for (const name of unknown) counts.set(name, (counts.get(name) ?? 0) + 1);
  }
  return [...counts.keys()]
    .filter((name) => (counts.get(name) ?? 0) >= RECURRING)
    .sort(byCountThenName(counts))
    .map((name) => `- ${name} (${counts.get(name)} source notes)`);
}

function teaser(bullet: string): string {
  return Array.from(bullet).slice(0, TEASER_LENGTH).join('');
}

function uncited(vault: Vault): string[] {
  return vault.hubs.flatMap((hub) =>
    Object.entries(CITED_SECTIONS).flatMap(([heading, kind]) =>
      (hub.sections.get(heading) ?? [])
        .filter(
          (bullet) => !bullet.includes('[[') && !bullet.startsWith(SUPERSEDED),
        )
        .map((bullet) => `- [[${hub.name}]] · ${kind} · ${teaser(bullet)}`),
    ),
  );
}

function localToday(): Date {
  const now = new Date();
  return new Date(now.getFullYear(), now.getMonth(), now.getDate());
}

function parseDay(raw: string): Date | null {
  const match = ISO_DAY.exec(raw);
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const parsed = new Date(year, month - 1, day);
  const same =
    parsed.getFullYear() === year &&
    parsed.getMonth() === month - 1 &&
    parsed.getDate() === day;
  return same ? parsed : null;
}

function draftIsOld(note: Note, today: Date): boolean {
  const raw =
    shown(note.meta.get('last_updated')) || shown(note.meta.get('date'));
  const decided = parseDay(raw);
  if (!decided) return true;
  const days = Math.round((today.getTime() - decided.getTime()) / DAY_MS);
  return days >= DRAFT_STALE_DAYS;
}

function adrIssues(vault: Vault): string[] {
  const today = localToday();
  return [...vault.adrs]
    .sort((one, other) => compare(one.name, other.name))
    .flatMap((note) => {
      const place = adrPlace(note.path);
      const status = shown(note.meta.get('status'));
      const metaProduct = shown(note.meta.get('product'));
      const slug = shown(note.meta.get('adr'));
      const lines: string[] = [];
      if (!KNOWN_ADR_STATUSES.includes(status)) {
        const label = status ? `\`${status}\`` : 'missing';
        lines.push(
          `- [[${note.name}]] — status ${label} is not a known ADR status`,
        );
      }
      if (place.product === null) {
        lines.push(
          `- [[${note.name}]] — path is not adrs/<product>/ or adrs/drafts/<product>/`,
        );
      } else if (metaProduct !== place.product) {
        const label = metaProduct ? `\`${metaProduct}\`` : 'missing';
        lines.push(
          `- [[${note.name}]] — product ${label} does not match folder \`${place.product}\``,
        );
      }
      if (status === 'draft' && !place.drafts) {
        lines.push(`- [[${note.name}]] — draft is outside adrs/drafts/`);
      }
      if (NON_DRAFT_STATUSES.includes(status) && place.drafts) {
        lines.push(
          `- [[${note.name}]] — \`${status}\` ADR is still under adrs/drafts/`,
        );
      }
      const approval = approvalState(note);
      if (approval === APPROVAL_MISSING) {
        lines.push(`- [[${note.name}]] — missing Approval`);
      } else if (status === 'draft' && approval === APPROVAL_CHECKED) {
        lines.push(`- [[${note.name}]] — Approval is checked on a draft`);
      } else if (status === 'accepted' && approval === APPROVAL_UNCHECKED) {
        lines.push(`- [[${note.name}]] — accepted ADR is not Approved`);
      }
      for (const heading of ['Context', 'Decision']) {
        if (!sectionBody(note.body, heading)) {
          lines.push(`- [[${note.name}]] — empty ${heading}`);
        }
      }
      if (status === 'draft' && draftIsOld(note, today)) {
        const when =
          shown(note.meta.get('last_updated')) ||
          shown(note.meta.get('date')) ||
          'undated';
        lines.push(`- [[${note.name}]] — aging draft (${when})`);
      }
      if (slug !== note.name) {
        const label = slug ? `\`${slug}\`` : 'missing';
        lines.push(
          `- [[${note.name}]] — adr ${label} does not match the filename`,
        );
      }
      return lines;
    });
}

function unnotedTickets(vault: Vault): string[] {
  const counts = new Map<string, number>();
  for (const [key, notes] of vault.mentions) {
    const isRecurring = !vault.tickets.has(key) && notes.size >= RECURRING;
    if (isRecurring) counts.set(key, notes.size);
  }
  return [...counts.keys()]
    .sort(byCountThenName(counts))
    .map((key) => `- ${vault.labels.get(key)} (${counts.get(key)} notes)`);
}

const CHECKS: [string, string, (vault: Vault) => string[]][] = [
  [
    'Needs promotion',
    "Topics whose lasting knowledge isn't in the areas yet.",
    promotionLines,
  ],
  [
    'Unfiled source notes',
    'No topic and no area, so only a search finds them.',
    unfiled,
  ],
  [
    'Frontmatter names a missing note',
    'A `topics:` or `areas:` entry with no note, or a dropped topic.',
    missingSlugs,
  ],
  ['Broken links', "Links to notes that don't exist.", brokenLinks],
  [
    'Duplicate note names',
    'A `[[link]]` to one of these could mean either note.',
    duplicates,
  ],
  [
    'People without a note',
    `Names in ${RECURRING}+ source notes that match no person or alias.`,
    unknownPeople,
  ],
  [
    'Bullets without a source',
    'Facts, decisions and constraints that cite no note.',
    uncited,
  ],
  [
    'Mentioned without a note',
    `Tickets and pull requests that ${RECURRING} or more notes mention.`,
    unnotedTickets,
  ],
  [
    'ADRs',
    'Drafts in the wrong place, a product that does not match its ' +
      'folder, a missing Approval line, an empty Context or Decision, ' +
      `or a draft older than ${DRAFT_STALE_DAYS} days.`,
    adrIssues,
  ],
];

/** The lint page's lines: one section per check that found something. */
export function render(vault: Vault): string[] {
  const lines = CHECKS.flatMap(([title, hint, check]) => {
    const found = check(vault);
    if (found.length === 0) return [];
    return [`## ${title} (${found.length})`, '', hint, '', ...found, ''];
  });
  return lines.length > 0 ? lines : ['Nothing to tidy.', ''];
}
