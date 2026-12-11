/* Interactive, archive-backed research figures. Counts come from one saved run;
   category controls change emphasis only, never the denominator. */
(() => {
  "use strict";

  const PAIR_FIGURES = ["pair_git_timing", "pair_pr_adjusted_timing"];
  const FIGURES = ["languages", "files", "exclusions", "test_exclusions", "rq1_matching", "rq1_timing", "baseline_matching", "baseline_timing", ...PAIR_FIGURES,"vic_original_matching","vic_original_timing"];
  const MODES = ["included", "automatic", "manual", "active"];
  const MATCH_FIELDS = {
    Single: "rq1_matched", Multiple: "rq1_multiple_modules", Ambiguous: "rq1_ambiguous",
    Unmatched: "rq1_unmatched", "Review required": "rq1_review_required",
  };
  const TIMINGS = ["After", "Same", "Before", "Unclear", "Mixed", "Unresolved"];
  const FILE_FIELDS = {
    After: "rq1_file_after", Same: "rq1_file_same", Before: "rq1_file_before",
    Unclear: "rq1_file_unclear", Mixed: "rq1_file_mixed", Unresolved: "rq1_file_unresolved",
  };
  const SINGLE_FIELDS = {
    After: "rq1_after", Same: "rq1_same", Before: "rq1_before",
    Unclear: "rq1_unclear", Unresolved: "rq1_history_unresolved",
  };
  const LOCALE_INDEX = { en: 0, th: 1, "zh-CN": 2 };
  const WORDS = {
    count: ["Count", "จำนวน", "数量"],
    share: ["Share (%)", "สัดส่วน (%)", "比例 (%)"],
    modeScale: ["Chart scale", "มาตราส่วนกราฟ", "图表刻度"],
    chartLegend: ["Category emphasis", "เน้นหมวดหมู่", "类别强调"],
    toggleNote: ["Use the legend to dim categories without changing any counts or denominators. Moving stripes are visual cues only, not analysis progress.", "ใช้คำอธิบายสีเพื่อลดการเน้นหมวดหมู่โดยไม่เปลี่ยนจำนวนหรือตัวหาร ลายเส้นเคลื่อนไหวเป็นเพียงการเน้นด้วยภาพ ไม่ใช่ความคืบหน้าการวิเคราะห์", "点击图例可淡化类别，不会改变计数或分母。移动斜线仅作视觉提示，不代表分析进度。"],
    inspectCount: ["Hover or focus a bar for its exact count.", "ชี้เมาส์หรือโฟกัสแท่งเพื่อดูจำนวนที่แน่นอน", "将鼠标移至或聚焦柱形，查看精确数量。"],
    inspect: ["Hover or focus a segment for its exact count and share.", "ชี้เมาส์หรือโฟกัสส่วนของแท่งเพื่อดูจำนวนและสัดส่วนที่แน่นอน", "将鼠标移至或聚焦柱形分段，查看精确数量与比例。"],
    dataTable: ["View exact chart data", "ดูข้อมูลกราฟที่แน่นอน", "查看图表精确数据"],
    row: ["Repository / group", "ที่เก็บโค้ด / กลุ่ม", "仓库 / 分组"],
    stored: ["Archived chart data", "ข้อมูลกราฟที่จัดเก็บไว้", "已归档图表数据"],
    pinnedDerived: ["Recounted from exact pinned tree", "นับใหม่จากโครงสร้าง Git ที่กำหนดคอมมิตไว้", "从精确固定版本树重新统计"],
    derived: ["Reconstructed from saved CSV", "สร้างใหม่จาก CSV ที่บันทึกไว้", "根据已保存的 CSV 重建"],
    axesCount: ["File count", "จำนวนไฟล์", "文件数量"],
    axesPairCount: ["Pair count", "จำนวนคู่", "配对数量"],
    assertionMethod: ["Assertion", "Assertion", "断言"],
    baselineMethod: ["Vic Baseline", "Vic Baseline", "Vic 基线"],
    originBasis: ["Origin", "Origin", "Origin（起源）"],
    snapshotBasis: ["Snapshot", "Snapshot", "Snapshot（快照）"],
    pairGitNote: ["Each bar partitions the measured test–module pairs of this method and observation point. Unlinked files are excluded; unresolved histories remain included.", "แต่ละแท่งแบ่งคู่เทสต์–โมดูลที่วัดได้ของวิธีและจุดสังเกตนี้ ไม่รวมไฟล์ที่ไม่มีลิงก์ แต่ยังนับประวัติที่ไม่ชัดเจน", "每条柱形划分该方法和观察点的已测量测试–模块配对。不包括未链接文件，但保留未解析历史。"],
    pairPrNote: ["The pair denominator is identical to Figure 8. Only verified PR Before or After evidence reclassifies original Same pairs; missing evidence retains Same. Unmeasured PR results are unavailable.", "ตัวหารจำนวนคู่เหมือนรูป 8 มีเฉพาะหลักฐาน PR Before หรือ After ที่ยืนยันได้เท่านั้นที่จัดประเภทคู่ Same ใหม่ หลักฐานที่ขาดหายคง Same ไว้ ผล PR ที่ไม่ได้วัดไม่พร้อมใช้", "配对分母与图 8 相同。仅经验证的 PR Before 或 After 证据重新划分原始 Same；缺失证据保留 Same。未测量的 PR 结果不可用。"],
    axesShare: ["Share of this row (%)", "สัดส่วนของแถวนี้ (%)", "本行占比 (%)"],
    selected: ["Selected language", "ภาษาที่เลือก", "选定语言"],
    discoveryLanguageFilter: ["Discovery language filter", "ตัวกรองภาษาสำหรับการค้นหา", "测试发现语言筛选"],
    fullTrackedFiles: ["Full tracked files", "ไฟล์ที่ Git ติดตามทั้งหมด", "全部跟踪文件"],
    languageSelectedFiles: ["Language-selected files", "ไฟล์ในภาษาที่เลือก", "选定语言文件"],
    unrestrictedLanguages: ["All languages (unrestricted)", "ทุกภาษา (ไม่จำกัด)", "所有语言（不限制）"],
    fullInventoryNote: ["Figure 0 is not restricted by that filter. Stripes mark the selected-language subset before test or folder/file scan exclusions.", "รูป 0 ไม่ถูกจำกัดด้วยตัวกรองนี้ ลายเส้นแสดงไฟล์ภาษาที่เลือกก่อนยกเว้นเทสต์หรือไฟล์/โฟลเดอร์จากการสแกน", "图 0 不受此筛选限制。斜线标出测试及目录／文件扫描排除前的选定语言子集。"],
    fullInventoryUnrestrictedNote: ["The unrestricted language inventory includes every tracked regular file. This is before test or folder/file scan exclusions.", "เมื่อไม่จำกัดภาษา จะนับไฟล์ปกติทั้งหมดที่ Git ติดตาม ก่อนยกเว้นเทสต์หรือไฟล์/โฟลเดอร์จากการสแกน", "不限语言时包含全部 Git 跟踪普通文件，尚未应用测试及目录／文件扫描排除。"],
    highlighted: ["Highlighted scope", "ขอบเขตที่เน้น", "突出显示的范围"],
    unset: ["Manual scope unset", "ยังไม่ได้ตั้งค่าขอบเขตด้วยตนเอง", "未配置手动范围"],
    candidates: ["Discovered candidates", "ไฟล์ทดสอบที่ตรวจพบ", "候选测试文件"],
    unsetNote: ["Striping marks an unset manual scope, not evidence of an additional exclusion.", "ลายเส้นแสดงขอบเขตด้วยตนเองที่ยังไม่ได้ตั้งค่า ไม่ใช่หลักฐานของการตัดออกเพิ่มเติม", "斜线表示手动范围未配置，并非额外排除的证据。"],
    missing: ["N/A", "ไม่มีข้อมูล", "不可用"],
    missingRows: ["Some chart rows have missing or inconsistent data. They are shown as N/A, never as zero.", "ข้อมูลบางแถวขาดหายหรือไม่สอดคล้องกัน จึงแสดงว่าไม่มีข้อมูลและไม่แทนด้วยศูนย์", "部分图表行的数据缺失或不一致，因此标为不可用，而不计作零。"],
    zero: ["No observations", "ไม่มีหน่วยสังเกต", "无观察记录"],
    scrollNote: ["Scroll within the chart to explore all rows; exact values are also in the table below.", "เลื่อนภายในกราฟเพื่อดูทุกแถว ตัวเลขที่แน่นอนอยู่ในตารางด้านล่างด้วย", "在图表内滚动以查看全部数据行；下方表格也提供精确数值。"],
    noRows: ["No chart rows are available for this repository selection.", "ไม่มีข้อมูลกราฟสำหรับที่เก็บโค้ดที่เลือก", "所选仓库没有可用的图表行。"],
    languagesNote: ["All tracked regular files in each pinned repository are counted; hatching marks selected discovery languages, not a filter on the totals.", "นับไฟล์ปกติทั้งหมดที่ติดตามในที่เก็บโค้ดตามคอมมิตที่กำหนด ลายเส้นแสดงภาษาที่เลือกค้นหา แต่ไม่ตัดออกจากยอดรวม", "统计各固定版本仓库的全部 Git 跟踪普通文件；斜线标记发现测试时选定的语言，而非总数筛选。"],
    activeNote: ["This figure uses the archived run’s active source scope. The comparison scope selector does not redefine it.", "รูปนี้ใช้ขอบเขตซอร์สที่ใช้งานในการรันที่จัดเก็บไว้ ตัวเลือกขอบเขตเปรียบเทียบไม่เปลี่ยนขอบเขตนี้", "本图使用该归档运行的生效源文件范围，不会随对比范围选择器重新定义。"],
    scopesNote: ["Alternative scopes are overlapping cohorts; the selected scope is highlighted and others remain visible for comparison.", "ขอบเขตทางเลือกเป็นกลุ่มข้อมูลที่ทับซ้อนกัน เน้นขอบเขตที่เลือกและคงขอบเขตอื่นไว้เพื่อเปรียบเทียบ", "各备选范围相互重叠；突出显示选中范围，并保留其他范围以便比较。"],
    matchingNote: ["Each bar partitions the RQ1-selected files of that repository and scope into five matching outcomes.", "แต่ละแท่งแบ่งไฟล์ที่คัดเลือกสำหรับ RQ1 ของที่เก็บโค้ดและขอบเขตนั้นเป็นห้าผลลัพธ์การจับคู่", "每条柱形将相应仓库及范围的 RQ1 入选文件划分为五类匹配结果。"],
    timingNote: ["Each bar uses the matching-status file count as its denominator. Unresolved and Mixed outcomes remain in the counts.", "แต่ละแท่งใช้จำนวนไฟล์ของสถานะการจับคู่เป็นตัวหาร โดยคง Unresolved และ Mixed ไว้ในการนับ", "每条柱形以相应匹配状态的文件数为分母，并保留 Unresolved 和 Mixed 结果。"],
    baselineMatchingNote: ["Single (heuristic) is the archived Linked category. Each bar partitions all selected files; Multiple targets is not applicable to the single-target Baseline. Heuristic links are not verified assertions.", "เป้าหมายเดี่ยว (ฮิวริสติก) คือหมวด Linked ที่บันทึกไว้ แต่ละแท่งแบ่งไฟล์ที่คัดเลือกทั้งหมด หลายเป้าหมายไม่เกี่ยวข้องกับ Baseline แบบเป้าหมายเดียว ลิงก์ฮิวริสติกไม่ใช่ assertion ที่ยืนยันแล้ว", "单一目标（启发式）即归档中的 Linked 类别。每条柱形划分全部入选文件；多个目标不适用于单目标基线。启发式关联并非已验证断言。"],
    baselineTimingNote: ["Recorded Vic Baseline at the pinned snapshot: the denominator is all selected test files. Unresolved includes files with no usable link or unresolved Git history; each file has at most one linked module.", "Vic Baseline ที่บันทึก ณ snapshot ที่ตรึงไว้: ใช้ไฟล์ทดสอบที่คัดเลือกทั้งหมดเป็นตัวหาร Unresolved รวมไฟล์ที่ไม่มีลิงก์ที่ใช้ได้หรือประวัติ Git ที่ยังไม่ชัดเจน แต่ละไฟล์มีโมดูลที่เชื่อมโยงได้ไม่เกินหนึ่งไฟล์", "已记录的固定快照 Vic 基线：以全部入选测试文件为分母。Unresolved 包括无可用关联或 Git 历史未解析的文件；每个文件最多关联一个模块。"],
    aggregateFile: ["Legacy aggregate timing: shares are of the timing outcomes actually reported, not a matching-status breakdown or all selected files.", "ลำดับเวลารวมจากข้อมูลเดิม: สัดส่วนเทียบกับผลลัพธ์เวลาที่รายงานจริง ไม่ใช่การแจกแจงสถานะการจับคู่หรือไฟล์ที่เลือกทั้งหมด", "旧版汇总时序：比例以实际报告的时序结果为分母，并非匹配状态交叉细分或全部入选文件。"],
    aggregateSingle: ["Legacy aggregate timing: shares are of the Single-module timing outcomes actually reported; unavailable outcomes are not inferred.", "ลำดับเวลารวมจากข้อมูลเดิม: สัดส่วนเทียบกับผลลัพธ์เวลาของโมดูลเดียวที่รายงานจริง ไม่อนุมานผลลัพธ์ที่ไม่มีข้อมูล", "旧版汇总时序：比例以实际报告的 Single 模块时序结果为分母，不推断缺失结果。"],
    comparatorNote: ["Interactive view of the paired Snapshot comparator; the original PNG retains the archived primary observation basis.", "กราฟแบบโต้ตอบของผลเปรียบเทียบ Snapshot ในกลุ่มเดียวกัน รูป PNG ต้นฉบับยังใช้ฐานการสังเกตหลักของการรันที่จัดเก็บไว้", "此互动图显示同组 Snapshot 对照结果；原始 PNG 保留归档运行的主要观察基准。"],
    comparatorMissing: ["The same-cohort Snapshot comparator does not contain sufficient verified counts for this chart.", "ผลเปรียบเทียบ Snapshot ในกลุ่มเดียวกันไม่มีจำนวนที่ยืนยันได้เพียงพอสำหรับกราฟนี้", "同组 Snapshot 对照缺少足够的已验证计数，无法绘制本图。"],
    other_parsed: ["Other parsed files", "ไฟล์อื่นที่แยกวิเคราะห์ได้", "可解析的其他文件"],
    test_candidates: ["Test candidates (union)", "ไฟล์ทดสอบที่ตรวจพบ (ยูเนียน)", "候选测试（并集）"],
    both_detectors: ["Both detectors", "ทั้งสองตัวตรวจหา", "两种检测器均发现"],
    tree_sitter_only: ["Tree-sitter only", "เฉพาะ Tree-sitter", "仅 Tree-sitter"],
    pattern_only: ["Path pattern only", "เฉพาะกฎชื่อไฟล์", "仅路径规则"],
    parse_errors: ["Parse errors", "ข้อผิดพลาดการแยกวิเคราะห์", "解析错误"],
    incomplete_artifacts: ["Incomplete files", "ไฟล์ที่ไม่สมบูรณ์", "不完整文件"],
    retained: ["Retained source files", "ไฟล์ซอร์สที่เหลือ", "保留源文件"],
    other: ["Other", "อื่น ๆ", "其他"],
    included: ["No exclusions", "ไม่ตัดออก", "不排除"],
    automatic: ["Automatic", "อัตโนมัติ", "自动"],
    manual: ["Manual", "กำหนดเอง", "手动"],
    active: ["Active custom", "ขอบเขตปัจจุบัน", "当前自定义"],
  };

  const LANGUAGES = {
    python: "Python", java: "Java", scala: "Scala", javascript: "JavaScript", typescript: "TypeScript",
    go: "Go", c: "C", cpp: "C++", csharp: "C#", rust: "Rust", dart: "Dart", kotlin: "Kotlin", r: "R",
    ruby: "Ruby", php: "PHP", swift: "Swift", shell: "Shell", bash: "Shell", sql: "SQL",
  };
  const LANGUAGE_COLORS = {
    python: "#a9d6ec", java: "#f2d4a5", scala: "#eec0c9", javascript: "#f3e59d", typescript: "#b1c8f2",
    go: "#b1dfde", c: "#bdcae3", cpp: "#c1b9e6", rust: "#e4ba9f", dart: "#a6d8f0",
    kotlin: "#dec4ea", r: "#bedcad", ruby: "#f0bcbc", other: "#d9dedf",
  };
  const SOURCE_COLORS = {
    other_parsed: "#e3e9ea", test_candidates: "#a3d7bb", both_detectors: "#87cfb4",
    tree_sitter_only: "#a5cde9", pattern_only: "#d2bfe8",
    parse_errors: "#edb4ac", incomplete_artifacts: "#efdaa1",
  };
  const MATCH_COLORS = {
    Single: "#9ed5b7", Multiple: "#b1c9ec", Ambiguous: "#ecd4a2",
    Unmatched: "#c6d0d9", "Review required": "#dec1dd",
  };
  const BASELINE_MATCH_COLORS = {
    Linked: "#c8b5e6", Ambiguous: "#f0d4a0", Unmatched: "#bacbd5", Unsupported: "#e2e7ec",
  };
  const TIMING_COLORS = {
    Before: "#a2d2f2", Same: "#b8dfa7", After: "#f1b9a8",
    Mixed: "#ebcf92", Unclear: "#cfbde7", Unresolved: "#e1e5e9",
  };
  const PAIR_TIMING_COLORS = {Before:"#98c9b4", Same:"#aac8e8", After:"#eed0a3", Unclear:"#bfcbd7", "History unresolved":"#e2e7ec"};
  const MODE_COLORS = { included: "#b6c8e8", automatic: "#9cd9c2", manual: "#e7c6a1", active: "#cfb8e4" };
  const FALLBACK_COLORS = ["#b3c8e6", "#b8ded0", "#f0d9a4", "#d0c4e5", "#eac0c2", "#b8dadb", "#dbe4c8"];

  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"})[c]);
  }

  function translate(key, locale) {
    const localized = WORDS[key] || window.RQ1_RESULTS_I18N?.[key];
    return localized?.[LOCALE_INDEX[locale] ?? 0] || localized?.[0] || key;
  }

  function titleFor(id, locale) { return translate(`${id}.title`, locale); }

  function labelFor(key, locale) {
    return LANGUAGES[key] || translate(key, locale);
  }

  function integer(value) {
    // Archive values and the validated CSV compatibility layer use integers.
    if (typeof value === "string" && /^\d+$/.test(value.trim())) value = Number(value.trim());
    return Number.isSafeInteger(value) && value >= 0 ? value : null;
  }

  function sum(values) {
    return values.every(value => value !== null) ? integer(values.reduce((a, b) => a + b, 0)) : null;
  }

  function format(value, locale) {
    if (value === null || value === undefined) return translate("missing", locale);
    return new Intl.NumberFormat(locale === "en" ? "en-GB" : locale).format(value);
  }

  function formatShare(value, denominator, locale) {
    if (value === null || denominator === null || !denominator || value > denominator) return translate("missing", locale);
    const ratio = value / denominator;
    return ratio > 0 && ratio < .0005 ? "<0.1%" : new Intl.NumberFormat(locale === "en" ? "en-GB" : locale, {
      style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1,
    }).format(ratio);
  }

  function groupTitle(row, showRepo, locale) {
    const labels = [];
    if (showRepo || !row.mode) labels.push(row.repo);
    if (row.mode) labels.push(labelFor(row.mode, locale));
    if (row.method) labels.push(translate(row.method==="vic_original"?"vicOriginalMethod":row.method==="hybrid"?(row.hybridPolicyVersion===2?"hybridUnionName":"hybridLegacyName"):row.method==="assertion"?"assertionMethod":"baselineMethod",locale));
    if (row.targetBasis) labels.push(translate(row.targetBasis==="origin"?"originBasis":"snapshotBasis",locale));
    if (row.matchStatus) labels.push(labelFor(row.matchStatus, locale));
    return labels.join(" · ");
  }

  function rowTitle(row, locale) {
    return groupTitle(row, true, locale);
  }

  function isSameCohort(summary) {
    const baseline = summary?.rq1_snapshot_baseline;
    const selected = integer(summary?.rq1_selected);
    return !!baseline && selected !== null && selected === integer(baseline.rq1_selected);
  }

  function checkedMatrix(summary) {
    if (!isSameCohort(summary)) return null;
    const row = summary.rq1_snapshot_baseline;
    const matrix = row.rq1_timing_by_match;
    if (!matrix || typeof matrix !== "object") return null;
    for (const [status, field] of Object.entries(MATCH_FIELDS)) {
      const total = sum(TIMINGS.map(key => integer(matrix[status]?.[key])));
      if (total === null || total !== integer(row[field])) return null;
    }
    for (const timing of TIMINGS) {
      const column = sum(Object.keys(MATCH_FIELDS).map(key => integer(matrix[key]?.[timing])));
      if (column === null || column !== integer(row[FILE_FIELDS[timing]])) return null;
    }
    const total = sum(Object.values(MATCH_FIELDS).map(field => integer(row[field])));
    return total === integer(row.rq1_selected) ? matrix : null;
  }

  function comparatorRows(payload, dataset) {
    const lookup = new Map((dataset?.rows || []).map(row => [JSON.stringify([row.repo, row.mode]), row]));
    return payload.rows.map(row => {
      const summary = lookup.get(JSON.stringify([row.repo, row.mode]));
      const baseline = summary?.rq1_snapshot_baseline;
      if (!isSameCohort(summary)) return { ...row, available: false, total: null, values: {} };
      let values = {};
      let total = null;
      if (payload.id === "rq1_matching") {
        values = Object.fromEntries(payload.categories.map(category => [category, integer(baseline[MATCH_FIELDS[category]])]));
        total = integer(baseline.rq1_selected);
      } else if (payload.kind === "matrix" || row.matchStatus) {
        const matrix = checkedMatrix(summary);
        if (!matrix || !row.matchStatus) return { ...row, available: false, total: null, values: {} };
        values = Object.fromEntries(payload.categories.map(category => [category, integer(matrix[row.matchStatus]?.[category])]));
        total = integer(baseline[MATCH_FIELDS[row.matchStatus]]);
      } else {
        const fields = payload.timingScope === "single" ? SINGLE_FIELDS : FILE_FIELDS;
        values = Object.fromEntries(payload.categories.map(category => [category, integer(baseline[fields[category]])]));
        total = sum(Object.values(values));
      }
      return { ...row, values, total, available: total !== null && sum(Object.values(values)) === total };
    });
  }

  function normalizeRow(row, categories) {
    const values = Object.fromEntries(categories.map(key => [key, integer(row.values?.[key])]));
    const total = integer(row.total);
    const valid = row.available !== false && total !== null && sum(Object.values(values)) === total;
    return { ...row, values, total, valid };
  }

  // Figure 0 always has a full-tree denominator. Derive the language-gate
  // subtotal from the archived chart's own selectedLanguages and values,
  // never from the current main.py configuration or the test candidate count.
  function selectedLanguageKeys(payload) {
    if (payload.selectedLanguages === null) return [];
    return Array.isArray(payload.selectedLanguages) &&
      payload.selectedLanguages.every(key=>typeof key==="string")
      ? [...new Set(payload.selectedLanguages)] : null;
  }
  function selectedLanguageLabel(payload, locale) {
    const keys=selectedLanguageKeys(payload);
    return keys===null?translate("missing",locale):
      keys.length?keys.map(key=>labelFor(key,locale)).join(" + "):translate("unrestrictedLanguages",locale);
  }
  function selectedLanguageCount(payload, row) {
    const keys=selectedLanguageKeys(payload);
    if (!row.valid || keys===null) return null;
    if (!keys.length) return row.total;
    // For an unsupported/missing category, the subset is not measurable.
    return sum(keys.map(key=>integer(row.values[key])));
  }
  function languageMetrics(payload,row,locale) {
    const selectedCount=selectedLanguageCount(payload,row);
    const selectedLabel=selectedLanguageLabel(payload,locale);
    const total=row.valid?row.total:null;
    return `<div class="rq1-viz-total rq1-viz-language-metrics" aria-label="${esc(translate("discoveryLanguageFilter",locale))}">
      <span class="rq1-viz-language-metric" data-viz-full-file-total="${esc(total ?? "")}"><span>${esc(translate("fullTrackedFiles",locale))}</span> <b>${esc(format(total,locale))}</b></span>
      <span class="rq1-viz-language-metric rq1-viz-language-selected" data-viz-selected-language-count="${esc(selectedCount ?? "")}"><span>${esc(translate("languageSelectedFiles",locale))} · ${esc(selectedLabel)}</span> <b>${esc(format(selectedCount,locale))}</b></span></div>`;
  }

  function selectColor(payload, key, index) {
    const palette = payload.id === "languages" ? LANGUAGE_COLORS
      : payload.id === "exclusions" ? MODE_COLORS
      : payload.id === "rq1_matching" ? MATCH_COLORS
      : ["baseline_matching","vic_original_matching"].includes(payload.id) ? BASELINE_MATCH_COLORS
      : PAIR_FIGURES.includes(payload.id) ? PAIR_TIMING_COLORS
      : ["rq1_timing","baseline_timing"].includes(payload.id) ? TIMING_COLORS : SOURCE_COLORS;
    return palette[key] || FALLBACK_COLORS[index % FALLBACK_COLORS.length];
  }

  function categoriesFor(payload, rows) {
    if (payload.id !== "exclusions") return payload.categories;
    // Scan exclusions are grouped by mode; an unset manual scope is still
    // shown as the repeated no-exclusion count recorded by the analysis.
    const modes = [...new Set(rows.map(row => row.mode || "active"))];
    return [...MODES.filter(mode => modes.includes(mode)), ...modes.filter(mode => !MODES.includes(mode))];
  }

  function scaleFor(rows) {
    const highest = Math.max(0, ...rows.filter(row => row.valid).map(row => row.total));
    if (highest <= 4) {
      const maximum = Math.max(1, highest);
      return { maximum, ticks: Array.from({ length: maximum + 1 }, (_, index) => index) };
    }
    const step = highest / 4;
    const magnitude = Math.pow(10, Math.floor(Math.log10(step)));
    const factor = [1, 2, 5, 10].find(value => value * magnitude >= step) || 10;
    const increment = factor * magnitude;
    const n = Math.ceil(highest / increment);
    return { maximum: n * increment, ticks: Array.from({ length: n + 1 }, (_, index) => index * increment) };
  }

  function pctWidth(value, total) {
    return total > 0 ? Math.max(0, Math.min(100, value * 100 / total)) : 0;
  }

  function axis(values, locale, share) {
    const max = values.at(-1) || 1;
    return values.map((value, i) => `<span class="rq1-viz-tick${i === 0 ? " first" : i === values.length - 1 ? " last" : ""}" style="left:${100 * value / max}%">${esc(format(value, locale))}${share ? "%" : ""}</span>`).join("");
  }

  function markHatch(payload, row, category) {
    return (payload.id === "languages" && Array.isArray(payload.selectedLanguages) && payload.selectedLanguages.includes(category))
      || (payload.id === "exclusions" && row.mode === "manual" && row.manualConfigured === false)
      || (PAIR_FIGURES.includes(payload.id) && category === "History unresolved")
      || (["rq1_timing","baseline_timing"].includes(payload.id) && category === "Unresolved");
  }

  function markFlow(payload, row, key, options) {
    // A flowing stripe is a visual emphasis on a selected research outcome,
    // not a claim of a running analysis. Semantic hatch segments retain their
    // distinct stripe pattern and use the same Bootstrap animation.
    if (row.mode && options.mode && row.mode !== options.mode) return false;
    if (payload.id === "rq1_matching") return key === "Single";
    if (["baseline_matching","vic_original_matching"].includes(payload.id)) return key === "Linked";
    if (["rq1_timing","baseline_timing",...PAIR_FIGURES].includes(payload.id)) return key === "Before";
    if (payload.id === "files" || payload.id === "test_exclusions") return key === "both_detectors" || key === "test_candidates";
    return false;
  }

  function legendMarkup(payload, legendKeys, options) {
    const { locale } = options;
    return legendKeys.map((key, idx) => {
      const hatched = payload.id === "languages" && payload.selectedLanguages?.includes?.(key);
      const caption = labelFor(key, locale);
      return `<button type="button" class="btn btn-sm rq1-viz-legend-item${hatched ? " is-hatched" : ""}" data-viz-category="${esc(key)}" aria-pressed="true" title="${esc(caption)}">
        <span class="rq1-viz-swatch${hatched ? " is-hatched" : ""}" aria-hidden="true" style="--viz-color:${selectColor(payload, key, idx)}"></span>
        <span>${esc(caption)}</span>
        ${hatched ? `<span class="rq1-viz-language-mark" aria-label="${esc(translate("selected", locale))}">✓</span>` : ""}
      </button>`;
    }).join("");
  }

  function renderTrack(payload, row, scale, legendKeys, options) {
    const { locale } = options;
    if (!row.valid) return `<div class="rq1-viz-track rq1-viz-unavailable"><span>${esc(translate("missing", locale))}</span></div>`;
    if (row.total === 0) return `<div class="progress rq1-viz-track rq1-viz-empty" role="img" aria-label="${esc(translate("zero", locale))}"><span>${esc(translate("zero", locale))}</span></div>`;
    const segments = payload.categories.flatMap(key => {
      const value = row.values[key];
      if (value === 0 || value === null) return [];
      const legendKey = payload.id === "exclusions" ? row.mode || "active" : key;
      const caption = payload.id === "exclusions" ? translate("retained", locale) : labelFor(key, locale);
      const candidate = integer(row.candidates);
      const context = candidate !== null && (payload.id === "rq1_matching" || payload.id === "rq1_timing") ? ` · ${translate("candidates", locale)}: ${format(candidate, locale)}` : "";
      const share = payload.id === "exclusions" ? "" : ` (${formatShare(value, row.total, locale)})`;
      const tip = `${rowTitle(row, locale)} — ${caption}: ${format(value, locale)}${share}${context}`;
      const countWidth = pctWidth(value, scale.maximum);
      const shareWidth = pctWidth(value, row.total);
      const hatch = markHatch(payload, row, key);
      const flow = !hatch && markFlow(payload, row, key, options);
      const striped = hatch || flow;
      const color = selectColor(payload, legendKey, legendKeys.indexOf(legendKey));
      return [`<span tabindex="0" role="img" title="${esc(tip)}" aria-label="${esc(tip)}" data-viz-tip="${esc(tip)}" data-viz-segment="${esc(legendKey)}"
          class="progress-bar rq1-viz-segment${hatch ? " is-hatched" : ""}${striped ? " progress-bar-striped progress-bar-animated" : ""}${flow ? " rq1-viz-flow" : ""}${countWidth < 14 ? " compact-label" : ""}"
          data-viz-count="${countWidth.toFixed(8)}" data-viz-share="${shareWidth.toFixed(8)}" style="--viz-color:${color};width:${countWidth.toFixed(8)}%">
          <span aria-hidden="true" class="rq1-viz-value" data-viz-value-count="${esc(format(value,locale))}" data-viz-value-share="${esc((shareWidth > 0 && shareWidth < 0.05 ? "<0.1" : shareWidth.toFixed(1)) + "%")}">${esc(format(value, locale))}</span>
        </span>`];
    }).join("");
    return `<div class="progress rq1-viz-track" role="group" aria-label="${esc(rowTitle(row, locale))}">${segments}</div>`;
  }

  function renderRow(payload, row, scale, legendKeys, options, hasGroupHeading) {
    const { locale } = options;
    const highlighted = !!row.mode && row.mode === options.mode;
    const unset = row.mode === "manual" && row.manualConfigured === false;
    // Unavailable values may coexist with denominator metadata; show N/A on
    // the bar to avoid presenting an incomplete stack as a measured total.
    return `<div class="rq1-viz-row${highlighted ? " is-highlighted" : ""}" data-repo="${esc(row.repo)}" data-mode="${esc(row.mode || "")}"${row.matchStatus ? ` data-match-status="${esc(row.matchStatus)}"` : ""}${row.method ? ` data-method="${esc(row.method)}" data-target-basis="${esc(row.targetBasis)}"` : ""}>
      <span class="rq1-viz-row-label">${esc(groupTitle(row, !hasGroupHeading, locale))}${highlighted ? `<span title="${esc(translate("highlighted", locale))}" class="rq1-viz-mode-mark" aria-label="${esc(translate("highlighted", locale))}">●</span>` : ""}
      ${unset ? `<span class="badge rounded-pill rq1-viz-unset">${esc(translate("unset", locale))}</span>` : ""}</span>
      ${renderTrack(payload, row, scale, legendKeys, options)}
      ${payload.id==="languages"?languageMetrics(payload,row,locale):`<strong class="rq1-viz-total">${esc(format(row.valid ? row.total : null, locale))}</strong>`}
    </div>`;
  }

  function renderRows(payload, rows, scale, legendKeys, options) {
    const groupByRepo = rows.some(row => row.mode || row.matchStatus) && payload.id !== "files";
    if (!groupByRepo) return rows.map(row => renderRow(payload, row, scale, legendKeys, options, false)).join("");
    const groups = new Map();
    for (const row of rows) {
      if (!groups.has(row.repo)) groups.set(row.repo, []);
      groups.get(row.repo).push(row);
    }
    return [...groups.entries()].map(([repo, group]) => `<section class="rq1-viz-repo-group" aria-label="${esc(repo)}">
      <div class="rq1-viz-repo-title">${esc(repo)}</div>
      ${group.map(row => renderRow(payload, row, scale, legendKeys, options, true)).join("")}
    </section>`).join("");
  }

  function tableFor(payload, rows, options) {
    const { locale } = options;
    const heading = payload.categories.map(key => `<th scope="col">${esc(labelFor(key, locale))}</th>`).join("");
    const includeCandidates = (payload.id === "rq1_matching" || payload.id === "rq1_timing")
      && rows.some(row => integer(row.candidates) !== null);
    const candidatesHeading = includeCandidates ? `<th scope="col">${esc(translate("candidates", locale))}</th>` : "";
    const languageFigure=payload.id==="languages";
    const languageHeading=languageFigure?`<th scope="col">${esc(translate("languageSelectedFiles",locale))} · ${esc(selectedLanguageLabel(payload,locale))}</th>`:"";
    // Keep partially measured values visible for audit, but the chart refuses
    // to draw a stack whose components cannot be reconciled with its total.
    const body = rows.map(row => `<tr${row.valid ? "" : ' class="rq1-viz-invalid-row"'}><th scope="row">${esc(rowTitle(row, locale))}</th>${payload.categories.map(key => `<td>${esc(format(row.values[key], locale))}</td>`).join("")}<td class="rq1-viz-table-total">${esc(format(row.total, locale))}</td>${includeCandidates ? `<td>${esc(format(integer(row.candidates), locale))}</td>` : ""}${languageFigure?`<td>${esc(format(selectedLanguageCount(payload,row),locale))}</td>`:""}</tr>`).join("");
    return `<details class="rq1-viz-details"><summary>${esc(translate("dataTable", locale))}</summary><div class="table-responsive rq1-viz-table-scroll" tabindex="0"><table class="table table-sm table-striped align-middle rq1-viz-table"><thead><tr><th scope="col">${esc(translate("row", locale))}</th>${heading}<th scope="col">${esc(translate(languageFigure?"fullTrackedFiles":"total", locale))}</th>${candidatesHeading}${languageHeading}</tr></thead><tbody>${body}</tbody></table></div></details>`;
  }

  function noteFor(payload, locale) {
    const notes = { languages: "languagesNote", files: "activeNote", exclusions: "scopesNote", test_exclusions: "scopesNote", rq1_matching: "matchingNote",
      baseline_matching: "baselineMatchingNote", baseline_timing: "baselineTimingNote",
      pair_git_timing:"pairGitNote",pair_pr_adjusted_timing:"pairPrNote",vic_original_matching:"vicOriginalMatchingCaption",vic_original_timing:"vicOriginalTimingCaption" };
    if (payload.id === "rq1_timing") {
      return translate(payload.kind === "aggregate" ? payload.timingScope === "single" ? "aggregateSingle" : "aggregateFile" : "timingNote", locale);
    }
    if(payload.id==="pair_pr_adjusted_timing" && payload.rows.some(row=>row.hybridPolicyVersion===2)) return translate("hybridUnionPRDesc",locale);
    if(payload.id==="pair_pr_adjusted_timing" && payload.rows.some(row=>["hybrid","vic_original"].includes(row.method))) return translate("hybridPrCaption",locale);
    return translate(notes[payload.id], locale);
  }

  function validPayload(figure) {
    const payload = figure?.data;
    return payload && FIGURES.includes(figure.id) && (payload.id === figure.id || payload.id === undefined)
      && Array.isArray(payload.categories) && payload.categories.length > 0
      && payload.categories.every(key => typeof key === "string")
      && new Set(payload.categories).size === payload.categories.length
      && Array.isArray(payload.rows) && payload.rows.every(row => row && typeof row.repo === "string");
  }

  function render(figure, supplied = {}) {
    if (!validPayload(figure)) return null;
    const options = { locale: "en", repo: "*", mode: null, basis: "primary", dataset: null, large: false, ...supplied };
    const { locale } = options;
    const payload = { ...figure.data, id: figure.id };
    const comparator = options.basis === "baseline" && (payload.id === "rq1_matching" || payload.id === "rq1_timing");
    const pairFigure=PAIR_FIGURES.includes(payload.id);
    const selectedBasis=options.basis==="baseline"?"snapshot":options.dataset?.targetBasis;
    const selectedMethods=Array.isArray(options.methods)?options.methods.map(m=>m==="primary"?"assertion":m):null;
    const baseRows = comparator ? comparatorRows(payload, options.dataset) : payload.rows;
    const rows = baseRows.filter(row => (Array.isArray(options.repos) ? options.repos.includes(row.repo) :
        options.repo === "*" || !options.repo || row.repo === options.repo)
        && (!options.selectionLocked || !row.mode || row.mode === options.mode || row.mode==="standalone" && row.method==="vic_original")
        && (!pairFigure || ((!selectedMethods || selectedMethods.includes(row.method)) &&
          (["baseline","vic_original"].includes(row.method)||!selectedBasis||row.targetBasis===selectedBasis))))
      .map(row => normalizeRow(row, payload.categories));
    const legendKeys = categoriesFor(payload, rows);
    const scale = scaleFor(rows);
    const shareEnabled = payload.id !== "exclusions";
    const initialScale = shareEnabled && options.scale === "share" ? "share" : "count";
    const sourceKind = figure.sourceKind || payload.sourceKind;
    const note = translate(payload.id === "exclusions" ? "inspectCount" : "inspect", locale);
    const allMissing = comparator && rows.length > 0 && rows.every(row => !row.valid);
    const notes = [noteFor(payload, locale)];
    if (rows.length > 7) notes.push(translate("scrollNote", locale));
    if (payload.id === "exclusions" && rows.some(row => row.mode === "manual" && row.manualConfigured === false)) notes.push(translate("unsetNote", locale));
    if (comparator) notes.push(translate("comparatorNote", locale));
    if (allMissing) notes.push(translate("comparatorMissing", locale));
    else if (rows.some(row => !row.valid)) notes.push(translate("missingRows", locale));

    return `<section class="rq1-viz card${options.large ? " rq1-viz-large" : ""}" data-rq1-viz="${esc(payload.id)}" data-viz-initial-scale="${initialScale}" style="--viz-grid-size:${100 / Math.max(1,scale.ticks.length - 1)}%" aria-label="${esc(titleFor(payload.id, locale))}">
      <div class="rq1-viz-header">
        <span class="badge rounded-pill rq1-viz-source">${esc(translate(sourceKind === "summary-derived" ? "derived" : sourceKind === "pinned-tree-derived" ? "pinnedDerived" : "stored", locale))}</span>
        ${shareEnabled && !options.selectionLocked ? `<div class="btn-group btn-group-sm rq1-viz-scale" role="group" aria-label="${esc(translate("modeScale", locale))}"><button type="button" class="btn rq1-viz-scale-btn is-active" data-viz-scale="count" aria-pressed="true">${esc(translate("count", locale))}</button><button type="button" class="btn rq1-viz-scale-btn" data-viz-scale="share" aria-pressed="false">${esc(translate("share", locale))}</button></div>` : ""}
      </div>
      ${payload.id==="languages"?`<p class="rq1-viz-language-context"><strong>${esc(translate("discoveryLanguageFilter",locale))}: ${esc(selectedLanguageLabel(payload,locale))}</strong><br>${esc(translate(selectedLanguageKeys(payload)?.length===0?"fullInventoryUnrestrictedNote":"fullInventoryNote",locale))}</p>`:""}
      <div class="rq1-viz-legend" role="group" aria-label="${esc(translate("chartLegend", locale))}">${legendMarkup(payload, legendKeys, options)}</div>
      <p class="rq1-viz-toggle-note">${esc(translate("toggleNote", locale))}</p>
      <div class="rq1-viz-axes">
        <span class="rq1-viz-axis-title" data-viz-axis-title="count">${esc(translate(pairFigure?"axesPairCount":"axesCount", locale))}</span>
        <span class="rq1-viz-axis-title" data-viz-axis-title="share" hidden>${esc(translate("axesShare", locale))}</span>
        <div class="rq1-viz-axis" data-viz-axis="count">${axis(scale.ticks, locale, false)}</div>
        <div class="rq1-viz-axis" data-viz-axis="share" hidden>${axis([0, 25, 50, 75, 100], locale, true)}</div>
      </div>
      <div class="rq1-viz-body" tabindex="0" role="group" aria-label="${esc(titleFor(payload.id, locale))}">
        ${rows.length ? renderRows(payload, rows, scale, legendKeys, options) : `<div class="rq1-viz-none">${esc(translate("noRows", locale))}</div>`}
      </div>
      <div class="rq1-viz-inspect" data-viz-inspect role="status" aria-live="polite" data-viz-default="${esc(note)}">${esc(note)}</div>
      <p class="rq1-viz-note">${esc(notes.join(" "))}</p>
      ${rows.length ? tableFor(payload, rows, options) : ""}
    </section>`;
  }

  function setScale(chart, mode) {
    if (!["count", "share"].includes(mode)) return;
    chart.dataset.vizActiveScale = mode;
    chart.querySelectorAll("[data-viz-scale]").forEach(button => {
      const active = button.dataset.vizScale === mode;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-pressed", String(active));
    });
    chart.querySelectorAll("[data-viz-axis]").forEach(axis => { axis.hidden = axis.dataset.vizAxis !== mode; });
    chart.querySelectorAll("[data-viz-axis-title]").forEach(title => { title.hidden = title.dataset.vizAxisTitle !== mode; });
    chart.querySelectorAll("[data-viz-segment]").forEach(segment => {
      const width = Number(mode === "share" ? segment.dataset.vizShare : segment.dataset.vizCount);
      if (Number.isFinite(width)) {
        segment.style.width = `${Math.max(0, Math.min(100, width))}%`;
        const value = segment.querySelector(".rq1-viz-value");
        if (value) value.textContent = mode === "share" ? value.dataset.vizValueShare : value.dataset.vizValueCount;
        segment.classList.toggle("compact-label", width < 14);
      }
    });
  }

  function setEmphasis(chart, button) {
    const category = button.dataset.vizCategory;
    const active = button.getAttribute("aria-pressed") !== "true";
    button.setAttribute("aria-pressed", String(active));
    button.classList.toggle("is-muted", !active);
    chart.querySelectorAll("[data-viz-segment]").forEach(segment => {
      if (segment.dataset.vizSegment === category) segment.classList.toggle("is-dimmed", !active);
    });
  }

  function inspect(chart, segment) {
    const status = chart.querySelector("[data-viz-inspect]");
    if (status) status.textContent = segment?.dataset.vizTip || status.dataset.vizDefault || "";
  }

  function bind(root = document) {
    const charts = [...(root.matches?.("[data-rq1-viz]") ? [root] : []), ...root.querySelectorAll("[data-rq1-viz]")];
    for (const chart of charts) {
      if (chart.dataset.vizBound === "true") continue;
      chart.dataset.vizBound = "true";
      if (chart.dataset.vizInitialScale === "share") setScale(chart, "share");
      chart.addEventListener("click", event => {
        const button = event.target.closest?.("[data-viz-scale], [data-viz-category]");
        if (!button || !chart.contains(button)) return;
        if (button.dataset.vizScale) setScale(chart, button.dataset.vizScale);
        else setEmphasis(chart, button);
      });
      for (const type of ["pointerover", "focusin"]) chart.addEventListener(type, event => {
        const segment = event.target.closest?.("[data-viz-tip]");
        if (segment) inspect(chart, segment);
      });
      for (const type of ["pointerout", "focusout"]) chart.addEventListener(type, event => {
        if (!event.target.closest?.("[data-viz-tip]")) return;
        const next = event.relatedTarget?.closest?.("[data-viz-tip]");
        if (!next || !chart.contains(next)) inspect(chart, null);
      });
    }
  }

  window.RQ1_CHARTS = { render, bind };
})();
