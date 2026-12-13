// The committed baseline of known violations (ARCH-12). One entry per finding key, with the number
// of occurrences it excuses: a second identical violation in the same file is new debt. Pure: the
// check scripts read and write .fitness/baseline.json.

export const countKeys = (keys) => {
  const counts = {};
  for (const k of keys) counts[k] = (counts[k] ?? 0) + 1;
  return counts;
};

/** A baseline section is {key: count}; a legacy list of keys counts each line once. */
export const normalize = (section) =>
  Array.isArray(section) ? countKeys(section) : (section ?? {});

/**
 * @param current  {key: count} measured now
 * @param baseline {key: count} committed on this branch
 * @param base     {key: count} committed on the merge base, or null when it has none yet
 * @returns fresh: keys with more occurrences than the baseline allows (new debt);
 *          grown: baseline entries that rose against the merge base (the baseline only shrinks),
 *                 except those of a rule the merge base does not have: a new rule ships with the
 *                 baseline of the debt it finds today, in the same change (ARCH-12);
 *          slack: baseline entries looser than the code (the debt was paid, so the line must drop).
 */
export function ratchet({ current, baseline, base, isNewRule = () => false }) {
  const fresh = [];
  const grown = [];
  const slack = [];
  for (const [key, count] of Object.entries(current)) {
    const allowed = baseline[key] ?? 0;
    if (count > allowed) fresh.push({ key, count, allowed });
  }
  for (const [key, allowed] of Object.entries(baseline)) {
    if (base && !isNewRule(key) && allowed > (base[key] ?? 0))
      grown.push({ key, allowed, base: base[key] ?? 0 });
    if ((current[key] ?? 0) < allowed)
      slack.push({ key, allowed, count: current[key] ?? 0 });
  }
  return { fresh, grown, slack };
}

/** The baseline after paying debt: every count lowered to what the code has, never raised. */
export function shrink({ current, baseline }) {
  const next = {};
  for (const [key, allowed] of Object.entries(baseline)) {
    const n = Math.min(allowed, current[key] ?? 0);
    if (n > 0) next[key] = n;
  }
  return next;
}
