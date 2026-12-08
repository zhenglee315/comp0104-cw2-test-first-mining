"""Cross-tabulated timing bars use each selected test file once in its mode."""
import json
from types import SimpleNamespace
import unittest

from matplotlib import pyplot as plt

from COMMON.tools_repo import RepoTestAnalysis
from Wilson.scripts.analysis_outputs import plot_rq1_timing_comparison


class TimingLayoutTest(unittest.TestCase):
    modes = ("included", "automatic", "manual")

    def summary(self):
        timings = RepoTestAnalysis.FILE_TIMINGS
        labels = RepoTestAnalysis.MATCH_LABELS
        values = ((4, 3, 1, 1, 0, 0), (0, 1, 0, 0, 2, 0), (0, 0, 0, 0, 0, 4),
                  (0, 0, 0, 0, 0, 0), (0, 0, 0, 0, 0, 15))
        cells = {label: dict(zip(timings, counts)) for label, counts in zip(labels.values(), values)}
        row = {"rq1_selected": 31, "rq1_status": "compared", "rq1_timing_by_match": cells}
        for key, label in labels.items():
            row["rq1_" + key.lower().replace(" ", "_")] = sum(cells[label].values())
        for timing in timings:
            row["rq1_file_" + timing.lower()] = sum(counts[timing] for counts in cells.values())
        return row

    def test_fifteen_bars_per_repository_and_scope_denominator(self):
        scan = SimpleNamespace(statistics={"files": {"test_candidates": 31}})
        results = {name: dict.fromkeys(self.modes, scan) for name in ("repo-a", "repo-b", "apache-iceberg-python")}
        results["repo-a"]["automatic"] = SimpleNamespace(statistics={"files": {"test_candidates": 34}})
        summaries = {name: {mode: self.summary() for mode in self.modes} for name in results}
        saved = summaries["repo-a"]["included"]
        saved["rq1_timing_by_match"] = json.dumps(saved["rq1_timing_by_match"])
        summaries["repo-b"]["automatic"] = {"rq1_status": "matched_only", "rq1_timing_by_match": None}
        figure = plot_rq1_timing_comparison(results, summaries, manual_configured={"apache-iceberg-python": False})
        self.addCleanup(plt.close, figure)
        self.assertEqual(len(figure.axes), 3)
        self.assertGreater(figure.get_figheight(), figure.get_figwidth())
        first, unavailable, last = figure.axes
        figure.canvas.draw()
        renderer = figure.canvas.get_renderer()
        for name, axis in zip(results, figure.axes):
            self.assertEqual(axis.get_ylabel().replace("\n", ""), name)
            title = axis.yaxis.label.get_window_extent(renderer)
            ticks = axis.get_yticklabels()
            row_bounds = [text.get_window_extent(renderer) for text in ticks]
            self.assertGreaterEqual(title.x0, figure.bbox.x0)
            self.assertLess(title.x1, min(box.x0 for box in row_bounds))
            first_row, last_row = axis.get_yticks()[[0, -1]]
            mid_y = axis.transData.transform((0, (first_row + last_row) / 2))[1]
            self.assertAlmostEqual((title.y0 + title.y1) / 2, mid_y, delta=1)
        for upper, lower in zip(figure.axes, figure.axes[1:]):
            self.assertAlmostEqual(upper.get_position().x0, lower.get_position().x0)
            self.assertGreater(upper.get_position().y0, lower.get_position().y1)
        labels = list(RepoTestAnalysis.MATCH_LABELS.values()) * 3
        self.assertEqual([tick.get_text() for tick in first.get_yticklabels()], labels)
        self.assertEqual(len(first.containers), 6)
        self.assertEqual([sum(layer[i].get_width() for layer in first.containers) for i in range(15)],
                         [9, 3, 4, 0, 15] * 3)
        self.assertEqual([patch.get_width() for patch in first.containers[-1]], [0, 0, 4, 0, 15] * 3)
        centers = [bar.get_y() + bar.get_height() / 2 for bar in first.containers[0]]
        for tick, center in zip(first.get_yticks(), centers):
            self.assertAlmostEqual(tick, center)
        display_rows = [first.transData.transform((0, center))[1] for center in centers]
        self.assertTrue(all(a > b for a, b in zip(display_rows, display_rows[1:])))
        for index, mode in zip((0, 5, 10), ("No excl", "Auto", "Manual")):
            self.assertTrue(first.format_coord(1, centers[index]).startswith(mode))
        self.assertIn("Before 1", first.format_coord(3, centers[0]))
        self.assertIn("Unresolved 4", first.format_coord(1, centers[2]))
        self.assertTrue(all(patch.get_hatch() == "//" for patch in first.containers[-1]))
        self.assertTrue(any("N/A" in annotation.get_text() for annotation in unavailable.texts))
        self.assertIn("0", [annotation.get_text() for annotation in first.texts])
        mode_headings = [t.get_text() for t in last.texts if " · 31" in t.get_text()]
        self.assertEqual(len(mode_headings), 3)
        self.assertTrue(mode_headings[0].startswith("No excl"))
        self.assertTrue(mode_headings[1].startswith("Auto"))
        self.assertEqual(mode_headings[2], "Manual (unset) · 31")
        self.assertTrue(any("31 selected + 3 outside RQ1 = 34 candidates" in t.get_text() for t in figure.texts))
        self.assertEqual([t.get_text() for t in figure.legends[0].get_texts()], list(RepoTestAnalysis.FILE_TIMINGS))
        self.assertEqual(figure.legends[0].get_texts()[2].get_color(), "#1565C0")

    def test_rejects_inconsistent_row_column_and_selected_counts(self):
        results = {"x": dict.fromkeys(self.modes, SimpleNamespace(statistics={"files": {"test_candidates": 31}}))}
        for key in ("rq1_matched", "rq1_file_unresolved", "rq1_selected"):
            with self.subTest(key=key):
                summary = self.summary()
                summary[key] += 1
                with self.assertRaisesRegex(ValueError, "Inconsistent RQ1 timing counts for x"):
                    plot_rq1_timing_comparison(results, {"x": {"included": summary}})

    def test_all_timing_counts_are_printed_beside_each_available_bar(self):
        scan = SimpleNamespace(statistics={"files": {"test_candidates": 31}})
        mode_rows = {mode: self.summary() for mode in self.modes}
        mode_rows["automatic"] = {"rq1_status": "matched_only", "rq1_timing_by_match": None}
        fig = plot_rq1_timing_comparison({"repo": dict.fromkeys(self.modes, scan)}, {"repo": mode_rows})
        self.addCleanup(plt.close, fig)
        ax = fig.axes[0]
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        headings = ("After", "Same", "Before", "Unclear", "Mixed", "Unresolved", "Total")
        headers = [text for text in ax.texts if text.get_text() in headings]
        headers.sort(key=lambda text: text.get_position()[0])
        self.assertEqual(tuple(header.get_text() for header in headers), headings)
        legend_colors = {t.get_text(): t.get_color() for t in fig.legends[0].get_texts()}
        self.assertEqual(set(legend_colors), set(headings[:-1]))
        self.assertEqual(len(set(legend_colors.values())), 6)
        for header in headers[:-1]:
            self.assertEqual(header.get_color(), legend_colors[header.get_text()])
        self.assertNotIn(headers[-1].get_color(), legend_colors.values())
        self.assertEqual(headers[-1].get_color(), "#273440")
        for left, right in zip(headers, headers[1:]):
            self.assertLess(left.get_window_extent(renderer).x1, right.get_window_extent(renderer).x0)

        labels = tuple(RepoTestAnalysis.MATCH_LABELS.values())
        for idx, y in enumerate(ax.get_yticks()):
            mode = self.modes[idx // len(labels)]
            status = labels[idx % len(labels)]
            row_text = {text.get_position()[0]: text for text in ax.texts if text.get_position()[1] == y}
            values = mode_rows[mode]["rq1_timing_by_match"]
            for header in headers:
                name = header.get_text()
                cell = row_text.get(header.get_position()[0])
                with self.subTest(mode=mode, status=status, timing=name):
                    if values is None:
                        self.assertTrue(cell is None or cell.get_text() in {"—", "N/A"})
                        continue
                    expected = sum(values[status].values()) if name == "Total" else values[status][name]
                    self.assertIsNotNone(cell)
                    self.assertEqual(cell.get_text(), f"{expected:,}")
                    self.assertEqual(cell.get_color(), header.get_color())
                    if name == "Before":
                        self.assertEqual(cell.get_fontweight(), "bold")
                        self.assertEqual(cell.get_color(), "#1565C0")
