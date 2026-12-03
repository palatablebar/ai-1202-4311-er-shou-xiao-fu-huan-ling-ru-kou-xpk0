# 二手校服换领入口接口与数据说明

校园服务窗口运营查询在籍家庭旧校服换领会话时，使用 `POST /api/route-swap`。可以在调用之前查看 `GET /healthz` 和 `GET /routes`。

## 查询契约

```json
{
  "at": 1796176800,
  "request": "replay-normal",
  "query": "办 旧制服",
  "facts": {
    "household": "family-07",
    "grade": "jr",
    "mutual_group": "counter",
    "prior_campaign": "exchange"
  },
  "limit": 6
}
```

`request` 是同一身份下的幂等键。`at` 使用 UTC Unix 秒，省略时取当前时间。`limit` 范围为 1 至 20。已验证身份可通过 `follows` 指向自己的上一条请求，查询词「还有呢」会沿用原问题，并读取当前词典、目录与授权。相同请求键不能用于不同的输入。批量查询发送到 `POST /api/route-swap/batch`，请求体为 `{"queries":[...]}`，最多 24 条，整批使用同一个发布版号。

| 请求字段 | JSON 类型 | 示例 |
|---|---|---|
| `household` | 字符串 | `"family-07"` |
| `grade` | 字符串 | `"jr"` |
| `mutual_group` | 字符串 | `"counter"` |
| `prior_campaign` | 字符串 | `"exchange"` |

查询也接受 ` 年段=值`，可直接提供 `grade`。同一字段在两处给值时必须一致。

## 写入和发布

| 路由 | 关键字段 | 处理 |
|---|---|---|
| `POST /api/import` | `batch`, `rows` | 暂存待发布记录，返回通过数与隔离行。 |
| `POST /api/publish` | `expected`, `batch` 或 `aliases` | 对发布头做版本比较，生成新快照。 |
| `POST /api/rollback` | `expected`, `target` | 保留持续撤回标记与缩小后的授权范围。 |
| `POST /api/signals` | `event`, `target`, `kind`, `revision`, `at`, `data` | 按目标修订号写入实时事件，重试使用原事件键。 |
| `GET /api/state` | 操作员身份 | 查看版本历史和近期响应汇总。 |

发布响应的 `impact` 下用 `family_traffic_plan` 展示本版业务目录。运行状态的 `traffic.handover_assignment` 汇总近期查询中实际出具的结果和拒绝原因。

来源行具有 `key`、`revision`、`label`、`body`、`market`、`group`、`opens`、`closes`、`audience`、`tags` 和领域专用的 `fields`。词典条目包括 `term`、`target`、`locale`、`from`、`until` 与 `priority`。增量撤单只提交 `key`、`revision` 和 `withdraw: true`。时间窗口采用左闭右开。

## 检索与响应

本服务使用 `稀疏 TF-IDF 余弦` 文本检索和 `facet` 辅助路径。每路先确定名次，再加总 `1 / (28 + rank)`。无权限和已停用记录不进入倒排集合。授权变动以当前时间和请求时间中较晚的时间核验，特征观测仍读取请求时点。每个返回结果附业务判定理由、来源和对象修订号。`metrics.considered` 等于 `eligible + withheld`，`rendered` 受结果数量上限约束。

`status=insufficient_evidence` 表示没有可返回的业务结果。常见请求错误包括 `OBJECT_REQUIRED`、`REQUEST_ID_CONFLICT`、`EDITION_ADVANCED`。写请求和读取发布状态要求配置的操作员令牌，匿名查询只能使用读者权限，不能承接其他查询的会话上下文。

## 分流组配对与裁决

每条记录属于一个 `(campaign, allocation)` 分流组的 `direct`（直领）或 `fitting`（量身）臂。文本召回只命中一侧时，服务从当前版号目录中按同活动、同分流组、同年段且本身份可见的记录补齐另一侧；补臂没有文本分，检索来源标记为 `pair`，计数写入 `retrieval_paths.pair`。目录本身无法凭空造组：两侧都没有文本证据的分流组不会进入候选。

多个分流组同时可召回时，按组内全部命中臂融合分之和排序，避免单臂词面分过强把整组带偏；组内再按单臂分数排序。业务裁决按整组给出：双臂权重之和不等于 10000 个基点（目录改版后配比不守恒）时整组暂停签发，两侧都记 `ALLOCATION_NOT_CONSERVED`；量身臂交接失败率达到 `fail_limit`（且样本不少于 `min_events`）触发熔断时，只回退到同组仍可办的直领臂，量身臂记 `HANDOVER_BREAKER_OPEN`。任何情况下一次查询只对外出具一条可办通道。
