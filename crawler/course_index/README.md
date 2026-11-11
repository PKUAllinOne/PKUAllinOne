# crawler/course_index —— 课程资源索引域

**一句话**：把「课程号」和「资料/测评入口」关联起来，只存指针，不存内容。

## 为什么需要独立契约

现有 `contracts/course.schema.json` 描述的是**课程元数据本体**（课程号、学期、课名、教师、学分、课表……），
它的 `additionalProperties: false` 意味着无法承载"外部资源入口 + 可达性状态"这类索引字段，
而 `semester` 又是必填项——索引层按课程号去重，天然没有单一学期。

因此新增 `contracts/course_index.schema.json`（**只新增，不改动任何既有契约**），两者关系是：

| 契约 | 回答的问题 | 归属 |
| --- | --- | --- |
| `course.schema.json` | 这门课**是什么**（元数据本体） | 教务域（已有同学负责） |
| `course_index.schema.json` | 这门课的**资料/测评在哪、要不要登录** | 本域 |

索引层通过 `course_id` 与教务域的课程记录 join，**不重复采集课程元数据**。

## 数据边界

- 只存 URL 与可达性，不下载、不保存任何外站正文、资料文件、评论内容；
- 只用 HEAD 探测链接状态，不取页面正文；
- 不登录、不处理验证码、不绕任何访问控制；
- 探测到跳转登录页 → `requires_login: true`，如实记录，不尝试绕过。

## 运行

```bash
# 全量：读 courses.csv → HEAD 探测（2s/次）→ 写 data/raw/course_index/<日期>/
uv run python -m crawler.course_index

# 不联网，只生成索引结构
uv run python -m crawler.course_index --no-probe
```

## 输入

`courses.csv`（来自教务域的同学，四列即可）：

```csv
course_id,name,department,credits,source_url
00130201,高等数学(B),数学科学学院,5,
```

`name` 允许为空：此时产出 `name: null`，表示"课程号已登记、元数据待 join"。
最终交付前必须补全，`manifest.json` 里的 `named / courses` 就是补全率。

## 新增一个资源来源

在 `providers.json` 里加一项即可，URL 支持 `{course_id}` 占位：

```json
{ "key": "plib", "label": "Plib 课程资料", "url": "https://e.pkuhub.cn/course/{course_id}", "enabled": true }
```

## 产物

```
data/raw/course_index/<yyyy-mm-dd>/course_index.jsonl
data/raw/course_index/<yyyy-mm-dd>/manifest.json
```

`manifest.json` 记录：课程数、已命名数、链接数、需登录链接数、启用的 provider。

## 需要过会的点

1. 新增 `contracts/course_index.schema.json`，不改动既有契约；
2. `name` 允许为 `null`（元数据 join 前），最终交付前补全；
3. 本域只产出指针，不含任何外站内容，避免把第三方 UGC 引入知识库。
