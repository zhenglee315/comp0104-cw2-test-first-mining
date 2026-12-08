"""Run RQ1 test-to-module analysis with RepoScope + static Python AST linking and cross-validation."""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

from git import GitCommandError

from COMMON.ast_linker import ASTLinker, CrossValidationRecord, load_python_sources_from_git
from COMMON.repo_scope import RepoScope, get_repo_scope
from COMMON.wilson.rq1_pilot import RQ1Analysis, ReportRow


class ASTRQ1Analysis(RQ1Analysis):
    """Extend Wilson's RQ1Analysis with repo scoping, static AST import pairing, and cross-validation."""

    PINNED_TIPS = {
        **RQ1Analysis.PINNED_TIPS,
        "apache-superset": "4669e2767ebc2674d7beefd4418c0979521f863a",
        "apache-spark": "4d0c91cb9a53b374432cba3889fda7978c703876",
    }

    MATCH_RULES = (
        "same_name",
        "name_as_path",
        "drop_last_word",
        "ast_disambiguated",
        "ast_unique",
        "ast_name_aligned",
        "ast_dominant",
    )
    PAIRING_CATEGORIES = (*MATCH_RULES, "Unmatched", "Ambiguous")
    XVAL_FIELDS = CrossValidationRecord._fields

    def __init__(
        self,
        repo_name: str,
        repo: Path,
        revision: str = "HEAD",
        *,
        mode: str = "hybrid",
        scope: RepoScope | None = None,
    ) -> None:
        self.mode = mode
        self.scope = scope or get_repo_scope(repo_name)
        self._xval_records: dict[str, CrossValidationRecord] = {}
        super().__init__(repo_name, repo, revision)

    def _index_python_files(self, paths: list[str]) -> None:
        """Index scoped tests/modules and batch-load .py sources for AST linking."""
        self.tests = []
        self._test_stems = {}
        self.modules: list[str] = []

        for name in sorted(set(paths)):
            stem = self.scope.test_stem(name)
            if stem:
                self.tests.append(name)
                self._test_stems[name] = stem
            elif self.scope.is_production_module(name, include_init=False):
                self.modules.append(name)

        sources = load_python_sources_from_git(
            self._repo, self.revision, self.scope.archive_roots
        )
        self._linker = ASTLinker(self.scope, sources, self.modules)
        print(
            f"{self.repo_name}: scoped {len(self.tests):,} tests and {len(self.modules):,} "
            f"production modules (AST loaded {len(sources):,} .py blobs, "
            f"{len(self._linker.parse_errors)} syntax errors).",
            flush=True,
        )

    def match(self, test_path: str) -> RQ1Analysis.Match:
        """Pair one test file using the selected mode and record filename-vs-AST cross-validation."""
        decision, xval = self._linker.match_hybrid(test_path)
        self._xval_records[test_path] = xval
        if self.mode == "filename":
            fn = self._linker.match_filename(test_path)
            return RQ1Analysis.Match(fn.status, fn.rule, fn.module_path, fn.candidates, fn.name_key)
        if self.mode == "ast":
            ast_dec = self._linker.match_ast(test_path)
            return RQ1Analysis.Match(
                ast_dec.status, ast_dec.rule, ast_dec.module_path, ast_dec.candidates, ast_dec.name_key
            )
        return RQ1Analysis.Match(
            decision.status, decision.rule, decision.module_path, decision.candidates, decision.name_key
        )

    @staticmethod
    def parse_ast_arguments() -> tuple[argparse.ArgumentParser, argparse.Namespace]:
        """Parse CLI flags including pairing mode."""
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument(
            "--repo", action="append", metavar="FOLDER",
            help="Select a data/ folder without the menu. Repeat to compare repositories.",
        )
        parser.add_argument(
            "--revision", metavar="REF",
            help="Override the snapshot commit when selecting one repository.",
        )
        parser.add_argument(
            "--top", type=int, metavar="N",
            help="Analyze only the N most frequently changed test paths for a pilot sample.",
        )
        parser.add_argument(
            "--mode", choices=("hybrid", "filename", "ast"), default="hybrid",
            help="Pairing mode: hybrid (default), filename-only, or ast-only.",
        )
        parser.add_argument(
            "--skip-history", action="store_true",
            help="Run pairing and cross-validation only without tracing Git addition history.",
        )
        args = parser.parse_args()
        if args.top is not None and args.top < 1:
            parser.error("--top must be a positive number.")
        return parser, args

    @classmethod
    def output_directory_for_mode(
        cls, sources: list[RQ1Analysis.Source], limit: int | None, mode: str
    ) -> Path:
        """Write RZ results under RZ/results/ to keep Wilson's results/ untouched."""
        prefix = "rq1-ast" if mode == "hybrid" else f"rq1-{mode}"
        scope = f"{prefix}-full" if limit is None else f"{prefix}-top-{limit}"
        return cls.ROOT / "RZ" / "results" / scope / "-and-".join(source.folder.name for source in sources)

    @classmethod
    def _write_pairing_chart(cls, path: Path, summaries: list[RQ1Analysis.RepositorySummary]) -> None:
        """Plot test counts by pairing rule/status with readable rotated x-axis labels."""
        import matplotlib.pyplot as plt
        import seaborn as sns
        from matplotlib.ticker import MaxNLocator

        with sns.axes_style("whitegrid"):
            figure, axis = plt.subplots(figsize=(12, 5.5), layout="constrained")
            try:
                axis.set_title("Test-to-module pairing by rule (filename + AST)")
                if any(summary.selected for summary in summaries):
                    data = {"category": [], "count": [], "repo": []}
                    for summary in summaries:
                        for category in cls.PAIRING_CATEGORIES:
                            data["category"].append(category)
                            data["count"].append(summary.rules[category])
                            data["repo"].append(summary.repo)
                    sns.barplot(
                        data=data,
                        x="category",
                        y="count",
                        hue="repo",
                        order=cls.PAIRING_CATEGORIES,
                        hue_order=[summary.repo for summary in summaries],
                        palette="colorblind",
                        errorbar=None,
                        ax=axis,
                    )
                    for bars, summary in zip(axis.containers, summaries, strict=True):
                        axis.bar_label(
                            bars,
                            labels=[str(summary.rules[category]) for category in cls.PAIRING_CATEGORIES],
                            padding=3,
                        )
                    axis.set_ylim(0, max(1, max(data["count"]) * 1.15))
                    axis.yaxis.set_major_locator(MaxNLocator(integer=True))
                    axis.tick_params(axis="x", rotation=25)
                    axis.set_ylabel("Number of test files")
                    axis.set_xlabel("Pairing rule or status")
                    axis.legend(title="Repository", loc="upper left", bbox_to_anchor=(1.01, 1))
                else:
                    axis.set_axis_off()
                    axis.text(
                        0.5, 0.5, "No eligible test files selected",
                        ha="center", va="center", transform=axis.transAxes,
                    )
                figure.savefig(path, dpi=180)
            finally:
                plt.close(figure)

    def analyze_with_xval(
        self, limit: int | None = None, *, skip_history: bool = False
    ) -> tuple[list[ReportRow], list[dict[str, str]]]:
        """Run pairing (+ optional Git history tracing) and export cross-validation rows."""
        if skip_history:
            if not self.tests:
                raise ValueError(f"{self.repo_name}: no Python test files matched the discovery rules.")
            selected = self.tests
            if limit is not None:
                counts = self.touch_counts(selected)
                selected = sorted(selected, key=lambda path: (-counts[path], path))[:limit]
            else:
                counts = {path: 0 for path in selected}
            rows: list[ReportRow] = []
            for test_path in selected:
                m = self.match(test_path)
                rows.append(
                    {
                        "repo": self.repo_name,
                        "test_path": test_path,
                        "name_key": m.name_key,
                        "history_commits": counts[test_path],
                        "match_status": m.status,
                        "match_rule": m.rule,
                        "module_path": m.module_path or "",
                        "candidates": "; ".join(m.candidates),
                        "test_add_commit": "",
                        "module_add_commit": "",
                        "test_renames": "",
                        "module_renames": "",
                        "timing": "",
                        "history_note": "",
                    }
                )
        else:
            rows = self.analyze(limit)

        xval_rows = [
            self._xval_records[str(row["test_path"])]._asdict()
            for row in rows
            if str(row["test_path"]) in self._xval_records
        ]
        return rows, xval_rows

    @classmethod
    def run_sources(
        cls,
        sources: list[RQ1Analysis.Source],
        revision: str | None,
        limit: int | None,
        *,
        mode: str = "hybrid",
        skip_history: bool = False,
    ) -> tuple[dict[str, str], list[ReportRow], list[dict[str, str]]]:
        """Run all selected repositories and collect pairing, history, and cross-validation rows."""
        worker = partial(
            cls._run_one_source,
            revision=revision,
            limit=limit,
            mode=mode,
            skip_history=skip_history,
        )
        snapshots: dict[str, str] = {}
        rows: list[ReportRow] = []
        xval_rows: list[dict[str, str]] = []
        with ThreadPoolExecutor(max_workers=min(len(sources), 2)) as executor:
            for source, (snap, repo_rows, repo_xval) in zip(
                sources, executor.map(worker, sources), strict=True
            ):
                snapshots[source.folder.name] = snap
                rows.extend(repo_rows)
                xval_rows.extend(repo_xval)
        return snapshots, rows, xval_rows

    @classmethod
    def _run_one_source(
        cls,
        source: RQ1Analysis.Source,
        revision: str | None,
        limit: int | None,
        *,
        mode: str,
        skip_history: bool,
    ) -> tuple[str, list[ReportRow], list[dict[str, str]]]:
        name = source.folder.name
        if source.repository is None:
            raise ValueError(f"{name}: {source.message}")
        snapshot = revision or cls.PINNED_TIPS.get(name, "HEAD")
        analysis = cls(name, source.repository, snapshot, mode=mode)
        repo_rows, repo_xval = analysis.analyze_with_xval(limit, skip_history=skip_history)
        return analysis.revision, repo_rows, repo_xval

    @classmethod
    def _write_summary(cls, path: Path, summaries: list[RQ1Analysis.RepositorySummary], limit: int | None) -> None:
        """Write summary Markdown with dynamic headers matching all AST pairing categories."""
        super()._write_summary(path, summaries, limit)
        text = path.read_text(encoding="utf-8")
        old_header = (
            "| Repository | same_name | name_as_path | drop_last_word | Unmatched | Ambiguous |\n"
            "| --- | ---: | ---: | ---: | ---: | ---: |"
        )
        new_header = (
            cls._table_row("Repository", *cls.PAIRING_CATEGORIES)
            + "\n"
            + "| --- | "
            + " | ".join("---:" for _ in cls.PAIRING_CATEGORIES)
            + " |"
        )
        if old_header in text:
            path.write_text(text.replace(old_header, new_header, 1), encoding="utf-8")

    @classmethod
    def write_ast_reports(
        cls,
        output_dir: Path,
        rows: list[ReportRow],
        xval_rows: list[dict[str, str]],
        snapshots: dict[str, str],
        *,
        limit: int | None = None,
        mode: str = "hybrid",
    ) -> None:
        """Write Wilson-compatible reports plus cross_validation.csv and summary cross-validation."""
        cls.write_reports(output_dir, rows, snapshots, limit=limit)
        with TemporaryDirectory(dir=output_dir) as directory:
            staging = Path(directory)
            xval_path = staging / "cross_validation.csv"
            cls._write_csv(xval_path, cls.XVAL_FIELDS, xval_rows)
            xval_path.replace(output_dir / "cross_validation.csv")

        summary_path = output_dir / "SUMMARY.md"
        existing = summary_path.read_text(encoding="utf-8")
        extra_lines = [
            "",
            f"## Filename vs. AST cross-validation (`mode={mode}`)",
            "",
            "Each selected test is evaluated independently by filename rules and by static AST import resolution.",
            "",
            "| Repository | Total | Agree | AST contains filename | Conflict | AST rescues filename | Filename only | Both unresolved |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for repo in snapshots:
            sub = [r for r in xval_rows if r["repo"] == repo]
            counts = Counter(r["agreement"] for r in sub)
            total = len(sub)
            unresolved = counts["AST_multi_only"] + counts["Both_ambiguous"] + counts["Both_unmatched"]
            extra_lines.append(
                cls._table_row(
                    repo,
                    str(total),
                    cls._fraction(counts["Agree"], total),
                    cls._fraction(counts["AST_contains_filename"], total),
                    cls._fraction(counts["Conflict"], total),
                    cls._fraction(counts["AST_rescues_filename"], total),
                    cls._fraction(counts["Filename_only"], total),
                    cls._fraction(unresolved, total),
                )
            )
        extra_lines.extend(
            [
                "",
                "The [cross-validation CSV](cross_validation.csv) records both filename and AST candidates side-by-side for every test.",
                "",
            ]
        )
        summary_path.write_text(existing + "\n".join(extra_lines), encoding="utf-8")


def main() -> int:
    """CLI entry point for scoped + AST RQ1 mining."""
    parser, args = ASTRQ1Analysis.parse_ast_arguments()
    sources = ASTRQ1Analysis.select_sources(parser, args)
    if not sources:
        return 0
    try:
        snapshots, rows, xval_rows = ASTRQ1Analysis.run_sources(
            sources, args.revision, args.top, mode=args.mode, skip_history=args.skip_history
        )
        output = ASTRQ1Analysis.output_directory_for_mode(sources, args.top, args.mode)
        ASTRQ1Analysis.write_ast_reports(
            output, rows, xval_rows, snapshots, limit=args.top, mode=args.mode
        )
    except (ValueError, OSError, RuntimeError, GitCommandError) as error:
        print(f"Analysis failed: {error}", file=sys.stderr)
        return 1
    print(f"Saved {len(rows):,} test-file records and AST reports to {output.relative_to(ASTRQ1Analysis.ROOT)}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
