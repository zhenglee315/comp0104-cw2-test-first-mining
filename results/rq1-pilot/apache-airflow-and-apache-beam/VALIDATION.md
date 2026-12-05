# RQ1 pilot validation

## Pairing checks at the pinned snapshots

The five highest-ranked matched tests in each repository were inspected for imports, assertions or routes that support the current file pairing. The [summary](SUMMARY.md) gives the snapshot SHAs. This review checks the relationship at those snapshots. A test can exercise several modules or change what it covers over time.

| Repository | Test | Matched module | Source evidence |
| --- | --- | --- | --- |
| Airflow | `models/test_taskinstance.py` | `models/taskinstance.py` | Imports `TaskInstance` and asserts task instance state. |
| Airflow | `public/test_task_instances.py` | `public/task_instances.py` | Calls the task instances endpoint registered by the module. |
| Airflow | `models/test_dagrun.py` | `models/dagrun.py` | Imports `DagRun` and checks its state. |
| Airflow | `models/test_dag.py` | `models/dag.py` | Imports `DagModel` and checks persisted DAG IDs. |
| Airflow | `public/test_dag_run.py` | `public/dag_run.py` | Imports `clear_dag_runs` and exercises the DAG-run endpoint. |
| Beam | `transforms/ptransform_test.py` | `transforms/ptransform.py` | Imports `PTransform` and asserts its representation. |
| Beam | `dataframe/frames_test.py` | `dataframe/frames.py` | Imports `frames` and checks `DeferredSeries` behaviour. |
| Beam | `pipeline_test.py` | `pipeline.py` | Imports `Pipeline` and asserts pipeline output. |
| Beam | `runners/dataflow/internal/apiclient_test.py` | `runners/dataflow/internal/apiclient.py` | Uses the client module and checks the worker network in an environment. |
| Beam | `runners/dataflow/dataflow_runner_test.py` | `runners/dataflow/dataflow_runner.py` | Imports runner symbols and checks `DataflowPipelineResult` states. |

## Cases that affect interpretation

- **Airflow pairing missed by filename.** The top-ranked test, `jobs/test_scheduler_job.py`, has 228 commits touching its current path. It imports `airflow.jobs.scheduler_job_runner` and exercises the scheduler. The stem rule marks it `Unmatched` because the production module uses the extra `_runner` suffix.
- **Airflow `Same` from a file split.** Commit `6970b23396` split models out of `models.py` and added the separate DAG, DAG run and task instance test and production files in the same commit. The timing describes the introductions of these split files. The corresponding behaviour can predate the split.
- **Beam `Same` from the initial push.** Several pairs trace back to `9d0079f472`, labelled `Initial push.` The observed Git history places the files together at that point. Their earlier development order is unavailable in this repository history.
- **Beam's one `Before` is a file-level signal.** Commit `812cbec020` added `flink_runner_test.py` for running Python on Flink through `PortableRunner` and a Flink job server. Its descendant `e8a2de8266` added the Python `flink_runner.py` module. The initial test exercises Flink-backed execution. Its source does not establish that it was written for the later Python `FlinkRunner` module.

The [CSV](pairs.csv) keeps the automated labels so the pilot can be reproduced and checked against these cases.
