# H3 精简目录

## v4.14.4 — Tela 单卡

2026-12-06：H3 生成入口再收成 3 张。新增 `mmx-h3-tela-int8.json`，直接调用 Tela INT8（文生 / 参考图 / 音视频参考），不进入 ComfyUI。保留最完整的 Comfy INT8 全能卡 `mmx-h3-add-ez-fl2va-ref2va-ess-20step.json`，以及 FastH3 V2 `mmx-h3-fasth3-v2-i2v-8step.json`（无图文生，一张图为首帧）。原先启用的 Hybrid 4 步、独立 FastH3 文生卡和对白两阶段卡改为停用，文件仍在。LTX2.5 放大和 Music3 继续启用。部署、`tela serve` 启动参数和未使用权重清单见 `docs/TELA_H3.md`。

## v4.14.2

2026-09-30：原24个启用的H3生成入口保留5个、停用19个；其余原已停用变体保持停用。保留全部模型、工作流、配置、权限与历史。LTX2.5视频放大虽然文件名含H3，实际属于独立放大能力，保持原状态，不计入5个H3生成入口。

| 用途 | 文件 | 能力与已有验收 | 权限 |
|---|---|---|---|
| 快速文生视频 | `mmx-h3-fasth3-v2-8step.json` | FastH3V2；此前864×480、5秒约119.7秒。不是Ref2VA/FL2VA。 | 原管理员私有 |
| 快速首帧图生视频 | `mmx-h3-fasth3-v2-i2v-8step.json` | FastH3V2既有首帧适配；此前5秒约128.4秒。不支持多参考图或尾帧控制。 | 原管理员私有 |
| 全能快速 | `mmx-h3-add-ez-hybrid-lora-4step.json` | H3AddGuide；首尾帧、多参考图/视频/音频、动态5–60秒；8/30双seed比较约116.3秒/5秒，Hybrid4较值得保留。 | 原共享 |
| 全能原版 | `mmx-h3-add-ez-fl2va-ref2va-ess-20step.json` | H3AddGuide；原版20步、同类多模态及5–60秒；作为慢速基准和复杂任务备选，并非所有场景都更锐利。 | 原共享 |
| 对白细节增强 | `mmx-h3-fasth3-vsa-ez-learned-twopass-ref2va-test.json` | FastH3VSA；两阶段1.5倍，至少1张参考图、最长15秒；此前5秒约304.8秒，用户完整播放验收对白/音频/画面正常。 | 原管理员私有 |

时间来自不同条件下的已有测试，不能当作本轮同条件速度排名。此次仅整理目录，不更改采样图、权重或生成配置，不重新下载或推理。长时长、多参考能力依据既有配置和适配合同，5秒验收不能外推成60秒质量保证。FastH3 V2原有音量偏低现象仍需按场景检查。

停用对象包括重复T8/EZ组合、Hybrid8/20步、重复FL2VA4/8步以及Sol/VSA/Kijai实验对照。历史及文件保留。

## 恢复

40个受影响条目的原JSON/SQLite状态保存在：

`/Users/ai/Documents/Codex/2026-09-30/task/ez-audit/h3-curation-rollback/`

```bash
python3 scripts/restore_h3_catalog.py --backup-dir /Users/ai/Documents/Codex/2026-09-30/task/ez-audit/h3-curation-rollback --dry-run
python3 scripts/restore_h3_catalog.py --backup-dir /Users/ai/Documents/Codex/2026-09-30/task/ez-audit/h3-curation-rollback
```

脚本只恢复本次修改的名称、标签、启用状态，不覆盖后续所有者与共享设置。回退测试在隔离副本执行，不在生产列表来回切换。若撤回精简目录的Git合并，还需运行恢复脚本同步SQLite；不必撤回v4.14.1合并21633d4。

## 验证边界

同环境隔离全量基线74失败/1296通过，v4.14.1整理后76失败/1350通过，无新增失败测试函数。两项新增失败子用例是通用单主提示词检查错误地把FireRedTTS3克隆的`prompt_text`参考逐字稿、设计的`instruction`声音描述算作主朗读文本；专用TTS合同已验证各字段独立传递。保留通用检查的原断言，不为绿灯删断言或修改功能。隔离结果与原位运行66失败存在环境/路径差异，不混称同一测试结果。缺少torch的节点测试及vision-lab独立项目未纳入主项目验证。

本轮另验证5项集合、JSON/SQLite镜像、原权限、文件及采样图/配置合法性、目录/API呈现和恢复脚本。DGX连接恢复后检查所有可访问队列均空；按需停止的实例不为纯目录变更强制启动。未进行本轮新生成或质量/速度对照。

收尾结果：相关128项测试与75项子测试通过；管理员目录与工作流API恰有5项，普通现有凭证实时目录只返回2个共享入口，2项字段API通过。40项隔离回退全部恢复，并验证保留后续权限设置。SQLite与JSON启用集合、名称一致，原所有者/共享值保持不变；历史仍1517条。
