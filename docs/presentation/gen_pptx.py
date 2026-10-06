"""生成《阶段一课堂报告.pptx》——与同名 HTML 幻灯片内容 1:1，每页含讲稿备注。

用法：uv run python docs/presentation/gen_pptx.py
替换截图后重跑本脚本即可更新 PPTX（图片读取 docs/presentation/images/）。
本版按 8 分钟展示时长重构：12 页，愿景与选型按工业级标准表述。
"""

from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

HERE = Path(__file__).parent
IMG = HERE / "images"

# ---- 设计令牌（按角色，非按页）----
BG = RGBColor(0xFA, 0xFA, 0xF8)      # 暖白画布
INK = RGBColor(0x1A, 0x18, 0x16)     # 主文字
MUTED = RGBColor(0x5C, 0x56, 0x50)   # 次级文字
FAINT = RGBColor(0x9A, 0x92, 0x8A)   # 弱化文字
ACCENT = RGBColor(0x94, 0x07, 0x0A)  # 北大红
TINT = RGBColor(0xF6, 0xEC, 0xEB)    # 红的浅底
SURFACE = RGBColor(0xF4, 0xF3, 0xF0)  # 卡片底
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
LINE = RGBColor(0xD8, 0xD5, 0xD0)

FONT = "Microsoft YaHei"

TOTAL = 12
NO_GRID_STYLE = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"  # No Style, No Grid

prs = Presentation()
prs.slide_width = Inches(13.333)
prs.slide_height = Inches(7.5)
BLANK = prs.slide_layouts[6]


# ---------- 基元 ----------

def run(p, text, size=12, bold=False, color=INK, font=FONT):
    r = p.add_run()
    r.text = text
    r.font.size = Pt(size)
    r.font.bold = bold
    r.font.color.rgb = color
    r.font.name = font
    return r


def tb(slide, x, y, w, h, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, wrap=True):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = wrap
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.paragraphs[0].alignment = align
    return tf


def text(slide, x, y, w, h, content, size=12, bold=False, color=INK,
         align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, font=FONT, line_spacing=1.15, wrap=True):
    """content: str（可含 \\n 换行）或 [(text, {overrides}), ...]（单段多 run）。"""
    tf = tb(slide, x, y, w, h, align, anchor, wrap)
    p = tf.paragraphs[0]
    p.alignment = align
    p.line_spacing = line_spacing
    if isinstance(content, list):
        for seg, ov in content:
            run(p, seg, ov.get("size", size), ov.get("bold", bold),
                ov.get("color", color), ov.get("font", font))
    else:
        run(p, content, size, bold, color, font)
    return tf


def box(slide, x, y, w, h, fill=SURFACE, line=None, radius=0.10):
    sp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE,
                                Inches(x), Inches(y), Inches(w), Inches(h))
    sp.adjustments[0] = radius  # ROUNDED_RECTANGLE 恒有 1 个圆角调节值
    sp.fill.solid()
    sp.fill.fore_color.rgb = fill
    if line is None:
        sp.line.fill.background()
    else:
        sp.line.color.rgb = line
        sp.line.width = Pt(0.75)
    sp.shadow.inherit = False
    return sp


def hline(slide, x, y, w, color=LINE, weight=0.012):
    sp = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE,
                                Inches(x), Inches(y), Inches(w), Inches(weight))
    sp.fill.solid()
    sp.fill.fore_color.rgb = color
    sp.line.fill.background()
    sp.shadow.inherit = False
    return sp


def arrow(slide, x, y, w, h, color=LINE):
    sp = slide.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW,
                                Inches(x), Inches(y), Inches(w), Inches(h))
    sp.fill.solid()
    sp.fill.fore_color.rgb = color
    sp.line.fill.background()
    sp.shadow.inherit = False
    return sp


def arrow_line(slide, x1, y1, x2, y2, color=FAINT, dash=False, width=1.6):
    conn = slide.shapes.add_connector(1, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    conn.line.color.rgb = color
    conn.line.width = Pt(width)
    ln = conn.line._get_or_add_ln()
    if dash:
        ln.append(ln.makeelement(qn("a:prstDash"), {"val": "dash"}))
    ln.append(ln.makeelement(qn("a:tailEnd"), {"type": "triangle", "w": "med", "len": "med"}))
    return conn


def dline(slide, x1, y1, x2, y2, color=ACCENT, width=1.4):
    """无箭头的虚线连接线（回路用）。"""
    conn = slide.shapes.add_connector(1, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    conn.line.color.rgb = color
    conn.line.width = Pt(width)
    ln = conn.line._get_or_add_ln()
    ln.append(ln.makeelement(qn("a:prstDash"), {"val": "dash"}))
    return conn


def kicker(slide, prefix, tail, y=0.36):
    text(slide, 0.62, y, 11.0, 0.3,
         [(prefix + " ", {"color": FAINT}), (tail, {"color": ACCENT, "bold": True})], size=11)


def title(slide, s, y=0.66, size=27):
    text(slide, 0.62, y, 12.09, size / 72 + 0.55, s, size=size, bold=True, line_spacing=1.05)


def lead(slide, s, x=0.62, y=1.32, w=12.09, size=12.5, color=MUTED):
    text(slide, x, y, w, 0.65, s, size=size, color=color, line_spacing=1.3)


def footer(slide, idx, show=True):
    if not show:
        return
    text(slide, 0.62, 7.14, 7.0, 0.3, "PKUAllinOne · 北大百事通 — 第一阶段课堂报告",
         size=9, color=FAINT)
    folio = tb(slide, 11.6, 7.14, 1.12, 0.3, PP_ALIGN.RIGHT, wrap=False)
    p = folio.paragraphs[0]
    p.alignment = PP_ALIGN.RIGHT
    run(p, f"{idx:02d}", 10, True, ACCENT)
    run(p, f" / {TOTAL}", 10, False, FAINT)


def picture_cover(slide, path, x, y, w, h):
    """按目标框 aspect 居中裁剪放图（源图按 16:9 估算，避免渲染器差异）。"""
    pic = slide.shapes.add_picture(str(path), Inches(x), Inches(y), Inches(w), Inches(h))
    src = 16 / 9
    dst = w / h
    if src > dst:  # 源更宽 → 左右裁
        keep = dst / src
        c = (1 - keep) / 2
        pic.crop_left = c
        pic.crop_right = c
    elif src < dst:  # 源更高 → 上下裁
        keep = src / dst
        c = (1 - keep) / 2
        pic.crop_top = c
        pic.crop_bottom = c
    return pic


def strip(slide, x, y, w, b, t, size_b=12, size_t=11.5, fill=SURFACE):
    s_ = box(slide, x, y, w, 0.72, fill=fill, radius=0.12)
    p = s_.text_frame.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    run(p, b + "  ", size_b, True, ACCENT)
    run(p, t, size_t, False, MUTED)


def plain_table(tbl):
    """把表格切到无样式无网格，改用手工填充控制外观。"""
    tsid = tbl._tbl.tblPr.find(qn("a:tableStyleId"))
    if tsid is None:
        tsid = tbl._tbl.tblPr.makeelement(qn("a:tableStyleId"), {})
        tbl._tbl.tblPr.append(tsid)
    tsid.text = NO_GRID_STYLE


def cell(c, content, size=11, bold=False, color=INK, fill=None, align=PP_ALIGN.LEFT):
    if fill is not None:
        c.fill.solid()
        c.fill.fore_color.rgb = fill
    c.vertical_anchor = MSO_ANCHOR.MIDDLE
    c.margin_left = Inches(0.16)
    c.margin_right = Inches(0.1)
    c.margin_top = c.margin_bottom = Inches(0.04)
    tf = c.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = align
    run(p, content, size, bold, color)


def notes(slide, i, NOTES):
    slide.notes_slide.notes_text_frame.text = NOTES[i]


# ---------- 讲稿（与 HTML 版一致，8 分钟节奏）----------

NOTES = [
"【约20秒】各位老师、同学好，我们是 PKUAllinOne 项目组——北大百事通。接下来八分钟讲清楚一件事：我们要做一个让北大师生「有问必答、答必有据」的问答系统，以及我们怎么按工业标准去做它。最后有两分钟现场演示。",
"【约35秒】先说为什么做。在座各位应该都经历过：办个手续要在七八个网站间来回翻，还怕信息过期；找联系方式靠树洞口口相传；选课信息散落在课程网、群相册和师兄师姐的记忆里；查「离毕业还差什么学分」要对着几十页 PDF 一页页对。这不是某个人的烦恼，是全校几万学生的日常。我们的判断：这些信息总量其实不大，难的是散落、混乱、没人同步。",
"【约50秒】方案分两层讲。底座是 RAG，检索增强生成：回答前先从知识库找资料，模型只照资料作答，没资料就明说「没有」——这保证答案有出处。但朴素 RAG 有个天生短板：一次检索定生死，捞回来的资料不相关，模型也只能硬答，幻觉就是这么被逼出来的。所以我们在底座上加一层 Agent 大脑：问题先拆解、按需选通道——语义检索管意思、关键词管编号、表格查询管电话时间地点这类精确信息；每轮检索先自检，资料不够就换个问法再查一轮，而不是硬答。这套「拆解—检索—自检—重试」的循环就是 Agentic RAG，业界正在成为主流的架构，也是我们的技术路线。（若被问「现在就是智能体了吗」：当前 Demo 跑通的是它的固定流水线起点，智能体循环按计划在后期升级——两页后的 LangGraph 图会看到这条回边怎么长出来。）",
"【约40秒】目标很简单也很大：北大的同学遇到任何可能的问题——教务信息、办事流程、课程评价、培养方案、开课信息、教授信息——都应该能在这里问到答案。四条硬需求支撑它：大白话提问；答案带来源；库里没有必拒答；还有第四条，信息自动更新——校园信息会变，源站页面一变系统自动感知、增量重爬，保证答案不过期。每一条都可评测，尤其拒答这条，待会儿演示大家会亲眼看到。（若被问「现在覆盖了多少」：诚实答——演示数据用教务部通知做了样板，其余域按计划接入，自动更新是数据域负责人的正式任务。）",
"【约40秒】系统是一条流水线：原始数据进来，经过获取清洗、向量化入库、检索重排，由智能体组装回答，最后经后端送到前端。六个模块就是六个岗位。模块之间四个交接点的数据格式，开工前先写成「契约」——谁交什么、什么算合格，白纸黑字。这是八个人并行开发而不乱套的根本，也是工业项目的标准做法。",
"【约40秒】技术选型一句话：课程项目，工业标准。大模型用 DeepSeek；向量化 BGE-M3，中文开源里效果最好的；数据库 PostgreSQL 加 pgvector，向量和精确表格一库同存；前后端 FastAPI 加 React；编排 LangGraph——下一页专门讲；部署 Docker Compose，一条命令拉起全部服务。每一项都是生产环境的主流路线、社区活跃、学习资料最多——将来这套东西可以直接搬上服务器。",
"【约40秒】课程要求介绍一个开源项目，我们选自己正在用的 LangGraph。它把问答流程写成一张可控的状态图：现在三个节点——检索、生成、整理来源，今天 Demo 跑的就是它；将来给生成加一条「资料够不够」的回边，就升级成 Agentic RAG——业界正在成为主流的架构，图还是这张图、框架不用换。另外我们调研过 RAGFlow 这类成品引擎，最终选择自建：换取切块策略和智能体路径的完全自主。（时间紧的话，这页只讲第一句。）",
"【约50秒】我们最有特色的部分：八个人加 AI 怎么协作。2026 年大家都在用 AI 写代码，但八个人各自指挥 AI，写出来的一定是八种风格。所以开工先立五件基础设施：一，契约先行，接口只许加不许擅改；二，AGENTS.md 给 AI 立组规，人人产出同一风格；三，分支加 PR，同伴审查才进主干；四，接口级 mock，环境变量切换真假，演示永远稳定；五，评测驱动，先建考卷再改学生。这套把工业纪律带进 AI 时代协作的方法，就是我们的创意加分点。",
"【约2分钟·含现场】现在看真的。（切到浏览器 http://127.0.0.1:8000）第一步：地址栏访问 /test/hello——课程验收点，显示 hello world。第二步：点「补退选怎么操作？」——注意流式打字机输出，末尾来源卡片可以点开看原文。第三步：点「北大哪家食堂最好吃？」——注意，它拒答了：知识库里没有相关资料。它宁可不会答，也不瞎编，这是和通用聊天机器人最本质的区别，也是我们评测集里的拒答题。第四步：换个说法问「大一下学期想退掉一门课怎么办」——命中同一条来源，说明它懂的是语义不是关键词。演示用的是放映模式全回放，是接口级 mock 的实际应用；组内验收时切冒险模式，就是全真 API。（若现场翻车：笑着说「这就是我们评测集的第一个 bad case」，切回 PPT 继续。）",
"【约30秒】团队八个人、六块领地，分工已经全部认领：三位数据域负责人——周雨露、董钰、张璐怡，各管一个数据域的全链路；RAG 架构金馨煜；Agent 与后端机动李文静；后端服务潘宇辉；前端胡睿凡；项目管理郭林科。分工按数据域纵向切，每人对自己的数据从头管到尾，质量问题直接追到人；相邻岗位互审、互为 backup。仓库在 GitHub：PKUAllinOne 组织下的 PKUAllinOne，全员 collaborators。",
"【约30秒】计划四步走：第一阶段定调加 Demo——选型、契约、可行性验证，已完成，就是今天这些。第二阶段 MVP，一个数据域端到端跑通，人人电脑可演示。第三阶段横向铺开：更多数据域、评测驱动调优、混合检索与重排，服务上云——朝着全校可用的方向。第四阶段打磨交付：前端体验、智能体升级、答辩。详细甘特图在 10 月 15 日提交的开发计划文档里。",
"【约20秒】收尾三句话：我们要做的，是有问必答、答必有据的校园信息基础设施；我们沉淀的，是工业级的人加 AI 的协作方法；我们的路线，是从固定流水线到 Agentic RAG。不只是课程作业——目标是做一个自己天天会挂在浏览器里用的东西。谢谢，欢迎提问。（Q&A 备用：数据合规——只采公开通知、限速抓取、不碰需要登录的数据源，全组红线。为什么不用小北——通用合规问答无法定制校内信息检索这个具体场景。）",
]


def new_slide(i, show_footer=True):
    s = prs.slides.add_slide(BLANK)
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = BG
    footer(s, i + 1, show_footer)
    return s


def cards_grid(slide, items, x, y, w, h, cols=2, gap=0.22):
    """items: [(idx, title, desc)]"""
    cw = (w - gap * (cols - 1)) / cols
    ch = (h - gap * (len(items) // cols - 1)) / (len(items) // cols)
    for k, (idx, t, d) in enumerate(items):
        r, c = divmod(k, cols)
        cx, cy = x + c * (cw + gap), y + r * (ch + gap)
        box(slide, cx, cy, cw, ch, fill=SURFACE, radius=0.09)
        text(slide, cx + 0.24, cy + 0.2, cw - 0.48, 0.28, idx, size=10.5, bold=True, color=ACCENT)
        text(slide, cx + 0.24, cy + 0.52, cw - 0.48, 0.4, t, size=15, bold=True)
        text(slide, cx + 0.24, cy + 0.95, cw - 0.48, ch - 1.1, d, size=11, color=MUTED, line_spacing=1.35)


# ---------- S1 封面 ----------
s = new_slide(0, show_footer=False)
picture_cover(s, IMG / "01-home.png", 6.95, 0, 6.383, 7.5)
text(s, 0.62, 1.35, 5.9, 0.3, "2026 软件工程课程实践 · 第一阶段课堂报告", size=11, color=FAINT)
text(s, 0.62, 1.85, 6.1, 1.0, "PKUAllinOne", size=44, bold=True, color=ACCENT)
text(s, 0.62, 2.75, 6.1, 0.95, "北大百事通", size=38, bold=True, color=INK)
text(s, 0.62, 3.95, 5.7, 0.9, "把整个北大，装进一个对话框——\n有问必答，答必有据。", size=15, color=MUTED, line_spacing=1.5)
for k, tag in enumerate(["工业级 RAG", "Agentic 路线", "答案带来源", "敢拒答"]):
    bx = box(s, 0.62 + k * 1.52, 5.25, 1.4, 0.42, fill=BG, line=LINE, radius=0.5)
    p = bx.text_frame.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    run(p, tag, 10, False, MUTED)
notes(s, 0, NOTES)

# ---------- S2 痛点 ----------
s = new_slide(1)
kicker(s, "选题 ·", "为什么做")
title(s, "每个北大人，都有一堆不知道去哪问的问题")
text(s, 0.62, 1.55, 3.9, 2.0, "信息总量其实不大，\n但散落各处、格式混乱、\n更新没人同步。\n这不是某个人的烦恼——\n是全校几万学生的日常。",
     size=13, color=MUTED, line_spacing=1.6)
pains = [
    ("01 · 找流程", "签个章，跑七八个网站", "办手续要在教务部、学工部等网站间来回翻，找到的还可能是过期信息。"),
    ("02 · 找联系", "联系方式靠树洞口口相传", "想找某位老师、某个部门的电话，只能翻官网、问同学。"),
    ("03 · 找课程", "一门课的信息四处散落", "课程网、群相册、师兄师姐的记忆里各有一角。"),
    ("04 · 查方案", "培养方案是几十页 PDF", "「离毕业还差什么学分」只能自己一页页对。"),
]
for k, (idx, h, d) in enumerate(pains):
    y = 1.62 + k * 1.28
    text(s, 5.2, y + 0.02, 1.6, 0.3, idx, size=11, bold=True, color=ACCENT)
    text(s, 5.2, y + 0.36, 7.5, 0.4, h, size=15.5, bold=True)
    text(s, 5.2, y + 0.78, 7.5, 0.35, d, size=11, color=MUTED)
    if k < 3:
        hline(s, 5.2, y + 1.16, 7.5)
notes(s, 1, NOTES)

# ---------- S3 方案与原理：Agentic RAG ----------
s = new_slide(2)
kicker(s, "方案 ·", "原理一页看懂")
title(s, "Agentic RAG：开卷考试，自查自纠")
lead(s, "RAG 是底座——先检索、后生成，答案有出处；Agent 是大脑——自己决定查什么、查几次、查得够不够。", y=1.42)
io1 = box(s, 0.62, 2.15, 1.15, 1.45, fill=TINT, radius=0.12)
tf = io1.text_frame
tf.vertical_anchor = MSO_ANCHOR.MIDDLE
p = tf.paragraphs[0]
p.alignment = PP_ALIGN.CENTER
run(p, "用户提问\n（大白话也行）", 11.5, True, ACCENT)
steps = [
    ("① 规划", "拆解问题 · 选通道", 2.29),
    ("② 检索", "语义 + 关键词 + 表格", 4.61),
    ("③ 自检", "资料够吗？相关吗？", 6.93),
    ("④ 生成", "照资料作答 · 标 [1][2]", 9.25),
]
for kk, t, x in steps:
    box(s, x, 2.15, 1.8, 1.45, fill=SURFACE, radius=0.1)
    text(s, x, 2.32, 1.8, 0.28, kk, size=10.5, bold=True, color=ACCENT, align=PP_ALIGN.CENTER)
    text(s, x + 0.1, 2.68, 1.6, 0.75, t, size=11.5, bold=True, align=PP_ALIGN.CENTER, line_spacing=1.2)
io2 = box(s, 11.57, 2.15, 1.14, 1.45, fill=TINT, radius=0.12)
tf = io2.text_frame
tf.vertical_anchor = MSO_ANCHOR.MIDDLE
p = tf.paragraphs[0]
p.alignment = PP_ALIGN.CENTER
run(p, "回答 +\n来源链接", 11.5, True, ACCENT)
for x in (1.89, 4.21, 6.53, 8.85, 11.17):
    arrow(s, x, 2.74, 0.28, 0.26)
# 智能体回路：自检 → 下 → 左 → 上（箭头指回检索）
dline(s, 7.83, 3.60, 7.83, 3.98)
dline(s, 7.83, 3.98, 5.51, 3.98)
arrow_line(s, 5.51, 3.98, 5.51, 3.64, color=ACCENT, dash=True)
text(s, 5.31, 4.06, 3.0, 0.28, "资料不够？换个问法，再查一轮", size=10, bold=True, color=ACCENT,
     align=PP_ALIGN.CENTER, wrap=False)
ags = [
    ("RAG 底座", "答必有据", "先检索后生成，答案只来自知识库资料，没资料就明说「没有」——幻觉从源头压制。"),
    ("Agent 大脑", "绝不硬答", "复合问题先拆解、按需选工具；检索结果先自检，不够就换问法再查一轮——而不是硬答。"),
    ("多路工具", "各走最优通道", "语义检索懂「意思」，关键词抓「编号」，表格查询精确定位「电话 / 时间 / 地点」。"),
]
for k, (b, t, d) in enumerate(ags):
    x = 0.62 + k * 4.12
    box(s, x, 4.78, 3.86, 1.5, fill=SURFACE, radius=0.1)
    text(s, x + 0.25, 4.98, 3.4, 0.3, [(b + " · ", {"color": ACCENT}), (t, {})], size=13, bold=True)
    text(s, x + 0.25, 5.34, 3.4, 0.8, d, size=10.5, color=MUTED, line_spacing=1.35)
notes(s, 2, NOTES)

# ---------- S4 目标与需求 ----------
s = new_slide(3)
kicker(s, "目标 ·", "需求")
title(s, "有问必答，答必有据")
lead(s, "北大同学遇到的可能问题，都应该能在这里问到答案——覆盖全部校园信息域，且信息自动更新、答案不过期。", y=1.42)
pills = ["教务信息", "办事流程", "课程评价", "培养方案", "开课信息", "教授信息", "校园生活", "… 持续接入"]
px = 0.62
for k, t in enumerate(pills):
    w = 1.38 if k < 7 else 1.3
    pill = box(s, px, 2.2, w, 0.46, fill=BG, line=LINE, radius=0.5)
    p_ = pill.text_frame.paragraphs[0]
    p_.alignment = PP_ALIGN.CENTER
    run(p_, t, 11, False, MUTED)
    px += w + 0.14
reqs = [
    ("— 01", "大白话提问", "「想退掉一门课怎么办」也能命中，不要求术语准确。"),
    ("— 02", "答案带来源", "每个回答附可点击的原文链接，答案可验证、可追溯。"),
    ("— 03", "库外必拒答", "知识库里没有就明说「没有相关资料」，绝不编造。验收重点。"),
    ("— 04", "信息自动更新", "源站页面变化自动感知、增量重爬——知识库与校园信息保持同步，答案不过期。"),
]
cards_grid(s, reqs, 0.62, 3.1, 12.09, 3.35, cols=2, gap=0.22)
notes(s, 3, NOTES)

# ---------- S5 架构 ----------
s = new_slide(4)
kicker(s, "架构 ·", "模块与契约")
title(s, "一条流水线，五个交接点")
lead(s, "六个模块即六个岗位；交接点的数据格式开工前先写成「契约」——八个人并行开发而不互相挡路的前提。", y=1.42)
nodes = [
    ("原始数据", "各网站页面\nPDF / 表格", "", True),
    ("获取与清洗", "爬取·登记\n格式统一·切块", "数据域负责人", False),
    ("检索与存储", "向量化入库\n混合检索·重排", "RAG 架构", False),
    ("问答与智能体", "调用模型\n组装回答", "Agent 岗", False),
    ("后端服务", "API · 会话\n部署", "后端岗", False),
    ("前端界面", "聊天 · 来源\n交互展示", "前端岗", False),
]
nx, nw, gap_ = 0.62, 1.72, 0.35
for k, (t, d, r, src) in enumerate(nodes):
    x = nx + k * (nw + gap_)
    box(s, x, 2.3, nw, 1.62, fill=(SURFACE if src else WHITE), line=(LINE if src else None), radius=0.1)
    text(s, x + 0.12, 2.48, nw - 0.24, 0.3, t, size=12, bold=True, align=PP_ALIGN.CENTER)
    text(s, x + 0.12, 2.82, nw - 0.24, 0.55, d, size=9, color=MUTED, align=PP_ALIGN.CENTER, line_spacing=1.25)
    if r:
        text(s, x + 0.12, 3.5, nw - 0.24, 0.28, r, size=9, bold=True, color=ACCENT, align=PP_ALIGN.CENTER)
    if k < 5:
        arrow(s, x + nw + 0.045, 3.0, 0.26, 0.26)
badges = {0: "契约①", 1: "契约②", 2: "契约③", 4: "契约④"}
for k, b in badges.items():
    x = nx + k * (nw + gap_) + nw + gap_ / 2
    text(s, x - 0.42, 4.06, 0.84, 0.26, b, size=9.5, bold=True, color=ACCENT,
         align=PP_ALIGN.CENTER, wrap=False)
strip(s, 0.62, 4.65, 12.09, "契约⑤ · 评测集",
      "标准问答对，横跨整条链路——全项目唯一的裁判：先建考卷，再改学生，调优用分数说话。")
notes(s, 4, NOTES)

# ---------- S6 技术选型 ----------
s = new_slide(5)
kicker(s, "技术 ·", "选型")
title(s, "课程项目，工业标准")
lead(s, "全部对标生产环境的主流路线：有社区背书、可扩展、学习资料最多——将来可直接搬上服务器。", y=1.42)
stack = [
    ("大模型", "DeepSeek API", "前沿中文模型，推理与生成按量计费"),
    ("向量化 / 重排", "BGE-M3 / BGE-reranker", "中文向量模型开源最优，检索质量天花板高"),
    ("爬虫", "Playwright + httpx", "浏览器级抓取，动态渲染、登录页都吃得下"),
    ("PDF 解析", "MinerU", "中文复杂版面（尤其表格）解析效果好"),
    ("数据库", "PostgreSQL + pgvector", "生产级数据库，向量与精确表格一库同存"),
    ("后端 / 前端", "FastAPI · React + Vite + Tailwind", "工业主流栈，AI 辅助编程支持最好"),
    ("编排", "LangGraph", "生产级智能体编排框架（下页专门讲）"),
    ("部署", "Docker Compose", "一条命令拉起全部服务，部署从玄学变复制粘贴"),
]
tbl = s.shapes.add_table(9, 3, Inches(0.62), Inches(2.0), Inches(12.09), Inches(4.6)).table
plain_table(tbl)
for w, col in zip((Inches(2.0), Inches(3.7), Inches(6.39)), range(3)):
    tbl.columns[col].width = w
tbl.rows[0].height = Inches(0.5)
for r_ in range(1, 9):
    tbl.rows[r_].height = Inches(0.51)
for j, h in enumerate(["用途", "选型", "为什么"]):
    cell(tbl.cell(0, j), h, 10.5, True, WHITE, INK)
for i, (a, b, c_) in enumerate(stack):
    fill = WHITE if i % 2 == 0 else SURFACE
    cell(tbl.cell(i + 1, 0), a, 11, True, INK, fill)
    cell(tbl.cell(i + 1, 1), b, 11, False, INK, fill)
    cell(tbl.cell(i + 1, 2), c_, 11, False, MUTED, fill)
notes(s, 5, NOTES)

# ---------- S7 开源项目 LangGraph ----------
s = new_slide(6)
kicker(s, "开源 ·", "LangGraph")
title(s, "LangGraph：把流程画成一张图")
lead(s, "我们正在用的智能体编排框架——把问答流程写成一张可控的状态图。", y=1.42)
start = s.shapes.add_shape(MSO_SHAPE.OVAL, Inches(0.85), Inches(2.55), Inches(0.95), Inches(0.75))
start.fill.solid(); start.fill.fore_color.rgb = ACCENT; start.line.fill.background(); start.shadow.inherit = False
tf = start.text_frame; tf.vertical_anchor = MSO_ANCHOR.MIDDLE
p = tf.paragraphs[0]; p.alignment = PP_ALIGN.CENTER
run(p, "START", 9.5, True, WHITE)
gnodes = [
    ("retrieve 检索", "从知识库找相关资料", 2.45),
    ("generate 生成", "照着资料作答", 5.55),
    ("format 整理", "去重、附上来源", 8.65),
]
for t, d, x in gnodes:
    box(s, x, 2.4, 2.55, 1.05, fill=SURFACE, radius=0.12)
    text(s, x, 2.55, 2.55, 0.3, t, size=13, bold=True, align=PP_ALIGN.CENTER)
    text(s, x, 2.93, 2.55, 0.3, d, size=10, color=MUTED, align=PP_ALIGN.CENTER)
end = s.shapes.add_shape(MSO_SHAPE.OVAL, Inches(12.05), Inches(2.58), Inches(0.75), Inches(0.68))
end.fill.solid(); end.fill.fore_color.rgb = ACCENT; end.line.fill.background(); end.shadow.inherit = False
tf = end.text_frame; tf.vertical_anchor = MSO_ANCHOR.MIDDLE
p = tf.paragraphs[0]; p.alignment = PP_ALIGN.CENTER
run(p, "END", 9, True, WHITE)
arrow_line(s, 1.82, 2.93, 2.43, 2.93)
arrow_line(s, 5.02, 2.93, 5.53, 2.93)
arrow_line(s, 8.12, 2.93, 8.63, 2.93)
arrow_line(s, 11.22, 2.93, 12.03, 2.93)
arrow_line(s, 6.82, 2.38, 3.72, 2.38, color=ACCENT, dash=True)  # 回边：generate → retrieve
text(s, 3.0, 1.92, 6.6, 0.3, "将来：资料不够？换问法再查（智能体循环）", size=11, bold=True, color=ACCENT, align=PP_ALIGN.CENTER)
text(s, 0.62, 3.62, 12.09, 0.28, "今天 Demo 跑的就是这张图：三节点固定流水线", size=10, color=FAINT, align=PP_ALIGN.CENTER)
lgpts = [
    ("现在 · 固定流水线", "三节点线性图，检索一次、生成一次——今天演示的形态。"),
    ("将来 · Agentic RAG", "加一条「检索自检」回边即升级智能体循环——业界前沿架构，图不变、框架不换。"),
    ("打样 · 已完成", "Demo 已按 LangGraph 实现，相当于选型 spike 已跑完。"),
]
for k, (t, d) in enumerate(lgpts):
    x = 0.62 + k * 4.12
    box(s, x, 4.05, 3.86, 1.5, fill=SURFACE, radius=0.1)
    parts = t.split(" · ")
    label = [(parts[0] + " · ", {"color": ACCENT}), (parts[1], {})] if len(parts) > 1 else [(t, {"color": ACCENT})]
    text(s, x + 0.25, 4.26, 3.4, 0.3, label, size=13, bold=True)
    text(s, x + 0.25, 4.62, 3.4, 0.8, d, size=10.5, color=MUTED, line_spacing=1.35)
strip(s, 0.62, 5.8, 12.09, "为什么不用 RAGFlow 这类成品引擎",
      "自建 = 切块策略与智能体升级路径完全自主；成品引擎是参照系，验证了这条路线可行。", fill=TINT)
notes(s, 6, NOTES)

# ---------- S8 AI 工作流 ----------
s = new_slide(7)
kicker(s, "协作 ·", "AI 开发工作流")
title(s, "八个人 + AI：先立规矩，再开工")
lead(s, "八个人各自指挥 AI 写代码，写出来的是八种风格——我们用五件基础设施把协作管起来。", y=1.42)
wfs = [
    ("1", "契约先行", "模块间接口先写成规范（contracts/），只许加不许擅改——改契约要过会。"),
    ("2", "AI 组规", "仓库里的 AGENTS.md：AI 干活前先读它，人人产出的代码同一风格。"),
    ("3", "分支 + PR", "草稿在分支上改，同伴 24 小时内响应审查，合格才进主干。"),
    ("4", "接口级 mock", "假实现长在接口上，环境变量切换真假——演示效果永远稳定。"),
    ("5", "评测驱动", "先建考卷再改学生：调优不靠感觉，靠评测分数说话。"),
]
for k, (n, t, d) in enumerate(wfs):
    x = 0.62 + k * 2.4475
    box(s, x, 2.15, 2.3, 2.6, fill=SURFACE, radius=0.1)
    text(s, x + 0.22, 2.35, 1.0, 0.55, n, size=26, bold=True, color=ACCENT)
    text(s, x + 0.22, 3.0, 1.9, 0.35, t, size=14, bold=True)
    text(s, x + 0.22, 3.42, 1.9, 1.2, d, size=9.5, color=MUTED, line_spacing=1.35)
strip(s, 0.62, 5.2, 12.09, "创意加分点",
      "把工业界的工程纪律带进 AI 时代的团队协作——契约、组规、mock、评测，本身就是我们的创新。", fill=TINT)
notes(s, 7, NOTES)

# ---------- S9 Demo ----------
s = new_slide(8)
kicker(s, "演示 ·", "看真的", y=0.5)
title(s, "现场 Demo", y=0.82, size=30)
picture_cover(s, IMG / "02-answer.png", 0.62, 1.6, 5.95, 3.25)
picture_cover(s, IMG / "03-refusal.png", 6.76, 1.6, 5.95, 3.25)
text(s, 0.62, 4.95, 5.95, 0.3, [("①  ", {"color": ACCENT, "bold": True}),
                               ("回答带来源——引用可点开原文", {})], size=11.5, color=MUTED, align=PP_ALIGN.CENTER)
text(s, 6.76, 4.95, 5.95, 0.3, [("②  ", {"color": ACCENT, "bold": True}),
                               ("库里没有——它敢拒答，不瞎编", {})], size=11.5, color=MUTED, align=PP_ALIGN.CENTER)
text(s, 0.62, 5.75, 6.5, 0.4, "切到浏览器，三个问题见分晓。", size=13, color=MUTED)
metas = [("模式", "放映模式 · 全回放，稳定压倒一切"),
         ("依赖", "零网络 · 断网也能演"),
         ("操作", "按示例问题按钮点选")]
for k, (a, b) in enumerate(metas):
    y = 5.75 + k * 0.42
    text(s, 8.4, y, 4.31, 0.35, [(a + "  ", {"color": FAINT}), (b, {"color": INK})],
         size=10.5, align=PP_ALIGN.RIGHT)
notes(s, 8, NOTES)

# ---------- S10 团队与分工 ----------
s = new_slide(9)
kicker(s, "团队 ·", "分工")
title(s, "领地有主，代码无界")
lead(s, "分工按数据域纵向切，每人对自己的数据从头管到尾；相邻岗位互审。仓库：github.com/PKUAllinOne/PKUAllinOne", y=1.42)
team = [
    ("01", "数据域负责人 ×3", "DOMAIN OWNERS", "每人负责一个域全链路：获取→清洗→评测→调优（域划分已敲定）。", "周雨露 · 董钰 · 张璐怡"),
    ("02", "RAG 架构", "RETRIEVAL", "检索工具链：向量化入库、混合检索、重排、表格精确查询。", "金馨煜"),
    ("03", "Agent 与后端机动", "AGENT & PROMPT", "系统的大脑：智能体循环设计、prompt 构建与调优。", "李文静"),
    ("04", "后端服务", "BACKEND", "API 设计、会话管理、Docker 部署运维。", "潘宇辉"),
    ("05", "前端", "FRONTEND", "聊天界面、来源引用交互、体验打磨。", "胡睿凡"),
    ("06", "项目管理 + 机动", "PM & SWING", "进度、文档、协调、规范，哪里卡了补哪里。", "郭林科"),
]
for k, (n, t, en, d, owner) in enumerate(team):
    x = 0.62 + k * 2.02
    box(s, x, 2.1, 1.95, 4.4, fill=WHITE, line=LINE, radius=0.08)
    text(s, x + 0.16, 2.32, 1.0, 0.45, n, size=20, bold=True, color=ACCENT)
    text(s, x + 0.16, 2.9, 1.66, 0.65, t, size=12, bold=True, line_spacing=1.2)
    text(s, x + 0.16, 3.62, 1.66, 0.25, en, size=7.5, color=FAINT)
    text(s, x + 0.16, 4.0, 1.66, 1.7, d, size=9.5, color=MUTED, line_spacing=1.4)
    hline(s, x + 0.16, 5.95, 1.63)
    text(s, x + 0.16, 6.06, 1.66, 0.28, owner, size=9, bold=True, color=ACCENT, wrap=False)
notes(s, 9, NOTES)

# ---------- S11 计划 ----------
s = new_slide(10)
kicker(s, "计划 ·", "里程碑")
title(s, "四个阶段，先窄后宽")
lead(s, "先纵向打通最窄的完整链路，再横向铺开——每一步都朝着「全校可用」走。", y=1.42)
phases = [
    ("PHASE 1 · 第 1–2 周", "定调与 Demo", "✓ 已完成", "技术选型、协作契约、可行性 Demo——就是今天看到的。", True),
    ("PHASE 2 · 第 3–5 周", "MVP", "一个域端到端", "挑一个数据域跑通全链路，目标是每个人电脑上都能演示。", False),
    ("PHASE 3 · 第 6–9 周", "扩展与调优", "面向全校", "多数据域接入、评测驱动调优、混合检索与重排；服务上云。", False),
    ("PHASE 4 · 第 10 周起", "打磨与交付", "智能体升级", "前端体验打磨、Agentic RAG 升级、答辩材料。", False),
]
for k, (tp, tt, tw, td, done) in enumerate(phases):
    x = 0.62 + k * 3.06
    box(s, x, 2.1, 2.9, 3.15, fill=(TINT if done else SURFACE), radius=0.08)
    text(s, x + 0.24, 2.32, 2.5, 0.28, tp, size=9.5, bold=True,
         color=(ACCENT if done else FAINT))
    text(s, x + 0.24, 2.68, 2.5, 0.4, tt, size=16, bold=True)
    text(s, x + 0.24, 3.12, 2.5, 0.3, tw, size=10, color=(ACCENT if done else MUTED), bold=done)
    text(s, x + 0.24, 3.55, 2.5, 1.5, td, size=10.5, color=MUTED, line_spacing=1.4)
ms = box(s, 0.62, 5.75, 12.09, 0.7, fill=SURFACE, radius=0.12)
p = ms.text_frame.paragraphs[0]
p.alignment = PP_ALIGN.CENTER
run(p, "里程碑：", 11.5, True, INK)
run(p, "10/08 ", 11.5, True, ACCENT)
run(p, "课堂报告 · ", 11.5, False, MUTED)
run(p, "10/15 ", 11.5, True, ACCENT)
run(p, "阶段一文档（开发计划 / 甘特图 / 需求说明书 / UI 设计稿 / AI 辅助开发计划） · ", 11.5, False, MUTED)
run(p, "学期末 ", 11.5, True, ACCENT)
run(p, "答辩演示", 11.5, False, MUTED)
notes(s, 10, NOTES)

# ---------- S12 结尾 ----------
s = new_slide(11, show_footer=False)
sp = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, Inches(6.67), Inches(7.5))
sp.fill.solid(); sp.fill.fore_color.rgb = ACCENT; sp.line.fill.background(); sp.shadow.inherit = False
text(s, 0.72, 1.7, 5.4, 0.3, "PKUAllinOne · 北大百事通", size=11, color=RGBColor(0xF2, 0xC9, 0xC9))
text(s, 0.72, 2.25, 5.6, 2.2, "把整个北大\n装进一个对话框", size=32, bold=True, color=WHITE, line_spacing=1.35)
text(s, 0.72, 4.55, 5.4, 0.3, "2026 软件工程课程实践 · 第一阶段报告", size=12, color=RGBColor(0xE8, 0xB9, 0xBA))
text(s, 0.72, 6.85, 5.4, 0.3, "PKUAllinOne · 2026.10", size=10, color=RGBColor(0xD9, 0x9E, 0x9F))
text(s, 7.35, 1.35, 5.4, 0.3, "TAKEAWAYS · 三句话", size=11, color=FAINT)
takes = [
    ("01", "有问必答，答必有据", "全校知识库 + 拒答纪律——目标是校园信息基础设施。"),
    ("02", "工业级的人 + AI 协作", "契约、AI 组规、接口 mock、评测驱动——传统协作规范向 AI 时代的扩展。"),
    ("03", "演进路线清晰", "固定流水线起步，Agentic RAG 收尾——前沿架构，框架不用换。"),
]
for k, (n, t, d) in enumerate(takes):
    y = 1.85 + k * 1.35
    text(s, 7.35, y, 0.9, 0.6, n, size=26, bold=True, color=ACCENT)
    text(s, 8.25, y + 0.05, 4.5, 0.35, t, size=15, bold=True)
    text(s, 8.25, y + 0.48, 4.5, 0.7, d, size=10.5, color=MUTED, line_spacing=1.35)
    if k < 2:
        hline(s, 7.35, y + 1.16, 5.35)
text(s, 7.35, 6.15, 5.4, 0.35, "→ github.com/PKUAllinOne/PKUAllinOne · 欢迎提问",
     size=12, bold=True, color=ACCENT)
notes(s, 11, NOTES)

# ---------- 保存 ----------
out = HERE / "阶段一课堂报告.pptx"
prs.save(out)
print(f"已生成：{out}（共 {len(prs.slides._sldIdLst)} 页）")
