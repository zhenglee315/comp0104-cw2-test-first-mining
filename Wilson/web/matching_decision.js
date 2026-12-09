/* Interactive explanation of RepoTestAnalysis._match. No repository mining runs here. */
(function () {
  "use strict";
  const presets = [
    {id: "single", rule: "single", verified: 1, incomplete: false, retained: true, review: false, named: 1},
    {id: "multiple", rule: "multiple", verified: 2, incomplete: true, retained: true, review: false, named: 1},
    {id: "one-gap", rule: "one-gap", verified: 1, incomplete: true, retained: true, review: false, named: 1},
    {id: "no-method", rule: "priority-review", verified: 0, incomplete: false, retained: false, review: false, named: 2},
    {id: "explicit-review", rule: "priority-review", verified: 0, incomplete: true, retained: true, review: true, named: 2},
    {id: "ambiguous", rule: "ambiguous", verified: 0, incomplete: true, retained: true, review: false, named: 2},
    {id: "one-candidate", rule: "one-candidate", verified: 0, incomplete: true, retained: true, review: false, named: 1},
    {id: "unmatched", rule: "unmatched", verified: 0, incomplete: true, retained: true, review: false, named: 0}
  ];
  let state = {...presets[0]};
  let selectedPreset = presets[0].id;
  const escape = value => String(value).replace(/[&<>"']/g, char => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[char]));
  const count = value => value === 2 ? "2+" : String(value);
  const status = {
    single: {label: "Single", internal: "Matched"},
    multiple: {label: "Multiple", internal: "Multiple modules"},
    ambiguous: {label: "Ambiguous", internal: "Ambiguous"},
    unmatched: {label: "Unmatched", internal: "Unmatched"},
    review: {label: "Review required", internal: "Review required"}
  };

  // These conditions mirror the precedence in COMMON/tools_repo.py::_match.
  // The two one-target outcomes flatten its nested incomplete_methods check.
  function classify(s) {
    const complete = s.verified > 0 && !s.incomplete;
    const rules = [
      {id: "multiple", active: s.verified > 1, status: "multiple"},
      {id: "one-gap", active: s.verified === 1 && s.incomplete, status: "review"},
      {id: "single", active: s.verified === 1 && !s.incomplete, status: "single"},
      {id: "priority-review", active: !s.retained || s.review, status: "review"},
      {id: "ambiguous", active: s.named > 1, status: "ambiguous"},
      {id: "one-candidate", active: s.named === 1, status: "review"},
      {id: "unmatched", active: true, status: "unmatched"}
    ];
    const index = rules.findIndex(rule => rule.active);
    return {rule: rules[index].id, status: rules[index].status, complete, index, rules};
  }

  // The controls represent post-tracing evidence, not arbitrary, impossible AST states.
  function normalise(s) {
    if (!s.retained) {
      s.verified = 0;
      s.incomplete = false;
      s.review = false;
    } else if (s.verified === 0 || s.review) {
      s.incomplete = true;
    }
  }

  window.renderMatchingDecision = function (locale = "en") {
    const mount = document.getElementById("matching-decision-lab");
    if (!mount) return;
    const language = locale === "th" ? 1 : locale === "zh-CN" ? 2 : 0;
    const t = (en, th, zh) => [en, th, zh][language];
    const text = {
      header: t("From assertion evidence to a match category", "จากหลักฐาน assertion สู่ประเภทการจับคู่", "从断言证据到匹配类别"),
      intro: t("Explore the exact decision precedence used by <code>RepoTestAnalysis._match</code>. Change the evidence, or select an illustrative preset. The output is a <strong>simulator</strong>, not a new production run or the classification of a saved repository file.", "สำรวจลำดับการตัดสินจริงของ <code>RepoTestAnalysis._match</code> เปลี่ยนหลักฐานหรือเลือกกรณีตัวอย่าง ผลลัพธ์เป็น <strong>แบบจำลอง</strong> ไม่ใช่การรันวิเคราะห์ repository ใหม่หรือผลจัดประเภทไฟล์จริงที่บันทึกไว้", "探索 <code>RepoTestAnalysis._match</code> 的实际判定顺序。修改证据或选择示例。输出是<strong>模拟结果</strong>，而非重新运行生产代码分析或分类某个已保存仓库文件。"),
      unit: t("Count distinct production file paths. Two functions in <code>app/parser.py</code> count as one module. Two imported files do not automatically count as two targets: only the verified behaviour checked by assertions supplies a target.", "นับเส้นทางไฟล์ production ที่ไม่ซ้ำ ฟังก์ชันสองตัวใน <code>app/parser.py</code> นับเป็นโมดูลเดียว การ import สองไฟล์ไม่ได้หมายถึงสองเป้าหมายโดยอัตโนมัติ ต้องมีพฤติกรรมที่ assertion ตรวจสอบและยืนยันเป้าหมายได้", "统计不同的生产代码文件路径。<code>app/parser.py</code> 中的两个函数只算一个模块。导入两个文件不自动意味着两个目标；只有断言实际检查且被验证的行为才提供目标。"),
      presets: t("Illustrative evidence presets", "กรณีหลักฐานตัวอย่าง", "示例证据预设"),
      controls: t("Evidence controls", "ตัวควบคุมหลักฐาน", "证据控制"),
      verified: t("Verified distinct module paths", "เส้นทางโมดูลที่ยืนยันแล้วและไม่ซ้ำ", "不同的已验证模块路径"),
      verifiedHelp: t("Cardinality of the <code>targets</code> set, after declaration verification.", "จำนวนสมาชิกของเซต <code>targets</code> หลังตรวจสอบ declaration", "声明验证后 <code>targets</code> 集合的大小。"),
      retained: t("At least one retained method in the matcher", "มีเมธอดที่ matcher เก็บไว้อย่างน้อยหนึ่งตัว", "匹配器至少保留一个方法"),
      retainedHelp: t("Exclude non-unit methods before counting. A file may still be selected by naming yet contain no method recognised by this matcher.", "ตัดเมธอด non-unit ก่อนนับ ไฟล์อาจถูกคัดเลือกจากชื่อแต่ไม่มีเมธอดที่ matcher นี้รู้จัก", "先排除非单元测试方法再计数。文件可能因命名入选，但没有此匹配器识别的方法。"),
      incomplete: t("At least one incomplete retained method", "มีเมธอดที่เก็บไว้แต่หลักฐานไม่ครบอย่างน้อยหนึ่งตัว", "至少一个保留方法的证据不完整"),
      incompleteHelp: t("No recognised assertion, or a check with no resolved module, leaves a gap. One target plus a gap is not Single.", "ไม่มี assertion ที่รู้จักหรือมี check ที่ resolve โมดูลไม่ได้จะเกิดช่องว่าง หนึ่งเป้าหมายพร้อมช่องว่างไม่ใช่ Single", "没有已识别断言，或某个检查未解析到模块，会形成证据缺口。一个目标加缺口不是 Single。"),
      review: t("Explicit unresolved review evidence (<code>needs_review</code>)", "มีหลักฐาน unresolved ที่ต้องตรวจสอบชัดเจน (<code>needs_review</code>)", "存在明确的未解析审查证据（<code>needs_review</code>）"),
      reviewHelp: t("An unresolved evidence row already supplies a candidate module or reason. This is different from the generic reason added later by <code>_match</code>.", "แถวหลักฐานที่ยังไม่ resolve มี candidate module หรือเหตุผลอยู่แล้ว ต่างจากเหตุผลทั่วไปที่ <code>_match</code> เพิ่มภายหลัง", "未解析证据行原本已有候选模块或原因。这不同于 <code>_match</code> 随后自动添加的通用原因。"),
      named: t("Distinct candidate hints (<code>named</code>)", "candidate hints ที่ไม่ซ้ำ (<code>named</code>)", "不同的候选提示（<code>named</code>）"),
      namedHelp: t("Filename-stem candidates plus explicit candidate paths. Evaluated only when there are no verified targets and no higher-priority review condition.", "candidate จากชื่อไฟล์ร่วมกับเส้นทาง candidate ที่ชัดเจน ใช้ตัดสินเมื่อไม่มีเป้าหมายที่ยืนยันแล้วและไม่มีเงื่อนไข review ที่มีลำดับสูงกว่าเท่านั้น", "文件名词干候选与明确候选路径。仅在没有已验证目标且无更高优先级审查条件时用于判定。"),
      reset: t("Reset to Single preset", "กลับไปตัวอย่าง Single", "重置为 Single 示例"),
      result: t("Predicted match category", "ประเภทการจับคู่ที่จำลองได้", "模拟匹配类别"),
      route: t("Decision path · first satisfied rule wins", "เส้นทางการตัดสิน · ใช้กฎแรกที่เป็นจริง", "判定路径 · 首个满足的规则生效"),
      matched: t("Rule selected", "กฎที่เลือก", "命中规则"),
      failed: t("Not satisfied", "ไม่ตรงเงื่อนไข", "条件不满足"),
      skipped: t("Not evaluated", "ไม่ได้ประเมินต่อ", "不再判断"),
      complete: t("Target evidence complete", "หลักฐานเป้าหมายครบถ้วน", "目标证据完整"),
      internal: t("Internal match_status", "match_status ภายใน", "内部 match_status"),
      example: t("Illustrative source and evidence", "source และหลักฐานตัวอย่าง", "示意源码与证据"),
      exampleNotice: t("Assume the matcher yields the evidence displayed above for the named file. These examples explain the rules; no parser or real repository is executed here.", "สมมติว่า matcher ให้หลักฐานดังที่แสดงสำหรับไฟล์นั้น ตัวอย่างใช้เพื่ออธิบายกฎ ไม่ได้เรียก parser หรือรันวิเคราะห์ repository จริง", "假设匹配器为所示文件产生上述证据。这些示例用于解释规则；此处未执行解析器或真实仓库分析。"),
      manualNotice: t("You changed the evidence controls. Below is an illustrative source for the selected rule, not a derivation of your manually entered evidence.", "คุณเปลี่ยนหลักฐานด้วยตนเอง ด้านล่างเป็น source ตัวอย่างของกฎที่เลือก ไม่ใช่ที่มาของค่าหลักฐานที่ป้อนเอง", "你已手动修改证据。下方是所选规则的示意源码，而非手动输入证据的实际来源。"),
      report: t("REPORT-READY · English", "ข้อความสำหรับรายงาน · ภาษาอังกฤษ", "报告用语 · 英文"),
      more: t("2 or more", "ตั้งแต่ 2 ขึ้นไป", "2 个或以上")
    };
    const categoryText = {
      single: t("Exactly one verified file, with all retained evidence resolved.", "หนึ่งไฟล์ที่ยืนยันได้และหลักฐานที่เก็บไว้ resolve ครบถ้วน", "恰好一个已验证文件，且保留证据均已解析。"),
      multiple: t("Two or more verified files, even when additional target evidence is incomplete.", "ไฟล์ที่ยืนยันได้ตั้งแต่สองไฟล์ แม้หลักฐานเป้าหมายอื่นยังไม่ครบ", "至少两个已验证文件，即使其他目标证据仍不完整。"),
      ambiguous: t("No verified target, no higher-priority review condition and multiple remaining candidate hints.", "ไม่มีเป้าหมายยืนยัน ไม่มีเงื่อนไข review ที่สูงกว่า และเหลือ candidate hints หลายไฟล์", "无已验证目标，无更高优先级审查条件，且剩余多个候选提示。"),
      unmatched: t("No verified target or candidate, and no higher-priority review condition.", "ไม่มีเป้าหมายยืนยันหรือ candidate และไม่มีเงื่อนไข review ที่สูงกว่า", "无已验证目标、无候选，也无更高优先级审查条件。"),
      review: t("One verified file with gaps; missing retained methods or explicit review evidence; or only one unverified candidate.", "หนึ่งไฟล์ที่ยืนยันแล้วแต่มีช่องว่าง ไม่มีเมธอดที่เก็บไว้หรือมีหลักฐานให้ review หรือเหลือ candidate ที่ยังไม่ยืนยันเพียงหนึ่งไฟล์", "一个已验证文件但存在缺口；缺少保留方法或有明确审查证据；或仅有一个未验证候选。")
    };
    const definitions = {
      multiple: {condition: t("Verified targets > 1", "เป้าหมายยืนยัน > 1", "已验证目标 > 1"), reason: t("Assertions identify more than one production module. Additional incomplete methods do not override Multiple.", "assertion ระบุโมดูล production ได้มากกว่าหนึ่งไฟล์ เมธอดอื่นที่หลักฐานไม่ครบไม่เปลี่ยน Multiple", "断言识别出多个生产代码模块。其他不完整方法不会覆盖 Multiple。")},
      "one-gap": {condition: t("Exactly 1 verified target AND incomplete retained evidence", "เป้าหมายยืนยัน 1 และหลักฐานที่เก็บไว้ไม่ครบ", "恰好 1 个已验证目标且保留证据不完整"), reason: t("One module is verified, but at least one retained method has unresolved assertion evidence. The file is not a strict Single match.", "ยืนยันได้หนึ่งโมดูล แต่ยังมีเมธอดที่เก็บไว้และหลักฐาน assertion ไม่ครบ ไฟล์นี้จึงไม่ใช่ Single แบบเข้มงวด", "一个模块已验证，但至少一个保留方法的断言证据未解析，所以不是严格的 Single 匹配。")},
      single: {condition: t("Exactly 1 verified target AND no incomplete retained method", "เป้าหมายยืนยัน 1 และไม่มีเมธอดที่หลักฐานไม่ครบ", "恰好 1 个已验证目标且无不完整保留方法"), reason: t("All analysed retained methods resolve to one production file. The verified target set is complete within the supported evidence.", "เมธอดที่เก็บไว้และวิเคราะห์ทั้งหมด resolve ไปยังไฟล์ production เดียว เซตเป้าหมายครบถ้วนตามหลักฐานที่รองรับ", "所有经过分析的保留方法均解析到同一个生产代码文件。已验证目标集合在受支持证据范围内完整。")},
      "priority-review": {condition: t("No verified targets AND (no retained methods OR explicit review evidence)", "ไม่มีเป้าหมายยืนยัน และ (ไม่มีเมธอดที่เก็บไว้ หรือมีหลักฐาน review ชัดเจน)", "无已验证目标且（无保留方法或存在明确审查证据）"), reason: t("Retained methods lack sufficient verifiable target evidence. This takes precedence over counting filename candidates, even when there are several.", "เมธอดที่เก็บไว้ไม่มีหลักฐานเป้าหมายที่ยืนยันได้เพียงพอ เงื่อนไขนี้มาก่อนการนับ candidate จากชื่อไฟล์ แม้มีหลายไฟล์", "保留方法缺乏充分可验证目标证据。此条件优先于文件名候选计数，即使候选有多个。")},
      ambiguous: {condition: t("No earlier condition AND candidate hints > 1", "ไม่ตรงเงื่อนไขก่อนหน้า และ candidate hints > 1", "未命中前述条件且候选提示 > 1"), reason: t("Several candidate production modules remain, but none is verified by the checked behaviour.", "เหลือโมดูล production ที่เป็นไปได้หลายไฟล์ แต่ไม่มีไฟล์ใดได้รับการยืนยันจากพฤติกรรมที่ตรวจสอบ", "多个生产代码候选模块仍然存在，但检查行为没有验证其中任何一个。")},
      "one-candidate": {condition: t("No earlier condition AND exactly 1 candidate hint", "ไม่ตรงเงื่อนไขก่อนหน้า และ candidate hint 1", "未命中前述条件且恰好 1 个候选提示"), reason: t("A possible counterpart exists, but it is not a verified target. A single filename match is insufficient for Single.", "มีไฟล์คู่ที่เป็นไปได้ แต่ยังไม่ใช่เป้าหมายที่ยืนยันแล้ว ชื่อไฟล์ตรงเพียงหนึ่งไฟล์ไม่พอให้เป็น Single", "存在可能对应模块，但并非已验证目标。仅一个文件名匹配不足以判为 Single。")},
      unmatched: {condition: t("Otherwise: no verified target or candidate hint", "นอกเหนือจากนั้น: ไม่มีเป้าหมายยืนยันหรือ candidate hint", "否则：无已验证目标或候选提示"), reason: t("No verified production target or candidate module was found, with no higher-priority review condition.", "ไม่พบเป้าหมาย production ที่ยืนยันแล้วหรือโมดูล candidate และไม่มีเงื่อนไข review ที่สูงกว่า", "未找到已验证生产代码目标或候选模块，也没有更高优先级审查条件。")}
    };
    const examples = {
      single: {name: t("Single · two calls, one file", "Single · สองการเรียก หนึ่งไฟล์", "Single · 两个调用，一个文件"), file: "tests/test_parser.py", code: `from app.parser import parse, validate\n\ndef test_parser():\n    assert parse("42") == 42\n    assert validate("42")`, files: "app/parser.py", explain: t("Both checked symbols resolve to the same production path. Target count is 1 even with two assertions.", "symbol ที่ตรวจสอบทั้งสอง resolve ไปยังเส้นทาง production เดียว จึงนับเป้าหมาย 1 แม้มีสอง assertion", "两个被检查符号均解析至同一生产代码路径，因此即使有两个断言，目标数也为 1。")},
      multiple: {name: t("Multiple · two confirmed files + gap", "Multiple · สองไฟล์ที่ยืนยันแล้ว + ช่องว่าง", "Multiple · 两个已验证文件加缺口"), file: "tests/test_parser.py", code: `from app.parser import parse\nfrom app.storage import save\n\ndef test_workflow():\n    assert parse("42") == 42\n    assert save(42)\n    assert dynamic_check()`, files: "app/parser.py, app/storage.py", explain: t("Assume parse and save have verified declarations. The dynamic check is unresolved, but distinct verified targets already prove Multiple.", "สมมติว่า declaration ของ parse และ save ยืนยันได้ ส่วน dynamic check ยังไม่ resolve แต่สองเป้าหมายที่ยืนยันแล้วเพียงพอให้เป็น Multiple", "假设 parse 和 save 声明已验证。动态检查尚未解析，但两个不同的已验证目标足以确定 Multiple。")},
      "one-gap": {name: t("Review · one confirmed file + gap", "Review · หนึ่งไฟล์ยืนยันแล้ว + ช่องว่าง", "Review · 一个已验证文件加缺口"), file: "tests/test_parser.py", code: `from app.parser import parse\n\ndef test_parser():\n    assert parse("42") == 42\n    assert dynamic_check()`, files: "app/parser.py", explain: t("The parse declaration is verified, but the second check is not. Single requires complete retained evidence.", "ยืนยัน declaration ของ parse ได้ แต่การตรวจที่สองยังไม่ยืนยัน Single ต้องการหลักฐานที่เก็บไว้ครบถ้วน", "parse 声明已验证，但第二个检查未验证。Single 要求保留证据完整。")},
      "no-method": {name: t("Review · no recognised retained method", "Review · ไม่มีเมธอดที่เก็บไว้และรู้จัก", "Review · 无已识别保留方法"), file: "tests/test_parser.py", code: `# Filename pattern can select this file.\ndef fixture_helper():\n    return "42"`, files: "app/parser.py, plugins/parser.py", explain: t("The filename can nominate two candidates, but this file has no method recognised by the assertion matcher. At zero verified targets, review takes priority over Ambiguous.", "ชื่อไฟล์อาจเสนอ candidate สองไฟล์ แต่ไม่มีเมธอดที่ assertion matcher รู้จัก เมื่อไม่มีเป้าหมายยืนยัน ให้ Review มาก่อน Ambiguous", "文件名可能提示两个候选，但没有断言匹配器识别的方法。零已验证目标时，Review 优先于 Ambiguous。")},
      "explicit-review": {name: t("Review · explicit unresolved candidate", "Review · candidate ที่ยังไม่ยืนยันชัดเจน", "Review · 明确未解析候选"), file: "tests/test_parser.py", code: `from app.parser import missing\n\ndef test_parser():\n    assert missing("42")`, files: "app/parser.py, plugins/parser.py", explain: t("Assume the import nominates app/parser.py but its checked declaration cannot be verified. The unresolved row carries candidate/reason evidence; Review wins over filename ambiguity.", "สมมติว่า import เสนอ app/parser.py แต่ยืนยัน declaration ที่ตรวจสอบไม่ได้ แถว unresolved มี candidate/เหตุผลชัดเจน จึงเลือก Review ก่อนความคลุมเครือของชื่อไฟล์", "假设导入提示 app/parser.py，但其被检查声明不能验证。未解析证据行含候选或原因，因此 Review 优先于文件名歧义。")},
      ambiguous: {name: t("Ambiguous · two filename hints", "Ambiguous · ชื่อไฟล์ตรงสองไฟล์", "Ambiguous · 两个文件名提示"), file: "tests/test_parser.py", code: `def test_parser():\n    assert True`, files: "app/parser.py, plugins/parser.py", explain: t("Both stems nominate parser.py. The assertion does not resolve a module, and no explicit review evidence is assumed. The code retains two candidates but zero verified targets.", "ชื่อไฟล์เสนอ parser.py สองแห่ง assertion ไม่ resolve โมดูลและสมมติว่าไม่มีหลักฐาน review ชัดเจน จึงเหลือ candidate สองไฟล์ แต่เป้าหมายยืนยันเป็นศูนย์", "两个文件名词干均提示 parser.py。断言未解析模块，且假设无明确审查证据，因此有两个候选但零已验证目标。")},
      "one-candidate": {name: t("Review · one filename hint", "Review · ชื่อไฟล์ตรงหนึ่งไฟล์", "Review · 一个文件名提示"), file: "tests/test_parser.py", code: `def test_parser():\n    assert True`, files: "app/parser.py", explain: t("One name-based candidate alone is a hint, not a verified checked production file. Review required, not Single.", "candidate จากชื่อไฟล์เพียงหนึ่งไฟล์เป็นแค่คำใบ้ ไม่ใช่ไฟล์ production ที่ยืนยันจากการตรวจสอบ จึงเป็น Review required ไม่ใช่ Single", "仅有一个命名候选只是提示，不是已验证的受检查生产文件。因此为 Review required，而非 Single。")},
      unmatched: {name: t("Unmatched · no target or hint", "Unmatched · ไม่มีเป้าหมายหรือคำใบ้", "Unmatched · 无目标或提示"), file: "tests/test_lonely.py", code: `def test_lonely():\n    assert True`, files: t("None", "ไม่มี", "无"), explain: t("Assume no corresponding filename or verified module, no explicit review evidence, and a recognised retained method. No target or candidate remains.", "สมมติว่าไม่มีชื่อไฟล์ที่สอดคล้อง ไม่มีโมดูลที่ยืนยัน ไม่มีหลักฐาน review ชัดเจน และมีเมธอดที่เก็บไว้ซึ่ง matcher รู้จัก จึงไม่เหลือเป้าหมายหรือ candidate", "假设没有对应文件名、已验证模块或明确审查证据，且有已识别保留方法。没有目标或候选留下。")}
    };

    const select = (key, name, help) => `<div class="decision-control"><label for="decision-${key}">${name}</label><select id="decision-${key}" data-decision-control="${key}"><option value="0">0</option><option value="1">1</option><option value="2">${text.more}</option></select><small>${help}</small></div>`;
    const check = (key, name, help) => `<div class="decision-control"><label class="decision-check" for="decision-${key}"><input type="checkbox" id="decision-${key}" data-decision-control="${key}"><span>${name}</span></label><small>${help}</small></div>`;
    mount.innerHTML = `<section class="decision-lab" aria-labelledby="decision-title">
      <div class="decision-header"><span class="badge">L5 · ${t("Matching decision", "การตัดสินจับคู่", "匹配判定")}</span><h3 id="decision-title">${text.header}</h3><p>${text.intro}</p></div>
      <p class="decision-note note">${text.unit}</p>
      <div class="decision-categories">${Object.entries(status).map(([key, item]) => `<article class="decision-category decision-status-${key}"><strong>${item.label}</strong><p>${categoryText[key]}</p></article>`).join("")}</div>
      <h4>${text.presets}</h4>
      <div class="decision-presets">${presets.map(preset => `<button type="button" class="decision-preset" data-decision-preset="${preset.id}" aria-pressed="false">${examples[preset.id].name}</button>`).join("")}</div>
      <div class="decision-workbench">
        <fieldset class="decision-controls"><legend>${text.controls}</legend>
          ${select("verified", text.verified, text.verifiedHelp)}
          ${check("retained", text.retained, text.retainedHelp)}
          ${check("incomplete", text.incomplete, text.incompleteHelp)}
          ${check("review", text.review, text.reviewHelp)}
          ${select("named", text.named, text.namedHelp)}
          <button type="button" class="decision-reset" data-decision-reset>${text.reset}</button>
        </fieldset>
        <div class="decision-result" aria-live="polite" data-decision-output></div>
      </div>
      <div class="decision-example" data-decision-example></div>
      <div class="report-block"><div class="report-label">${text.report}</div><p data-report-text lang="en">We classified each selected test file by the number of distinct verified production file paths and the completeness of retained assertion evidence. Multiple was assigned when two or more targets were verified, even if additional checks remained unresolved. Single required exactly one verified target and complete retained evidence. In the absence of verified links, missing methods or explicit review evidence took precedence; remaining candidate counts distinguished Ambiguous, Review required and Unmatched. Filename correspondence and imports alone did not establish a verified target.</p></div>
      <div class="source-links"><a href="../COMMON/tools_repo.py">COMMON/tools_repo.py · _match</a><a href="../TRACE.md">TRACE.md</a></div>
    </section>`;

    const controls = Object.fromEntries(Array.from(mount.querySelectorAll("[data-decision-control]"), element => [element.dataset.decisionControl, element]));
    const result = mount.querySelector("[data-decision-output]");
    const example = mount.querySelector("[data-decision-example]");
    function update() {
      normalise(state);
      controls.verified.value = String(state.verified);
      controls.named.value = String(state.named);
      controls.retained.checked = state.retained;
      controls.incomplete.checked = state.incomplete;
      controls.review.checked = state.review;
      controls.verified.disabled = !state.retained;
      controls.review.disabled = !state.retained;
      controls.incomplete.disabled = !state.retained || state.verified === 0 || state.review;
      mount.querySelectorAll("[data-decision-preset]").forEach(button => button.setAttribute("aria-pressed", String(button.dataset.decisionPreset === selectedPreset)));
      const outcome = classify(state), item = status[outcome.status];
      result.innerHTML = `<div class="decision-result-head decision-status-${outcome.status}"><span>${text.result}</span><h4>${item.label}</h4><p>${definitions[outcome.rule].reason}</p></div>
        <div class="decision-meta"><span>${text.internal} <code>${item.internal}</code></span><span>${text.complete} <code>${outcome.complete}</code></span><span><code>targets=${count(state.verified)} · named=${count(state.named)}</code></span></div>
        <h4>${text.route}</h4><ol class="decision-path">${outcome.rules.map((rule, i) => {
          const pathState = i < outcome.index ? "failed" : i === outcome.index ? "active" : "skipped";
          const marker = pathState === "failed" ? "×" : pathState === "active" ? "✓" : "–";
          const label = pathState === "failed" ? text.failed : pathState === "active" ? text.matched : text.skipped;
          return `<li class="decision-rule is-${pathState}"${pathState === "active" ? ' aria-current="true"' : ''}><span class="decision-rule-marker" aria-hidden="true">${marker}</span><div><strong>${definitions[rule.id].condition}</strong><small>${label}</small></div><span class="decision-rule-status">${status[rule.status].label}</span></li>`;
        }).join("")}</ol>`;
      const fallbackId = outcome.rule === "priority-review" ? (state.retained ? "explicit-review" : "no-method") : outcome.rule;
      const sample = examples[selectedPreset || fallbackId];
      example.innerHTML = `<h4>${text.example}</h4><p>${selectedPreset ? text.exampleNotice : text.manualNotice}</p><span class="decision-example-label">${escape(sample.file)}</span><pre class="code-example"><code>${escape(sample.code)}</code></pre><div class="decision-files"><strong>${t("Relevant paths in the example", "เส้นทางไฟล์ที่เกี่ยวข้องในตัวอย่าง", "示例中的相关路径")}</strong> <code>${escape(sample.files)}</code></div><p>${sample.explain}</p>`;
      window.enhanceRQ1Selects?.();
    }
    mount.querySelectorAll("[data-decision-preset]").forEach(button => button.addEventListener("click", () => {
      const preset = presets.find(item => item.id === button.dataset.decisionPreset);
      state = {...preset}; selectedPreset = preset.id; update();
    }));
    mount.querySelector("[data-decision-reset]").addEventListener("click", () => {state = {...presets[0]}; selectedPreset = presets[0].id; update();});
    Object.entries(controls).forEach(([key, element]) => element.addEventListener("change", () => {
      state[key] = element.type === "checkbox" ? element.checked : Number(element.value);
      selectedPreset = null; update();
    }));
    update();
  };
})();
