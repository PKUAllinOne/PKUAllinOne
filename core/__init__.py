"""core：全员共同维护的共享内核（规划文档 8.1）。

只放真正共享的基础设施：config / db / embeddings / llm。
改动需通知所有人；依赖方向上 core 不许 import 仓库内其他模块。
"""
