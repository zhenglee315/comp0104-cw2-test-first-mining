(function () {
  "use strict";

  const POLICY = "wilson-vic-union-before-v2";
  const TIMINGS = ["before", "same", "after", "unclear", "history_unresolved"];
  const BASES = ["origin", "snapshot"];
  const SOURCES = ["wilson_only", "vic_only", "both"];
  const DECISIONS = ["vic", "wilson_before"];

  function count(value) {
    return Number.isSafeInteger(value) && value >= 0 ? value : null;
  }

  function counts(record, keys, prefix = "") {
    const values = keys.map(key => count(record?.[prefix + key]));
    return values.includes(null) ? null : Object.fromEntries(keys.map((key, index) => [key, values[index]]));
  }

  function total(record) {
    return record === null ? null : count(Object.values(record).reduce((sum, value) => sum + value, 0));
  }

  function sources(record, expected) {
    const values = counts(record, SOURCES);
    if (expected === null || total(values) !== expected) return null;
    return { assertionOnly: values.wilson_only, heuristicOnly: values.vic_only, both: values.both, total: expected };
  }

  function supplement(record, timing) {
    const values = counts(record, DECISIONS);
    return values && total(values) === total(timing) && values.wilson_before <= timing.before
      ? values.wilson_before : null;
  }

  function adjustedCounts(record, pairs) {
    if (pairs === null || ![1, 2].includes(record?.schemaVersion)) return null;
    const values = counts(record.pair_counts, TIMINGS);
    return total(values) === pairs ? values : null;
  }

  function adjustedHybrid(hybrid, git, pairs) {
    const record = hybrid.rq1_pr_timing;
    if (record?.schemaVersion !== 2) return null;
    const adjusted = adjustedCounts(record, pairs);
    const decisions = adjusted ? supplement(hybrid.pr_decisions, adjusted) : null;
    if (decisions === null) return null;

    const transitions = Object.fromEntries(TIMINGS.map(key => [key, counts(record.transitions?.[key], TIMINGS)]));
    const consistentRows = TIMINGS.every(key => total(transitions[key]) === git[key]);
    const consistentColumns = consistentRows && TIMINGS.every(target =>
      TIMINGS.reduce((sum, source) => sum + transitions[source][target], 0) === adjusted[target]);
    return consistentColumns ? { counts: adjusted, supplement: decisions, transitions } : null;
  }

  function assertionComparison(primary) {
    const git = counts(primary, TIMINGS, "rq1_pair_");
    const pairs = total(git);
    return { tests: count(primary.rq1_selected), pairs, git, pr: adjustedCounts(primary.rq1_pr_timing, pairs) };
  }

  function heuristicComparison(original) {
    if (original?.policy !== "vic-standalone-pinned-v1" || original.scope !== "standalone") {
      return { tests: null, pairs: null, git: null, pr: null };
    }
    const pairs = count(original.linked);
    const git = counts(original, TIMINGS);
    return {
      tests: count(original.selected),
      pairs,
      git: total(git) === pairs ? git : null,
      pr: adjustedCounts(original.pr_timing, pairs)
    };
  }

  function rows(dataset) {
    return Array.isArray(dataset?.rows) ? dataset.rows : [];
  }

  function read(dataset, repo, mode, basis) {
    if (!BASES.includes(basis)) return null;
    const row = rows(dataset).find(item => item?.repo === repo && item.mode === mode);
    if (typeof row?.sha !== "string" || !/^(?:[0-9a-f]{40}|[0-9a-f]{64})$/.test(row.sha)) return null;
    const pin = Array.isArray(dataset.repositories) ? dataset.repositories.find(item => item?.repo === repo) : null;
    if (pin && pin.sha !== row.sha) return null;

    const primary = row.rq1_target_basis === basis ? row : row.rq1_snapshot_baseline;
    const hybrid = primary?.rq1_vic_hybrid;
    if (primary?.rq1_target_basis !== basis || hybrid?.rq1_target_basis !== basis ||
        hybrid.schemaVersion !== 2 || hybrid.timingPolicy !== POLICY) return null;

    const tests = count(hybrid.rq1_selected);
    const gitCounts = counts(hybrid, TIMINGS, "rq1_pair_");
    const pairs = total(gitCounts);
    const discovery = sources(hybrid.discovery, tests);
    const pairing = sources(hybrid.pair_sources, pairs);
    const gitSupplement = gitCounts ? supplement(hybrid.git_decisions, gitCounts) : null;
    if (!discovery || !pairing || gitSupplement === null) return null;

    const assertion = assertionComparison(primary);
    const heuristic = heuristicComparison(row.rq1_vic_original);
    if ((assertion.tests !== null && discovery.assertionOnly + discovery.both !== assertion.tests) ||
        (heuristic.tests !== null && discovery.heuristicOnly + discovery.both !== heuristic.tests)) return null;

    const linkedTests = total(counts(hybrid, ["rq1_matched", "rq1_multiple_modules"]));
    const unlinkedTests = total(counts(hybrid, ["rq1_review_required", "rq1_ambiguous", "rq1_unmatched", "rq1_unsupported_language"]));
    const validTestPartition = linkedTests !== null && unlinkedTests !== null &&
      linkedTests + unlinkedTests === tests && linkedTests <= pairs;
    const pr = adjustedHybrid(hybrid, gitCounts, pairs);
    return {
      repo, sha: row.sha, mode, basis, discovery,
      pairing: { ...pairing, linkedTests: validTestPartition ? linkedTests : null, unlinkedTests: validTestPartition ? unlinkedTests : null },
      git: { counts: gitCounts, supplement: gitSupplement },
      pr,
      comparison: { assertion, heuristic, hybrid: { tests, pairs, git: gitCounts, pr: pr?.counts ?? null } }
    };
  }

  function bases(dataset, repo, mode) {
    return BASES.filter(basis => read(dataset, repo, mode, basis));
  }

  function modes(dataset, repo) {
    const candidates = rows(dataset).filter(row => row?.repo === repo).map(row => row.mode);
    return [...new Set(candidates)].filter(mode => typeof mode === "string" && bases(dataset, repo, mode).length);
  }

  function repos(dataset) {
    return [...new Set(rows(dataset).map(row => row?.repo))]
      .filter(repo => typeof repo === "string" && modes(dataset, repo).length);
  }

  function latest(data) {
    if (!Array.isArray(data?.datasets)) return null;
    const recorded = data.datasets.filter(dataset =>
      dataset?.archive === true && dataset.status === "complete" && dataset.rq1Complete === true &&
      Array.isArray(dataset.completedMethods) && dataset.completedMethods.includes("hybrid") &&
      dataset.vicHybridPolicy?.schemaVersion === 2 && dataset.vicHybridPolicy.policy === POLICY &&
      Number.isFinite(Date.parse(dataset.completedAt)));
    recorded.sort((a, b) => Date.parse(b.completedAt) - Date.parse(a.completedAt));
    return recorded.find(dataset => repos(dataset).length > 0) ?? null;
  }

  window.RQ1_HYBRID_FLOW_DATA = Object.freeze({ latest, repos, modes, bases, read });
}());
