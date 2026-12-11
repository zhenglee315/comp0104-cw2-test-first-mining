(() => {
  "use strict";

  const locales = ["en", "th", "zh-CN"];

  function method(stages, stageNodes, translations) {
    const nodes = Object.fromEntries(locales.map((locale, index) => [
      locale,
      Object.fromEntries(Object.entries(translations).map(([key, copy]) => {
        const [label, hint, detail] = copy[index];
        return [key, { label, hint, detail }];
      }))
    ]));
    return { stages, stageNodes, nodes };
  }

  window.RQ1_FLOW_METHODS = {
    assertion: method(
      {
        pin: "discover", discoverSyntax: "discover",
        assertionPair: "pair", verifiedPairs: "pair",
        lineageTime: "time", lineageOrder: "time"
      },
      { discover: "discoverSyntax", pair: "assertionPair", time: "lineageOrder" },
      {
        pin: [
          ["Pin the repository commit", "Set scope and observation",
            "Read the repository at one fixed Git commit. The scope selects eligible test files. The observation setting selects the historical test context for Origin or the pinned source for Snapshot."],
          ["ตรึงคอมมิตของคลังโค้ด", "กำหนดขอบเขตและจุดสังเกต",
            "อ่านคลังโค้ดจากคอมมิต Git ที่ตรึงไว้ ขอบเขตกำหนดไฟล์ทดสอบที่เข้าเกณฑ์ ส่วนจุดสังเกตกำหนดว่าจะใช้บริบทในอดีตของการทดสอบสำหรับ Origin หรือซอร์สโค้ดที่คอมมิตที่ตรึงไว้สำหรับ Snapshot"],
          ["固定仓库提交", "设置范围与观察点",
            "从固定的 Git 提交读取仓库。范围决定哪些测试文件符合条件，观察点决定使用测试引入时的历史上下文（Origin）还是固定提交处的源代码（Snapshot）。"]
        ],
        assertionPair: [
          ["Resolve assertion targets", "Follow checked values to their definitions",
            "Trace supported assertions and expected-exception calls through imports, declarations and local bindings to eligible production modules. Origin uses the test’s initial committed version. Snapshot uses the test at the pin."],
          ["ระบุเป้าหมายของ assertion", "ติดตามค่าที่ตรวจสอบไปยังนิยาม",
            "ติดตาม assertion และการเรียกที่คาดว่าจะเกิดข้อยกเว้นผ่านการนำเข้า คำประกาศ และตัวแปรในขอบเขต เพื่อหาโมดูลโปรดักชันที่เข้าเกณฑ์ Origin ใช้ไฟล์ทดสอบจากคอมมิตแรก ส่วน Snapshot ใช้ไฟล์ที่คอมมิตที่ตรึงไว้"],
          ["解析断言目标", "从被检查的值追踪定义",
            "沿导入、声明和局部绑定追踪受支持的断言及预期异常调用，确定符合条件的生产模块。Origin 使用测试首次提交的版本，Snapshot 使用固定提交处的测试版本。"]
        ],
        verifiedPairs: [
          ["Record verified pairs", "Keep each distinct verified target",
            "Emit one pair for each distinct verified module. Two or more verified targets give Multiple. One verified target with incomplete evidence stays Review required while its link enters timing. Every selected test stays in the file denominator."],
          ["บันทึกคู่ที่ยืนยันแล้ว", "เก็บเป้าหมายที่ยืนยันแล้วทุกตัว",
            "สร้างหนึ่งคู่ต่อโมดูลที่ยืนยันแล้วแต่ละตัว เมื่อยืนยันได้ตั้งแต่สองเป้าหมายให้จัดเป็นหลายเป้าหมาย หากยืนยันได้หนึ่งเป้าหมายแต่หลักฐานยังไม่ครบ ให้จัดเป็นต้องตรวจสอบ แต่ยังนำคู่นั้นไปวิเคราะห์เวลา ไฟล์ทดสอบที่เลือกทุกไฟล์ยังอยู่ในตัวหารระดับไฟล์"],
          ["记录已验证的配对", "保留每个不同的已验证目标",
            "每个不同的已验证模块形成一组配对。至少两个已验证目标归为多目标。只有一个已验证目标且证据不完整时，测试文件归为待审核，但该配对仍进入时序分析。所有入选的测试文件都计入文件分母。"]
        ],
        lineageTime: [
          ["Trace file lineage", "Compare Git introductions",
            "Trace each verified pair’s test and module back through their file histories, including renames with verified identity. Commit equality and ancestry establish Same, Before or After. Incomparable or missing evidence yields Unclear or History unresolved."],
          ["ติดตามสายประวัติไฟล์", "เปรียบเทียบการเริ่มมีไฟล์ใน Git",
            "ติดตามประวัติไฟล์ทดสอบและโมดูลของแต่ละคู่ที่ยืนยันแล้ว รวมถึงการเปลี่ยนชื่อที่ยืนยันว่าเป็นไฟล์เดียวกัน คอมมิตเดียวกันหรือความเป็นบรรพบุรุษกำหนดผลว่าเวลาเดียวกัน ก่อน หรือหลัง หากเปรียบเทียบไม่ได้หรือหลักฐานขาดหาย ให้จัดเป็นไม่ชัดเจนหรือประวัติยังระบุไม่ได้"],
          ["追踪文件谱系", "比较文件在 Git 中的引入顺序",
            "沿每个已验证配对中的测试与模块追溯文件历史，包括身份已验证的重命名。根据提交是否相同及其祖先关系判断同一提交、在先或在后。无法比较或缺少证据时，记录为不明确或历史未解析。"]
        ],
        lineageOrder: [
          ["Record Git and verified PR timing", "Refine eligible Git Same pairs",
            "Keep each pair’s order. Conflicting definite orders for one test give a Mixed file result. In the separate PR-adjusted view, refine an eligible Git Same pair only when the squash correspondence and introductions inside the PR verify Before or After."],
          ["บันทึกลำดับ Git และ PR ที่ยืนยัน", "ปรับเฉพาะคู่ Git เวลาเดียวกันที่เข้าเกณฑ์",
            "เก็บลำดับของแต่ละคู่ไว้ หากไฟล์ทดสอบเดียวกันมีลำดับที่ชัดเจนแต่ขัดกัน ให้จัดไฟล์เป็น Mixed ในมุมมองที่ปรับด้วย PR ให้ปรับเฉพาะคู่ Git เวลาเดียวกันที่เข้าเกณฑ์ เมื่อยืนยันความสอดคล้องของ squash และการเพิ่มไฟล์ใน PR แล้วได้ผลก่อนหรือหลัง"],
          ["记录 Git 与已验证的 PR 时序", "细化符合条件的同一提交配对",
            "保留每条配对的顺序。如果同一个测试的确定顺序相互冲突，则文件结果为 Mixed。在独立的 PR 调整视图中，仅当 squash 对应关系及 PR 内的引入记录证实在先或在后时，才调整符合条件的 Git 同一提交配对。"]
        ]
      }
    ),
    heuristic: method(
      {
        pin: "discover", discoverPaths: "discover",
        namePair: "pair", heuristicPair: "pair",
        primaryTime: "time", primaryOrder: "time"
      },
      { discover: "discoverPaths", pair: "namePair", time: "primaryOrder" },
      {
        pin: [
          ["Pin the repository commit", "Use the standalone Python scope",
            "Read candidate tests and modules from one fixed Git commit. This method uses its own repository-specific Python roots and rules. Its name and code matching uses source at that commit."],
          ["ตรึงคอมมิตของคลังโค้ด", "ใช้ขอบเขต Python แบบอิสระ",
            "อ่านไฟล์ทดสอบและโมดูลที่อาจเข้าเกณฑ์จากคอมมิต Git ที่ตรึงไว้ วิธีนี้ใช้โฟลเดอร์ราก Python และกฎเฉพาะของแต่ละคลังโค้ด การจับคู่จากชื่อและโค้ดใช้ซอร์สที่คอมมิตนั้น"],
          ["固定仓库提交", "使用独立的 Python 范围",
            "从固定的 Git 提交读取候选测试和模块。此方法使用仓库专属的 Python 根目录和规则，并在该提交处基于文件名和代码进行匹配。"]
        ],
        discoverPaths: [
          ["Scan Python test roots", "Apply standalone patterns and exclusions",
            "Walk the configured Python test roots for this repository at the pin. Keep paths that match a test filename pattern and pass this method’s exclusions. These eligible paths form the standalone test cohort."],
          ["สแกนโฟลเดอร์รากของการทดสอบ Python", "ใช้รูปแบบชื่อและข้อยกเว้นเฉพาะวิธี",
            "ค้นหาไฟล์ในโฟลเดอร์รากการทดสอบ Python ที่กำหนดสำหรับคลังโค้ด ณ คอมมิตที่ตรึงไว้ เก็บพาธที่ชื่อตรงกับรูปแบบไฟล์ทดสอบและผ่านเกณฑ์ข้อยกเว้นของวิธีนี้ พาธเหล่านี้เป็นกลุ่มไฟล์ทดสอบอิสระ"],
          ["扫描 Python 测试根目录", "应用独立的命名模式和排除规则",
            "在固定提交处遍历该仓库配置的 Python 测试根目录。保留文件名符合测试模式且通过本方法排除规则的路径，这些路径构成独立的测试文件集合。"]
        ],
        namePair: [
          ["Match names and code usage", "Try name rules, then inspect imports",
            "Try path and filename rules against eligible production modules at the pin. If those rules leave the test without a link, rank eligible imports after filtering helpers. Require name similarity of at least 0.60 and use call counts to break similarity ties."],
          ["จับคู่จากชื่อและการใช้โค้ด", "ลองกฎตามชื่อ แล้วตรวจการนำเข้า",
            "ใช้กฎพาธและชื่อไฟล์กับโมดูลโปรดักชันที่เข้าเกณฑ์ ณ คอมมิตที่ตรึงไว้ หากยังจับคู่ไม่ได้ ให้ตัดโมดูลช่วยเหลือออก แล้วจัดอันดับโมดูลที่นำเข้า ต้องมีคะแนนความคล้ายของชื่ออย่างน้อย 0.60 และใช้จำนวนการเรียกตัดสินเมื่อคะแนนเท่ากัน"],
          ["按名称与代码用法匹配", "先按名称匹配，再检查导入",
            "先在固定提交处对符合条件的生产模块应用路径和文件名规则。若未得到链接，则剔除辅助模块后，对符合条件的导入进行排序。要求名称相似度至少为 0.60，同分时比较调用次数。"]
        ],
        heuristicPair: [
          ["Record the proposed pair", "At most one module per test",
            "A successful rule stores one heuristic pair and its link rule. Tests that remain Ambiguous or Unmatched stay in the standalone file denominator. Timing uses the linked pairs."],
          ["บันทึกคู่ที่กฎเสนอ", "ไม่เกินหนึ่งโมดูลต่อไฟล์ทดสอบ",
            "เมื่อกฎจับคู่สำเร็จ ให้บันทึกหนึ่งคู่ตามเกณฑ์และกฎที่ใช้ ไฟล์ทดสอบที่ยังคลุมเครือหรือจับคู่ไม่ได้ยังอยู่ในตัวหารระดับไฟล์ของวิธีนี้ การวิเคราะห์เวลาใช้คู่ที่เชื่อมโยงแล้ว"],
          ["记录规则提出的配对", "每个测试最多关联一个模块",
            "匹配成功时记录一组启发式配对及其链接规则。仍有歧义或未匹配的测试继续计入独立的文件分母。时序分析使用成功配对的记录。"]
        ],
        primaryTime: [
          ["Trace earliest additions", "Follow renames and re-additions",
            "Walk Git history from oldest to newest. Follow renames detected at the 50% similarity threshold and retain the earliest birth for a path that was deleted and re-added. Compare the resulting test and module commits by ancestry."],
          ["ติดตามการเพิ่มไฟล์ครั้งแรก", "ติดตามการเปลี่ยนชื่อและเพิ่มใหม่",
            "อ่านประวัติ Git จากเก่าสุดไปใหม่สุด ติดตามการเปลี่ยนชื่อที่ตรวจพบด้วยเกณฑ์ความคล้าย 50% และเก็บจุดกำเนิดแรกสุดของพาธที่ถูกลบแล้วเพิ่มใหม่ จากนั้นเปรียบเทียบความเป็นบรรพบุรุษของคอมมิตไฟล์ทดสอบกับคอมมิตโมดูล"],
          ["追踪最早新增", "跟随重命名与重新添加",
            "按从旧到新的顺序遍历 Git 历史，跟随以 50% 相似度阈值检测出的重命名。路径被删除后重新添加时，保留其最早的引入记录。再按祖先关系比较测试与模块的引入提交。"]
        ],
        primaryOrder: [
          ["Record Git and inferred PR timing", "Check file introductions in the inferred PR",
            "Keep raw Git order and compute the PR-adjusted view separately. For eligible Same pairs, infer the PR number from the commit subject and compare initial additions inside the available PR history. A definite Before or After can refine the adjusted label."],
          ["บันทึกลำดับ Git และ PR ที่อนุมาน", "ตรวจการเพิ่มไฟล์ภายใน PR ที่อนุมาน",
            "เก็บลำดับ Git เดิมและคำนวณมุมมองที่ปรับด้วย PR แยกกัน สำหรับคู่เวลาเดียวกันที่เข้าเกณฑ์ ให้หาเลข PR จากหัวข้อคอมมิต แล้วเปรียบเทียบการเพิ่มไฟล์ครั้งแรกในประวัติ PR ที่มี ผลก่อนหรือหลังที่ชัดเจนสามารถปรับป้ายในมุมมองที่ปรับแล้วได้"],
          ["记录 Git 与推断的 PR 时序", "检查推断出的 PR 内的文件引入",
            "保留原始 Git 顺序，另行计算 PR 调整后的视图。对于符合条件的同一提交配对，从提交标题推断 PR 编号，并在可用的 PR 历史中比较首次添加记录。明确的在先或在后可用于细化调整后的标签。"]
        ]
      }
    )
  };
})();
