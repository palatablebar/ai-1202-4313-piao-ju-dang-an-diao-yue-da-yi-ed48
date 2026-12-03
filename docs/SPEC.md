# 票据档案调阅答疑接口与数据说明

单位档案经办员查询纸质付款凭证档案调阅条款时，使用 `POST /api/ask-voucher`。可以在调用之前查看 `GET /healthz` 和 `GET /routes`。

## 查询契约

```json
{
  "at": 1796176800,
  "request": "replay-normal",
  "query": "问 原票怎么拿",
  "facts": {
    "class": "original",
    "purpose": "expense",
    "max_clauses": 2,
    "copies": true
  },
  "limit": 6
}
```

`request` 是同一身份下的幂等键。`at` 使用 UTC Unix 秒，省略时取当前时间。`limit` 范围为 1 至 20。已验证身份可通过 `follows` 指向自己的上一条请求，查询词「还有呢」会沿用原问题，并读取当前词典、目录与授权。相同请求键不能用于不同的输入。批量查询发送到 `POST /api/ask-voucher/batch`，请求体为 `{"queries":[...]}`，最多 24 条，整批使用同一个发布版号。

| 请求字段 | JSON 类型 | 示例 |
|---|---|---|
| `class` | 字符串 | `"original"` |
| `purpose` | 字符串 | `"expense"` |
| `max_clauses` | 整数 | `2` |
| `copies` | 布尔 | `true` |
| `quote_budget` | 整数（可省略，1 至 16000） | `120` |

`max_clauses` 限制单份来源内摘出的命中句数；`quote_budget` 按**整单**给出引文总字数预算。预算只按整句（含相邻例外组）取舍，从不截断原句；超预算时整组弃用，被弃句数计入 `metrics.sentences_omitted_for_budget`，实际出具字数计入 `metrics.budgeted_characters`。当 `copies=true` 时，每条复印许可命中句会把相邻的限制/例外句（含“不得、除外、但书、禁止”等）作为不可拆分的一组随附，避免只引许可、漏引例外而错发副本。

查询也接受 ` 档类=值`，可直接提供 `class`。同一字段在两处给值时必须一致。

## 写入和发布

| 路由 | 关键字段 | 处理 |
|---|---|---|
| `POST /api/import` | `batch`, `rows` | 暂存待发布记录，返回通过数与隔离行。 |
| `POST /api/publish` | `expected`, `batch` 或 `aliases` | 对发布头做版本比较，生成新快照。 |
| `POST /api/rollback` | `expected`, `target` | 保留持续撤回标记与缩小后的授权范围。 |
| `POST /api/signals` | `event`, `target`, `kind`, `revision`, `at`, `data` | 按目标修订号写入实时事件，重试使用原事件键。 |
| `GET /api/state` | 操作员身份 | 查看版本历史和近期响应汇总。 |

发布响应的 `impact` 下用 `custody_register` 展示本版业务目录。运行状态的 `traffic.custody_quotes` 汇总近期查询中实际出具的结果和拒绝原因。

来源行具有 `key`、`revision`、`label`、`body`、`market`、`group`、`opens`、`closes`、`audience`、`tags` 和领域专用的 `fields`。词典条目包括 `term`、`target`、`locale`、`from`、`until` 与 `priority`。增量撤单只提交 `key`、`revision` 和 `withdraw: true`。时间窗口采用左闭右开。

## 检索与响应

本服务使用 `词项有序覆盖与倒排` 文本检索和 `anchor` 辅助路径。每路先确定名次，再加总 `1 / (28 + rank)`。无权限和已停用记录不进入倒排集合。授权变动以当前时间和请求时间中较晚的时间核验，特征观测仍读取请求时点。每个返回结果附业务判定理由、来源和对象修订号。`metrics.considered` 等于 `eligible + withheld`，`rendered` 受结果数量上限约束。

`status=insufficient_evidence` 表示没有可返回的业务结果。常见请求错误包括 `OBJECT_REQUIRED`、`REQUEST_ID_CONFLICT`、`EDITION_ADVANCED`。写请求和读取发布状态要求配置的操作员令牌，匿名查询只能使用读者权限，不能承接其他查询的会话上下文。
