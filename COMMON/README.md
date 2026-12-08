# Shared analysis modules

| File / Folder | Contents |
| --- | --- |
| [`wilson/`](wilson/README.md) | Wilson's RQ1 analysis for Airflow and Beam, organized in the `RQ1Analysis` class in `rq1_pilot.py`. |
| [`repo_scope.py`](repo_scope.py) | Declarative per-repository scoping (`RepoScope`), Python package-root mapping, and test-stem normalization (`test_*`, `*_test`, `*_tests`). |
| [`ast_linker.py`](ast_linker.py) | Batch `git archive` source loader, static Python `ast` import & `__init__.py` re-export resolver (`ASTLinker`), 1-to-many disambiguation, and filename-vs-AST cross-validation. |

Existing commands:
- `uv run --locked python COMMON/rq1_pilot.py` opens Wilson's analysis.
- `uv run --locked python -m RZ.scripts.rq1_ast --repo apache-superset --repo apache-spark` runs the scoped + AST-augmented RQ1 pipeline using `COMMON/repo_scope.py` and `COMMON/ast_linker.py`.
