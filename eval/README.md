# eval/ —— 评测集（契约⑤）

`questions.jsonl` 是种子评测集：示范 Demo 的演示三问，每行一道题，格式见 docs/roles/05（qid / domain / question / answer_points / source_url / difficulty / tags）。

- `demo-0002` 是**拒答题**（`tags: ["refusal"]`，`source_url` 为 null）：考"知识库外的问题必须拒答"，这是幻觉压制的主验收点；
- `demo-0003` 与 `demo-0001` 同源不同问法：考语义检索（大白话也能命中同一来源）。

开工后：每个数据域负责人为自己的域出题（先 20 题起步，全域约 80 题），bad case 确认后回流补录——评测集只进不删。评分脚本是正式版 TODO（先人工三档，见 docs/roles/05 §二）。
