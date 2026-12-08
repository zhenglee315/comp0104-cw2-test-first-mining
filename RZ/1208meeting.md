# 1208 小组会议 · RZ 工作进度

> 本文档位于 `RZ/`。以 `RZ/`、`COMMON/`、`Vic/`、`data/` 开头的路径相对 repo 根目录；其余路径相对 `RZ/`。命令仍从 repo 根目录运行。

## 30 秒版

> 我们负责 Superset 和 Spark 的 RQ1：看 Python 测试文件和它测的模块，在 Git 历史里谁先出现。agy 停工前已经把代码和全量运行做完了；我接手后确认全量运行成功（1,900 个测试文件，所有配对都追溯完）、8 个单元测试全过，并把结果表、复现说明和 AI 使用记录整理进了 `RZ/`。现在代码在 `RZ-mined` 分支，已 commit；`main` 保留给后面开 PR。

---

## 1. 我们到底在研究什么

一句话：**一个测试文件和它测的模块，在 Git 里谁先被创建？**

三种主要结果：

- **Before**：测试文件先出现，模块后出现
- **Same**：同一个 commit 同时加了测试和模块
- **After**：模块先出现，测试后出现

另外还有：

- **Unclear**：两个 commit 在并行的分支上，谁也不是谁的祖先
- **History unresolved**：Git 历史里找不到可靠的“第一次出现”，比如改名、合并、删了又重建

**很重要的一点**：这只反映“文件在 Git 里第一次出现的时间”，不等于“开发者先写测试再写代码”，也不代表测试真的运行过。这个限制报告里要写清楚。

---

## 2. agy 停工前做了什么

它做了四块：

1. **圈范围**
   - Superset：1,065 个单元测试，1,085 个生产模块
   - Spark：835 个测试，324 个模块
   - 排除了 migrations、examples、integration tests、Spark 的 testing helpers 等

2. **写配对代码**
   - 文件名规则：`same_name`、`name_as_path`、`drop_last_word`
   - **AST 规则**：读测试代码里的 `import`，判断它实际导入了哪个模块，而不是只看文件名像不像
   - 处理一个测试 import 多个模块的情况（能唯一确定就匹配，否则标成 `Ambiguous`，不硬猜）
   - 做 **filename vs AST 交叉验证**：两种方法并排记录，看它们是否一致

3. **先跑 Top-20 pilot，再跑全量**
   - pilot 时人工发现一个跨包误配：`test_connect_basic.py` 被文件名规则连到了完全不相关的 `errors/exceptions/connect.py`
   - 收紧规则，要求目录镜像对齐，并补了回归测试
   - 然后跑全量：**1,900 条记录**（1,065 + 835），所有配对都追溯完成

4. **写初版文档**
   - `SUMMARY.md`、`VALIDATION.md`、`README.md`
   - 然后 Antigravity 额度耗尽，停在没有 `git commit` 的状态

---

## 3. 我接手后确认了什么

- 全量运行：**exit 0，6 分 22 秒**，Superset `834/834`、Spark `347/347` 全部追溯完成
- 单元测试：**8 个全部通过**（交接时重新跑过）
- 三个 CSV 各 **1,900 行**，按仓库/状态/规则/timing 重算，和 `SUMMARY.md` 一致
- PII 扫描：没有贡献者姓名、邮箱或 handle
- 补了交付物：
  - `REPORT_MATERIAL.md`：只含事实和表格，给你们写报告用
  - `AI_USAGE.md`：RZ 自己的 AI Usage 披露，包括 agy 额度耗尽后迁移到开源模型的经过
  - `RUN_LOG.md`：全量运行和单测的原始输出
  - 更新 `README.md` 和 `VALIDATION.md`，补复现命令、版本、验证结果
- 提交在 `RZ-mined`（核心提交 `5b0f2ce`）；`main` 保留给后面开 PR。

---

## 4. 结果怎么读（关键数字）

| 仓库 | 配对成功 | Before | Same | After | Unclear | 历史未解决 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Superset | 834/1,065（78.3%） | 6（0.8%） | 311（39.5%） | 471（59.8%） | 0 | 46 |
| Spark | 347/835（41.6%） | 4（1.4%） | 45（15.2%） | 247（83.4%） | 0 | 51 |

可以这样讲：

- **能判定的配对里，After 是大多数**：模块先存在，测试后来加。
- **Before 很少**：Superset 0.8%，Spark 1.4%。
- **Same 不少，但要小心解释**：两个仓库都用 squash merge，一个 PR 里的多个 commit 被压成一个，所以同一个 PR 里先写测试还是先写代码，在 `master` 历史里看起来都是 Same。
- **Unclear 都是 0**：这次的数据里没有出现两条并行分支互相不可比的情况。

### 三个必须提醒小组的“坑”

1. **Before 不能直接当成 test-first 证据**
   我人工看了全部 10 个 Before 案例：
   - 有些是文件名误配（比如跨子包同名文件）
   - 有些是“老测试文件后来 import 了新模块”，不是“先写测试再写模块”
   所以 Before 的真实含义要具体案例具体看。

2. **文件名匹配不可靠，AST 有用**
   - 纯文件名覆盖率：Superset 55.1%，Spark 14.5%
   - 加上 AST 后：Superset 78.3%，Spark 41.6%
   - 但在文件名匹配成功的案例里，AST 判为冲突的比例：Superset 11.1%，Spark 32.2%
   - 说明“只看文件名”会误配；AST 能救回一部分，也能标出可疑匹配

3. **当前 hybrid 是“文件名优先，AST 补漏”**
   所以 AST 标出的 Conflict 还没有自动改掉，只是记录在 `cross_validation.csv` 里供人工判断。这是明天可以讨论的一个方法选择。

另外 Spark 的配对率低，很大原因是很多 Connect 测试是通过 `*TestsMixin` 继承基类测试，而不是直接 import 生产模块；静态 AST 看不到这种间接关系。

---

## 5. 交付物在哪

- 报告素材：`REPORT_MATERIAL.md`
- 结果目录：`results/rq1-ast-full/apache-superset-and-apache-spark/`
  - `SUMMARY.md`、`VALIDATION.md`、`RUN_LOG.md`
  - `links.csv`、`pairs.csv`、`cross_validation.csv`
  - `pairing.png`、`timing.png`
- AI 使用记录：`AI_USAGE.md`（RZ 自己的部分）
- 复现说明：`README.md`

---

## 6. 明天可以拿来讨论的点

1. 最终结果用 **filename-first** 还是 **AST-first**？现在 Conflict 只是记录，没有纠正。
2. Before 里的误配要不要人工清掉，还是保留并在报告里说明？
3. Same 被 squash merge 放大，要不要像 Vic 的 PyIceberg 那样，用 GitHub 的 PR refs 看 PR 内部的真实顺序？
4. Superset 的 examples / superset-core 要不要纳入？现在排除了，口径要在报告里写清楚。
5. 怎么和 Airflow、Beam、PyIceberg 的结果合并展示？
6. `RZ-mined` 什么时候 push / 开 PR；`main` 已经保留好了。

---

## 7. 一句话分享稿

> “Superset 和 Spark 的全量挖掘已经跑完并验证：1,900 个测试文件，Superset 78.3% 能配对，Spark 41.6%；可判定的配对里 After 占多数，Before 很少，Same 受 squash merge 影响需要谨慎解释；文件名匹配有明显误配，AST 交叉验证能提升覆盖并标出可疑案例。代码和结果在 `RZ-mined` 分支，文档和复现说明已补齐。”

---

## 8. 复跑核对（Wilson / Vic）

用同一套 locked `uv` 环境、同一批 pinned commit，复跑了仓库里已有的结果：

| 负责人 | 仓库 | 复跑情况 | 与仓库保存结果的差异 |
| --- | --- | --- | --- |
| Wilson | Apache Airflow + Apache Beam | exit `0`；820 条记录；Airflow `302/302`、Beam `308/308` 全部追溯完成 | `links.csv`、`pairs.csv`、`SUMMARY.md` **完全一致**；只有 `pairing.png` / `timing.png` 的像素不同，原因是绘图环境/字体渲染，图表的标题、标签、配色和底层数据都没有变 |
| Vic | PyIceberg @ `c7f78348` | exit `0`；76 个配对；18 个 PR 的内部顺序 | `links.csv`、`history.csv`、`commits.csv`、`pairs.csv` **逐行完全一致**；`repo_info.csv` 用 git 重算也一致 |
| Vic（trial） | Airflow @ `3d1c114` | 只复跑了链接步骤 | 462 条 `links.csv` **完全一致**（使用默认 `test_*.py` pattern）。完整 history/pairs 未重跑：这份 trial 没有 README/SUMMARY，而且需要完整 Airflow clone + 43k commits 的 rename 扫描；如果小组需要，可以再单独跑 |

复跑命令：

```bash
# Wilson
uv run --locked python -m COMMON.wilson.rq1_pilot --repo apache-airflow --repo apache-beam

# Vic PyIceberg
uv run --locked python Vic/scripts/mine.py \
  --repo data/apache-iceberg-python/upstream.git \
  --src pyiceberg --tests tests --pattern 'test_*.py' '*_test.py' \
  --exclude tests/integration tests/benchmark tests/notebooks \
  --copied-until b44b00a9 --pr-order
```

结论：**Wilson 和 Vic 的主结果都可以在当前环境复现，数据结果没有差异**。Airflow/Beam/Iceberg 的 upstream clone 只用于复跑，已被 `.gitignore` 排除，不会进入提交。

---

## 9. 如何排除 scope 外的测试（Superset / Spark）

不是跑完再过滤，而是在建索引时就用 `COMMON/repo_scope.py` 的 `RepoScope` 做路径级筛选；`RZ/scripts/rq1_ast.py` 的 `_index_python_files()` 调用 `scope.test_stem()` / `scope.is_production_module()`，把每个路径分到测试或生产模块，分不进去的直接不进入配对。

### 9.1 三层筛选

1. **只扫描指定根目录**
   - Superset：`test_roots=("tests/unit_tests/",)`，`module_roots=("superset/",)`
   - Spark：`test_roots=("python/pyspark/",)`，`module_roots=("python/pyspark/",)`，并要求路径里出现 `tests` 目录（`require_test_dir_marker=True`、`test_dir_markers=frozenset({"tests"})`）
   - 因此 `tests/integration_tests/`、`tests/testcontainers/`、`dev/prmerge/tests/`、`examples/` 等根本不在根里

2. **前缀排除 + 目录名排除**
   - `RepoScope.is_excluded()` 同时检查 `excluded_prefixes` 和 `DEFAULT_EXCLUDED_DIRS`，只看目录段，不看文件名
   - Superset：排除 `superset/migrations/`、`tests/unit_tests/migrations/`
   - Spark：排除 `python/pyspark/testing/`（含 `testing/tests/`）
   - `DEFAULT_EXCLUDED_DIRS` 包括 docs、example(s)、fixture(s)、integration(_tests)、test_data/testdata、testcontainers、example_data、e2e_extensions、mypy_fixtures 等

3. **命名规则 + test/production 分离**
   - Superset：`test_*.py`、`*_test.py`、`*_tests.py`
   - Spark：只认 `test_*.py`
   - `test_stem()` 对 `__init__.py`、`conftest.py` 和非测试命名返回 `None`
   - `is_production_module()` 排除测试目录里的文件；因此 `superset/cli/test_db.py` 等生产文件不会被误当成测试

### 9.2 为什么还要排除 examples

- Superset：`tests/unit_tests/examples/` 的 3 个测试 + `superset/examples/` 的 8 个模块 → 候选 1,068/1,093 变成最终 **1,065/1,085**
- Spark：`python/pyspark/testing/tests/` 的 8 个测试 → 843 个 `test_*.py` 变成最终 **835**
- 这不是数字矛盾，而是 `ANALYSIS.md` 的“候选数”和 `RZ/README.md` 的“最终 scope”区别

### 9.3 AST 阶段也只看 scope 内源码

`archive_roots`：

- Superset：`("superset", "tests/unit_tests")`
- Spark：`("python/pyspark",)`

所以被排除的目录连 AST 都不会解析，避免 test-helper 污染。

一句话：**根目录先圈死，前缀/目录名兜底，命名规则分类，生产模块池单独维护**。这是纯路径规则，不依赖运行测试；代价是如果测试被放到非约定目录就会漏掉，这一点已作为 limitation 写在 `ANALYSIS.md` / `VALIDATION.md`。

