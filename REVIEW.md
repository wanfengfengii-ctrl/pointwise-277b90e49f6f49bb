# 分条讲评的课堂演练

## 准备原卷

使用 Python 3.11 或兼容版本（仅标准库）。在项目根目录生成一份普通已交卷，再启动原证题台。

```sh
python3 -B review_fixture.py seed --db review-example.sqlite3
python3 -B review_fixture.py serve --host 127.0.0.1 --port 8000 --db review-example.sqlite3
```

`seed` 使用新的数据库文件名，经原网页表单开题、领题、选据和交卷，输出复阅地址和实际冻结的步骤与出处。教师从该地址打开原卷。题版有两条同名的 `P` 前提，三个步骤都以重申得出 `P`，依次选择第一条、第一条、第二条前提。现有工程的其他操作及表单见 README.md。

## 办理讲评（已交付）

在教师复阅页 `/review?role=teacher&number=P-000001` 底部的「开一轮分条讲评」面板，勾选同一已交卷的 **2–8 个步骤**后提交（`POST /review/round`，字段 `number` 与可重复的 `round_steps`）。勾选顺序任意：例如按第三、第一、第二步提交，分发的轮内步号仍按冻结步骤的卷内顺序（块树前序、块内保存次序）编为第 1、2、3 条。

发行页即复领页 `GET /commentary/J-000001?role=teacher`（讲评号为 `J-` 加六位顺序号，与提交号 `P-000001` 各自独立编号），提供：

* **一张验单**：页面上的验单 JSON 全文，或 `GET /commentary/J-000001/manifest?role=teacher` 下载 `qinghe-yanDan-J-000001.json`。验单只含 `kind/version/round/count/key`（轮随机核验密钥），不含学员、原声明号、块路径、备注，也不含步号到来源的对照。
* **可分别交付的证条**：每张证条卡片只展示讲评号、轮内步号、结论、规则四个字段，外加一行不透明证条代码 `QHSLIP1.<载荷>.<MAC>`；可在卡片中复制，或经 `GET /commentary/J-000001/slips/<slot>?role=teacher` 单独下载代码文本。

讲评轮的验单文本与全部证条代码在发行时一次性生成并原样存入 `commentary_rounds` 表。按讲评号复领取回的是同一批字符串；之后学员/教师改稿、改名、编辑步骤，或证题台进程重启、数据库重新幂等初始化，复领结果保持不变（回归 `tests/test_commentary.py` 与 `demo` 均断言）。课次首页也有「按讲评号复领分条」表单（`GET /commentary?role=teacher&number=J-000001`）。

### 独立核验网页（原台停用也可运行）

核验站是独立 WSGI 应用 `web.verify_site`，使用自己的核验台数据库，只读取讲评员事先可信保存的验单与逐条录入的证条代码，**不导入证题台应用、不打开 workshop 数据库、不访问原卷**。启动命令与首页地址：

```sh
python3 -B -m commentary.verify_server init --db verify.sqlite3
python3 -B -m commentary.verify_server serve --host 127.0.0.1 --port 8010 --db verify.sqlite3
# 首页：http://127.0.0.1:8010/    健康检查：http://127.0.0.1:8010/health
```

操作路径：

1. 在首页文本框粘贴事先可信保存的验单 JSON，`POST /verify/load` 载入，得到核验台地址 `/verify/bench/<token>`（核验台与已录条目持久化在 `verify.sqlite3`，核验站重启后仍在；首页列出最近核验台）。
2. 在核验台逐条粘贴证条代码，`POST /verify/bench/<token>/check`（字段 `slip`）。单条通过 MAC 与轮次校验后显示「验真通过，待第二条」。
3. 两张**不同的同轮**证条都验过后，核验台的两两比对表按发行时绑定的随机来源标签给出结论：标签相同为**同源**，不同为**异源**。判定只依据交卷冻结件里步骤实际采用的声明发生记录——本例第 1、2 步都引用第一条 `P` 前提（声明记录 1）判同源；第 3 步引用另一条同名同式的 `P` 前提（声明记录 2）判异源，不会因名称与公式相同而误判。

拒绝情形（页面均给出 `data-verify-result` 代码且不产生比对）：

* `wrong_round`（409）：证条载荷的讲评号与已载入验单不同（错轮）；
* `tampered`（422）：代码编码、字段或 HMAC 完整性校验失败（正文被改/录入损坏）；
* `duplicate_slip`（409）：同一证条代码、同一随机 nonce 或同一步号重复录入，即拿同一条充作两条；
* `invalid_slip` / `manifest_invalid`（422）：代码或验单无法识别。

### 隐私与防伪机制

证条载荷由验单中的轮密钥做 HMAC-SHA256 认证，任何对代码正文的改动都会使校验失败。同源关系不靠可猜测的声明编号或公式：发行时按冻结的「声明发生记录 id」分组，为每个不同来源分配一个 128 位随机标签 `g`，标签只随对应证条代码交付；验单与单张证条都不含其他槽位的标签，标签也不是声明 id 的确定性函数，因此仅凭验单和已到的一条证条，无法核实对未到证条同源关系的猜测；同一原卷另开一轮会重新生成密钥与标签，跨轮不可链接。核验页本身只渲染四个允许字段，不展示标签、原声明号、路径、备注或其他证条内容。

## 演练与回归

```sh
python3 -B check_project.py          # 全部 unittest（含 tests/test_commentary.py，共 36 项）
python3 -B review_fixture.py demo   # 临时库走通 发行→乱序编号→隐私断言→复领→改稿/重启一致
                                     # →独立核验站停源验条（同源/异源/错轮/篡改/重复）→真实 HTTP 自检
```

`demo` 先输出既有 `POINTWISE_REVIEW_FIXTURE` 行（原卷步骤与出处 `steps=["1","2","3"] origins=["1","1","2"]`），再输出一行 `POINTWISE_COMMENTARY` JSON，其中 `ok=true` 并记录各步槽位、关系判定、核验结果代码与复领一致性；任一步断言失败时进程以非零码退出。也可用 `/tmp` 下的新库执行上面的 `seed` + 两个 serve 命令，按本文路径用浏览器或 HTTP 客户端手工演练；`demo` 内的真实 HTTP 自检与 `tests/test_commentary.py` 已覆盖两条服务的 WSGI 入口。

## 运行约定

运行清单 `.pointwise-runtime.json` 的 `start` 启动原证题台，`${POINTWISE_HOST}` 和 `${POINTWISE_PORT}` 由运行方提供，站点监听 `127.0.0.1`。`readiness_path` 为首页。独立核验网页用上面的 `commentary.verify_server` 命令单独启动并给出首页地址，使核验站可在原台停用时单独运行（已在演练中关闭 8000 端口原台、仅保留 8010 核验站完成逐条核验）。清单的 `verify` 重跑 `check_project.py` 全量业务断言，断言失败返回非零；`demo` 展示真实业务结果并走通发行、停源验条与复领。原普通交卷、选据、检查与旧卷按号复阅回归保持不变。
