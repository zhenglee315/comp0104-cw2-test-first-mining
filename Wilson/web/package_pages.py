"""Build a GitHub Pages artifact containing only the Wilson research website.

The committed web/data.js and web/flow_data.js preserve the results and provenance
of the actual analysis run. Do not re-run the analysis or infer figure freshness
from Git checkout timestamps. Validate the snapshots, copy only their referenced
public assets, and link implementation references to the exact GitHub revision.
"""

from __future__ import annotations

import argparse
from html.parser import HTMLParser
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
import shutil
from urllib.parse import quote

if __package__:
    from .update_data import (_archives, _legacy_census, _legacy_chart_data, _load_legacy_census,
                              _read_summary)
else:
    from update_data import (_archives, _legacy_census, _legacy_chart_data, _load_legacy_census,
                             _read_summary)

WILSON_DIR = Path(__file__).resolve().parents[1]
_BOOTSTRAP_NOTICES = ("web/vendor/bootstrap/LICENSE", "web/vendor/bootstrap/VERSION.txt")
_SOURCE_PATH = r"(?:\.agent|\.\./[^\s\"'<>?#]+\.(?:py|md)|(?:scripts|tests)/[^\s\"'<>?#]+\.py)"
_SOURCE_LINK = re.compile(r'(?P<start>href="|\[")(?P<path>' + _SOURCE_PATH + r')(?P<end>")')


class _AssetParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.assets = set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        path = attrs.get("src") if tag == "script" else attrs.get("href") if tag == "link" else None
        if path:
            self.assets.add(path)


def _artifact_path(relative, prefix, suffix=None):
    if not isinstance(relative, str):
        raise ValueError("Invalid artifact path.")
    parts = relative.split("/")
    path = PurePosixPath(relative)
    if ("\\" in relative or path.is_absolute() or len(parts) < 2 or parts[0] != prefix
            or any(not part or part.startswith(".") for part in parts)
            or (suffix is not None and path.suffix != suffix)):
        raise ValueError(f"Unsafe or unexpected artifact path: {relative!r}")
    return path


def _file(root, relative):
    path = root / relative
    if not path.is_file() or path.resolve() != path:
        raise ValueError(f"Missing or symlinked website dependency: {relative}.")
    return path


def _snapshot(path, assignment):
    text = path.read_text(encoding="utf-8").strip()
    prefix = f"window.{assignment} = "
    if not text.startswith(prefix) or not text.endswith(";"):
        raise ValueError(f"Invalid generated snapshot: {path.name}.")
    result = json.loads(text[len(prefix):-1])
    if not isinstance(result, dict):
        raise ValueError(f"Invalid generated snapshot: {path.name}.")
    return result


def _reports(wilson, snapshot):
    """Follow the generated manifest; never copy all of results/ indiscriminately."""
    archives, partial, _, files = _archives(wilson, strict=True)
    accounted = set()
    datasets = snapshot["datasets"]
    if archives != [dataset for dataset in datasets if dataset.get("archive")] or partial != snapshot.get("partialRuns", []):
        raise ValueError("Archive index differs from data.js. Run python3 Wilson/web/update_data.py before committing.")
    census = _load_legacy_census(wilson)
    seen_sidecar = False
    for dataset in datasets:
        if dataset.get("archive"):
            continue
        source = dataset["source"]
        relative = _artifact_path(source, "results", ".csv")
        if relative.name != "summary.csv":
            raise ValueError(f"Unexpected summary path: {source}.")
        rows, basis, languages = _read_summary(_file(wilson, relative))
        if (rows != dataset["rows"] or basis != dataset["targetBasis"] or languages != dataset["languages"]):
            raise ValueError(f"{source} differs from data.js. Run python3 Wilson/web/update_data.py before committing.")
        files.add(source)
        accounted.add(source)
        # Generated browser charts must still be the exact validated CSV
        # projection (or an independently measured, revision-matched census).
        expected_data = _legacy_chart_data(rows)
        census_probe = {**dataset, "figures": [{"id": "languages"}]}
        _legacy_census(census_probe, census, wilson)
        expected_census = census_probe["figures"][0]
        for figure in dataset["figures"]:
            if figure["id"] == "languages":
                if (figure.get("data") != expected_census.get("data")
                        or figure.get("dataSource") != expected_census.get("dataSource")):
                    raise ValueError("Legacy language census differs from data.js. Refresh the saved report before committing.")
                if figure.get("dataSource"):
                    seen_sidecar = True
            elif figure.get("data") != expected_data.get(figure["id"]):
                raise ValueError("Summary chart data differs from data.js. Refresh the saved report before committing.")
        if dataset.get("pairsSource"):
            pair = _artifact_path(dataset["pairsSource"], "results", ".csv")
            if pair.name != "pairs.csv" or pair.parent != relative.parent:
                raise ValueError(f"Unexpected pair report path: {pair}.")
            _file(wilson, pair)
            # Detailed per-pair mining data stays in the private workspace.
    if seen_sidecar:
        files.add("web/data/legacy_census.json")
    for item in snapshot.get("duplicatedLegacyReports", []):
        relative = _artifact_path(item["source"], "results", ".csv")
        archive = next((dataset for dataset in archives if dataset["runId"] == item.get("runId")), None)
        if relative.name != "summary.csv" or archive is None:
            raise ValueError("Invalid legacy report archive alias.")
        # The conventional results copy is replaceable and is not a published
        # source once its immutable archive has been validated. A checkout may
        # omit it or still contain a previous committed copy at the same path.
        # Never package or require synchronizing that unused duplicate.
        accounted.add(str(relative))
    accounted.update(item["source"] for item in snapshot.get("ignoredReports", []))
    for path in (wilson / "results").rglob("summary.csv"):
        relative = path.relative_to(wilson).as_posix()
        if relative not in accounted:
            raise ValueError(f"{relative} is not recorded in data.js. Refresh the saved report before committing.")

    for manifest in [*datasets, *partial, snapshot["configured"]]:
        for figure in manifest["figures"]:
            if not figure.get("available"):
                continue
            if isinstance(figure.get("src"), str) and figure["src"].startswith("web/data/"):
                if figure["src"] not in files:
                    raise ValueError("Unverified archive figure reference in data.js.")
                if not any(figure == saved for run in [*archives, *partial] for saved in run["figures"]):
                    raise ValueError("Archive figure differs from its verified manifest.")
                continue
            relative = _artifact_path(figure["src"], "results", ".png")
            path = _file(wilson, relative)
            if relative.name not in {"repository_language_composition.png", "test_file_counts.png",
                                      "folder_exclusion_counts.png", "test_file_exclusion_counts.png",
                                      "rq1_matching_by_exclusion_mode.png", "rq1_timing_by_exclusion_mode.png"}:
                raise ValueError(f"Unexpected figure: {relative}.")
            if path.stat().st_size != figure["size"]:
                raise ValueError(f"{relative} differs from data.js. Refresh the saved report before committing.")
            files.add(str(relative))
    return files


def _public_data_projection(data):
    """Do not create download links to optional detailed pair evidence on Pages."""
    # The private archive remains byte-for-byte intact. Aggregate and chart
    # data, run IDs and timestamps are identical in the hosted projection.
    changed = False
    for dataset in [*data["datasets"], *data.get("partialRuns", [])]:
        if "pairsSource" in dataset:
            del dataset["pairsSource"]
            dataset["pairsLocalOnly"] = True
            changed = True
    if not changed:
        return None
    import hashlib
    canonical = json.dumps({key: value for key, value in data.items() if key not in {"digest", "generatedAt"}},
                           ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":"))
    data["digest"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return "window.RQ1_DATA = " + json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(",", ":")) + ";\n"


def _rewrite_source_links(text, wilson, repository, revision):
    """Keep references clickable without publishing repository source in Pages."""
    def replace(match):
        relative = posixpath.normpath("Wilson/" + match["path"])
        if relative.startswith("../") or relative.startswith("/"):
            raise ValueError(f"Source link escapes the repository: {match['path']}.")
        _file(wilson.parent, relative)
        url = f"https://github.com/{repository}/blob/{revision}/{quote(relative, safe='/')}"
        return match["start"] + url + match["end"]
    return _SOURCE_LINK.sub(replace, text)


def package_pages(output_dir, *, repository, revision, wilson_dir=WILSON_DIR):
    """Return the artifact's relative file paths after validating all dependencies."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise ValueError("Expected a GitHub owner/repository slug.")
    if not re.fullmatch(r"[a-fA-F0-9]{40}|[a-fA-F0-9]{64}", revision):
        raise ValueError("Expected the complete published commit SHA.")
    wilson = Path(wilson_dir).resolve()
    output = Path(output_dir).resolve()
    if output == wilson.parent or output.is_relative_to(wilson):
        raise ValueError("Use a separate output directory, not the repository root or Wilson.")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("The artifact output directory must be empty.")

    index = _file(wilson, "index.html").read_text(encoding="utf-8")
    parser = _AssetParser()
    parser.feed(index)
    assets = parser.assets | set(_BOOTSTRAP_NOTICES)
    for asset in assets:
        relative = _artifact_path(asset, "web")
        if relative.suffix not in {".js", ".css"} and asset not in {*_BOOTSTRAP_NOTICES, "web/favicon.svg"}:
            raise ValueError(f"Unexpected static dependency: {asset}.")
        _file(wilson, relative)
    for required in ("web/data.js", "web/flow_data.js"):
        if required not in assets:
            raise ValueError(f"Missing snapshot script in index.html: {required}.")
    data = _snapshot(_file(wilson, "web/data.js"), "RQ1_DATA")
    _snapshot(_file(wilson, "web/flow_data.js"), "RQ1_FLOW_DATA")
    reports = _reports(wilson, data)

    # Validate and rewrite all authored link references before creating an output.
    rewritten = {"index.html": _rewrite_source_links(index, wilson, repository, revision)}
    public_data = _public_data_projection(data)
    if public_data is not None:
        rewritten["web/data.js"] = public_data
    for asset in assets - {"web/data.js", "web/flow_data.js"}:
        if asset.endswith(".js") and not asset.startswith("web/vendor/"):
            rewritten[asset] = _rewrite_source_links((wilson / asset).read_text(encoding="utf-8"),
                                                      wilson, repository, revision)

    output.mkdir(parents=True, exist_ok=True)
    for relative in sorted(assets | reports | {"index.html"}):
        dest = output / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        if relative in rewritten:
            dest.write_text(rewritten[relative], encoding="utf-8")
        else:
            shutil.copyfile(wilson / relative, dest)
    (output / ".nojekyll").touch()
    return sorted(assets | reports | {"index.html", ".nojekyll"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repository", required=True, help="GitHub owner/repository")
    parser.add_argument("--revision", required=True, help="Complete commit SHA")
    args = parser.parse_args()
    try:
        files = package_pages(args.output, repository=args.repository, revision=args.revision)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"Cannot package Wilson Pages: {exc}\n")
    print(f"Packaged {len(files)} files in {args.output}:")
    for file in files:
        print(f"  {file}")


if __name__ == "__main__":
    main()
