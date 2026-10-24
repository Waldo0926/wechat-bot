# Evaluation / 评测

No run on the live knowledge base yet, so there are no numbers here. This file is replaced by the report that
`python -m wxbot eval` writes (see [OPERATIONS.md](OPERATIONS.md) §10).

还没有在线上知识库上跑过，所以这里没有数字。`python -m wxbot eval` 生成的报告会替换这个文件（见[运维手册](OPERATIONS.zh-CN.md)第 10 节）。

The questions are in [`eval/questions.jsonl`](../eval/questions.jsonl): 43 that the sources answer (taught Q&A from
`qa/mamo-topics.json` asked another way, and Monash Hub's FAQ and Malaysia guide pages), each with the links that answer
it and 1–2 expected points, and 7 that nothing answers. They were written from those sources, not taken from the log
(students' questions are deleted after 90 days and are not copied into the repository).
