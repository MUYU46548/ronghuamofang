# 绒花墨坊工作区 · 给 AI 的说明

这是**绒花墨坊（NovelForge）的用户工作区**，不是开发仓库。这里放着某一本书的配置、素材、提示词、脚本和产物；不要重建，不要改写流水线，不要迁移目录。所有命令都在本目录（工作区根）下执行。

## 先看现状
- 项目：`config/project.yaml`（书名 / 类型 / 章数）；进度看 `data/state/progress.json` 或 `GET http://127.0.0.1:8765/state`。
- 桌面端在跑时优先走 HTTP；`/state` 里的 `form`、`runtime_python`、`approval_stages`、`current_job` 是权威字段，端口不通再改走命令行。
- 命令行入口：`scripts/nfctl.py status` / `scripts/nfctl.py check`（用 `/state` 报的 `runtime_python`，不要用裸 `python` 去猜）；跑流水线用 `scripts/orchestrator.py`（`--from N` 续跑 / `--stage N` 只跑某阶段）。
- 模板与阶段说明在 `prompts/`；更完整的协作口径在 `prompts/agent_kickoff.md`。

## 只归作者的事
审批 / 放行、打回、采用候选或写正文、切书、改止烧阈值与外部协作开关，只能由作者在绒花墨坊界面点。你不能代替作者签字，不能伪造来源头绕过守卫，也不要直接改 `data/state/` 里的进度文件来“假装跑过”。破坏性操作先 `scripts/snapshot.py` 留快照，再问作者。

## 干活边界
- 阶段产物由 `orchestrator.py` 与各阶段脚本写出；不要手写 `data/chapters/raw`、`checked`、`refined` 冒充结果。
- 模型调用只走 `engine: dsh`（由本机 DSH 处理，墨坊不存 Key）；`engine: self` 只出任务书、不调模型。
- 长任务先看 token 用量与单章预算（`设置 → 预算与止烧`），别一次跑满。
- 外部 Agent / 自动化调用也受审批门与来源守卫约束；遇到 403 先读提示，不要重试绕过。
