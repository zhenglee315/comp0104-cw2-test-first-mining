(() => {
  "use strict";

  const shared = window.RQ1_HYBRID_FLOW_EXAMPLES.nodes;
  const localized = (en, th, zh) => ({ en, th, "zh-CN": zh });
  const row = (text, mark, lane, to) => ({ text, mark, lane, to });

  const pin = {
    ...shared.pin,
    steps: [
      ...shared.pin.steps.slice(0, 2),
      localized("Read the selected method’s source and test inputs from this fixed tree.",
        "อ่านซอร์สโค้ดและไฟล์ทดสอบที่วิธีนี้ใช้จากโครงสร้างไฟล์ที่ตรึงไว้",
        "从这棵固定的文件树读取所选方法需要的源码和测试文件。"),
    ],
  };

  const assertion = {
    pin,
    verifiedPairs: {
      action: localized("Keep verified links", "เก็บคู่ที่ยืนยันแล้ว", "保留已验证链接"),
      lines: [
        row("from app.math import add", "app.math", 1, "app/math.py"),
        row("from app.format import fmt", "app.format", 2, "app/format.py"),
        row("assert add(2, 3) == 5", "add(2, 3)", 1, "app/math.py"),
        row("assert fmt(5) == '5'", "fmt(5)", 2, "app/format.py"),
      ],
      results: [
        row("tests/test_math.py → app/math.py", "app/math.py", 1),
        row("tests/test_math.py → app/format.py", "app/format.py", 2),
        row("status: Multiple"),
      ],
      steps: [
        localized("Read both checks in tests/test_math.py for the chosen observation.",
          "อ่านการตรวจสอบทั้งสองรายการใน tests/test_math.py ณ จุดสังเกตที่เลือก",
          "读取所选观测版本中 tests/test_math.py 的两条检查。"),
        localized("Resolve each checked call to its production definition. The two definitions live in different modules.",
          "ตามฟังก์ชันที่ตรวจสอบแต่ละตัวไปยังนิยามในโค้ดหลัก นิยามทั้งสองอยู่คนละโมดูล",
          "分别定位两个被检查函数在生产代码中的定义，它们位于不同模块。"),
        localized("One selected test yields two verified pairs and receives the Multiple status.",
          "ไฟล์ทดสอบที่เลือกหนึ่งไฟล์ให้คู่ที่ยืนยันแล้วสองคู่ จึงได้สถานะ Multiple",
          "一个入选测试文件形成两条已验证配对，归为 Multiple。"),
      ],
    },
    lineageOrder: {
      action: localized("Summarize per test", "สรุปต่อไฟล์ทดสอบ", "汇总每个测试文件"),
      lines: [
        row("app/math.py: Before", "Before", 1, "Mixed"),
        row("app/format.py: After", "After", 2, "Mixed"),
      ],
      results: [
        row("tests/test_math.py: Mixed", "Mixed"),
        row("verified pairs: 2"),
        row("selected test files: 1"),
      ],
      steps: [
        localized("Read the Git order of each verified pair for tests/test_math.py.",
          "อ่านลำดับ Git ของคู่ที่ยืนยันแล้วแต่ละคู่ของ tests/test_math.py",
          "读取 tests/test_math.py 的每条已验证配对在 Git 中的顺序。"),
        localized("The test predates math and follows format. These are two different definite orders for one test file.",
          "ไฟล์ทดสอบมาก่อน math แต่มาหลัง format จึงได้ลำดับที่ชัดเจนสองแบบในไฟล์เดียว",
          "测试文件早于 math、晚于 format，同一个测试文件得到了两个不同的确定顺序。"),
        localized("Retain the two pair orders and count the selected file once under Mixed.",
          "เก็บลำดับของทั้งสองคู่ และนับไฟล์ทดสอบนี้หนึ่งครั้งในกลุ่ม Mixed",
          "保留两条配对各自的顺序，并将该测试文件计入 Mixed 一次。"),
      ],
      variants: {
        pr: {
          action: localized("Verify PR order", "ยืนยันลำดับ PR", "验证 PR 顺序"),
          lines: [
            row("Git: Same (one squash commit)", "Same", 1, "Same"),
            row("squash correspondence: verified", "verified", 2, "Before"),
            row("PR order: test → module", "test → module", 2, "Before"),
          ],
          results: [
            row("Git: Same", "Same", 1),
            row("PR-adjusted: Before", "Before", 2),
          ],
          steps: [
            localized("Start with a verified pair that has the same introduction commit in Git.",
              "เริ่มจากคู่ที่ยืนยันแล้วซึ่ง Git บันทึกว่าไฟล์ทั้งสองถูกเพิ่มในคอมมิตเดียวกัน",
              "从一条已验证配对开始，两个文件在 Git 中由同一提交引入。"),
            localized("Check that the PR corresponds to the squash commit. The verified PR history places the test first.",
              "ตรวจยืนยันความสอดคล้องระหว่าง PR กับ squash commit ประวัติ PR ที่ยืนยันได้แสดงว่าไฟล์ทดสอบมาก่อน",
              "验证 PR 与 squash 提交的对应关系。已验证的 PR 历史显示测试文件先引入。"),
            localized("Store Git Same and PR-adjusted Before on the same pair.",
              "บันทึก Git เป็น Same และลำดับหลังปรับด้วย PR เป็น Before สำหรับคู่เดียวกัน",
              "在同一配对中分别记录 Git 的 Same 和 PR 调整后的 Before。"),
          ],
        },
      },
    },
  };

  const heuristic = {
    pin,
    heuristicPair: {
      action: localized("Keep one target", "เก็บเป้าหมายเดียว", "保留一个候选目标"),
      lines: [
        row("test: tests/test_math.py"),
        row("name match: app/math.py", "app/math.py", 2),
        row("also called: app/format.py"),
      ],
      results: [
        row("target: app/math.py", "app/math.py", 2),
        row("status: Single (heuristic)"),
      ],
      steps: [
        localized("The example test calls functions from math and format, and its name points to math.",
          "ไฟล์ทดสอบตัวอย่างเรียกฟังก์ชันจาก math และ format ส่วนชื่อไฟล์ชี้ไปที่ math",
          "示例测试调用 math 和 format 中的函数，而测试名称指向 math。"),
        localized("The unique name link ends the search. Static code is a fallback when the name rules leave the test unlinked.",
          "เมื่อชื่อชี้ไปที่โมดูลเดียว การค้นหาจะจบลง การวิเคราะห์โค้ดเป็นทางสำรองเมื่อกฎชื่อยังจับคู่ไม่ได้",
          "找到唯一的名称链接后结束搜索。名称规则未能建立链接时，才回退到静态代码分析。"),
        localized("Record one heuristic pair for math. Ambiguous and unmatched tests still count as selected files.",
          "บันทึกคู่จากการจับคู่แบบฮิวริสติกหนึ่งคู่สำหรับ math ไฟล์ที่กำกวมหรือจับคู่ไม่ได้ยังนับเป็นไฟล์ทดสอบที่เลือก",
          "为 math 记录一条启发式配对。目标模糊或未匹配的测试仍计入入选文件数。"),
      ],
    },
    primaryOrder: {
      action: localized("Classify one pair", "จัดลำดับหนึ่งคู่", "判定单条配对"),
      lines: [
        row("first test add: c101abc", "c101abc", 1, "Same"),
        row("first module add: c101abc", "c101abc", 2, "Same"),
      ],
      results: [
        row("Git: Same", "Same"),
        row("linked pairs: 1"),
      ],
      steps: [
        localized("Read the earliest recorded additions for the chosen test and module.",
          "อ่านคอมมิตแรกที่บันทึกการเพิ่มไฟล์ทดสอบและโมดูลที่จับคู่ไว้",
          "读取配对中的测试文件和模块最早记录到的新增提交。"),
        localized("Both additions refer to c101abc. Equal commit IDs give Same for this pair.",
          "การเพิ่มทั้งสองรายการชี้ไปที่ c101abc รหัสคอมมิตที่ตรงกันจึงให้ป้าย Same",
          "两次新增都指向 c101abc，提交 ID 相同，因此该配对归为 Same。"),
        localized("Store one Git timing result for the heuristic pair.",
          "บันทึกลำดับ Git หนึ่งรายการสำหรับคู่จากการจับคู่แบบฮิวริสติก",
          "为这条启发式配对记录一个 Git 顺序结果。"),
      ],
      variants: {
        pr: {
          action: localized("Apply PR birth order", "ใช้ลำดับการเพิ่มใน PR", "应用 PR 内的新增顺序"),
          lines: [
            row("Git: Same", "Same", 1),
            row("squash subject: Add math (#42)", "#42", 2, "After"),
            row("PR #42 order: module → test", "module → test", 2, "After"),
          ],
          results: [
            row("Git: Same", "Same", 1),
            row("PR-adjusted: After", "After", 2),
          ],
          steps: [
            localized("Start with Git Same and identify the PR using the number in the squash subject.",
              "เริ่มจาก Git เป็น Same แล้วระบุ PR ด้วยหมายเลขในหัวข้อ squash commit",
              "从 Git 的 Same 结果出发，用 squash 提交标题中的编号定位 PR。"),
            localized("In the available PR history, the module’s first addition is an ancestor of the test’s.",
              "ในประวัติ PR ที่อ่านได้ คอมมิตเพิ่มโมดูลครั้งแรกเป็นบรรพบุรุษของคอมมิตเพิ่มไฟล์ทดสอบ",
              "在可用的 PR 历史中，模块首次新增的提交是测试文件首次新增提交的祖先。"),
            localized("Record After in the PR-adjusted view and Same in the Git view.",
              "บันทึก After ในมุมมองหลังปรับด้วย PR และ Same ในมุมมอง Git",
              "在 PR 调整视图记录 After，在 Git 视图记录 Same。"),
          ],
        },
      },
    },
  };

  window.RQ1_FLOW_METHOD_EXAMPLES = { assertion, heuristic };
})();
