# 固定初始剧本基线

本目录是 `pytest`、`demo_flow`、`demo_http_flow` 与 `playtest` 使用的
**唯一初始剧本基线**，内容对应“落日残碑”第 1 天 / 72 小时的开局。

它与运行时的 `backend/data/` 故意分离：

- `backend/data/` 是玩家真实游玩的存档，会被快进、结算与 X 光编辑改写；
- `backend/fixtures/initial/` 不参与运行时读写，只用于测试与离线验证。

修改初始剧本时，需要同时更新本目录与 `backend/data/`，否则测试基线和
新玩家开局会不一致。测试只复制本目录到 `tmp_path`，不会污染运行时存档。
