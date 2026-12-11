/* Repository-level flow from validated same-run aggregate counts. No mining,
   private evidence, guessed transitions or substituted historical data. */
(() => {
  "use strict";

  const WORDS = {
  vicOriginal: ["Vic Original","Vic Original","Vic \u539f\u59cb\u65b9\u6cd5"],
  vicOriginalInterpretation: ["Vic Original discovers and pairs its own test files using the standalone Vic rules. Its Git and PR timing is independent of Wilson's mode; percentages use its own denominator.","Vic Original \u0e04\u0e49\u0e19\u0e2b\u0e32\u0e41\u0e25\u0e30\u0e08\u0e31\u0e1a\u0e04\u0e39\u0e48\u0e44\u0e1f\u0e25\u0e4c\u0e02\u0e2d\u0e07\u0e15\u0e19\u0e40\u0e2d\u0e07\u0e15\u0e32\u0e21\u0e01\u0e0e Vic \u0e40\u0e27\u0e25\u0e32 Git/PR \u0e44\u0e21\u0e48\u0e02\u0e36\u0e49\u0e19\u0e01\u0e31\u0e1a\u0e42\u0e2b\u0e21\u0e14 Wilson \u0e43\u0e0a\u0e49\u0e15\u0e31\u0e27\u0e2b\u0e32\u0e23\u0e02\u0e2d\u0e07\u0e15\u0e19\u0e40\u0e2d\u0e07","Vic \u539f\u59cb\u65b9\u6cd5\u6309\u72ec\u7acb Vic \u89c4\u5219\u53d1\u73b0\u5e76\u914d\u5bf9\u6d4b\u8bd5\u6587\u4ef6\u3002Git\uff0fPR \u65f6\u5e8f\u4e0d\u53d7 Wilson \u6a21\u5f0f\u5f71\u54cd\uff1b\u4f7f\u7528\u81ea\u8eab\u5206\u6bcd\u3002"],
  vicOriginalMatching: ["Standalone Vic selected files; Single (heuristic) is original Linked. Multiple is not applicable; this is not the Wilson selected cohort.","\u0e44\u0e1f\u0e25\u0e4c Vic \u0e17\u0e35\u0e48\u0e40\u0e25\u0e37\u0e2d\u0e01\u0e41\u0e22\u0e01 \u0e40\u0e1b\u0e49\u0e32\u0e2b\u0e21\u0e32\u0e22\u0e40\u0e14\u0e35\u0e22\u0e27\u0e04\u0e37\u0e2d Linked \u0e2b\u0e25\u0e32\u0e22\u0e40\u0e1b\u0e49\u0e32\u0e2b\u0e21\u0e32\u0e22\u0e44\u0e21\u0e48\u0e40\u0e01\u0e35\u0e48\u0e22\u0e27\u0e02\u0e49\u0e2d\u0e07 \u0e44\u0e21\u0e48\u0e43\u0e0a\u0e48\u0e01\u0e25\u0e38\u0e48\u0e21 Wilson","Vic \u72ec\u7acb\u5165\u9009\u6587\u4ef6\uff1b\u5355\u4e00\u76ee\u6807\uff08\u542f\u53d1\u5f0f\uff09\u5373 Linked\u3002\u591a\u4e2a\u76ee\u6807\u4e0d\u9002\u7528\uff1b\u5e76\u975e Wilson \u5165\u9009\u6837\u672c\u3002"],
  vicFolderTitle: ["Independent Vic test-folder discovery","\u0e01\u0e32\u0e23\u0e04\u0e49\u0e19\u0e2b\u0e32\u0e42\u0e1f\u0e25\u0e40\u0e14\u0e2d\u0e23\u0e4c\u0e40\u0e17\u0e2a\u0e15\u0e4c Vic \u0e41\u0e22\u0e01","\u72ec\u7acb Vic \u6d4b\u8bd5\u76ee\u5f55\u53d1\u73b0"],
  vicFolderCaption: ["All-type test-folder files","\u0e44\u0e1f\u0e25\u0e4c\u0e17\u0e38\u0e01\u0e0a\u0e19\u0e34\u0e14\u0e43\u0e19\u0e42\u0e1f\u0e25\u0e40\u0e14\u0e2d\u0e23\u0e4c\u0e40\u0e17\u0e2a\u0e15\u0e4c","\u6d4b\u8bd5\u76ee\u5f55\u5168\u90e8\u6587\u4ef6"],
  vicIndependentFlow: ["Independent standalone branch \u00b7 does not receive Wilson's selected files","\u0e2a\u0e32\u0e02\u0e32\u0e41\u0e22\u0e01 \u0e44\u0e21\u0e48\u0e23\u0e31\u0e1a\u0e44\u0e1f\u0e25\u0e4c\u0e17\u0e35\u0e48 Wilson \u0e40\u0e25\u0e37\u0e2d\u0e01","\u72ec\u7acb\u8fd0\u884c\u5206\u652f \u00b7 \u4e0d\u63a5\u6536 Wilson \u5165\u9009\u6587\u4ef6"],
  vicFolderNonPython: ["Non-Python","\u0e44\u0e21\u0e48\u0e43\u0e0a\u0e48 Python","\u975e Python"],
  vicFolderExcluded: ["Excluded Python","Python \u0e17\u0e35\u0e48\u0e22\u0e01\u0e40\u0e27\u0e49\u0e19","\u6392\u9664\u7684 Python"],
  vicFolderOther: ["Other retained Python","Python \u0e2d\u0e37\u0e48\u0e19\u0e17\u0e35\u0e48\u0e04\u0e07\u0e44\u0e27\u0e49","\u5176\u4ed6\u4fdd\u7559 Python"],
  vicFolderSelected: ["Filename-selected tests","\u0e40\u0e17\u0e2a\u0e15\u0e4c\u0e15\u0e32\u0e21\u0e0a\u0e37\u0e48\u0e2d\u0e44\u0e1f\u0e25\u0e4c","\u6309\u6587\u4ef6\u540d\u5165\u9009\u6d4b\u8bd5"],
  vicOriginalConfig: ["Original documented commands","\u0e04\u0e33\u0e2a\u0e31\u0e48\u0e07\u0e40\u0e14\u0e34\u0e21\u0e17\u0e35\u0e48\u0e1a\u0e31\u0e19\u0e17\u0e36\u0e01","\u539f\u59cb\u5df2\u8bb0\u5f55\u547d\u4ee4"],
  vicOriginalExtension: ["Runner-audited scope extension","\u0e02\u0e22\u0e32\u0e22\u0e02\u0e2d\u0e1a\u0e40\u0e02\u0e15\u0e08\u0e32\u0e01 runner \u0e17\u0e35\u0e48\u0e15\u0e23\u0e27\u0e08\u0e2a\u0e2d\u0e1a","\u7ecf\u5ba1\u8ba1 runner \u8303\u56f4\u6269\u5c55"],
    hybridCrossRules: ["Hybrid may re-include a Vic-selected path excluded by Wilson. Cross-matching uses the deepest Vic root or corresponding physical package, otherwise audited production roots; Airflow stays same-package. Keep the native helper population (>10%) and 0.60 name cutoff. Nonconventional Wilson-only Python names use the whole stem for matching only.", "Hybrid อาจรวมเส้นทางที่ Wilson ตัดออกแต่ Vic เลือก จับคู่ตามราก Vic ที่ลึกที่สุดหรือแพ็กเกจเดียวกัน มิฉะนั้นใช้ราก production ที่ตรวจสอบแล้ว Airflow จำกัดแพ็กเกจเดียวกัน คงกลุ่ม helper เดิม (>10%) และเกณฑ์ชื่อ 0.60 ชื่อ Python ที่ Wilson พบและไม่ตรงรูปแบบใช้ stem เต็มเพื่อจับคู่เท่านั้น", "Hybrid 可能纳入 Wilson 排除但 Vic 入选的路径。交叉匹配采用最深 Vic 根目录或对应物理子项目，否则使用审计过的生产根目录；Airflow 保持同包限制。保留原始 helper 样本（>10%）和 0.60 名称相似度阈值。Wilson 独有的非常规 Python 文件名仅在匹配时使用完整 stem。"],
    hybridUnionName: ["Hybrid · Union v2", "Hybrid · สหภาพ v2", "混合 · 联集 v2"],
    hybridLegacyName: ["Hybrid v1 · historical timing-only", "Hybrid v1 · ผลเก่าเฉพาะเวลา", "混合 v1 · 历史仅时序"],
    hybridUnionDesc: ["Union discovery and links; Vic timing, Wilson Before supplement.", "รวมการค้นหาและคู่ ใช้เวลา Vic และเสริม Before จาก Wilson", "发现与配对联集；Vic 时序优先，Wilson 补充 Before。"],
    hybridUnionNote: ["Deduplicate paths and test–module pairs. Retain Vic Before/After; replace only Vic Same or History unresolved with Wilson Before. Apply independently to Git and PR-adjusted evidence. Single/Multiple includes heuristic links. Origin combines Wilson historical targets with Vic pinned-snapshot links.", "รวมเส้นทางและคู่โดยไม่ซ้ำ คง Before/After ของ Vic และใช้ Before ของ Wilson แทนเฉพาะ Same หรือ History unresolved ใช้แยกใน Git และ PR คู่ Single/Multiple อาจเป็นฮิวริสติก Origin รวมเป้าหมายเดิม Wilson กับคู่ Vic ที่ pin", "路径与配对去重。保留 Vic Before/After，仅当 Vic 为 Same 或 History unresolved 时采用 Wilson Before。Git 与 PR 调整独立应用。Single/Multiple 包括启发式配对。Origin 合并 Wilson 历史目标与 Vic 固定快照配对。"],
    hybridUnionPending: ["Full Hybrid v2 has not been measured in this saved run. Earlier timing-only results remain historical; rerun to produce the union.", "ยังไม่ได้วัด Hybrid v2 ในผลนี้ ผลเฉพาะเวลาเดิมเป็นประวัติ ให้รันใหม่เพื่อวัดสหภาพ", "此保存运行尚未测量完整 Hybrid v2。旧仅时序结果为历史数据；重新运行以生成联集。"],
    hybridUnionTitle: ["Hybrid · discovery, matching and timing provenance", "Hybrid · ที่มาของการค้นหา คู่ และเวลา", "混合 · 发现、配对及时序来源"],
    hybridUnionPartition: ["Selected files and distinct pairs, partitioned by the discovering or linking method.", "ไฟล์ที่เลือกและคู่ไม่ซ้ำ แยกตามวิธีค้นหาหรือจับคู่", "入选文件与去重配对，按发现或配对方法划分。"],
    hybridSourceWilson: ["Wilson only", "เฉพาะ Wilson", "仅 Wilson"],
    hybridSourceVic: ["Vic only", "เฉพาะ Vic", "仅 Vic"],
    hybridSourceBoth: ["Both", "ทั้งสอง", "两者"],
    hybridGitSupplement: ["Git Before supplied by Wilson", "Git Before ที่ Wilson เสริม", "Wilson 补充的 Git Before"],
    hybridPrSupplement: ["PR-adjusted Before supplied by Wilson", "PR Before ที่ Wilson เสริม", "Wilson 补充的 PR 调整 Before"],
    hybridUnionPairCount: ["{count} union pairs", "{count} คู่รวม", "{count} 个联集配对"],
    hybridUnionCoverage: ["Each method uses its own selected files. Hybrid merges distinct links including Vic heuristics; not all links are assertion-verified.", "แต่ละวิธีใช้ไฟล์ของตน Hybrid รวมคู่ไม่ซ้ำรวมถึงฮิวริสติก Vic ไม่ใช่ทุกคู่ได้รับการยืนยัน", "每种方法使用自身入选文件分母。Hybrid 合并去重配对，包括 Vic 启发式链接，并非全部断言验证。"],
    hybridUnionPRDesc: ["Git and PR-adjusted figures count the same union pairs. Hybrid applies priority independently, so changes need not start at Git Same. Same-pair diagnostics are not total PR coverage.", "รูป Git และ PR ใช้คู่รวมเดียวกัน แต่ Hybrid ใช้กฎแยกกัน การเปลี่ยนแปลงไม่จำกัดที่ Git Same และสถิติ Same ไม่ใช่ความครอบคลุมทั้งหมด", "Git 与 PR 调整图使用相同联集配对。Hybrid 独立应用优先规则，因此变化不限于 Git Same；Same 诊断并非全部 PR 覆盖率。"],
    hybridUnionSame: ["Same-pair outcomes only (not total PR coverage)", "เฉพาะผลคู่ Same (ไม่ใช่ความครอบคลุมทั้งหมด)", "仅 Same 配对结果（非全部 PR 覆盖率）"],
    hybridUnionDownloads: ["Hybrid original whole-run CSVs (local detail)", "CSV Hybrid ทั้งรอบ (รายละเอียดในเครื่อง)", "Hybrid 原始完整运行 CSV（本地明细）"],
    hybridUnionCsvNote: ["Shared stage CSV/preview covers Wilson or historical Baseline. Independent Vic Original and Hybrid v2 have separate whole-run downloads for all repositories, modes and bases.", "CSV/ตัวอย่างร่วมใช้กับ Wilson หรือ Baseline เดิม ดาวน์โหลด Vic Original และ Hybrid v2 แยก ไฟล์ทั้งรอบมีทุกคลัง โหมด และจุดสังเกต", "共享阶段 CSV／预览涵盖 Wilson 或历史 Baseline。Vic Original 与 Hybrid v2 使用独立完整运行下载，包含所有仓库、模式及观察点。"],
    hybridHistoryPartial: ["Vic history unavailable for {repos}; only Wilson Before may supplement missing order.", "ประวัติ Vic ไม่พร้อมสำหรับ {repos} ใช้ Wilson Before เสริมได้เท่านั้น", "{repos} 的 Vic 历史不可用；仅 Wilson Before 可补充缺失时序。"],
    hybridUnionDiscovery: ["Union discovery", "การค้นหาแบบสหภาพ", "联集发现"],
    hybrid: ["Wilson pairing + Vic timing","\u0e01\u0e32\u0e23\u0e08\u0e31\u0e1a\u0e04\u0e39\u0e48 Wilson + \u0e40\u0e27\u0e25\u0e32 Vic","Wilson \u914d\u5bf9 + Vic \u65f6\u5e8f"],
    hybridInterpretation: ["Matching is shared with Wilson. Git history and PR timing use Vic's earliest-add and PR-number heuristic, not Wilson's verified squash equivalence.","\u0e01\u0e32\u0e23\u0e08\u0e31\u0e1a\u0e04\u0e39\u0e48\u0e40\u0e2b\u0e21\u0e37\u0e2d\u0e19 Wilson \u0e41\u0e15\u0e48\u0e40\u0e27\u0e25\u0e32 Git \u0e41\u0e25\u0e30 PR \u0e43\u0e0a\u0e49\u0e01\u0e32\u0e23\u0e40\u0e1e\u0e34\u0e48\u0e21\u0e04\u0e23\u0e31\u0e49\u0e07\u0e41\u0e23\u0e01\u0e41\u0e25\u0e30\u0e2b\u0e21\u0e32\u0e22\u0e40\u0e25\u0e02 PR \u0e41\u0e1a\u0e1a Vic \u0e44\u0e21\u0e48\u0e43\u0e0a\u0e48\u0e01\u0e32\u0e23\u0e22\u0e37\u0e19\u0e22\u0e31\u0e19 squash \u0e41\u0e1a\u0e1a Wilson","\u5339\u914d\u4e0e Wilson \u76f8\u540c\uff1bGit \u5386\u53f2\u53ca PR \u65f6\u5e8f\u91c7\u7528 Vic \u6700\u65e9\u5f15\u5165\u53ca PR \u7f16\u53f7\u89c4\u5219\uff0c\u800c\u975e Wilson \u5df2\u9a8c\u8bc1\u7684 squash \u7b49\u4ef7\u3002"],
    hybridPr: ["Vic PR-local order: {n} available \u00b7 {share}","\u0e25\u0e33\u0e14\u0e31\u0e1a\u0e43\u0e19 PR \u0e41\u0e1a\u0e1a Vic: \u0e21\u0e35 {n} \u00b7 {share}","Vic PR \u5185\u987a\u5e8f\uff1a{n} \u53ef\u7528 \u00b7 {share}"],
    hybridFork: ["Same {n} selected files \u00b7 three methods","\u0e44\u0e1f\u0e25\u0e4c\u0e17\u0e35\u0e48\u0e04\u0e31\u0e14\u0e40\u0e25\u0e37\u0e2d\u0e01\u0e40\u0e14\u0e35\u0e22\u0e27\u0e01\u0e31\u0e19 {n} \u0e44\u0e1f\u0e25\u0e4c \u00b7 \u0e2a\u0e32\u0e21\u0e27\u0e34\u0e18\u0e35","\u76f8\u540c\u7684 {n} \u4e2a\u5165\u9009\u6587\u4ef6 \u00b7 \u4e09\u79cd\u65b9\u6cd5"],
    hybridGit: ["Vic chronological earliest-add, rename (50%) and readd semantics. Unavailable exact paired paths remain unresolved.","\u0e01\u0e32\u0e23\u0e40\u0e1e\u0e34\u0e48\u0e21\u0e04\u0e23\u0e31\u0e49\u0e07\u0e41\u0e23\u0e01 rename (50%) \u0e41\u0e25\u0e30\u0e40\u0e1e\u0e34\u0e48\u0e21\u0e43\u0e2b\u0e21\u0e48\u0e41\u0e1a\u0e1a Vic \u0e40\u0e2a\u0e49\u0e19\u0e17\u0e32\u0e07\u0e17\u0e35\u0e48\u0e44\u0e21\u0e48\u0e1e\u0e1a\u0e22\u0e31\u0e07\u0e44\u0e21\u0e48\u0e17\u0e23\u0e32\u0e1a\u0e1c\u0e25","Vic \u6309\u65f6\u95f4\u904d\u5386\u6700\u65e9\u5f15\u5165\u300150% \u91cd\u547d\u540d\u53ca\u91cd\u65b0\u6dfb\u52a0\u89c4\u5219\u3002\u4e0d\u53ef\u7528\u7684\u7cbe\u786e\u914d\u5bf9\u8def\u5f84\u4fdd\u7559\u672a\u89e3\u6790\u3002"],
    hybridPrNote: ["Vic identifies PRs using the squash subject number and local PR births. It does not verify squash tree equivalence. Copied PyIceberg history is not refined.","Vic \u0e43\u0e0a\u0e49\u0e2b\u0e21\u0e32\u0e22\u0e40\u0e25\u0e02 PR \u0e41\u0e25\u0e30\u0e08\u0e38\u0e14\u0e40\u0e1e\u0e34\u0e48\u0e21\u0e43\u0e19 PR \u0e42\u0e14\u0e22\u0e44\u0e21\u0e48\u0e22\u0e37\u0e19\u0e22\u0e31\u0e19 tree squash \u0e44\u0e21\u0e48\u0e1b\u0e23\u0e31\u0e1a\u0e1b\u0e23\u0e30\u0e27\u0e31\u0e15\u0e34 PyIceberg \u0e17\u0e35\u0e48\u0e04\u0e31\u0e14\u0e25\u0e2d\u0e01","Vic \u4f7f\u7528 squash \u63d0\u4ea4\u4e3b\u9898\u4e2d\u7684\u7f16\u53f7\u53ca PR \u5185\u5f15\u5165\u8bb0\u5f55\uff0c\u4e0d\u9a8c\u8bc1 squash \u6811\u7b49\u4ef7\u3002PyIceberg \u8fc1\u79fb\u5386\u53f2\u4e0d\u8fdb\u884c\u7ec6\u5316\u3002"],
    hybridAdjusted: ["Only Vic PR-local Before/After changes Same; the result is not a Wilson-verified squash correspondence.","Before/After \u0e43\u0e19 PR \u0e41\u0e1a\u0e1a Vic \u0e40\u0e17\u0e48\u0e32\u0e19\u0e31\u0e49\u0e19\u0e40\u0e1b\u0e25\u0e35\u0e48\u0e22\u0e19 Same \u0e44\u0e21\u0e48\u0e43\u0e0a\u0e48\u0e01\u0e32\u0e23\u0e22\u0e37\u0e19\u0e22\u0e31\u0e19 squash \u0e02\u0e2d\u0e07 Wilson","\u4ec5 Vic PR \u5185 Before/After \u6539\u53d8 Same\uff0c\u7ed3\u679c\u4e0d\u4ee3\u8868 Wilson \u5df2\u9a8c\u8bc1 squash \u5bf9\u5e94\u3002"],
    title: ["Measured repository flow", "ผังข้อมูลจริงรายคลังโค้ด", "仓库实测数据流"],
    intro: ["Follow the selected repository from its full pinned file inventory to Git and PR-adjusted pair timing. Every number comes from the selected saved run.", "ติดตามคลังโค้ดที่เลือกตั้งแต่รายการไฟล์ทั้งหมด ณ รุ่นที่ตรึงไว้ จนถึงลำดับคู่ใน Git และหลังปรับด้วย PR ทุกจำนวนมาจากผลการรันที่บันทึกไว้ที่เลือก", "追踪所选仓库从固定版本的完整文件清单到 Git 时序与 PR 调整后配对时序的过程。所有数字均来自所选已保存运行。"],
    repo: ["Repository in this diagram", "คลังโค้ดในผังนี้", "本图中的仓库"],
    filterNote: ["The diagram follows the shared run, scope, methods and assertion observation point. Choose one of the selected repositories here; the other charts do not change.", "ผังนี้ใช้ผลการรัน ขอบเขต วิธี และจุดสังเกต assertion จากตัวกรองร่วม เลือกหนึ่งในคลังที่เลือกไว้ที่นี่โดยไม่เปลี่ยนกราฟอื่น", "本图遵循共享运行、范围、方法及断言观察点筛选。在此选择已选仓库之一，不影响其他图表。"],
    jumpStage: ["Jump to a stage", "ไปยังขั้นตอน", "跳转至阶段"],
    jumpInventory: ["00–01 · Inventory & scope", "00–01 · รายการไฟล์และขอบเขต", "00–01 · 清单与范围"],
    jumpDiscovery: ["02–03 · Discovery", "02–03 · การค้นหา", "02–03 · 发现与筛选"],
    jumpMatching: ["04–05 · Matching", "04–05 · การจับคู่", "04–05 · 匹配与配对"],
    jumpGit: ["06 · Git timing", "06 · ลำดับเวลา Git", "06 · Git 时序"],
    jumpPr: ["07 · PR evidence", "07 · หลักฐาน PR", "07 · PR 证据"],
    jumpAdjusted: ["08 · Adjusted timing", "08 · ลำดับเวลาหลังปรับ", "08 · 调整后时序"],
    directionNote: ["Moving dashes show the direction of each step, not measured throughput.", "เส้นประที่เคลื่อนไหวแสดงทิศทางของแต่ละขั้น ไม่ใช่อัตราการประมวลผลที่วัดได้", "移动的虚线表示各步骤的流向，而非实测处理速度。"],
    pauseMotion: ["Pause flow animation", "หยุดภาพเคลื่อนไหวของผัง", "暂停流动动画"],
    playMotion: ["Resume flow animation", "เล่นภาพเคลื่อนไหวของผังต่อ", "继续流动动画"],
    run: ["Run", "การรัน", "运行"],
    pin: ["Pinned revision", "รุ่นที่ตรึงไว้", "固定版本"],
    actual: ["SAVED MEASUREMENTS", "ผลวัดที่บันทึกไว้", "已保存测量"],
    na: ["N/A", "ไม่มีข้อมูล", "不可用"],
    nativeSource: ["Original run export", "ไฟล์ส่งออกจากการรันเดิม", "原始运行导出"],
    derivedSource: ["Projection of validated saved summary", "ข้อมูลที่แสดงจากสรุปที่บันทึกและตรวจสอบแล้ว", "已验证历史汇总的投影"],
    sourceJson: ["View archived flow JSON", "ดู JSON ผังข้อมูลที่เก็บไว้", "查看已归档数据流 JSON"],
    emptyRun: ["Select a completed research run to display its measured flow.", "เลือกผลการรันวิจัยที่เสร็จสมบูรณ์เพื่อแสดงผังข้อมูลจริง", "请选择已完成的研究运行以显示实测数据流。"],
    emptyRepos: ["Select at least one repository in the shared filters.", "เลือกอย่างน้อยหนึ่งคลังโค้ดในตัวกรองร่วม", "请在共享筛选器中至少选择一个仓库。"],
    emptyMethods: ["Select a matching method in the shared filters to follow its measured timing.", "เลือกวิธีจับคู่ในตัวกรองร่วมเพื่อติดตามลำดับเวลาที่วัดไว้", "请在共享筛选器中选择匹配方法，以追踪其已测量的时序。"],
    missing: ["This saved run has no validated measurement for this stage. Unavailable does not mean zero.", "ผลการรันนี้ไม่มีผลวัดที่ตรวจสอบแล้วในขั้นนี้ ข้อมูลไม่พร้อมไม่ได้หมายถึงศูนย์", "此保存运行没有此阶段的已验证测量。不可用不等于零。"],
    missingRepo: ["This saved run does not contain validated flow counts for the selected repository and scope. No other run is substituted.", "ผลการรันนี้ไม่มีจำนวนที่ตรวจสอบแล้วสำหรับคลังและขอบเขตที่เลือก ไม่ใช้ข้อมูลจากการรันอื่นแทน", "此保存运行不含所选仓库及范围的已验证流程计数，不会替换为其他运行的数据。"],
    incomplete: ["The saved breakdown is incomplete; only recorded counts are displayed.", "การแจกแจงที่บันทึกไว้ไม่ครบ แสดงเฉพาะจำนวนที่บันทึกไว้", "已保存分组不完整，仅显示实际记录的计数。"],
    inconsistent: ["The saved partitions do not reconcile. This breakdown is unavailable.", "การแจกแจงที่บันทึกไว้ไม่สอดคล้องกัน จึงไม่พร้อมแสดงข้อมูล", "已保存分组无法核对一致，此分组不可用。"],
    zero: ["No observations in this measured group.", "ไม่มีรายการในกลุ่มที่วัดนี้", "此实测分组没有观测值。"],
    files: ["files", "ไฟล์", "个文件"],
    pairs: ["pairs", "คู่", "个配对"],
    denominator: ["Denominator: {n} {unit}", "ตัวหาร: {n} {unit}", "分母：{n} {unit}"],
    inventoryTitle: ["00 · Full pinned inventory", "00 · รายการไฟล์ทั้งหมด ณ รุ่นที่ตรึงไว้", "00 · 固定版本完整文件清单"],
    inventoryCaption: ["all tracked regular files (Figure 0)", "ไฟล์ปกติที่ Git ติดตามทั้งหมด (รูป 0)", "Git 跟踪的全部常规文件（图 0）"],
    inventoryDerived: ["Figure 0 census reconstructed at the exact saved Git pin.", "สำรวจไฟล์ในรูป 0 จาก Git pin เดิมที่บันทึกไว้อย่างตรงกัน", "图 0 清单由准确的已保存 Git 固定版本重建。"],
    selectedLanguage: ["Selected research language files", "ไฟล์ภาษาที่เลือกสำหรับการวิจัย", "所选研究语言文件"],
    outsideLanguage: ["Outside selected languages", "ไฟล์นอกภาษาที่เลือก", "所选语言之外的文件"],
    languageScope: ["Selected research language(s): {languages}. Files outside this language scope never enter the eligible discovery inventory.", "ภาษาที่เลือกวิจัย: {languages} ไฟล์นอกขอบเขตภาษานี้จะไม่เข้าสู่รายการไฟล์ที่มีสิทธิ์สแกน", "所选研究语言：{languages}。语言范围之外的文件不进入可发现文件清单。"],
    allLanguageScope: ["No research language filter was applied in this saved run. The full inventory may still contain files ineligible for source/test discovery.", "ผลการรันนี้ไม่ได้ใช้ตัวกรองภาษาวิจัย รายการไฟล์ทั้งหมดอาจยังมีไฟล์ที่ไม่เข้าเกณฑ์การค้นหาซอร์สหรือทดสอบ", "此保存运行未应用研究语言筛选。完整文件清单仍可能包含不符合源码／测试发现条件的文件。"],
    inventoryEqual: ["{n} selected-language files = {n} eligible discovery files (stage 01). Folder/file scan exclusions are applied afterwards.", "ไฟล์ภาษาที่เลือก {n} ไฟล์ = ไฟล์ที่เข้าเกณฑ์ค้นหาในขั้น 01 จำนวน {n} ไฟล์ จากนั้นจึงยกเว้นไฟล์/โฟลเดอร์จากการสแกน", "{n} 个所选语言文件 = 阶段 01 的 {n} 个可发现文件。随后才执行目录／文件扫描排除。"],
    inventoryEligibility: ["Selected-language inventory → eligible discovery files", "จากรายการไฟล์ภาษาที่เลือก → ไฟล์ที่เข้าเกณฑ์ค้นหา", "所选语言文件清单 → 可发现文件"],
    eligibleDiscovery: ["Eligible discovery files", "ไฟล์ที่เข้าเกณฑ์ค้นหา", "可发现文件"],
    eligibilityGap: ["Outside eligible discovery inventory", "อยู่นอกรายการไฟล์ที่เข้าเกณฑ์ค้นหา", "可发现范围之外的文件"],
    eligibilityGapNote: ["The measured gap is {n} files before folder/file scan exclusions. The saved census and discovery totals establish its size, not a reason for each file.", "ผลต่างที่วัดได้คือ {n} ไฟล์ก่อนยกเว้นไฟล์/โฟลเดอร์จากการสแกน ข้อมูลสำรวจและยอดค้นหาที่บันทึกไว้ระบุจำนวน แต่ไม่ได้ระบุเหตุผลของแต่ละไฟล์", "目录／文件扫描排除前的实测差额为 {n} 个文件。已保存的文件清单和发现总数能确定差额大小，但不能确定每个文件的排除原因。"],
    inventoryUnavailable: ["A same-run Figure 0 language inventory is missing or cannot be reconciled with the eligible discovery scope. No upstream counts are substituted.", "รายการไฟล์แยกภาษาจากรูป 0 ของผลการรันเดียวกันขาดหายหรือไม่สอดคล้องกับขอบเขตค้นหาที่เข้าเกณฑ์ ไม่ใช้จำนวนอื่นมาแทน", "同次运行的图 0 语言清单缺失，或无法与可发现范围核对一致。不以其他上游计数替代。"],
    scopeTitle: ["01 · Eligible files", "01 · ไฟล์ในขอบเขต", "01 · 范围内文件"],
    eligibleCaption: ["eligible files before folder/file scan exclusions", "ไฟล์ในขอบเขตก่อนยกเว้นไฟล์/โฟลเดอร์จากการสแกน", "目录／文件扫描排除前的范围内文件"],
    scanned: ["Scanned files", "ไฟล์ที่สแกน", "已扫描文件"],
    folderExcluded: ["Scan excluded", "ถูกยกเว้นจากการสแกน", "扫描排除"],
    scopeNote: ["Folder/file scan exclusions operate before test discovery.", "การยกเว้นไฟล์/โฟลเดอร์จากการสแกนทำก่อนตรวจหาไฟล์ทดสอบ", "目录／文件扫描排除在测试发现之前执行。"],
    detectionTitle: ["02 · Test discovery", "02 · ค้นหาไฟล์ทดสอบ", "02 · 测试发现"],
    detectedCaption: ["unique test candidate files", "ไฟล์ผู้สมัครทดสอบไม่ซ้ำ", "去重候选测试文件"],
    detectorTitle: ["Detector overlap", "การตรวจพบที่ทับซ้อนกัน", "检测器重叠"],
    testFunctions: ["{n} detected test functions / methods (item count, not a file denominator).", "ตรวจพบฟังก์ชันหรือเมธอดทดสอบ {n} รายการ (จำนวนรายการ ไม่ใช่ตัวหารไฟล์)", "检测到 {n} 个测试函数／方法（项目计数，非文件分母）。"],
    retainTitle: ["03 · RQ1 selection", "03 · การคัดเลือก RQ1", "03 · RQ1 筛选"],
    retainedCaption: ["test files retained for matching", "ไฟล์ทดสอบที่คงไว้สำหรับจับคู่", "保留用于匹配的测试文件"],
    researchExcluded: ["{n} excluded candidates are recorded as research-scope exclusions (a subset, not an extra subtraction).", "ผู้สมัครที่ถูกยกเว้น {n} ไฟล์ถูกบันทึกเป็นการยกเว้นตามขอบเขตวิจัย เป็นกลุ่มย่อย ไม่ใช่การหักเพิ่ม", "其中 {n} 个被排除的候选记录为研究范围排除（子集，而非额外扣除）。"],
    fork: ["Same {n} selected files · methods run independently", "ไฟล์ที่เลือกชุดเดียวกัน {n} ไฟล์ · แต่ละวิธีทำงานแยกกัน", "共享 {n} 个入选文件 · 各方法独立运行"],
    oneMethod: ["{n} selected files enter the chosen method", "ไฟล์ที่เลือก {n} ไฟล์เข้าสู่วิธีที่เลือก", "{n} 个入选文件进入所选方法"],
    matchingTitle: ["04 · Matching dispositions", "04 · ผลการจับคู่", "04 · 匹配分类"],
    matchingCaption: ["selected test files classified", "ไฟล์ทดสอบที่คัดเลือกและจำแนก", "已分类的入选测试文件"],
    assertionNote: ["Verified edges can come from multiple-target or review-required files; an unresolved file can still contribute verified pairs.", "คู่ที่ตรวจสอบแล้วอาจมาจากไฟล์ที่มีหลายเป้าหมายหรือต้องตรวจสอบเพิ่มเติม ไฟล์ที่ยังไม่ลงข้อสรุปอาจยังมีคู่ที่ยืนยันได้", "已验证关系可能来自多目标或需要复核的文件；尚未解决的文件仍可能包含已验证配对。"],
    baselineNote: ["Single (heuristic) is the original Linked category: at most one proposed module per test file. Multiple targets: N/A (not applicable). A link is not assertion verification.", "เป้าหมายเดี่ยว (ฮิวริสติก) คือหมวด Linked เดิม: เสนอโมดูลได้ไม่เกินหนึ่งโมดูลต่อไฟล์ทดสอบ หลายเป้าหมาย: ไม่เกี่ยวข้อง ลิงก์ไม่ใช่การยืนยันด้วย assertion", "单一目标（启发式）对应原始 Linked 类别：每个测试文件最多推断一个模块。多个目标：N/A（不适用）。关联不等于断言验证。"],
    baselineRules: ["Yield by matching rule (linked pairs only)", "ผลตามกฎการจับคู่ (เฉพาะคู่ที่เชื่อมโยง)", "各匹配规则产出（仅已关联配对）"],
    pairTitle: ["05 · File → pair boundary", "05 · จากไฟล์เป็นคู่", "05 · 文件 → 配对边界"],
    unitChange: ["Different denominators", "ตัวหารต่างกัน", "分母不同"],
    fileToPair: ["Selected test files", "ไฟล์ทดสอบที่คัดเลือก", "入选测试文件"],
    verifiedPairs: ["Verified test–module pairs", "คู่ทดสอบ–โมดูลที่ยืนยันแล้ว", "已验证测试–模块配对"],
    heuristicPairs: ["Heuristic test–module links", "ลิงก์ทดสอบ–โมดูลเชิงฮิวริสติก", "启发式测试–模块配对"],
    pairNote: ["This changes the unit from files to distinct test–module pairs. It is not a one-to-one flow or a percentage of selected files.", "หน่วยเปลี่ยนจากไฟล์เป็นคู่ทดสอบ–โมดูลไม่ซ้ำ จึงไม่ใช่การไหลแบบหนึ่งต่อหนึ่งหรือร้อยละของไฟล์ที่เลือก", "单位从文件转换为去重的测试–模块配对，并非一对一流转，也不是入选文件的百分比。"],
    gitTitle: ["06 · Git timing", "06 · ลำดับเวลา Git", "06 · Git 时序"],
    gitCaption: ["measured test–module pairs", "คู่ทดสอบ–โมดูลที่วัดไว้", "已测量测试–模块配对"],
    before: ["Before · test first", "Before · ทดสอบก่อน", "Before · 测试先于模块"],
    same: ["Same · same commit", "Same · commit เดียวกัน", "Same · 同一提交"],
    after: ["After · module first", "After · โมดูลก่อน", "After · 模块先于测试"],
    unclear: ["Unclear · incomparable", "Unclear · เปรียบเทียบไม่ได้", "Unclear · 无法比较"],
    history_unresolved: ["History unresolved", "ประวัติยังไม่ชัดเจน", "历史未解决"],
    gitNote: ["Order is based on the commits introducing each file and their ancestry, not the order of edits.", "ลำดับอิง commit ที่เพิ่มแต่ละไฟล์และสายบรรพบุรุษ ไม่ใช่ลำดับแก้ไขไฟล์", "顺序依据引入各文件的提交及其祖先关系，而非文件编辑顺序。"],
    prOnly: ["Only Git Same pairs enter the PR evidence check", "เฉพาะคู่ Git Same เข้าสู่การตรวจหลักฐาน PR", "仅 Git Same 配对进入 PR 证据检查"],
    keepOthers: ["{n} non-Same pairs retain their original Git labels.", "คู่ที่ไม่ใช่ Same {n} คู่คงป้าย Git เดิม", "{n} 个非 Same 配对保留原 Git 分类。"],
    prTitle: ["07 · PR evidence for Same pairs", "07 · หลักฐาน PR ของคู่ Same", "07 · Same 配对的 PR 证据"],
    prCaption: ["original Git Same pairs", "คู่ Git Same เดิม", "原 Git Same 配对"],
    prBefore: ["PR Before", "PR Before", "PR Before（测试先）"],
    prSame: ["Verified PR Same", "PR Same ที่ยืนยันแล้ว", "已验证 PR Same"],
    prAfter: ["PR After", "PR After", "PR After（模块先）"],
    prUnclear: ["PR Unclear", "PR Unclear", "PR Unclear（不可比较）"],
    prUnavailable: ["PR unavailable / not verified", "PR ไม่พร้อมหรือยังไม่ยืนยัน", "PR 不可用／未验证"],
    verified: ["{n} verified · {share}", "ยืนยันแล้ว {n} · {share}", "已验证 {n} · {share}"],
    moved: ["{n} reclassified to Before or After", "จัดประเภทใหม่เป็น Before หรือ After {n} คู่", "{n} 个重新分类为 Before 或 After"],
    legacyPr: ["Historical supplemental PR outcomes only; the run did not record an adjusted timing partition.", "ผล PR เสริมในอดีตเท่านั้น การรันไม่ได้บันทึกการแจกแจงลำดับเวลาหลังปรับ", "仅历史补充 PR 结果；该运行未记录调整后时序分组。"],
    disabledPr: ["PR evidence analysis was disabled for this saved run; no PR-adjusted result was measured.", "ปิดการวิเคราะห์หลักฐาน PR ในผลการรันนี้ จึงไม่ได้วัดผลหลังปรับด้วย PR", "此已保存运行关闭了 PR 证据分析，未测量 PR 调整后结果。"],
    prNote: ["Unverified or incomparable PR histories remain Same in the adjusted view; they are disclosed separately above.", "ประวัติ PR ที่ไม่ยืนยันหรือเปรียบเทียบไม่ได้ยังคง Same ในมุมมองหลังปรับและแสดงแยกไว้ข้างต้น", "未验证或不可比较的 PR 历史在调整视图中保持 Same，并在上方单独披露。"],
    adjustedTitle: ["08 · PR-adjusted timing", "08 · ลำดับเวลาหลังปรับด้วย PR", "08 · PR 调整后时序"],
    adjustedCaption: ["same test–module pair cohort", "กลุ่มคู่ทดสอบ–โมดูลชุดเดิม", "同一测试–模块配对样本"],
    adjustedNote: ["Only verified PR Before and After move pairs out of Git Same. All original Git results remain available.", "เฉพาะ PR Before และ After ที่ยืนยันแล้วเท่านั้นย้ายคู่ออกจาก Git Same ผล Git เดิมยังคงอยู่", "仅已验证的 PR Before 和 After 将配对移出 Git Same。原始 Git 结果完整保留。"],
    fileTiming: ["File-level timing (separate selected-file denominator)", "ลำดับเวลาระดับไฟล์ (ตัวหารไฟล์ที่เลือกแยกต่างหาก)", "文件级时序（独立入选文件分母）"],
    fileGit: ["Original Git file timing", "ลำดับเวลาไฟล์ Git เดิม", "原始 Git 文件时序"],
    fileAdjusted: ["PR-adjusted file timing", "ลำดับเวลาไฟล์หลังปรับด้วย PR", "PR 调整后文件时序"],
    fileNote: ["Multi-target files keep mixed or unresolved evidence; these file counts are not the pair counts above.", "ไฟล์หลายเป้าหมายคงหลักฐานแบบ mixed หรือ unresolved จำนวนไฟล์นี้ไม่ใช่จำนวนคู่ข้างต้น", "多目标文件保持混合或未解决证据；这些文件计数并非上方配对计数。"],
    evidenceNote: ["Source: validated aggregate measurements of the selected archive; this diagram does not reconstruct missing paths or PR histories.", "แหล่งข้อมูล: ผลวัดรวมที่ตรวจสอบแล้วของคลังผลที่เลือก ผังนี้ไม่สร้างเส้นทางไฟล์หรือประวัติ PR ที่ขาดหายขึ้นใหม่", "来源：所选归档的已验证汇总测量。本图不会重建缺失文件路径或 PR 历史。"],
    assertionOrigin: ["Wilson · Assertion Origin", "Wilson · Assertion Origin", "Wilson · 断言 Origin"],
    assertionSnapshot: ["Wilson · Assertion Snapshot", "Wilson · Assertion Snapshot", "Wilson · 断言 Snapshot"],
    baseline: ["Vic Baseline", "Vic Baseline", "Vic 基线"],
  };
  const DISCOVERY = ["test_candidates", "other_parsed", "parse_errors", "incomplete_artifacts"];
  const DETECTORS = ["both_detectors", "tree_sitter_only", "pattern_only"];
  const MATCHING = {assertion:["single","multiple","review","ambiguous","unmatched"],
    baseline:["linked","ambiguous","unmatched","unsupported"],hybrid:["single","multiple","review","ambiguous","unmatched"],vic_original:["linked","ambiguous","unmatched","unsupported"]};
  const PAIR = ["before","same","after","unclear","history_unresolved"];
  const PR = ["before","same","after","unclear","unavailable"];
  const FILE = ["before","same","after","unclear","mixed","unresolved"];
  const RULES = ["same_name","test_init","name_as_path","drop_last_word","similar_name"];
  const LANGUAGE_NAMES = {python:"Python",java:"Java",scala:"Scala",javascript:"JavaScript",typescript:"TypeScript",
    go:"Go",c:"C",cpp:"C++",rust:"Rust",dart:"Dart",kotlin:"Kotlin",r:"R",other:"Other"};
  const PR_LABELS = {before:"prBefore",same:"prSame",after:"prAfter",unclear:"prUnclear",unavailable:"prUnavailable"};
  const COLORS = {wilson_only:"#9ac9b9",vic_only:"#b9abd9",both:"#adc5e7",non_python:"#c6d4de",excluded_python:"#dfb9cf",other_python:"#d2d8dd",vic_selected:"#bfb0df",
    selected_language_files:"#8dbdaf",outside_language_files:"#c6d5e5",eligible_discovery_files:"#8dbdaf",outside_eligibility:"#d4dee5",
    scanned:"#8dbdaf",excluded_files:"#d4dee5",test_candidates:"#8dbdaf",other_parsed:"#c6d5e5",
    parse_errors:"#e7c2cb",incomplete_artifacts:"#e0e5e9",both_detectors:"#8dbdaf",tree_sitter_only:"#9eb9de",
    pattern_only:"#c5b3e0",selected:"#8dbdaf",scope_excluded:"#d4dee5",single:"#8dbdaf",multiple:"#a4bde3",
    review:"#dfb9cf",ambiguous:"#eed0a2",unmatched:"#c6d4de",unsupported:"#e0e5e9",linked:"#bfb0df",
    before:"#93c4b0",same:"#acc7e8",after:"#efca94",unclear:"#b5c3d1",history_unresolved:"#dce2e7",
    unavailable:"#dce2e7",mixed:"#c5b4e3",unresolved:"#dce2e7",
    same_name:"#8dbdaf",test_init:"#9eb9de",name_as_path:"#c5b3e0",drop_last_word:"#eed0a2",similar_name:"#dfb9cf",
  };
  let chosenRepo = null;
  let motionPaused = false;
  const isCount = value => Number.isSafeInteger(value) && value >= 0;
  const sum = values => values.every(isCount) && isCount(values.reduce((a,b)=>a+b,0)) ? values.reduce((a,b)=>a+b,0) : null;
  const esc = value => String(value ?? "").replace(/[&<>"']/g, ch=>({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[ch]));
  function language(locale) {
    const index = {en:0,th:1,"zh-CN":2}[locale] ?? 0;
    const local = {en:"en",th:"th","zh-CN":"zh-CN"}[locale] || "en";
    const t = (key, args={}) => String((WORDS[key] || window.RQ1_COMPARISON_I18N?.[key])?.[index] || key)
      .replace(/\{(\w+)\}/g,(all,name)=>args[name] ?? all);
    const fmt = count => isCount(count) ? new Intl.NumberFormat(local).format(count) : t("na");
    const share = (n,total) => {
      if (!isCount(n) || !isCount(total) || !total || n>total) return "—";
      const fmtPercent = value => new Intl.NumberFormat(local,{style:"percent",maximumFractionDigits:1,minimumFractionDigits:1}).format(value);
      const ratio=n/total;
      return ratio>0 && ratio<.0005 ? "<"+fmtPercent(.001) : fmtPercent(ratio);
    };
    return {t,te:(key,args)=>esc(t(key,args)),fmt,share};
  }

  function measurement(dataset,repo,mode) {
    const metrics=dataset?.flowMetrics;
    if (metrics?.schemaVersion!==1 || !Array.isArray(metrics.rows)) return null;
    const matches=metrics.rows.filter(row=>row?.repo===repo && row.mode===mode);
    if (matches.length!==1) return null;
    const value=matches[0];
    // Never pair a projection with the wrong revision or a second row from
    // another mode. The Python writer is responsible for exact reconciliation.
    const recorded=(dataset.rows || []).filter(row=>row?.repo===repo && row.mode===mode);
    return recorded.length===1 && value.sha===recorded[0].sha && value.discovery && Array.isArray(value.methods) ? value : null;
  }

  function inventoryView(dataset,metric) {
    // Figure 0 is a repository-wide census attached to the same validated run.
    // Its PNG may be absent for a legacy pinned-tree projection; only the
    // structured measurement determines whether it is usable here.
    const figures=(dataset.figures || []).filter(figure=>figure?.id==="languages");
    if (figures.length!==1 || !["run-exported","pinned-tree-derived"].includes(figures[0].sourceKind)) return null;
    const data=figures[0].data;
    if (data?.schemaVersion!==1 || data.id!=="languages" || data.kind!=="stacked" || data.unit!=="files" ||
        !Array.isArray(data.rows) || !Array.isArray(data.categories) || !data.categories.length ||
        new Set(data.categories).size!==data.categories.length || data.categories.some(key=>typeof key!=="string" || !Object.hasOwn(LANGUAGE_NAMES,key))) return null;
    const normalize=value=>value===null?[]:Array.isArray(value) && new Set(value).size===value.length &&
      value.every(key=>typeof key==="string" && Object.hasOwn(LANGUAGE_NAMES,key) && key!=="other")?[...value].sort():null;
    const selected=normalize(data.selectedLanguages), configured=normalize(dataset.languages);
    if (!selected || !configured || JSON.stringify(selected)!==JSON.stringify(configured) ||
        selected.some(key=>!data.categories.includes(key))) return null;
    const rows=data.rows.filter(row=>row?.repo===metric.repo);
    if (rows.length!==1 || rows[0].available!==true || rows[0].mode!=null || rows[0].matchStatus!=null) return null;
    const row=rows[0];
    if (!row.values || typeof row.values!=="object" || Array.isArray(row.values) || Object.keys(row.values).length!==data.categories.length ||
        !partitionValid(row.values,data.categories,row.total)) return null;
    const inScope=selected.length?sum(selected.map(key=>row.values[key])):row.total;
    const eligible=metric.discovery.eligible_total;
    if (!isCount(inScope) || !isCount(eligible) || eligible>inScope) return null;
    return {total:row.total,selected:inScope,outside:row.total-inScope,eligible,gap:inScope-eligible,
      languages:selected.map(key=>LANGUAGE_NAMES[key]),sourceKind:figures[0].sourceKind};
  }

  function requestedMethods(options) {
    return ["primary","baseline","hybrid"].filter(key=>options.methods?.includes(key)).map(key=>({
      method:key==="primary"?"assertion":key,basis:key==="baseline"?"snapshot":options.basis==="snapshot"?"snapshot":"origin",
    }));
  }
  function methodView(metric,requested) {
    if(requested.method==="vic_original") return metric.vic_original?.method || null;
    const rows=metric.methods.filter(row=>row?.method===requested.method && row.basis===requested.basis);
    return rows.length===1 ? rows[0] : null;
  }
  function methodName(requested,options,l) {
    return options.methodLabels?.[requested.method] || l.t(requested.method==="vic_original"?"vicOriginal":requested.method==="hybrid"?"hybrid":requested.method==="baseline"?"baseline":requested.basis==="snapshot"?"assertionSnapshot":"assertionOrigin");
  }
  const partitionValid = (values,keys,total) => isCount(total) && sum(keys.map(key=>values?.[key]))===total;

  function partition(l,values,keys,total,unit,{labels={},kind="",title=null}={}) {
    const valid=partitionValid(values,keys,total);
    const allKnown=keys.every(key=>isCount(values?.[key]));
    const inconsistent=values && isCount(total) && (keys.some(key=>isCount(values[key]) && values[key]>total) || (allKnown && !valid));
    const shown=inconsistent?null:values;
    const label=key=>l.t(labels[key] || key);
    const data=keys.map(key=>({key,n:shown?.[key],label:label(key)}));
    const bar=valid && total>0 ? `<div class="rf-bar" aria-hidden="true">${data.filter(v=>v.n>0).map(v=>
      `<span style="--rf-color:${COLORS[v.key]};--rf-share:${v.n/total*100}%" data-rf-segment="${v.key}" data-rf-value="${v.n}"></span>`).join("")}</div>` :
      `<div class="rf-empty-bar">${l.te(valid?"zero":inconsistent?"inconsistent":values?"incomplete":"missing")}</div>`;
    return `<div class="rf-partition" data-rf-partition="${esc(kind)}" data-rf-total="${isCount(total)?total:""}" data-rf-available="${valid}">
      ${title?`<h5>${l.te(title)}</h5>`:""}<div class="rf-denominator">${l.te("denominator",{n:l.fmt(total),unit:l.t(unit)})}</div>${bar}
      <ul class="rf-values">${data.map(v=>`<li data-rf-value-key="${v.key}" data-rf-value="${isCount(v.n)?v.n:""}"><span class="rf-value-name"><i style="--rf-color:${COLORS[v.key]}" aria-hidden="true"></i>${esc(v.label)}</span><strong>${esc(l.fmt(v.n))}</strong><span class="rf-percent">${esc(l.share(v.n,total))}</span></li>`).join("")}</ul></div>`;
  }

  function count(l,n,caption,unit=null) {
    return `<div class="rf-count"><strong>${esc(l.fmt(n))}</strong>${unit?`<span>${l.te(unit)}</span>`:""}</div><p class="rf-caption">${l.te(caption)}</p>`;
  }
  const node=(l,title,content,stage)=>`<div class="rf-node" data-rf-stage="${esc(stage)}" tabindex="-1"><h4>${l.te(title)}</h4>${content}</div>`;
  const arrow=(direction="down")=>`<div class="rf-arrow rf-arrow-${direction}" aria-hidden="true"><span class="rf-dash"></span></div>`;
  // The inventory connects to the first, not the middle, discovery card on
  // wide screens. Likewise, the third card flows into the central method fork.
  // Both elbow routes straighten when discovery becomes a vertical stack.
  const elbow=direction=>`<div class="rf-elbow rf-elbow-${direction}" aria-hidden="true"><span class="rf-dash rf-elbow-start"></span><span class="rf-dash rf-elbow-bend"></span><span class="rf-dash rf-elbow-end rf-tip-down"></span></div>`;
  // Horizontal branch dashes travel outward from a shared source; on narrow
  // screens a left-side distribution rail connects both independent lanes.
  const branch=methods=>methods.length===1?arrow():`<div class="rf-branch" aria-hidden="true"><span class="rf-dash rf-branch-stem"></span><span class="rf-dash rf-branch-left"></span><span class="rf-dash rf-branch-right"></span><span class="rf-dash rf-branch-left-end rf-tip-down"></span><span class="rf-dash rf-branch-right-end rf-tip-down"></span>${methods.length===3?'<span class="rf-dash rf-branch-centre-end rf-tip-down"></span>':""}</div>`;
  const laneInlet=()=>`<div class="rf-lane-inlet" aria-hidden="true"><span class="rf-dash rf-inlet-stem"></span><span class="rf-dash rf-inlet-end rf-tip-right"></span></div>`;
  const note=(l,key,args)=>`<p class="rf-note">${l.te(key,args)}</p>`;
  function controls(l,methods) {
    const links=[["inventory","jumpInventory"],["discovery","jumpDiscovery"]];
    if(methods.length) links.push(["matching","jumpMatching"],["git","jumpGit"],["pr","jumpPr"],["adjusted","jumpAdjusted"]);
    return `<div class="rf-controls"><div class="rf-controls-top"><span class="rf-controls-label">${l.te("jumpStage")}</span><button type="button" class="rf-motion-toggle" data-rf-motion-toggle aria-pressed="${motionPaused}"><span aria-hidden="true" class="rf-motion-icon"></span><span data-rf-motion-label>${l.te(motionPaused?"playMotion":"pauseMotion")}</span></button></div>
      <nav class="rf-stage-jumps" aria-label="${l.te("jumpStage")}">${links.map(([stage,label])=>`<button type="button" data-rf-jump="${stage}">${l.te(label)}<span aria-hidden="true">↘</span></button>`).join("")}</nav><p>${l.te("directionNote")}</p></div>`;
  }
  function inventory(l,dataset,metric) {
    const view=inventoryView(dataset,metric);
    if(!view) return node(l,"inventoryTitle",`<p class="rf-empty-bar">${l.te("inventoryUnavailable")}</p>`,"inventory");
    const {total,selected,outside,eligible,gap,languages}=view;
    const counts={selected_language_files:selected,outside_language_files:outside};
    const eligibleCounts={eligible_discovery_files:eligible,outside_eligibility:gap};
    return `<div class="rf-inventory">${node(l,"inventoryTitle",`<div class="rf-inventory-layout"><div>${count(l,total,"inventoryCaption")}
      ${note(l,languages.length?"languageScope":"allLanguageScope",{languages:languages.join(", ")})}
      ${view.sourceKind==="pinned-tree-derived"?note(l,"inventoryDerived"):""}</div><div>
      ${partition(l,counts,["selected_language_files","outside_language_files"],total,"files",{labels:{selected_language_files:"selectedLanguage",outside_language_files:"outsideLanguage"},kind:"inventory"})}</div></div>
      ${gap?partition(l,eligibleCounts,["eligible_discovery_files","outside_eligibility"],selected,"files",{labels:{eligible_discovery_files:"eligibleDiscovery",outside_eligibility:"eligibilityGap"},kind:"eligibility",title:"inventoryEligibility"})+
        note(l,"eligibilityGapNote",{n:l.fmt(gap)}):`<p class="rf-inventory-bridge">${l.te("inventoryEqual",{n:l.fmt(eligible)})}</p>`}`,"inventory")}</div>`;
  }
  function discovery(l,d) {
    const excluded={scanned:d.total,excluded_files:d.excluded_files};
    const retain={selected:d.selected,scope_excluded:d.scope_excluded};
    const scope=node(l,"scopeTitle",count(l,d.eligible_total,"eligibleCaption")+
      partition(l,excluded,["scanned","excluded_files"],d.eligible_total,"files",{labels:{excluded_files:"folderExcluded"},kind:"eligible"})+note(l,"scopeNote"),"eligible");
    const detectorCounts=DETECTORS.some(key=>isCount(d[key])) ? d : null;
    const detected=node(l,"detectionTitle",count(l,d.test_candidates,"detectedCaption")+
      partition(l,d,DISCOVERY,d.total,"files",{kind:"detection"})+
      partition(l,detectorCounts,DETECTORS,d.test_candidates,"files",{kind:"detectors",title:"detectorTitle"})+
      (isCount(d.test_functions)?note(l,"testFunctions",{n:l.fmt(d.test_functions)}):""),"discovery");
    const retained=node(l,"retainTitle",count(l,d.selected,"retainedCaption")+
      partition(l,retain,["selected","scope_excluded"],d.test_candidates,"files",{labels:{selected:"retained_scope",scope_excluded:"excluded_scope"},kind:"retention"})+
      (isCount(d.research_scope_excluded) && isCount(d.scope_excluded) && d.research_scope_excluded<=d.scope_excluded ? note(l,"researchExcluded",{n:l.fmt(d.research_scope_excluded)}):""),"selection");
    return `<div class="rf-discovery-grid">${scope}${arrow("right")}${detected}${arrow("right")}${retained}</div>`;
  }

  function lane(l,metric,requested,options) {
    const view=methodView(metric,requested);
    const union=!!view?.union_discovery;
    const files=union?view.selected:requested.method==="vic_original"?metric.vic_original?.selected:metric.discovery.selected;
    const matching=partitionValid(view?.matching,MATCHING[requested.method],files)?view.matching:null;
    const pairs=isCount(view?.pair_total)?view.pair_total:null;
    const git=partitionValid(view?.git_timing,PAIR,pairs)?view.git_timing:null;
    const prDisabled=options.dataset.prTimingPolicy?.mode==="off";
    const pr=!prDisabled&&partitionValid(view?.pr_outcomes,PR,git?.same)?view.pr_outcomes:null;
    const adjustedValid=union ? !!git&&!!pr&&partitionValid(view?.adjusted_timing,PAIR,pairs)&&PAIR.every(k=>partitionValid(view.transitions?.[k],PAIR,git[k])&&sum(PAIR.map(src=>view.transitions?.[src]?.[k]))===view.adjusted_timing[k]) : ["refinement","vic-heuristic"].includes(view?.pr_source) && partitionValid(view?.adjusted_timing,PAIR,pairs) && pr && git &&
      PAIR.every(k=>view.adjusted_timing[k]===({before:git.before+pr.before,same:git.same-pr.before-pr.after,after:git.after+pr.after,
        unclear:git.unclear,history_unresolved:git.history_unresolved})[k]);
    const adjusted=adjustedValid?view.adjusted_timing:null;
    const name=methodName(requested,options,l);
    const ruleKeys=view?.baseline_schema_version===2||requested.method==="vic_original"?RULES:RULES.slice(0,4);
    const ruleYield=["baseline","vic_original"].includes(requested.method) && partitionValid(view?.rule_yield,ruleKeys,matching?.linked)?view.rule_yield:null;
    const matchNode=node(l,"matchingTitle",count(l,matching?files:null,"matchingCaption")+
      partition(l,matching,MATCHING[requested.method],files,"files",{kind:"matching"})+
      (ruleYield?partition(l,ruleYield,ruleKeys,matching.linked,"pairs",{kind:"rules",title:"baselineRules"}):"")+
      note(l,requested.method==="vic_original"?"vicOriginalMatching":requested.method==="hybrid"?(union?"hybridUnionNote":"hybridInterpretation"):requested.method==="assertion"?"assertionNote":"baselineNote"),"matching");
    const transition=node(l,"pairTitle",`<div class="rf-unit-change"><span>${l.te("unitChange")}</span><div class="rf-unit-grid">
      <div><strong>${esc(l.fmt(files))}</strong><small>${l.te("fileToPair")}</small></div>${arrow("inline")}<div><strong>${esc(l.fmt(pairs))}</strong><small>${l.te(union?"hybridUnionPairCount":!["baseline","vic_original"].includes(requested.method)?"verifiedPairs":"heuristicPairs",{count:l.fmt(pairs)})}</small></div></div></div>`+note(l,"pairNote"),"pairs");
    const gitNode=node(l,"gitTitle",count(l,pairs,"gitCaption")+partition(l,git,PAIR,pairs,"pairs",{kind:"git"})+note(l,union?"hybridUnionDesc":["hybrid","vic_original"].includes(requested.method)?"hybridGit":"gitNote")+(union?`<p><strong>${l.te("hybridGitSupplement")}: ${l.fmt(view.git_decisions?.wilson_before)}</strong></p>`:""),"git");
    const coverage=pr?sum(PR.filter(key=>key!=="unavailable").map(key=>pr[key])):null;
    const moved=pr?sum([pr.before,pr.after]):null;
    const prNode=node(l,"prTitle",count(l,git?.same,"prCaption")+
      partition(l,pr,PR,git?.same,"pairs",{labels:PR_LABELS,kind:"pr"})+
      (pr&&!union?`<div class="rf-coverage"><strong>${l.te(["hybrid","vic_original"].includes(requested.method)?"hybridPr":"verified",{n:l.fmt(coverage),share:l.share(coverage,git.same)})}</strong>${adjusted?`<span>${l.te("moved",{n:l.fmt(moved)})}</span>`:""}</div>`:"")+
      note(l,prDisabled?"disabledPr":union?"hybridUnionSame":view?.pr_source==="legacy-supplement"?"legacyPr":["hybrid","vic_original"].includes(requested.method)?"hybridPrNote":"prNote"),"pr");
    const adjustedNode=node(l,"adjustedTitle",count(l,adjusted?pairs:null,"adjustedCaption")+
      partition(l,adjusted,PAIR,pairs,"pairs",{kind:"adjusted"})+note(l,union?"hybridUnionPRDesc":["hybrid","vic_original"].includes(requested.method)?"hybridAdjusted":"adjustedNote")+(union?`<p><strong>${l.te("hybridPrSupplement")}: ${l.fmt(view.pr_decisions?.wilson_before)}</strong></p>`:""),"adjusted");
    const fileGit=partitionValid(view?.file_timing,FILE,files)?view.file_timing:null;
    const fileAdjusted=adjusted&&partitionValid(view?.adjusted_file_timing,FILE,files)?view.adjusted_file_timing:null;
    const fileDetails=`<details class="rf-file-details"><summary>${l.te("fileTiming")}</summary>${note(l,"fileNote")}
      ${partition(l,fileGit,FILE,files,"files",{title:"fileGit",kind:"file-git"})}${partition(l,fileAdjusted,FILE,files,"files",{title:"fileAdjusted",kind:"file-adjusted"})}</details>`;
    return `<article class="rf-lane rf-lane-${requested.method}" data-rf-method="${requested.method}" data-rf-basis="${requested.basis}">
      ${laneInlet()}<div class="rf-lane-heading"><i aria-hidden="true"></i><h3>${esc(name)}</h3></div>${matchNode}${arrow()}${transition}${arrow()}${gitNode}
      <div class="rf-pr-connector">${arrow()}<strong>${l.te(union?"hybridUnionPRDesc":"prOnly")}</strong>${git&&!union?`<small>${l.te("keepOthers",{n:l.fmt(pairs-git.same)})}</small>`:""}${arrow()}</div>
      ${prNode}${arrow()}${adjustedNode}${fileDetails}</article>`;
  }

  function independentVic(l,metric,options) {
    const independent=metric.vic_original;
    if(!independent)return "";
    const d=independent.discovery;
    const values={non_python:d.nonPython,excluded_python:d.excludedPython,other_python:d.nonTestName,vic_selected:d.detectedTests};
    const keys=["non_python","excluded_python","other_python","vic_selected"];
    return `<section class="rf-independent-vic" data-rf-independent="vic_original"><div class="rf-fork-label">${l.te("vicIndependentFlow")}</div>${node(l,"vicFolderTitle",count(l,d.folderFiles,"vicFolderCaption")+
      partition(l,values,keys,d.folderFiles,"files",{labels:{non_python:"vicFolderNonPython",excluded_python:"vicFolderExcluded",other_python:"vicFolderOther",vic_selected:"vicFolderSelected"},kind:"vic-discovery"})+
      note(l,independent.scopeKind==="original-config"?"vicOriginalConfig":"vicOriginalExtension"),"vic-discovery")}${arrow()}
      ${lane(l,metric,{method:"vic_original",basis:"snapshot"},options)}</section>`;
  }
  function independentHybrid(l,metric,requested,options){
    const v=methodView(metric,requested);
    if(!v?.union_discovery)return "";
    const keys=["wilson_only","vic_only","both"];
    const labels={wilson_only:"hybridSourceWilson",vic_only:"hybridSourceVic",both:"hybridSourceBoth"};
    return `<section class="rf-independent-vic" data-rf-independent="hybrid"><div class="rf-fork-label">${l.te("hybridUnionName")}</div>${node(l,"hybridUnionDiscovery",count(l,v.selected,"retainedCaption")+partition(l,v.union_discovery,keys,v.selected,"files",{labels,kind:"hybrid-discovery"})+partition(l,v.pair_sources,keys,v.pair_total,"pairs",{labels,kind:"hybrid-pair-sources"})+note(l,"hybridUnionPartition"),"hybrid-discovery")}${arrow()}${lane(l,metric,requested,options)}</section>`;
  }
  function body(options,repo) {
    const l=language(options.locale);
    const metric=measurement(options.dataset,repo,options.mode);
    if(!metric) return `<div class="rf-unavailable" role="status">${l.te("missingRepo")}</div>`;
    const requested=requestedMethods(options);
    const full=requested.find(m=>m.method==="hybrid"&&methodView(metric,m)?.union_discovery);
    const methods=requested.filter(m=>m!==full);
    const vic=options.methods?.includes("vic_original");
    const sourceKind=options.dataset.flowMetricsSourceKind;
    const source=sourceKind==="run-exported"?"nativeSource":sourceKind==="summary-derived"?"derivedSource":null;
    const sourcePath=typeof options.runId==="string"&&/^\d{4}_\d{2}_\d{2}_v\d+$/.test(options.runId) ? `web/data/${options.runId}/flow_metrics.json`:null;
    const sourceLink=sourcePath&&sourceKind==="run-exported"&&options.dataset.flowMetricsSource===sourcePath?` · <a href="${esc(sourcePath)}">${l.te("sourceJson")} ↗</a>`:"";
    return `${controls(l,vic?[...requested,{method:"vic_original",basis:"snapshot"}]:requested)}<div class="rf-context"><span><strong>${l.te("run")}</strong> ${esc(options.runId)}</span>
      <span>${l.te(options.mode)}</span><span><strong>${l.te("pin")}</strong> <code title="${esc(metric.sha)}">${esc(String(metric.sha || "").slice(0,12))}</code></span>${source?`<span class="rf-source-chip">${l.te(source)}</span>`:""}</div>
      ${inventory(l,options.dataset,metric)}${methods.length||(!vic&&!full)?`${elbow("entry")}${discovery(l,metric.discovery)}`:""}
      ${methods.length?`${elbow("exit")}<div class="rf-fork" data-rf-method-count="${methods.length}"><div class="rf-fork-label">${l.te(methods.length===3?"hybridFork":methods.length===2?"fork":"oneMethod",{n:l.fmt(metric.discovery.selected)})}</div>${branch(methods)}</div>
        <div class="rf-lanes" data-rf-lanes="${methods.length}">${methods.map(method=>lane(l,metric,method,options)).join("")}</div>`:vic||full?"":`<p class="rf-unavailable">${l.te("emptyMethods")}</p>`}
      ${vic?independentVic(l,metric,options):""}${full?independentHybrid(l,metric,full,options):""}
      <p class="rf-source">${l.te("evidenceNote")}${sourceLink}</p>`;
  }
  function reposOf(options) {
    const selected=new Set((options.repos || []).filter(repo=>typeof repo==="string"));
    // The archived repository order is also the Figure 0 order; the shared
    // checkbox selection only restricts this list, not the order or data.
    const saved=[...new Set((options.dataset?.repositories || []).map(entry=>entry?.repo))].filter(repo=>selected.has(repo));
    return [...saved,...[...selected].filter(repo=>!saved.includes(repo)).sort()];
  }
  function html(options,repo=chosenRepo) {
    const l=language(options.locale);
    const repos=reposOf(options);
    const active=repos.includes(repo)?repo:repos[0];
    return `<section class="rf-panel" aria-labelledby="research-flow-title" data-rf-scale="${options.scale==="count"?"count":"share"}" data-rf-motion="${motionPaused?"paused":"animated"}">
      <div class="rf-header"><div><span class="rf-kicker">${l.te("actual")}</span><h3 id="research-flow-title">${l.te("title")}</h3><p>${l.te("intro")}</p></div>
      ${options.dataset&&repos.length?`<label class="rf-repo-field" for="research-flow-repository"><span>${l.te("repo")}</span><select id="research-flow-repository" data-rf-repo>${repos.map(value=>`<option value="${esc(value)}"${value===active?" selected":""}>${esc(value)}</option>`).join("")}</select></label>`:""}</div>
      ${options.dataset&&repos.length?`<p class="rf-filter-note">${l.te("filterNote")}</p>`:""}
      <div data-rf-body>${options.dataset&&repos.length?body(options,active):`<p class="rf-unavailable" role="status">${l.te(options.dataset?"emptyRepos":"emptyRun")}</p>`}</div>
      <p class="rf-sr-only" data-rf-announce role="status" aria-live="polite"></p></section>`;
  }
  function render(target,options) {
    if(!target) return;
    const repos=reposOf(options);
    if(!repos.includes(chosenRepo)) chosenRepo=repos[0] || null;
    target.innerHTML=html(options,chosenRepo);
    const selector=target.querySelector?.("[data-rf-repo]");
    selector?.addEventListener("change",event=>{
      if(!repos.includes(event.target.value)) return;
      chosenRepo=event.target.value;
      const content=target.querySelector("[data-rf-body]");
      if(content) content.innerHTML=body(options,chosenRepo);
      const announce=target.querySelector("[data-rf-announce]");
      if(announce) announce.textContent=chosenRepo + " · " + String(options.runId ?? "");
    });
    // Delegation survives the repository selector replacing the diagram body.
    target.querySelector?.("[data-rf-body]")?.addEventListener?.("click",event=>{
      const button=event.target.closest?.("[data-rf-jump], [data-rf-motion-toggle]");
      if(!button) return;
      if(button.hasAttribute("data-rf-motion-toggle")) {
        motionPaused=!motionPaused;
        target.querySelector?.(".rf-panel")?.setAttribute("data-rf-motion",motionPaused?"paused":"animated");
        button.setAttribute("aria-pressed",String(motionPaused));
        const label=button.querySelector("[data-rf-motion-label]");
        if(label) label.textContent=language(options.locale).t(motionPaused?"playMotion":"pauseMotion");
        return;
      }
      const stage=button.getAttribute("data-rf-jump");
      if(!["inventory","discovery","matching","git","pr","adjusted"].includes(stage)) return;
      const item=target.querySelector(`[data-rf-stage="${stage}"]`);
      if(!item) return;
      item.focus?.({preventScroll:true});
      item.scrollIntoView?.({block:"start",behavior:window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches||motionPaused?"auto":"smooth"});
    });
    window.enhanceRQ1Selects?.();
  }
  window.RQ1_RESEARCH_FLOW=Object.freeze({render,html,body,measurement,inventoryView});
})();
