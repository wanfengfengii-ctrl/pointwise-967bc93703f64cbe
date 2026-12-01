# 河埠社区口述史电话导览

早班馆员发布固定讲述稿。居民拨入后用电话的下一段键续听，值班员可按边沿截点换线。收班馆员按实际起播顺序领取固定复盘件。本机模拟端用持久化的起播事件表示实际输出，事件包含当时播放的文字。服务面向本地模拟电话端。

## 运行

```sh
python3 -B -m calls.http_api --database guide.sqlite3 --port 8765
python3 -B check_project.py
python3 -B -m unittest discover -s tests -t . -v
python3 -B -m tests.test_scenarios
```

使用 Python 3.11 标准库。服务只绑定 127.0.0.1。首次启动初始化 SQLite，沿用同一个文件重开会保留发行、通话、首执和原封存件。启动不会导入样例。演示在测试临时目录启动真实本机 HTTP 服务，显式提交 `samples/shift.json` 和 `samples/recovery.json` 中的稿件与事件。

## JSON HTTP

七项操作均使用 `POST` 和 JSON 对象，响应也是 JSON 对象。成功或已明确结清为 HTTP 200，`pending` 为 202。参数格式错误为 400，找不到通话、发行、查单或封存号为 404，其他业务拒绝为 409。拒绝返回 `status: rejected` 与 `reason`。待核没有 `receipt`。

| 路径 | 输入字段 | 业务结果 |
| --- | --- | --- |
| `/publish` | `route_id`，`segments`（有序的 `{text, source}` 对象数组） | `published`、`edition_id`、`segment_count` |
| `/dial` | `route_id`、`line`，可选 `first_sequence`（默认 1） | `dialed`、`session_id`、`edition_id`、实际开场 `receipt`。首播待核时返回通话号与查单号 `opening` |
| `/edge` | `session_id`、`line`、`sequence`、`key`（`next`）、`direction`（`down` 或 `up`） | `accepted`、`pending`、`played` 或 `end`，已知时返回原 `ticket` |
| `/handover` | `session_id`、`old_line`、`new_line`、`cutoff` | `transferred` 或 `pending`。截点本身归旧线 |
| `/receipt` | `session_id`、`ticket` | `played` 及原首执、`end` 或 `pending`。可驱动原待办续办 |
| `/hangup` | `session_id`、`request_id` | `closed`、原挂断号和已交操作截止 `through_order` |
| `/archive` | `session_id` 或 `archive_number` 二选一 | `archived` 及固定 `archive`，未结束或未结清时不能签出 |

路线号、线路号、请求号、键码与查单号为非空可打印字符串，最多 128 个字符，无首尾空白。通话号与边沿序号为正整数，截点可为 0。序号上限为 9223372036854775806。稿件正文可含换行，正文和出处均不得全为空白。发布校验整份稿件，成功后更新路线现用入口。已拨入的通话继续使用原固定发行。对仍占用初始线路且参数相同的拨入重投，续办该通话的开场。线路释放后拨入可开启新通话。

电话端连续编号，服务保存先到但有缺口的边沿。值班员提交截点后如缺旧线证据，可补送属于旧线的边沿并原参重投换接。确认前新线尚不可接纳，确认后旧线仍可按原参数重送截点以内的历史边沿。换接提议与结果保留在库中。待核的换接提议限定旧线截点，直到按原参数完成换接或通话结束。截点不能低于已接纳的旧线边沿。同序异参会拒绝。孤立松手或已有按住时再按下会作为无效信号记入连续前缀，不产生播放。正常按压的查单号是 `edge-<松手序号>`，同一次按压的两边沿均可复领这张单。

例如拨入时给 `first_sequence: 17`，在 A 送 `17/down`，以 17 为截点换到 B，再送 `18/up`。首张翻段单 `edge-18` 对应第 2 段，第 2 个实播号。随后在 B 送 `19/down`、`20/up`，`edge-20` 对应第 3 段。在等候 18 时，提前到达的 19 和 20 不会引起起播。

首执含通话、查单、操作次序、固定发行、原段号、实播号、原出处和播放文字。开场操作次序为 0，后续每次完整按压递增。实播号只随真正的起播递增。行至末段后，按键仍结清为 `end`，且没有新首执。接入确认、交播与播放提交是独立事务。挂断冻结已经交播的范围并释放占用，已交待办可按原单查证或续办。缓冲尚未完成的边沿及尚未发出的交播待办不会扩展结束范围。原复盘件可以按通话号再领，也可以重开后按封存号领取。

`test_open.py` 核对固定发行、改稿、空发布和重开。`test_continue.py` 核对同键、截点、缺序、提交前暂缓、提交后丢答及原单。`test_close.py` 核对挂断截止、原出处和结清后封存。`test_scenarios.py` 从发布走到按原号复领，核对下游复盘与真实起播。模拟夹具控制请求在起播前暂缓、提交后的回包和查询可见性，使用项目本身的播放入口处理在途重投。
