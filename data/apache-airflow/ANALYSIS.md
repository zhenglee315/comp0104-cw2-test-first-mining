# Apache Airflow Git history

Snapshot acquired on 5 December 2026 from [apache/airflow](https://github.com/apache/airflow).
The default branch is `main` at `3d1c11431dd33273b5971e257d51225fd2dbf4f2`.

## Snapshot summary

| Measure | Count or date range |
| --- | ---: |
| Fetched branch tips | 247 |
| Fetched tags | 10,908 |
| Commits reachable from the default tip | 43,674 |
| Unique commits reachable from all branches | 61,529 |
| Unique commits reachable from all branches and tags | 62,302 |
| Extra commits reachable only when tags are included | 773 |
| Default-branch merge commits | 1,116 (2.56%) |
| Commits on the default tip's first-parent chain | 41,567 |
| Root commits reachable from the default tip | 1 |
| Default history committer times (UTC) | 2014-10-06 21:29:38 to 2026-12-05 17:13:46 |

## Commits by year

Years use the recorded committer timestamp converted to UTC. Each column counts a commit once within its own scope. The merge column is a subset of the default column. 2026 covers only the snapshot available on 5 December.

| Year (UTC) | `main` ancestry | Merges in `main` ancestry | All branches | All branches and tags |
| ---: | ---: | ---: | ---: | ---: |
| 2014 | 214 | 69 | 214 | 214 |
| 2015 | 2,080 | 549 | 2,080 | 2,084 |
| 2016 | 1,339 | 375 | 1,339 | 1,364 |
| 2017 | 771 | 82 | 1,090 | 1,121 |
| 2018 | 1,295 | 40 | 1,497 | 1,500 |
| 2019 | 1,986 | 1 | 3,467 | 3,547 |
| 2020 | 3,571 | 0 | 4,920 | 5,167 |
| 2021 | 3,361 | 0 | 4,872 | 4,887 |
| 2022 | 3,832 | 0 | 5,505 | 5,562 |
| 2023 | 4,159 | 0 | 6,208 | 6,213 |
| 2024 | 4,857 | 0 | 6,551 | 6,567 |
| 2025 | 7,583 | 0 | 10,370 | 10,553 |
| 2026 | 8,626 | 0 | 13,416 | 13,523 |
| **Total** | **43,674** | **1,116** | **61,529** | **62,302** |

## Notes for selecting an analysis range

- The biggest annual gap between the default ancestry and all refs is 2026, with 8,626 commits on the default ancestry and 13,523 across branches and tags. `constraints-main` contributes 436 of the 4,897 additional commits that year. It has 3,322 commits outside the default ancestry over the full snapshot.
- The default ancestry has no multi-parent commits from 2020 through the snapshot. A squash or rebase can leave a single-parent commit, so the merge count measures the recorded graph structure.
- The pinned tree has production modules under `airflow-core/src/airflow/` and tests under `airflow-core/tests/`. The root also has a separate `providers/` tree. Check historical layouts before using these paths to filter older commits.
- Use the commit graph to establish before or after for a test-to-production pair. UTC years describe activity volume. Commits on separate lines of ancestry can be incomparable, and a rename can look like a file addition unless the history is traced.

## Reachable commits by branch

The counts include the tip itself and all its ancestors through every parent. Histories overlap, so adding the rows would count shared commits repeatedly. The last two columns count the portions of the two histories that are exclusive to each tip.

| Branch | Snapshot tip SHA | Reachable commits | Only in this branch vs `main` | Only in `main` vs this branch |
| --- | --- | ---: | ---: | ---: |
| `main` | `3d1c11431dd33273b5971e257d51225fd2dbf4f2` | 43,674 | 0 | 0 |
| `3.1.4-patch` | `5dd0bc37c46076363ce60203f3745eb42e8f6339` | 33,524 | 711 | 10,861 |
| `3.1.5-docs` | `a4a2a74bf59a7f34d7f4116768f795712711d5ea` | 33,539 | 726 | 10,861 |
| `3.1.7-docs` | `895dbbe98bcb5e14bfb1fd3e55918c6d45e912da` | 33,827 | 1,014 | 10,861 |
| `3.1.8-docs` | `62cbb86cff840b54202eaf1fc431232b65126514` | 33,999 | 1,186 | 10,861 |
| `3.2.0-docs` | `4fd1d5c9a1bb10a68f21c9baafa729d46cb42bf9` | 37,061 | 90 | 6,703 |
| `3.2.1-docs` | `e53b8153222926f72d32f0c1d230d8936d9c3a75` | 37,188 | 217 | 6,703 |
| `3.3.0-docs` | `c0d12a11d5bd80798750547ab8b7b3cd8c4c80f3` | 39,275 | 44 | 4,443 |
| `add-openlineage-config-spark-submit` | `bdac9ba75ac4824b5b95a442d7ec43c7475c5429` | 28,876 | 2 | 14,800 |
| `add-pr-template-instructions-for-agents` | `6203a54a092eb895c13ef0285aa3829b8e35fdcb` | 36,195 | 1 | 7,480 |
| `aip-125/03-inbound-delivery-table` | `882d006d9c2b5c01e0660eca8187af09a361fa66` | 42,299 | 3 | 1,378 |
| `aip-125/05-discover-webhook-sources` | `e3e3017dd8dc249b0e3bc5dd580ec993b9bad512` | 42,301 | 5 | 1,378 |
| `aip-125/07-webhooks-app-pipeline` | `9534429170309cbc10f7d6a78a167b78efd5597a` | 42,303 | 7 | 1,378 |
| `aip-125/10-deliveries-api` | `4f8d4164926875b125d764a6ebe1a73b53a31af0` | 42,306 | 10 | 1,378 |
| `aip-125/13-webhook-naming-shared` | `ea00bcb645fc9276c3606d3f7884b4cf1f3ff41d` | 42,309 | 13 | 1,378 |
| `aip-125/14-sdk-webhook-topic` | `d0d40e5fae8bca8e4a5427c90d56d1eb0f398fef` | 42,310 | 14 | 1,378 |
| `aip-125/17-asset-event-webhook-source` | `3e98123d9c71d4710d3f5265cef83346fa05e5bf` | 42,313 | 17 | 1,378 |
| `aip-125/18-serve-webhooks-app` | `5c2345d1058e66c262597f83863604d4a06300c2` | 42,315 | 19 | 1,378 |
| `aip-125/25-register-wait-route` | `1544e3761a484366816f21352e39829b4b0d2822` | 42,321 | 25 | 1,378 |
| `aip-125/27-delivery-resume` | `38f637b276baa51d77bfb2f692b82775f1a9ec74` | 42,323 | 27 | 1,378 |
| `aip-125/30-wait-operator` | `5376611e8bba76774c6280e91ca1a661684eab31` | 42,326 | 30 | 1,378 |
| `aip99-crewai` | `6c982c8f3ea717ca4583dd41c93c775523044245` | 38,449 | 4 | 5,229 |
| `airflow-ctl/v0-1-stable` | `ec86fdb5bb1db63ee2282da7503f4985f1e38e22` | 37,286 | 315 | 6,703 |
| `airflow-ctl/v0-1-test` | `94fb73dc81dad3b647944e04509d30928fceaefb` | 37,296 | 325 | 6,703 |
| `asset-event-extra` | `5fb613a9645bd1073a4fe8d2430de90802eb4ba5` | 28,808 | 1 | 14,867 |
| `back-62053` | `8898c26004e095e6c5cf197141bef85b64aa39a3` | 33,969 | 1,156 | 10,861 |
| `backport-05d86b2-v3-4-test` | `c9c6ec2a4b2e6121e760b8908f6a0736cdec2529` | 42,437 | 445 | 1,682 |
| `backport-42ac710-v3-4-test` | `17e8bb6beecda78196e26106bc623e354460f5c7` | 42,546 | 554 | 1,682 |
| `backport-46321fb-v3-4-test` | `2a97bc6b4705b72f02edb7be8a2653a6f2e68f9d` | 42,437 | 445 | 1,682 |
| `backport-494f65e-v3-4-test` | `d9fb8d8eb07bfb03083e5cff5fe50c7d458ce90c` | 42,390 | 398 | 1,682 |
| `backport-75073-chart/v1-2x-test` | `2a10cb4d539c165b1b467b1a04cd92c1322857e6` | 37,148 | 119 | 6,645 |
| `backport-8693c08-v3-4-test` | `9c024435d2c0a93b97dd7475619638576f3a5367` | 42,437 | 445 | 1,682 |
| `backport-b394b88-v3-4-test` | `d95c8bc53292c40502fd7a337f2e05ea34b2b9df` | 42,369 | 377 | 1,682 |
| `backport-e263d4a-v3-4-test` | `e0426d20aa6afa3cf4842e32dc6ecbddbcfe0a80` | 42,536 | 544 | 1,682 |
| `backport-e74a735-v3-4-test` | `ad81c03bf08f92360f1d4a8696740db4076ece9f` | 42,483 | 491 | 1,682 |
| `beta-support-start-rc-process` | `86a75201759bb0d3d893ae51cbd0020d3253de11` | 39,092 | 0 | 4,582 |
| `bkp-64220` | `68279e6677d6f50db9742a0a97b6c3f1e220f095` | 37,171 | 200 | 6,703 |
| `bound-heartbeat-purge-batch` | `bd1eca3b9c485b4ce756b3c28763fdf3bca97798` | 42,193 | 3 | 1,484 |
| `breeze-shell-forward-ports` | `89fd4a09234d25a256cf78c30dfdcc6b569fd90b` | 41,981 | 1 | 1,694 |
| `brown-mnm-test` | `4ad62d59262029a65fde9d690308fd8223af6e4b` | 38,750 | 1 | 4,925 |
| `changes-3.1.8rc1` | `0f3cc0ac1bb507a0a0c3eb964268745cb0c8362f` | 33,995 | 1,182 | 10,861 |
| `changes318rc1` | `873559eb29615e618488a1d6c7362474edafb916` | 33,999 | 1,186 | 10,861 |
| `changes320rc1` | `37069948c093e4b6720ec4821ff0ed7d6c069935` | 37,053 | 82 | 6,703 |
| `chart/v1-2x-stable` | `ac0225eb8d80086cca3c959087a5f9a2b49d3021` | 37,108 | 79 | 6,645 |
| `chart/v1-2x-test` | `8ae42c2999e782fa96cbfe1c21ea46ed0eac9828` | 37,165 | 136 | 6,645 |
| `check-core-shim-targets-exist` | `22750260e71e4570ca4d0cfdbf0e1f27bfeca878` | 43,031 | 3 | 646 |
| `cherry-pick-65260` | `4e6c2dbede922d618d6097b8f9b5b17e490a3a66` | 37,239 | 268 | 6,703 |
| `ci-image-keyed-cache` | `018b9c04ead97b1178ebc14cf7f0750e29aaf9dd` | 43,195 | 4 | 483 |
| `ci-upgrade-1ebe16f3b1` | `40f85538a78de45ec9c299bf2c50a285f1b8d8ca` | 34,026 | 1,213 | 10,861 |
| `ci-upgrade-main` | `7fe60bb0949486f548e05947b770798fdd1f4641` | 43,669 | 1 | 6 |
| `ci-upgrade-v3-2-test` | `5ba039e814574ef0812d8fef277eb6cbc0a516df` | 37,583 | 612 | 6,703 |
| `ci-upgrade-v3-3-test` | `1b9c6900aef9d818c8493de0fedeac7ce37058d0` | 39,914 | 683 | 4,443 |
| `ci/v3-2-test/fix-ui-static-check` | `3011105dcce7b28aa118fbd1f1bab23c55255323` | 37,010 | 39 | 6,703 |
| `constraints-1-10` | `5a94e34938858ce2bb390ddf0fd16ddfd1312a9b` | 31 | 31 | 43,674 |
| `constraints-2-0` | `db5cbf208dbc7b150f645319b4a35becf926421d` | 112 | 112 | 43,674 |
| `constraints-2-1` | `6a0b26641f723d444298f07811e95d4369b1efe7` | 223 | 223 | 43,674 |
| `constraints-2-1-fixed` | `eb2b03cb212fb7c1c11260febb6dca59d2973750` | 225 | 225 | 43,674 |
| `constraints-2-10` | `c75509b6b37c3aee10237ab2beda2a132932a5a2` | 1,995 | 1,995 | 43,674 |
| `constraints-2-11` | `2cc7b7edecc0584eff33f57f3a5862749bc194ed` | 2,043 | 2,043 | 43,674 |
| `constraints-2-11-1-fix` | `4e8c79ad11c6c8d38f896e710a74a94e967067e0` | 2,028 | 2,028 | 43,674 |
| `constraints-2-2` | `2bdb3bfd857dee0be4c48d3abdac5f6a6f876e8d` | 331 | 331 | 43,674 |
| `constraints-2-2-2-fixed` | `67c26e85b94f18b3327b555499705bc71c8ebfb7` | 295 | 295 | 43,674 |
| `constraints-2-2-3-fixed` | `8a962740270a9ecf6b4f910173321b183e7adf4a` | 296 | 296 | 43,674 |
| `constraints-2-4` | `9209ce567d19647ed8fe6bad162f97fde4b02779` | 736 | 736 | 43,674 |
| `constraints-2-5` | `d1fde1549f010cab9e2411287e68031842e31a5a` | 819 | 819 | 43,674 |
| `constraints-2-5-2-fixed` | `7c8c7bb316d230f89e1adbdf8894447b49229ca8` | 815 | 815 | 43,674 |
| `constraints-2-6` | `72a6e07a21526c99b18eec8ff9105f1e098be3ce` | 1,080 | 1,080 | 43,674 |
| `constraints-2-7` | `a9c16469d5e6c2baa12a3bc7e7d1a7dfb997a70d` | 1,078 | 1,078 | 43,674 |
| `constraints-2-8` | `db4e87ae10c5fb0bdfb311b01f28f94fff9b2978` | 1,482 | 1,482 | 43,674 |
| `constraints-2-9` | `e4ebc27b4e1e0416652de5ddd429ddc241ad11ad` | 1,752 | 1,752 | 43,674 |
| `constraints-2.0.0-fix` | `14a18b7672bab6899f169f7e75545d566596dfc8` | 101 | 101 | 43,674 |
| `constraints-2.0.1-fix` | `087749ea6a54c72c2a30d1e2bd8e5010d66178b0` | 102 | 102 | 43,674 |
| `constraints-2.0.2-fix` | `f83f86f6f6493cd807bf3f0a38cddc0aba47efb5` | 112 | 112 | 43,674 |
| `constraints-2.1.0-fix` | `193d0de01592c523362d76a8fc0adfc0dfbe1d51` | 198 | 198 | 43,674 |
| `constraints-2.1.1-fix` | `610c36123341a35ff6ad11c0bf0804a88b485b94` | 200 | 200 | 43,674 |
| `constraints-2.1.2-fix` | `7259f86f5c3cff8cf847675a71339d9b63cea64e` | 202 | 202 | 43,674 |
| `constraints-2.1.3-fix` | `526d2dcca52f8b48fb714245bebcdab26d342aab` | 218 | 218 | 43,674 |
| `constraints-2.1.4-fix` | `96a52e8b34ff7aed0951c5fa0c46fae9efb24568` | 226 | 226 | 43,674 |
| `constraints-2.10.3rc2-fix` | `d03c3927cb52da279991c37450d9b41c581da8be` | 1,938 | 1,938 | 43,674 |
| `constraints-2.2.0-fix` | `edb5dc719dd752e66de7100a6582ab1974de869f` | 292 | 292 | 43,674 |
| `constraints-2.2.1-fix` | `9f8b49cc82f41a15182d988050e6151bd29122f3` | 292 | 292 | 43,674 |
| `constraints-2.2.2-fix` | `ecf8a3a6b31644dd7777dc2471160eeef4a25755` | 296 | 296 | 43,674 |
| `constraints-2.2.3-fix` | `2f05b9d2fbf300a59655c3b92e2022c29aeb5a5c` | 301 | 301 | 43,674 |
| `constraints-2.2.4-fix` | `be4330b578012a13bbfdcce7e04768ad13b7f08f` | 320 | 320 | 43,674 |
| `constraints-2.2.5-fix` | `acf5191da20a3d2ce8e73d44eb69ca3cfd314797` | 334 | 334 | 43,674 |
| `constraints-2.3.0-fix` | `089691f00989ecc7a0ea2855c7e6e89fa6fa7d86` | 574 | 574 | 43,674 |
| `constraints-2.3.0-fixed` | `bd07f2c70228c5d692b4521b8cd94afa83bab912` | 572 | 572 | 43,674 |
| `constraints-2.3.1-fix` | `5f51889a8f9e2069a79651269459de264a74e3e6` | 596 | 596 | 43,674 |
| `constraints-2.3.1-fixed` | `c1bd50270227da8a1a6878b303a4784b966d4f4f` | 594 | 594 | 43,674 |
| `constraints-2.3.2-fix` | `f1fcbd7f3964db29e71829d87e130c1ea8c0f9e0` | 606 | 606 | 43,674 |
| `constraints-2.3.2-fixed` | `d99621981df76ea86e0f3b731371328d93ba75e3` | 604 | 604 | 43,674 |
| `constraints-2.3.3-fix` | `3faf62a0f7272140ccc68033e1733102a09ed71c` | 612 | 612 | 43,674 |
| `constraints-2.3.4-fix` | `24884e984747fc1706d543de526f30a1fe0f28fe` | 619 | 619 | 43,674 |
| `constraints-2.4.0-fix` | `e838f30387da643497891ee0754b990f46ed45d0` | 729 | 729 | 43,674 |
| `constraints-2.4.1-fix` | `6e41133687ddb06e5ec403739ae26969253dfd36` | 733 | 733 | 43,674 |
| `constraints-2.4.2-fix` | `adbee631f3d9920ecf1af3d688a54818390b1bf4` | 736 | 736 | 43,674 |
| `constraints-2.4.3-fix` | `0ece21a46bbeac47d15f3e4f8925596f891d61ed` | 737 | 737 | 43,674 |
| `constraints-2.5.0-fix` | `8706129f2dbafc7084cec2bf074b2a35b38513ba` | 807 | 807 | 43,674 |
| `constraints-2.5.1-fix` | `4744ac5b2c8a8b195d85aa3d385246e95643b51d` | 813 | 813 | 43,674 |
| `constraints-2.5.2-fix` | `35c45c0da0445b1bb7556693d5b851fb5faf2542` | 817 | 817 | 43,674 |
| `constraints-2.5.3-fix` | `f4373eac419e4e88d2ecd38569c8cf58fdfb026c` | 820 | 820 | 43,674 |
| `constraints-2.6.0-fix` | `3fd5881ede24cc7df1b0538ce64f8c2b81c3b0a5` | 1,061 | 1,061 | 43,674 |
| `constraints-2.6.1-fix` | `efb79b43d490a2ba6903c43d2d8c1884b9995968` | 1,067 | 1,067 | 43,674 |
| `constraints-2.6.2-fix` | `1d54c54e29bdc9b6724d20c72d69da153aecf0d6` | 1,075 | 1,075 | 43,674 |
| `constraints-2.6.3-fix` | `e514f908c8f943e5bc922b0f1674879fbbd2eeb3` | 1,082 | 1,082 | 43,674 |
| `constraints-2.7.1-fix` | `97e1bdcc5aa076c7006568af63eb0def45958ce5` | 1,069 | 1,069 | 43,674 |
| `constraints-2.7.2-fix` | `25045f21816e9037b6406238bab775def2eaf941` | 1,074 | 1,074 | 43,674 |
| `constraints-2.7.3-fix` | `4463fa057171078bdac9c1bbb4f7ffb81b9f30ec` | 1,078 | 1,078 | 43,674 |
| `constraints-2.8.1-fix` | `039aea9d02e578cfd2609ad65b659fb6dc9f55a3` | 1,463 | 1,463 | 43,674 |
| `constraints-2.8.2-fix` | `d6962c4c333cd92d73fa46cffa97a40dda67e547` | 1,479 | 1,479 | 43,674 |
| `constraints-2.9.3-fix` | `fc8581c8d92b9f05a805a13a4875e7f9e2fd5464` | 1,750 | 1,750 | 43,674 |
| `constraints-3-0` | `763f70a962497904f279abd965d10411cd1a30af` | 2,569 | 2,569 | 43,674 |
| `constraints-3-1` | `eaafb1a9f1bed052a3cb3407dde0046631060fc6` | 2,881 | 2,881 | 43,674 |
| `constraints-3-2` | `6a6a7b9a519016d81723f196284de3960a41cbc0` | 3,078 | 3,078 | 43,674 |
| `constraints-3-3` | `811149da85acd33a0b2b21048a4350cc328ae89c` | 3,168 | 3,168 | 43,674 |
| `constraints-3-4` | `42bffbc65dbebeede8a3648789eaa9737ee037db` | 3,286 | 3,286 | 43,674 |
| `constraints-3.1.2-fix` | `5ca5bbf8641354a6347b49237148d200236922cd` | 2,759 | 2,759 | 43,674 |
| `constraints-3.3.0-fix` | `dce316a589d156b364eda656b65ee197298c5bfd` | 3,149 | 3,149 | 43,674 |
| `constraints-3.4.0rc2-fix` | `ae0ca82e5f7992e80975f6d31da90efe040d2f4b` | 3,275 | 3,275 | 43,674 |
| `constraints-build-not-ready-providers-from-source` | `544945269566244979d17bc060939bf7db3c08c0` | 40,273 | 1 | 3,402 |
| `constraints-main` | `a98d770492e4412cfd719fab2a00abb7f60abda5` | 3,322 | 3,322 | 43,674 |
| `dabla/agent-async/01-task-agent-aexecute` | `4049e1a2ef0301f4c881459f35fc8ddc8d35853a` | 43,506 | 3 | 171 |
| `dag-processor-deployment` | `8fe0fc77d116bdef0496a27821b5da8490402685` | 43,585 | 3 | 92 |
| `delete-retired-image-packages` | `d54d74d7b56b46cbe79766836ee65a055c0034a4` | 43,201 | 2 | 475 |
| `dependabot/github_actions/github-actions-updates-3c205eb2f8` | `8079c9408278373f1d7db554fd251febf67cbfe3` | 43,655 | 1 | 20 |
| `dependabot/gradle/java-sdk/java-sdk-dependency-updates-28c83dbffe` | `50242f2dab2f686026bdb9065fff7b9bc6aa7242` | 43,655 | 1 | 20 |
| `dependabot/npm_and_yarn/airflow-core/src/airflow/api_fastapi/auth/managers/simple/ui/auth-ui-package-updates-346b6be47b` | `a926636a6af9dd1c7102f316ff0eb53e9eba6931` | 43,655 | 1 | 20 |
| `dependabot/npm_and_yarn/airflow-core/src/airflow/api_fastapi/auth/managers/simple/ui/eslint-plugin-unicorn-80.0.0` | `2c616cad21cca1d8f1396823fe91caef1ad88617` | 43,652 | 1 | 23 |
| `dependabot/npm_and_yarn/airflow-core/src/airflow/ui/core-ui-package-updates-c54aaa87c8` | `2a9fb2c993d0d1da7960eafefa831eb30a962351` | 42,829 | 1 | 846 |
| `dependabot/npm_and_yarn/airflow-core/src/airflow/ui/eslint-0dcae94096` | `63bb3b0d5036c55ab0b300ed35fd6a63ec2c127a` | 43,655 | 1 | 20 |
| `dependabot/npm_and_yarn/airflow-core/src/airflow/ui/i18next-27.0.1` | `03f66b818ef38e25324ba0cd3d1ffe4e94d443b3` | 43,276 | 1 | 399 |
| `dependabot/npm_and_yarn/airflow-core/src/airflow/ui/i18next-27.2.10` | `69d8b4de204b153454a829b3598e81eba16f2c8d` | 43,644 | 1 | 31 |
| `dependabot/npm_and_yarn/airflow-core/src/airflow/ui/react-6427693d43` | `9f52300a8eafdb5e5fb09df6bd66ac949d3c71cf` | 43,655 | 1 | 20 |
| `dependabot/npm_and_yarn/airflow-core/src/airflow/ui/typescript-af27dcc561` | `5607e58d11e10a2ac7666be05a563d3792fa10ce` | 43,655 | 1 | 20 |
| `dependabot/npm_and_yarn/airflow-core/src/airflow/ui/v3-4-test/3-4-core-ui-package-updates-d359e665f0` | `c94d1595cee909b10fa5c64cdc94cc8be034f4c1` | 42,367 | 375 | 1,682 |
| `dependabot/npm_and_yarn/dev/react-plugin-tools/react_plugin_template/ui-plugin-template-package-updates-7d4cf1a8ef` | `165cff251dbfdcaa6a09c568cb95e50d1327151f` | 43,655 | 1 | 20 |
| `dependabot/npm_and_yarn/providers/edge3/src/airflow/providers/edge3/plugins/www/edge-ui-package-updates-45bf409ce2` | `3fcf62b8bf142e59a4efa71b4cad370f79a5ea4e` | 43,655 | 1 | 20 |
| `dependabot/npm_and_yarn/providers/fab/src/airflow/providers/fab/www/fab-ui-package-updates-db3ccd3b1d` | `afdd5d8a0e1d11f501ad793a7cbf477bedd24fbb` | 43,655 | 1 | 20 |
| `dependabot/npm_and_yarn/ts-sdk/ts-sdk-package-updates-b38b0794a4` | `748fdc6e6e183fd7bf8eabd96150825f6c55d101` | 43,655 | 1 | 20 |
| `dependabot/uv/dev/breeze/uv-dependency-updates-0a26cc0713` | `40f69a53bb96da7ba5b86e60d93a36e6c1d268bd` | 43,655 | 1 | 20 |
| `dependabot/uv/dev/breeze/uv-security-updates-74cb7d61cb` | `baa912ac9f91dbd7c8f1e8eb902ac72a90a589aa` | 43,672 | 1 | 3 |
| `docs-rebuild/3.2.0-theme` | `45412d8e40d6aa066576b627a7995cb7134409e5` | 37,060 | 89 | 6,703 |
| `feature/replace-redoc-with-swagger` | `20337fa15dde843bbc41adfb456c36a7b0593256` | 38,557 | 5 | 5,122 |
| `fix-e2e-tests` | `8e4b79da4bb00c24fdcc8ad1216c6fdf7a065a93` | 36,167 | 8 | 7,515 |
| `fix-google-provider-py314-install` | `d59f24735bc3a45e775320a35d4652f50a060f3a` | 40,305 | 1 | 3,370 |
| `fix-k8s-executor-pod-override-pickle` | `7cf53dc6bf531405544d3baf5f2e3daf6a0bb523` | 39,166 | 1 | 4,509 |
| `fix-manual-state-change-not-use-fork` | `ad017dc6afabd2882c281a78c06058bc993bc9f8` | 37,678 | 4 | 6,000 |
| `fix-publish-docs-no-auto-java-sdk` | `529b7b2940a41028aee7514cfbeb2d8560017a4b` | 38,865 | 1 | 4,810 |
| `fix-registry-incremental-provider-flag` | `fce97bc0c56b0055090a8336b56bea904da0a555` | 36,809 | 11 | 6,876 |
| `fix-scheduler-deser-starved-dagruns-v3-4-test` | `8004272ceb3eb9340bb0b53668fff4e314142a13` | 42,280 | 288 | 1,682 |
| `fix-static-checks-toolchain-v3-3-test` | `595fe17af0201fd29dc6d4633af0f53b4e11e22b` | 39,846 | 615 | 4,443 |
| `fix-v3-3-static-checks` | `7b523acae8f3c0c030e1d1741095220455325c17` | 39,847 | 616 | 4,443 |
| `fix/allow-newer-packages-stable-compat-test` | `00aee9b3f25597fca84d8eb4d40071f577e62bfe` | 37,322 | 2 | 6,354 |
| `fix/asset-watcher-trigger-hash-mismatch` | `3f10aad4295f359ec5f85fe794c8f53390289636` | 37,220 | 1 | 6,455 |
| `fork-ci-approved-commit-approves-runs` | `71729b5060c15b0e28e3d01f0f23609e80c371a0` | 43,202 | 1 | 473 |
| `fork-ci-label-commands` | `6263b549fab76f193b58f7bb283d6fc85e187ef4` | 43,203 | 1 | 472 |
| `glue-pass-params-v2` | `808b5a5b34b9e18ccca92018fe3df04e9a792d7c` | 35,650 | 1 | 8,025 |
| `heads/constraints-2-3` | `aca17c0fd11447df7d3181095bcaf27b84066b47` | 619 | 619 | 43,674 |
| `heads/constraints-3.3.1rc1` | `cc90c098d2c27fa07d310ae47cc25def005ce754` | 3,155 | 3,155 | 43,674 |
| `heads/constraints-3.3.1rc2` | `6babb3f68d6617590f2e37732167fb94eb47e583` | 3,156 | 3,156 | 43,674 |
| `heads/constraints-3.3.2rc1` | `8e0f43ace1f26088613d2e848d68d7c88796d6fe` | 3,163 | 3,163 | 43,674 |
| `heads/constraints-3.4.0b1` | `a7298401d650075b0a36ec840567f2907608af98` | 3,258 | 3,258 | 43,674 |
| `include_deferred_conf` | `d9aa8a41f927c35d1a49d456f9f8bac09c7fe4cb` | 40,693 | 5 | 2,986 |
| `install-rustup-cargo-in-images` | `7ae0bf9321ee13e670f6b2880f3e26a32801bcf3` | 37,271 | 3 | 6,406 |
| `jason/core-taskhandler-refactor/02-task-handler-tables` | `69ca1b83f5af2142f88d533a00ddcf1d3b935bc9` | 41,745 | 13 | 1,942 |
| `jason/core-taskhandler-refactor/03-parse-process-base` | `7e26f0d11be3e98e894b51c3b2a0d2b864435210` | 41,661 | 25 | 2,038 |
| `jason/core-taskhandler-refactor/04-task-handler-parse-messages` | `1b43f7b56e93a568eea70d283464e8173df16c07` | 41,787 | 43 | 1,930 |
| `jason/core-taskhandler-refactor/05-runtime-parse-transport` | `6129fc1f807962d7b1c94a56d265b84d4480f3e9` | 41,798 | 54 | 1,930 |
| `jason/core-taskhandler-refactor/06-go-sdk-task-handler-parse` | `04698db571248ba69fade3ccdcc9cf1b69d60da0` | 41,804 | 60 | 1,930 |
| `jason/core-taskhandler-refactor/07-ts-sdk-task-handler-parse` | `9c284fc6a4a566a3fe93d53f8f66bfb81a09b705` | 41,814 | 70 | 1,930 |
| `jason/core-taskhandler-refactor/08-java-sdk-task-handler-parse` | `9037ea211ec54a04d6f4db7f0c2c743ab77b1347` | 41,811 | 67 | 1,930 |
| `jason/core-taskhandler-refactor/09-known-artifacts-push-down` | `00586dbfdb89979ed3727e691b5904162a0fd9c8` | 41,730 | 94 | 2,038 |
| `jason/core-taskhandler-refactor/10-task-handler-bindings-reconcile` | `aa3f77152c53d202c8b0e66f2c4c4c38b66a9fc2` | 41,742 | 106 | 2,038 |
| `jason/core-taskhandler-refactor/11-candidate-listing-fast-path` | `d238a1872c00af0d650fd169b217d2e37fcdc5ea` | 41,748 | 112 | 2,038 |
| `jason/core-taskhandler-refactor/13-stub-task-checks` | `c72868e28ecb49c56767015994f8f44b9f408474` | 41,816 | 72 | 1,930 |
| `jason/core-taskhandler-refactor/14-task-handler-parse-validation` | `b94ed373a8dda239264142e67d783b108c72359b` | 41,822 | 78 | 1,930 |
| `jason/core-taskhandler-refactor/15-task-handler-artifact-ref` | `0e9b94223670bbf8fe9f1a0a81c99d9be01f6fc7` | 41,768 | 132 | 2,038 |
| `jason/core-taskhandler-refactor/16-send-task-handler-artifact` | `94ca9b14cfe13aacc7115b167d949a79b004c641` | 41,773 | 137 | 2,038 |
| `jason/core-taskhandler-refactor/17-run-task-handler-artifact-by-path` | `3c099d6d08c4e2da37ff8a28ac98760284877165` | 41,781 | 145 | 2,038 |
| `jason/core-taskhandler-refactor/18-bundle-metadata-without-dags` | `216dc089241bd202ae72894d2e5b955cd7532317` | 41,788 | 152 | 2,038 |
| `jason/core-taskhandler-refactor/19-task-handler-compose-e2e` | `b119b49733fd8c92b027d999eaa14e7af256f82a` | 41,834 | 90 | 1,930 |
| `jason/core-taskhandler-refactor/20-task-handler-k8s-tests` | `9f861bee979a8eb868f6133120fe853c05cd4caa` | 41,808 | 172 | 2,038 |
| `jason/lang-sdk-e2e/01-coordinator-dag-bundle-name` | `18334707dec6270b3ddd418f48fee87b1a57b223` | 41,542 | 11 | 2,143 |
| `java-sdk/1.0.0-beta1-release` | `c50eaa432dfa06fd15a7c695ca8feb4cf67d66c6` | 39,597 | 2 | 4,079 |
| `log-groups-ux-tweaks` | `c740af45415eea0404d3ae3c850e58f4fdeca10d` | 33,198 | 1 | 10,477 |
| `mobuchowski/cache-connection` | `0ae0d6afa754a225c8f2237227d3c4a032917bd7` | 38,175 | 1 | 5,500 |
| `openlineage-composite-transport-serialization` | `f27350fe47e3c4fe9bf6a6ade1a4184805bfc3ac` | 28,875 | 1 | 14,800 |
| `openlineage-execute-in-thread` | `4b1fa541569ff9171ca1677e52117c1fc2c695e2` | 39,140 | 6 | 4,540 |
| `os-deps-pins-with-upgrade` | `ee6b9a804ddcebf702deaf05bc9773e4fe757730` | 43,670 | 10 | 14 |
| `pandas-3-support` | `0779e0a2b1077e5f931ec4d7de3aa30f14b3ac3c` | 40,018 | 3 | 3,659 |
| `pr-draft-human-centric-only` | `a67f8cb3cf865e16d824d413632ee6349a0f4054` | 41,442 | 1 | 2,233 |
| `providers-fab/v1-5` | `ac96f66f400ee14f5757a9d7bc52bdd95419632b` | 26,723 | 17 | 16,968 |
| `providers-google/22.0.0-docs` | `506cd90d06e4e43a5a8f8b90feef98d003913baa` | 38,387 | 1 | 5,288 |
| `providers/2026-04-26-docs` | `354d547e8d78f1afebfe96f40d903eb3645d4ca4` | 37,788 | 2 | 5,888 |
| `providers/2026-09-22-docs` | `9da7631d2ef03848357af5d77488918968e26fcb` | 41,430 | 2 | 2,246 |
| `providers/standard-1-4` | `61ec92f4d224c590f9bd7c07329d33cbb2abe799` | 31,451 | 2 | 12,225 |
| `py-client-sync` | `586f88b3d585c3d7e0843933fe44a7a134bd277e` | 37,019 | 46 | 6,701 |
| `release-image-attestations` | `fee1decf6757272d94502f928907aca8966e5ee9` | 43,678 | 5 | 1 |
| `revert-66571-fix/tasksdk-remote-log-load-warning` | `75e4ac83be44d379d8b913130071f04ffc003094` | 38,750 | 1 | 4,925 |
| `standard-provider-1.4.1` | `61ec92f4d224c590f9bd7c07329d33cbb2abe799` | 31,451 | 2 | 12,225 |
| `task-loops-stack-12` | `545c14df628e2db544a7b8f7cd69319a1b5d1253` | 41,841 | 28 | 1,861 |
| `temp-3.3.1rc1-google-fix` | `559ad7951d963fd3f885af1736767f5f15acb3c3` | 39,575 | 344 | 4,443 |
| `temp-3.3.1rc1-pin-fix` | `3bfe054a75d8476f1dcb4013d8635528f68840d9` | 39,574 | 343 | 4,443 |
| `test-runs-on-github-actions-runner` | `9544800d4f31219b56f5b2835ce957d4e110eeee` | 42,121 | 5 | 1,558 |
| `triggers-deadline-deprecation-shim` | `b6bf0108f78a64bfdfccd757916fe7562b1d00b8` | 41,189 | 1 | 2,486 |
| `update-providers-metadata-2026-03-03` | `9a4e764b4cbca05cc42723413d7965f20d97b632` | 36,267 | 1 | 7,408 |
| `update-providers-metadata-2026-07-04` | `03d80afcdce09ad0eeb39ae0858510226daaf493` | 39,429 | 3 | 4,248 |
| `v1-10-stable` | `d3b066931191b82880d216af103517ea941c74ba` | 8,031 | 3,012 | 38,655 |
| `v1-10-test` | `530aeb77c5cbf0fcd53f2517a8b42400a89cdd9e` | 8,033 | 3,014 | 38,655 |
| `v1-8-stable` | `4e370ffc9ab579aa75de0fa8704c96683b9b963e` | 3,846 | 128 | 39,956 |
| `v1-8-test` | `4731f44a4b048bce41b494853a5bf25aa87b8b6b` | 3,874 | 156 | 39,956 |
| `v1-9-stable` | `a592e732356427b4fd1ed27c890cf82e9cf495f0` | 4,261 | 115 | 39,528 |
| `v1-9-test` | `1b53882a7cc64358e09eed3afb53069c1fba2b94` | 4,252 | 106 | 39,528 |
| `v2-0-stable` | `0b594d9245b73b6e40f769f497574f540c9e3c16` | 11,693 | 590 | 32,571 |
| `v2-1-stable` | `3c58f90bdcd4d021737e438046c9b376a480ae66` | 12,717 | 305 | 31,262 |
| `v2-1-test` | `755380351ed69de294835b7ced45ce2e1c7e28e4` | 12,724 | 312 | 31,262 |
| `v2-10-stable` | `12a124af3d0483ae85c01874bcb45effa6834e26` | 25,654 | 260 | 18,280 |
| `v2-10-test` | `0c6e6bd86fc8406014f3a7d298471769c9902271` | 25,688 | 294 | 18,280 |
| `v2-11-stable` | `8bf498965c87d562486a8e9344ccdb84aa351b2d` | 25,795 | 401 | 18,280 |
| `v2-11-test` | `c780893f642bd5e79f3676f0d5fe5b05f4c0b0bb` | 25,818 | 424 | 18,280 |
| `v2-2-stable` | `e89961e5ab8344e9c8a3b768c2a218e0676f54f0` | 14,264 | 493 | 29,903 |
| `v2-2-test` | `78dbd3285387720d93eed90162e95e1a4db5a5ec` | 14,263 | 492 | 29,903 |
| `v2-3-stable` | `daec3f10e48315487c24b1e4a269ac205ca4b4db` | 16,401 | 487 | 27,760 |
| `v2-3-test` | `a1918b5b10a2ebe9d1789322d68af6709010ceba` | 16,402 | 488 | 27,760 |
| `v2-4-stable` | `a1a6497f078d0865c833e03bb60e351601e24a69` | 17,569 | 214 | 26,319 |
| `v2-4-test` | `8f57b9400e54aaafc4717c8a7589607f5b9a8753` | 17,568 | 213 | 26,319 |
| `v2-5-stable` | `17fe90d367238e2c3f30f51145e19e77e59ef24f` | 18,477 | 375 | 25,572 |
| `v2-5-test` | `d539e74dae610d8568ff5e54c29cc2ac21a31c34` | 18,478 | 376 | 25,572 |
| `v2-6-stable` | `ddf619766b730c3a0292865ab01b55e43853aa46` | 19,679 | 299 | 24,294 |
| `v2-6-test` | `95b546f477eed999cd40881026c3dfa21bc9ab6b` | 19,680 | 300 | 24,294 |
| `v2-7-stable` | `a991351f1aa51e6efa944258fb10318b53ad3966` | 21,103 | 477 | 23,048 |
| `v2-7-test` | `25426faced3b93225dbc9abd1c6051444d43f24a` | 21,103 | 477 | 23,048 |
| `v2-8-stable` | `63da8f29ed8fdda2019531ee078dcf9df9295f3c` | 22,719 | 490 | 21,445 |
| `v2-8-test` | `74c1a2c896e2cada24d6146ebf1b139bb46e791f` | 22,720 | 491 | 21,445 |
| `v2-9-stable` | `f9ef02a7ca1c3da61f9bf4ff433e9d7b5ab2c024` | 24,118 | 323 | 19,879 |
| `v2-9-test` | `2c58d6b395f6a5f7b923a08a0136e1b5c8493b22` | 24,118 | 323 | 19,879 |
| `v3-0-stable` | `e965c2e676d85ced65a485d4b2601addc2fd3e97` | 30,547 | 827 | 13,954 |
| `v3-0-test` | `8a1b512f221c46191bafdb43979d8320ec11e6c4` | 30,580 | 860 | 13,954 |
| `v3-1-stable` | `27f9660ab259e27157e6814310e9e4dc19e8be08` | 33,999 | 1,186 | 10,861 |
| `v3-1-test` | `f6e93b3cdaa3e58492765df33aebe806d0a63b67` | 34,107 | 1,294 | 10,861 |
| `v3-2-stable` | `21cbbf663b140f4a84cf123acb90328a6a4d30f5` | 37,523 | 552 | 6,703 |
| `v3-2-test` | `65f6935da705e1813e650dd894d6950ae362ae7d` | 37,586 | 615 | 6,703 |
| `v3-3-stable` | `74fce887eb0bd6706a74b3f17f9c8b085aed8275` | 39,854 | 623 | 4,443 |
| `v3-3-test` | `1fa2bbbfc41e285a48464f98d14b259136931a62` | 39,914 | 683 | 4,443 |
| `v3-4-stable` | `60f7b78ab92a02b632bfb223027fc6de157397f5` | 42,676 | 684 | 1,682 |
| `v3-4-test` | `96c9aec43e0f5bc44c4d7c838d7c39f7b565e3cc` | 42,678 | 686 | 1,682 |
| `worktree-modular-stargazing-lampson` | `2e24bbc0112ee356e50d43f72fc24a1c80a52982` | 36,809 | 1 | 6,866 |

## Reproduce the counts

Run from the team repo root with the local history clone available. For a different branch, substitute its snapshot tip SHA. The branch union and all-ref union reflect the refs present in that local clone.

```bash
repo=data/apache-airflow/upstream.git
tip=3d1c11431dd33273b5971e257d51225fd2dbf4f2
git -C "$repo" rev-list --count "$tip"
git -C "$repo" rev-list --first-parent --count "$tip"
git -C "$repo" rev-list --count --branches
git -C "$repo" rev-list --count --all
git -C "$repo" rev-list --left-right --count "$tip...refs/heads/constraints-main"
TZ=UTC git -C "$repo" log --format=%cd --date=format-local:%Y "$tip" | sort | uniq -c
```

The left-right command prints the commits exclusive to the default tip first and those exclusive to the example branch second. For yearly counts, replace the tip in the final command with `--branches` or `--all` to reproduce the other columns, and add `--merges` for the default ancestry's merge count.
