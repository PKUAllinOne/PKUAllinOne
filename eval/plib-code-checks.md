# Plib 采集代码离线验收

在仓库根目录执行（不加载真实登录、不访问网站或数据库）：

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_plib.py tests/test_plib_client.py tests/test_plib_data.py tests/test_plib_workflow.py tests/test_plib_sync.py tests/test_contracts.py -q --basetemp=.pytest-tmp-plib-local
.\.venv\Scripts\python.exe -m ruff check crawler/plib pipeline/plib tests/test_plib*.py
```

| 测试文件 | 检查内容 |
| --- | --- |
| test_plib_client.py | 首次及连续请求间隔、异常后间隔、非法限速、请求白名单、禁止外站/下载/预览、HTTP重定向及错误停止、不重试、登录验证、响应类型和大小 |
| test_plib_data.py | 介绍容器、嵌套标签、脚本/预览/评论排除、追踪参数去除、同名不同课程、归类、缺失字段、长文切片完整性、稳定ID、白名单导出、错误数据不覆盖旧产物 |
| test_plib_workflow.py | 每次新增上限、重复运行、已完成资料恢复、失败后保留快照、异常页面不保存、空列表不冒充全量完成、损坏快照保护 |
| test_plib.py、test_contracts.py | 基础产出及项目契约兼容 |

本轮修复：非有限间隔值被接受、来源URL缺少显式校验、外站链接被当作相对路径、
介绍内脚本文本混入、段落间缺少换行。

## 全量同步验收

`test_plib_sync.py`覆盖分页遍历、一轮采集加一轮检查、检查轮新增补采、
循环/缺少下一页标记停止、预算暂停、列表恢复回扫、详情断点恢复、
已采资料内容更新、稳定ID、近期跳过策略、消失资料待核实、
进程锁与发布故障不切换旧批次等场景。

已用真实登录会话限速读取newest排序前两页，每页20份、两页无重复，下一页标记连续。
本轮未启动全站任务。离线模拟通过不等于已经证明真实站点全量覆盖。

边界：两轮ID不一致仅记录差异，不触发第三轮；旧第三轮检查点可直接复用已完成扫描。
没有可靠源站总数或快照机制，因此不能保证某一时刻绝对完整；
不能从单机锁控制其他电脑的共享出口IP；暂不自动删除下架记录或回收历史批次。
这些代码测试不等同于RAG召回评测或Agent题目通过率。
