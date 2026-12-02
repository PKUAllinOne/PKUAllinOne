# BL-S-04 限流与并发 · 冒烟留档

- **日期**：2026-12-02
- **脚本**：`scripts/smoke_concurrent_chat.py`
- **原始结果**：`docs/backend/smoke_concurrent_chat_result.json`
- **条件**：`APP_ENV=ci`，内存会话，Agent `stream_reply` 打桩，JWT 鉴权；不连真库、不调真模型

## 结果摘要

| 项 | 值 |
|---|---|
| 并发 | 20 |
| HTTP 200 | 20 |
| HTTP 429 | 0 |
| 其他 / 5xx | 0 |
| p50 | 1.37 s |
| max | 1.39 s |
| 结论 | pass |

对应《软件需求说明书》「≥ 20 人同时使用」的后端自测口径：打桩下短请求不崩、无 5xx。
