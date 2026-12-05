# Shared analysis modules

`COMMON/` holds Python code that can be reused across project analyses. The RQ1 pilot uses shared modules for Git history, Python test matching and report generation.

## Run the pilot

Run from the team repository root with Git and uv installed. The uv lockfile records the pilot environment, including PyDriller 2.12 and Seaborn 0.13.2.

```bash
uv sync --locked
uv run --locked python COMMON/rq1_pilot.py
```

Choose a folder under `data/`. The picker shows a message if a folder has no Git clone. Put a bare clone in `data/<project>/upstream.git` or a single working clone inside the project folder. The script also accepts a working clone at the project folder itself. Use a non-shallow clone to retain the full ancestry.

Run the initial two-project comparison without the picker.

```bash
uv run --locked python COMMON/rq1_pilot.py --repo apache-airflow --repo apache-beam
```

Airflow and Beam use the commit pins in the main README. Other repositories use `HEAD` and record the resolved commit in the report. For one repository, `--revision` accepts a different Git ref.

## Pilot method

1. Discover Python tests from the pinned tree. Airflow uses `airflow-core/tests/unit/` and pairs against `airflow-core/src/airflow/`. Beam uses `sdks/python/apache_beam/`, including co-located `*_test.py` files. The filter excludes example and integration directories and integration-test filename suffixes. Other repositories use the `test_*.py` and `*_test.py` naming conventions.
2. Rank tests by the number of non-merge commits in the pinned ancestry that changed their current pathname. Select up to 20 per project, breaking ties by path. The ranking measures activity under the current path. The separate origin check follows identifiable older paths.
3. Look for a co-located module or a mirrored package path, then a unique matching module basename. Record all candidates and retain unmatched and ambiguous tests in the CSV. Each selected test contributes one row.
4. Use Git to locate candidate additions in the reachable history and PyDriller to inspect file changes. Trace identical-content renames and use Git's 50% similarity threshold for plausible edited moves. Record inconclusive origins separately.
5. Classify known pairs as Before, Same, After or Unclear using the two commit SHAs and ancestry. Unclear means neither addition commit is an ancestor of the other.

The sample intentionally favours frequently changed test paths that survive at the snapshot. A file-name match is a candidate relationship. Check the test imports and assertions before interpreting a pair as evidence of test-first development.

## Reports

Reports are saved under `results/rq1-pilot/`. The folder name reflects the selected repositories.

| File | Contents |
| --- | --- |
| `pairs.csv` | One record per selected test with its rank count, pairing evidence, addition SHAs, rename count and timing result. |
| `SUMMARY.md` | Snapshot SHAs, pairing coverage and timing counts with their denominators. |
| `timing.png` | Seaborn grouped bar chart with a count and denominator for each timing category. |

Pairing coverage uses all selected tests. Timing percentages use the matched cases with both additions identified. The summary also reports the number of matched cases whose history is unresolved.
