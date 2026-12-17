// Symptom → repair-case matcher.
//
// Split out of app.js so it can be unit-tested from selftest.html without a DOM.
// Scoring: a full tag hit is worth 3 when the tag is a phrase ("no power") and 2
// when it is a single word; a partial word-prefix hit is worth 1. A case whose
// referenced components exist on the current board gets +1, because a fix you can
// actually point at on this board is more useful than a generic one.

export function scoreCases(cases, text, refs = new Set(), limit = 4) {
  const q = String(text || '').toLowerCase().trim();
  if (!q) return [];
  const tokens = q.split(/[^\p{L}\p{N}]+/u).filter((x) => x.length > 1);

  return cases
    .map((c) => {
      let score = 0;
      for (const tag of c.tags || []) {
        const tl = String(tag).toLowerCase();
        if (!tl) continue;
        if (q.includes(tl)) score += tl.includes(' ') ? 3 : 2;
        else if (tl.length > 3 && tokens.some((tok) => tok.startsWith(tl) || tl.startsWith(tok))) score += 1;
      }
      const hits = (c.refs || []).filter((r) => refs.has(r));
      if (hits.length) score += 1;
      return { c, score, hits };
    })
    .filter((x) => x.score > 1)
    .sort((a, b) => b.score - a.score)
    .slice(0, limit);
}
