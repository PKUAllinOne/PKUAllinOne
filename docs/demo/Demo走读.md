# Demo 走读：从一个问题到带来源的回答

> **这份文档是写给谁的**：写给所有组员——尤其是没接触过 RAG、Agent、前后端协同这些概念的同学。不要求任何背景知识，读的时候可以不开电脑。
>
> **⚠️ 现状说明**：本文第四节「放映/冒险模式」描述的 record & replay（`MOCK_*` 开关、`record.py`、fixtures 回放）**已从代码中移除**，现阶段服务全真运行，测试改为在契约接口上打桩（monkeypatch，示例见 `tests/`）。该节保留作为方法论记录，其余各节描述的链路与目录结构仍然有效（fixtures 相关路径除外）。
>
> **它和《Demo 示范实现指南》的区别**：[Demo 示范实现指南](Demo示范实现指南.md) 是"怎么做 Demo"的操作手册，这份是"看懂 Demo"的导览。读完你应该能回答三个问题：**一句话敲进浏览器之后，到收到带引用的回答之前，中间发生了什么？知识库是怎么建出来的？仓库里每个文件夹是干什么的？**
>
> **怎么读（双轨制）**：正文一路通俗到底，跳过所有代码也完全不影响理解；关键处附「走读代码」——贴出关键代码、加易懂注释、标明文件位置。想深入的同学顺着读，其他人直接跳过去。

配套阅读：[00-总览](../roles/00-总览.md)（我是谁、我的领地在哪）、[项目介绍与规划](../../项目介绍与规划.md)（项目从"为什么做"讲到 RAG 原理）。

***

## 一、先建三个心智模型

后面所有的细节都挂在这三个模型上。第一次读可以只读这一节，有个印象再往下走。

### 1.1 为什么不直接问大模型？——RAG = 开卷考试

直接问 ChatGPT"补退选怎么操作"，它会遇到三个问题：它的知识里没有北大最新的通知（**知识过时**）；它可能会一本正经地编一套流程出来（**幻觉**）；它说不出"依据是什么"（**没有出处**）。

RAG（检索增强生成）的思路一句话：**与其闭卷考试，不如开卷**。回答之前，先从我们自己的知识库里把相关资料翻出来，连着问题一起交给模型，并规定：只许照着资料答。对应到开卷考试：

| 开卷考试         | RAG 里的对应物        |
| ------------ | ---------------- |
| 考生           | 大模型（DeepSeek）    |
| 允许带进考场的资料    | 知识库（爬来的教务部通知等）   |
| 翻书           | 检索（retrieval）    |
| 照着资料作答       | 生成（generation）   |
| 资料里没有的题宁可交白卷 | 拒答（"知识库里没有相关资料"） |

最后一条是灵魂：我们和裸聊机器人的本质区别，不是答得多好，而是**不知道的时候老实说不知道**。

### 1.2 那 Agent 是什么？——会自己安排答题策略的考生

上面的流程每一步都是写死的：问题来了 → 检索一次 → 生成 → 结束。这叫**固定流水线**，简单可靠，但不够聪明——比如问题太复杂需要拆成两问、查回来的资料明显不够用却还是硬答。

**Agent** 是把"答题策略"也交给模型自己决定：先拆解问题 → 选择用哪个工具查 → 查完自己检查资料够不够 → 不够就换个问法再查 → 够了才组织回答（规划 → 检索 → 自检 → 生成，不够就转回去重查）。

我们的 Demo 目前是固定流水线（对 Demo 来说够用），但骨架选了 LangGraph——它用"图"来表达流程，现在画的是一条直线，将来把"资料不够 → 回去重查"这条边加上，就升级成了智能体循环，**框架不用换、代码不重写**。课堂报告里讲的 Agentic RAG，指的就是这个升级方向。

### 1.3 前后端怎么协同？——只靠一条消息流

前端不引用后端任何代码，后端也不知道前端长什么样。它们唯一的接触面是契约④定义的一个 HTTP 接口：前端发一个 POST 请求，后端回一条**源源不断的消息流**（SSE），里面有文字、有来源、有结束信号。

这条消息流的格式在 `contracts/openapi.yaml` 里写死，前后端都只认它。于是产生一个很妙的结果：**前端根本不知道后头是真数据库、真模型，还是回放录像**——后端随便切换，前端一行代码不用改。

***

## 二、从前端一句询问，发生了什么

你在浏览器输入\*\*"补退选怎么操作？"\*\*，按下回车。

先看全景，再一站一站细说：

```mermaid
flowchart TB
    Q["① 浏览器输入<br/>「补退选怎么操作？」"]
    API["② 后端服务 · server/api/main.py<br/>收下问题交给大脑<br/>把回答实时转成 SSE 流"]
    FE["⑥ 前端 · web/<br/>打字机气泡 + 引用角标"]

    subgraph BRAIN["大脑 · LangGraph（server/agent/graph.py）"]
        direction LR
        RET["③ retrieve 翻书<br/>向量检索，取回 3 块资料"]
        GEN["④ generate 作答<br/>DeepSeek 逐 token 生成"]
        FMT["⑤ format 整理引用<br/>按来源去重"]
        RET --> GEN --> FMT
    end

    DB[("pgvector 知识库<br/>怎么建起来的 → 第三节")]

    Q -->|"POST /api/chat（就发了一个字符串）"| API
    API --> BRAIN
    RET -->|"按坐标距离取最近的 3 块"| DB
    GEN -.->|"token：一个字一个字往外冒"| API
    FMT -.->|"sources：标题 / 链接 / 摘要"| API
    API ==>|"SSE 事件流：token… → sources → done"| FE

    classDef front fill:#e8f0fe,stroke:#1a73e8
    classDef serve fill:#fef7e0,stroke:#f9ab00
    classDef agent fill:#f3e8fd,stroke:#9334e6
    classDef data fill:#e6f4ea,stroke:#34a853
    class Q,FE front
    class API serve
    class RET,GEN,FMT agent
    class DB data
```

每一站都回答三个问题：**它做了什么、为什么这么做、对应哪个文件**。

### 第一站：浏览器——发出一个问题

前端做的事简单到意外：把你的问题装进一个只有两个字段的请求体（`session_id` 和 `message`），POST 给后端，然后**开始等回音**。注意它不是"发出去、等一个完整回答"——它等的是一条会持续到来的流。

**走读代码 ·** **`web/src/api/chat.ts`** **→** **`streamChat()`** **的开头**

```ts
export async function streamChat(question: string, handlers: StreamHandlers, signal?: AbortSignal) {
  // 发请求：整个前端对后端的唯一调用（契约④），请求体就两个字段
  const res = await fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ session_id: 'demo', message: question }),
  })
  if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`)
  // 注意：res.body 不是"完整答案"，而是一根还在往里进水的水管——
  // 怎么接这根水管，是第六站的事
}
```

请求体的两个字段和 `contracts/openapi.yaml` 里定义的请求结构一字不差——前端对后端的全部认知就这么多。

### 第二站：后端服务——把问题交给大脑，把回答变成流

FastAPI 收到请求后做两件事：

1. 把问题交给"大脑"（下一站的 LangGraph 图）去运行；
2. 大脑运行过程中冒出来的所有内容，**实时**转成 SSE 事件发回浏览器。

为什么要用 SSE（流式）而不是等答案生成完再一次性返回？因为模型生成一段回答要好几秒到十几秒，干等体验极差；流式让模型**吐一个词、屏幕上就多一个词**——你在 ChatGPT 里看到的打字机效果就是同一原理。

SSE 的本质就是一条不会断的 HTTP 响应，里面一个事件接一个事件。我们只用了四种事件：

| 事件        | 时机               | 内容             |
| --------- | ---------------- | -------------- |
| `token`   | 模型每生成一小段（几十毫秒一次） | 一小段文字          |
| `sources` | 回答结束时            | 引用列表（标题/链接/摘要） |
| `done`    | 一切结束             | 消息 ID          |
| `error`   | 任何环节出错           | 人话错误提示（不许白屏）   |

**走读代码 ·** **`server/api/main.py`** **→** **`chat()`** **与** **`_sse_stream()`**

```python
@app.post("/api/chat")
def chat(req: ChatRequest):
    # StreamingResponse：响应不是攒够了再一次性发，而是"边生成边发"的一条流
    return StreamingResponse(_sse_stream(req.message), media_type="text/event-stream")


def _sse_stream(message: str):
    sources: list = []
    try:
        # graph.stream 同时开两路"直播"：
        #   custom  = generate 节点里 writer() 广播出来的 token（第四站会见到它）
        #   updates = 各节点跑完后落定的状态（format 的引用列表从这路拿）
        for mode, payload in graph.stream({"question": message}, stream_mode=["custom", "updates"]):
            if mode == "custom" and payload[0] == "token":
                yield _sse("token", {"text": payload[1]})   # 模型吐一段 → 发一个 token 事件
            elif mode == "updates" and isinstance(payload, dict):
                for delta in payload.values():
                    if isinstance(delta, dict) and "sources" in delta:
                        sources = delta["sources"]
        if sources:
            yield _sse("sources", {"items": sources})       # 回答收尾 → 引用列表
        yield _sse("done", {"message_id": uuid.uuid4().hex[:8]})   # 最后一个事件：结束
    except Exception:
        yield _sse("error", {"message": "回答生成失败，请重试"})  # 任何异常都变成 error 事件，不许白屏
```

每个 `yield` 就是一个 SSE 事件——`_sse()` 负责把"事件名 + JSON"拼成两行文本发出去。

### 第三站：retrieve——去知识库翻书

大脑的第一个节点：拿你的问题去知识库检索，取回最相关的 **3 块资料**（chunk，即文档切片）。知识库本身怎么建起来的，第三节专门讲；这里只看"翻书"这个动作。

怎么判断"相关"？这里出现全项目最关键的概念——**embedding（向量）**。把一段文字喂给一个专门模型（我们用 BGE-M3），它会吐出 1024 个数字，可以理解成这段文字在"意义空间"里的坐标。**意思越接近的文字，坐标离得越近**。检索时把问题也变成坐标，然后在数据库里找离它最近的几个资料块（pgvector 就是一个能按"坐标距离"查询的 PostgreSQL 插件）。

这一步解释了一个反直觉的现象：\*\*"大一下学期想退掉一门课怎么办"\*\*和"补退选"三个字都对不上，关键词搜索一无所获，但在意义空间里它们离得很近——向量检索找到的是"意思相近"，不是"字面相同"。

**走读代码 ·** **`server/retrieval/search.py`** **→** **`search()`** **与** **`_search_pgvector()`**

```python
def search(query: str, top_k: int = 3, filters: dict | None = None) -> list[dict]:
    """契约③的工具签名——Agent 只认这个签名，不关心背后怎么实现。"""
    if mock_search():                      # .env 里 MOCK_SEARCH=1 → 放映模式（第四节）
        return _search_mock(query)
    return _search_pgvector(query, top_k)  # 正常链路 → 真查数据库
```

真实现——向量检索的全部秘密就是一条 SQL：

```python
def _search_pgvector(query: str, top_k: int) -> list[dict]:
    sql = """
        SELECT c.chunk_id, c.text, d.title, d.source_url,
               1 - (c.embedding <=> %(q)s::vector) AS score
        FROM chunks c JOIN documents d USING (doc_id)
        ORDER BY c.embedding <=> %(q)s::vector
        LIMIT %(k)s
    """
    # <=> 是 pgvector 的"余弦距离"：两段文字意思越近，值越小——
    # 所以 ORDER BY 距离 = 按"意思远近"排序，LIMIT 3 = 取最像的 3 块
    vec = embed_texts([query])[0]   # 把问题也变成 1024 维坐标
    ...                             # 执行 SQL、把行拼成 dict 返回（字段带齐契约③要求的 8 个）
```

注意 `embed_texts`（`core/embeddings/`）是全局唯一一份向量化函数——入库（第三节）和查询用它，坐标体系才一致，否则查不准。另外真实现里查询失败会**响亮抛错**而不是返回空——因为"检索出异常"和"知识库里没有"是两回事，混了就会把故障伪装成拒答。

### 第四站：generate——开卷作答

第二个节点，两步走：

**第一步，拼考卷**。把 3 块资料编号拼进提示词（prompt），变成一张"开卷考卷"。考卷上的规则就三条：

1. 只能根据下面的【资料】回答，不许用资料之外的知识；
2. 资料不足以回答时，直接说"知识库里没有相关资料"，不许编造；
3. 引用资料的地方标注 \[1]\[2]。

**第二步，作答**。考卷交给 DeepSeek，流式生成——模型每吐出一个小片段，就通过 SSE 的 `token` 事件实时送到浏览器。

**拒答是怎么发生的**：问一个知识库里没有的问题（比如"北大哪家食堂最好吃？"）→ 检索找不到相关资料块 → 考卷的【资料】区是空的 → 规则 2 生效 → 模型老实回答"知识库里没有相关资料"。拒答不是模型"脾气好"，是**检索结果为空 + 提示词规则**共同保证的——这也是演示三问里"食堂问"那一幕的原理。

**走读代码 ·** **`server/agent/prompts.py`** **→ 考卷模板，`server/agent/graph.py`** **→** **`generate()`**

先看考卷——`prompts.py` 的 `PROMPT_TEMPLATE`（就是上面那三条规则的原文）和拼装函数：

```python
PROMPT_TEMPLATE = """你是"北大百事通"，回答关于北大办事流程、联系方式、课程信息的问题。

规则：
1. 只能根据下面的【资料】回答，不许使用资料之外的知识；
2. 资料不足以回答时，直接说"知识库里没有相关资料"，不许编造；
3. 回答中引用资料的地方标注 [1][2]，回答末尾不需要重复列出来源（系统会另行展示）。

【资料】
{chunks}
"""   # 占位符 {chunks} 由 render_context() 填入


def render_context(chunks: list[dict]) -> str:
    """把检索结果拼成带编号的资料块——prompt 里 [1][2] 的编号来源。"""
    if not chunks:
        return "（无检索结果）"    # 知识库里没有时【资料】区就是这个 → 规则 2 生效
    # 每块资料变成「【资料1】部门 > 标题
    # 正文」的样子
    ...
```

再看作答——`graph.py` 的 `generate()`：

```python
def generate(state: State) -> dict:
    writer = get_stream_writer()    # LangGraph 发的"广播喇叭"：往图外实时喊话
    context = render_context(state["chunks"])    # 3 块资料 → 编号拼好的【资料】区
    messages = [
        {"role": "system", "content": PROMPT_TEMPLATE.format(chunks=context)},  # 考卷（规则 + 资料）
        {"role": "user", "content": state["question"]},                        # 题目
    ]
    tokens = []
    for token in chat_stream(messages):    # DeepSeek 每吐一小段……
        tokens.append(token)
        writer(("token", token))           # ……立刻广播出去 → 第二站转成 SSE → 你的屏幕
    return {"answer": "".join(tokens)}
```

`chat_stream`（`core/llm/client.py`）是真 DeepSeek 客户端，流式的关键就这几行：

```python
def _stream_real(messages: list[dict]):
    client = OpenAI(api_key=DEEPSEEK_API_KEY, base_url="https://api.deepseek.com")
    stream = client.chat.completions.create(model="deepseek-chat", messages=messages, stream=True)
    for chunk in stream:
        delta = chunk.choices[0].delta.content
        if delta:
            yield delta    # 模型每吐一小段，就往外递一小段——"流"就是这么来的
```

### 第五站：format——整理引用卡片

检索回来的 3 块资料可能来自同一篇文档（比如通知正文和附注各一块），直接全列出来会重复。这个节点把资料块按来源文档去重，每篇抽出标题、链接、正文前 80 字摘要，打包成 `sources` 事件——也就是你在界面末尾看到的引用角标。

**走读代码 ·** **`server/agent/graph.py`** **→** **`format_node()`**

```python
def format_node(state: State) -> dict:
    seen: set[str] = set()
    sources = []
    for c in state["chunks"]:
        if c["source_url"] in seen:     # 同一篇文档命中多块 → 只留一张卡片
            continue
        seen.add(c["source_url"])
        sources.append(
            {
                "title": c["title"],
                "url": c["source_url"],
                "snippet": c["text"][:80],   # 摘要取正文前 80 字（动手环节改的就是这一行）
            }
        )
    return {"sources": sources}
```

注意 `title / url / snippet` 三个字段名和契约④（`contracts/openapi.yaml`）里 `Source` 的定义一字不差——契约就是在这类细节上生效的。

### 第六站：回到浏览器——打字机与引用卡片

前端在第一站发出的请求，此刻开始不断收到字节流。它做的事：持续读取 → 按空行把流切成一个个事件 → 解析出事件名和内容 → 按事件名分派：`token` 就往聊天气泡里追加文字（打字机效果），`sources` 就渲染引用角标，`error` 就显示错误提示。**前端对"后头发生了什么"一无所知**——它这辈子只见过这四种事件，这就是 1.3 节说的"只靠一条消息流协同"。

**走读代码 ·** **`web/src/api/chat.ts`** **→** **`dispatch()`** **与读取循环，`web/src/App.tsx`** **→** **`ask()`**

先看怎么"切事件、认事件"：

```ts
const dispatch = (rawEvent: string) => {
  let event = 'message'
  let data = ''
  for (const line of rawEvent.split('\n')) {
    if (line.startsWith('event: ')) event = line.slice(7).trim()   // 第一行：事件名
    else if (line.startsWith('data: ')) data += line.slice(6)      // 第二行：JSON 载荷
  }
  const payload = JSON.parse(data)
  if (event === 'token') handlers.onToken(payload.text)            // → 气泡追加一段字
  else if (event === 'sources') handlers.onSources(payload.items)  // → 渲染引用角标
  else if (event === 'done') handlers.onDone(payload.message_id)   // → 收尾
  else if (event === 'error') handlers.onError(payload.message)    // → 显示错误提示
}

while (true) {
  const { done, value } = await reader.read()      // 从"水管"再接一块字节
  if (done) break
  buffer += decoder.decode(value, { stream: true })
  // 在 buffer 里找空行（连续两个换行 = 一个完整事件的边界），切出来交给 dispatch
  ...
}
```

四个回调最终在 `App.tsx` 的 `ask()` 里落到界面状态上——每个事件如何驱动 UI，一目了然：

```tsx
await streamChat(q, {
  onToken: (t) => { got += t; patchMessage(convId, botMsg.id, { text: got }) }, // 打字机：来一段追加一段
  onSources: (items) => patchMessage(convId, botMsg.id, { sources: items }),    // 引用角标
  onDone: () => patchMessage(convId, botMsg.id, { done: true }),
  onError: (msg) => patchMessage(convId, botMsg.id, { error: true, text: msg, done: true }),
})
```

***

## 三、知识库是怎么构建出来的？

第二节里检索到的 3 块资料不是天上掉下来的。知识库的构建是一条独立的小流水线——**数据域负责人将来对它负全责**，Demo 期由项目负责人手工打样：

```mermaid
flowchart LR
    RAW["手工收集原始页面<br/>data/raw/ + SOURCES 登记"] -->|"pipeline/clean.py<br/>清洗 · 切片 · schema 校验"| CLEAN["data/clean/<br/>documents + chunks.jsonl"] -->|"server/retrieval/ingest.py<br/>BGE-M3 向量化"| DB[("pgvector<br/>documents + chunks 两张表")]
```

### 3.1 数据获取：手工收集 + 登记

Demo 期不做自动爬虫：把教务部通知页面手工存进 `data/raw/`（按 `域/站点/日期/文件` 组织），并在 `clean.py` 顶部的 `SOURCES` 列表里为每份文件登记元数据——它是谁（来源 url、部门、类别、标题）。将来数据域负责人把自己域的爬虫写进 `crawler/<域>/`，产出仍按同样的方式登记，下游一行不改。

抓取时间不用手写：`_load_crawl_log()` 会从契约①的 `crawl_log.jsonl`（抓取时自动生成的登记簿）按 url 回填 `fetched_at`——契约①的产出喂给契约②，交接点就是这么接上的。

### 3.2 清洗与切片：pipeline/clean.py

**为什么清洗**：网页 HTML 里导航栏、侧边栏、页脚、分享栏占了一大半，正文只占一小块——不清洗，垃圾会跟着进知识库。

**为什么切片**：整篇文档太长——检索要的粒度是"块"（块太大，一个块里混多个主题，检索不准；块太小，语义不完整）。我们的策略是**标题边界优先、400 字兜底**：一个标题下的内容往往是一个完整意思，先按标题分组，超长的组再按 400 字硬切。

**走读代码 ·** **`pipeline/clean.py`** **→ 三个关键函数**

```python
def extract_main(raw: str) -> str:
    """站点定向提取：教务部通知的正文在 <div class="newsinfo_box"> 容器里。"""
    start = raw.find('<div class="newsinfo_box">')
    if start >= 0:
        end = raw.find('<div class="share_ds">', start)   # 正文后紧跟的分享栏
        return raw[start : end if end > start else len(raw)]
    return raw   # 其他站点：回退整页，靠标签清洗兜底
    # 这是数据域负责人的核心工作——每个站点都有自己的正文容器，
    # 找到它就能把导航/侧边栏/页脚一次性挡在门外


def clean_html(raw: str) -> str:
    """HTML → Markdown：script/style 全删，标题变 #，<li> 变 -，其余标签剥掉。"""
    ...


def chunk_markdown(content: str, department: str, doc_title: str) -> list[dict]:
    """按标题切块（契约②：标题边界 > 字数边界）。"""
    # 遍历每一行：遇到 # 标题就把之前攒的内容结成一块，换新标题接着攒；
    # 每块超过 400 字（CHUNK_TARGET_CHARS）再硬切成多块；
    # 每块记录 heading（所属标题）和 section_path（"部门 > 标题"）
    ...
```

**契约不是装饰**：产出的每份 document、每个 chunk 都要用 `contracts/` 里的 JSON schema 逐条校验，字段多一个少一个直接抛错——校验不过，`data/clean/` 下的 `documents.jsonl` / `chunks.jsonl` 根本不会生成：

```python
def validate(demo_documents, demo_chunks) -> None:
    for d in demo_documents:
        DOC_VALIDATOR.validate(d)    # contracts/document.schema.json
    for c in demo_chunks:
        CHUNK_VALIDATOR.validate(c)  # contracts/chunk.schema.json——失败直接抛错
```

### 3.3 向量化与入库：server/retrieval/ingest.py

清洗产物还是纯文本，检索之前要变成坐标。`ingest.py` 干三件事：读 `data/clean/` 的两个 jsonl → 每块文本过一遍 `embed_texts`（BGE-M3，走硅基流动 API）变成 1024 维向量 → 连同文本写进 pgvector 的两张表。

**走读代码 ·** **`server/retrieval/ingest.py`** **→** **`main()`** **的核心**

```python
docs = ...   # 读 documents.jsonl：10 份文档的元数据 + 全文
chunks = ... # 读 chunks.jsonl：切好的资料块

vectors = embed_texts([c["text"] for c in chunks])   # 每块文本 → 1024 维坐标（BGE-M3）

with connect() as conn:
    init_schema(conn)          # 建表（没有才建）：documents + chunks（含 embedding vector(1024) 列）
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO chunks (chunk_id, doc_id, text, heading, section_path,
                                order_in_doc, embedding)
            VALUES (%s,%s,%s,%s,%s,%s,%s::vector)
            ON CONFLICT (chunk_id) DO UPDATE        # 重跑不报错、不重复：
                SET text = EXCLUDED.text, ...       #   同一块重新入库 = 原地覆盖
            """,
            [(c["chunk_id"], c["doc_id"], ..., vec_str(v)) for c, v in zip(chunks, vectors)],
        )
```

两个值得记住的设计：

1. **向量化函数全局只有一份**（`core/embeddings/`）——入库和第三站的查询用一个函数，坐标体系天然一致；
2. **`ON CONFLICT ... DO UPDATE`** **让入库可以反复跑**——数据更新了就重跑一遍，旧数据原地覆盖，这就是将来"数据更新机制"的雏形。

### 3.4 全链路实录：跟着一篇通知从 0 到 1

前面三节讲了每一步"做什么"，这一节用仓库里的**真实数据**把整条流水线串起来。主角选《2025-2026学年秋季学期本科生中期退课通知》——因为演示第 3 问"大一下学期想退掉一门课，怎么办？"最终命中的就是它。

**第 0 环：原始网页**。通知挂在教务部官网（`dean.pku.edu.cn/web/notice_details.php?id=703`）。浏览器里看到的是一篇干净的通知，但"查看源代码"会发现整页 16KB 的 HTML 里正文只占一小块——外面包着站点导航、侧边栏、页脚，正文住在 `<div class="newsinfo_box">` 容器里：

```html
<div class="newsinfo_box">
    <h1>2025-2026学年秋季学期本科生中期退课通知</h1>
    <span>2025-10-22</span>
    <p>各位同学：</p>
    <p>根据校历及《北京大学本科生中期退课管理办法》，现将本学期中期退课安排通知如下：</p>
    <p>退课时间：<strong>第八周周一（10月27日）早9:00至第九周周五（11月7日）中午12:00</strong>……</p>
    …
</div>
```

**第 1 环：抓取存档**。Demo 期是手工"另存为"：`data/raw/jiaowu-web/dean.pku.edu.cn/2026-10-03/notice_703.html`（目录结构就是 `域/域名/日期`），抓取时间自动登记进同目录的 `crawl_log.jsonl`（契约①）。

**第 2 环：清洗**。`clean.py` 两步走：`extract_main()` 认出 `newsinfo_box` 容器，把导航页脚挡在门外；`clean_html()` 把 HTML 转成 Markdown。产出登记进 `data/clean/documents.jsonl`（契约②），全文从 16KB 缩成不到 1KB 的纯正文：

```json
{"doc_id": "demo-002",
 "source_url": "https://dean.pku.edu.cn/web/notice_details.php?id=703",
 "title": "2025-2026学年秋季学期本科生中期退课通知",
 "content": "# 2025-2026学年秋季学期本科生中期退课通知\n\n各位同学：\n\n根据校历及《北京大学本科生中期退课管理办法》……",
 "fetched_at": "2026-10-03T14:42:09+00:00", "department": "教务部", "category": "办事流程", …}
```

**第 3 环：切片**。这篇通知很短，按标题边界只切成 2 块（`data/clean/chunks.jsonl`）：

| chunk_id | 字数 | 开头 |
| --- | --- | --- |
| demo-002-c001 | 400 | 各位同学：根据校历及《北京大学本科生中期退课管理办法》，现将本学期中期退课安排…… |
| demo-002-c002 | 279 | 3.根据办法，退课后每学期所修学分一般不得低于14学分下限…… |

**第 4 环：向量化入库**。`ingest.py` 把两块文本各变成 1024 维坐标，连同原文写进 pgvector。此后数据库里这两行就静静躺着，等一个问题的到来。

**第 5 环：召回**。演示第 3 问来了——"大一下学期想退掉一门课，怎么办？"。检索结果（录制自冒险模式的真实运行，`server/retrieval/fixtures/search/q3.json`）：

| 排名 | 命中 | 相似度 | 来自 |
| --- | --- | --- | --- |
| 1 | demo-002-c002 | 0.69 | 中期退课通知（学分下限段） |
| 2 | demo-002-c001 | 0.67 | 中期退课通知（时间与方式段） |
| 3 | demo-001-c005 | 0.62 | **选课通知**里恰好讲退课的段落 |

两个值得咀嚼的细节：问题里没有一个字和"中期退课"对得上，但两块都命中了——这就是第二节说的"意思相近"而非"字面相同"；第 3 名来自**另一篇**文档（选课通知里恰好有一段讲退课的规则），说明检索是真的在语义空间里找，不是只会翻同一篇。

之后的路你在第二节已经走过一遍：这几块资料拼进考卷 → DeepSeek 照着作答 → 引用角标指回教务部原文。**从一个 URL 到一句带来源的回答，全链路闭环。**

***

## 四、放映/冒险模式——一种针对老师的优化

第二节走的是正常链路，但课堂演示时我们不敢赌现场网络、不敢赌模型自觉（生成模型被低相关检索结果带偏硬答，是 Demo 现场最常见的翻车方式）。所以 Demo 有两档模式，`.env` 里两个开关（`MOCK_LLM` / `MOCK_SEARCH`）切换，**业务代码一行不改**：

| 模式   | 背后是什么                                     | 用来干什么        |
| ---- | ----------------------------------------- | ------------ |
| 放映模式 | 检索读映射文件、生成读录像（fixtures），零 key、零数据库，断网也能演  | 课堂演示、随时复现    |
| 冒险模式 | DeepSeek + 硅基流动 + pgvector 全真跑（即第二节的正常链路） | 组内验收，证明链路真的通 |

这套东西叫 **record & replay（录制回放）**：先用真 API 跑一遍，把检索结果和模型的流式回答录成文件（`record.py` 就是干这个的），之后不联网也能原样重演。这是公司里做测试的常见手法——你以后在实习里会反复遇到 "fixtures / mock / 回放" 这几个词，就是这件事。

三条值得记住的纪律（Demo 示范实现指南有完整版）：

1. **mock 长在契约接口上，不长成 if 分支**——检索的 mock 就是第三站见过的 `search()` 的另一个分支，同签名读文件而不是查库；
2. **哪些永远是真的**：服务层（FastAPI + SSE）和前端在两种模式下都是真跑，所以契约④的消息流在两种模式下完全一致，前端写一遍就够；
3. **mock 数据是手工艺术品**——回放文件录制自真实运行，拒答那一条逐字打磨过，保证现场绝不翻车。

***

## 五、Demo 代码树讲解

### 5.1 先过一遍每个文件夹

```
pku-all-in-one/            # = 仓库根
├── contracts/             # 契约（机器可校验）：document/chunk 的 schema + openapi.yaml——全员过会，只能加不能擅改
├── core/                  # 共享地基：配置、数据库、向量化、LLM 客户端（全员共护）
├── crawler/               # 数据获取领地——Demo 期只有 README（手工收集的登记说明），正式版长出各域爬虫
├── pipeline/              # 清洗切片领地——clean.py（第三节细讲过）
├── server/                # 后端三兄弟：retrieval（检索）/ agent（大脑）/ api（服务）
├── web/                   # 前端领地（React + Vite + Tailwind）
├── eval/                  # 评测集：演示三问的 questions.jsonl（数据域负责人将来为自己域出题的地方）
├── deploy/                # docker-compose（pgvector）+ .env 模板
├── tests/                 # 契约守门测试（CI 跑：schema 和 openapi 与文档声明保持一致）
├── docs/                  # 文档：项目规划、roles 契约系列（00–05）、demo 系列（本文件所在）
├── data/                  # Demo 数据进 git：raw/（原始页面）、clean/（清洗产物），clone 即可复现
├── record.py              # fixtures 录制工具（第四节讲过）
└── pyproject.toml         # uv 管理的 Python 环境与依赖
```

依赖方向一句话记牢（AGENTS.md 红线）：`server/api → server/agent → server/retrieval → core`，`pipeline → core`——**单向，不许回头引用**。看目录名就能发现一个规律：越靠外（api）越贴近用户，越靠内（core）越通用。

### 5.2 重要文件夹细看

**`server/`——后端三兄弟，按依赖方向从内到外读**：

```
server/
├── retrieval/                  # RAG 架构领地（契约③）
│   ├── ingest.py               #   入库：clean 产物 → BGE-M3 → pgvector（第三节）
│   ├── search.py               #   检索：search(query, top_k)——Agent 唯一的"翻书"工具（第三站）
│   └── fixtures/search/        #   放映模式的"问题 → chunks"录像（q1/q2/q3.json，第四节）
├── agent/                      # Agent 领地
│   ├── graph.py                #   LangGraph 三节点：retrieve → generate → format（第二站）
│   └── prompts.py              #   考卷模板 + 资料拼装（第四站）
└── api/                        # 后端服务领地（契约④）
    └── main.py                 #   FastAPI + SSE，前端唯一入口；也托管前端构建产物（第二站）
```

**`core/`——四个公共零件，谁都用，谁都不许私有化**：

```
core/
├── config/__init__.py          # .env 集中读取（key 只在这里出现）+ mock 开关（MOCK_LLM/MOCK_SEARCH）
├── db/__init__.py              # pgvector 连接、建表语句（documents / chunks 两张表）
├── embeddings/__init__.py      # BGE-M3 向量化——入库与查询共用（坐标体系一致的保证）
└── llm/
    ├── client.py               # chat_stream：DeepSeek 流式客户端，真假同接口（第四站）
    └── fixtures/               #   生成回放录像 q1–q3.stream.jsonl（第四节）
```

**`web/src/`——前端，从 App.tsx 开始读最容易**：

```
web/src/
├── App.tsx                     # 总装：会话状态 + ask()（第六站的四个回调在这里）
├── main.tsx                    # React 入口
├── api/chat.ts                 # streamChat：发请求 + 解析 SSE（第一、六站）
├── components/                 # 界面零件，文件名即界面部位
│   ├── Sidebar.tsx             #   左侧会话列表
│   ├── Welcome.tsx             #   欢迎页（三个示例问题按钮）
│   ├── MessageList.tsx         #   消息气泡 + 引用角标
│   ├── Composer.tsx            #   底部输入框
│   └── icons.tsx               #   图标
├── lib/markdown.tsx            # 回答文本里的 Markdown 渲染
├── suggestions.ts              # 示例问题文案（演示三问的按钮文字来自这里）
└── types.ts                    # Source / Message 等类型定义（与契约④对齐）
```

**`pipeline/`——清洗切片领地，Demo 期就一个文件，但值得看懂它的内部地图**：

```
pipeline/
└── clean.py        # 一次性脚本：data/raw/ 的原始页面 → data/clean/ 的两个 jsonl（第三节）
```

`clean.py` 从上到下读，正好是数据流经的顺序：

```
clean.py 内部地图（自上而下）
├── SOURCES             # 手工登记表：每份原始文件一条（url、部门、类别、标题）
├── _load_crawl_log()   # 从契约①的登记簿按 url 回填 fetched_at（①的产出喂给②）
├── extract_main()      # 站点定向提取：认出教务部页面的正文容器，把导航/页脚挡在门外
├── clean_html()        # HTML → Markdown：删 script/style、标题变 #、剥掉其余标签
├── chunk_markdown()    # 切片：标题边界优先，超 400 字的块再硬切；记下 heading / section_path
├── validate()          # 契约守门：逐条过 contracts/ 的两个 schema，不过就抛错
└── main()              # 串起来：遍历 SOURCES → 清洗 → 切片 → 校验 → 写两个 jsonl
```

将来每个数据域会在 `pipeline/<域>/` 下长出自己的清洗管线（结构照抄这个地图），`data/raw/` 里也会按 `域/站点/日期/` 长出各自的目录——那是数据域负责人的领地。

***

## 六、动手环节（推荐，不做硬性要求）

四个任务由浅入深，前三个只需要放映模式（零 key、零数据库）：

1. **跑起来**（5 分钟）：按 README 的"快速开始"起服务，把演示三问各问一遍，看表现是否符合预期（正常作答带来源 / 干净拒答 / 大白话问法也能答对）。
2. **看看"录像"里是什么**：打开 `core/llm/fixtures/q1.stream.jsonl` 和 `server/retrieval/fixtures/search/q1.json`——你会发现放映模式演的不是魔法，就是这两个文件的逐条回放。
3. **改一处真代码，看效果**：把 `server/agent/graph.py` 里 `format_node()` 的摘要截断 `c["text"][:80]` 改成 `[:20]`，重启服务再问第 1 问——引用卡片的摘要变短了。这一步能亲身体会第四节的"哪些永远是真的"：format 节点不被 mock，改了立即生效；而同模式下改 prompt 不会有任何变化，因为生成走的是回放（想改 prompt 的效果，用冒险模式）。
4. **跑一遍全真链路（冒险模式）**：克隆下来直接跑这一步跑不通是**正常的**——key 不进 git（组规红线），所以 `.env` 里 `DEEPSEEK_API_KEY` / `SILICONFLOW_API_KEY` 都是空的（放映模式不受影响，前三个任务照跑）。想跑真链路，两条路：
   - **自己申请**：DeepSeek 和硅基流动官网各注册一个账号领 key（都有免费额度），填进 `.env`；
   - **让 AI 换别的模型**：客户端走的是 OpenAI 兼容协议（`core/llm/client.py` 生成、`core/embeddings/` 向量化），把 base_url 和模型名换成其他厂商的即可——生成模型随便换；若连 embedding 也换，注意新模型的维度要和 pgvector 表的 1024 维匹配，不然得改建表语句。

   配好后按 README 的冒险模式跑一遍，感受和放映模式的差别。

加分项：起 pgvector 后用 psql 查两眼——"10 篇文档切成了多少块"，亲眼看见第三节的数据真实躺在表里，而不是演的。

做完 3 你就理解了这套 Demo 最核心的工程思想：**真的和假的在契约边界上切换，其余一切照常运转。**
