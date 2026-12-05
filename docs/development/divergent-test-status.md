# 神赐珍宝（差分组）开发与测试状态

## 定位

神赐珍宝是 `divergent`（差分宇宙）下的实验功能，尚未达到正式发行标准。代码目前平铺在 `core/divergent/`，而不是独立子包：

- `divine_treasure_entry.py`：入场内核 `DivineTreasureKernel`、单轮开局入口与图鉴采集入口。
- `divine_treasure_actions.json`：入场流程的界面识别与动作，由 `ScriptKernel.match_actions` 驱动。
- `divine_treasure_masks.py`、`collect_snow_masks.py`：面具与图鉴采集。
- `divine_treasure_assets/`：队伍空槽位等模板图。
- `tests/`：功能测试。

`core/divergent/module.ini` 中的内核仍是普通 `Divergent` 内核；神赐珍宝通过 `divine_treasure_entry.main()` 单独启动，不属于 `new_gui` 的默认运行入口。

## 测试位置与运行方式

测试位于 `core/divergent/tests/`，**不参与** `python -m unittest discover -s test -t .`。这些测试按模块目录作为顶层导入（`import divine_treasure_entry`），因此需要显式指定顶层目录：

```bash
# 仓库根目录执行，解释器沿用项目的 Python 环境
UV_PROJECT_ENVIRONMENT='E:\Simulated_Scepter\master\.venv' uv run --no-sync python -m unittest discover -s core/divergent/tests -t core/divergent
```

单独跑某个文件时同样带上 `-t core/divergent`：

```bash
... -m unittest discover -s core/divergent/tests -t core/divergent -p test_divine_treasure_team.py
```

不要直接运行 `python core/divergent/tests/test_xxx.py`：那样不会先导入项目的测试隔离设施，也可能污染真实 `user/` 目录。

## 当前已知状态

- `test_divine_treasure_team.py`：4 个测试通过（模板匹配，使用合成图）。
- `test_divine_treasure_entry.py`：5 个测试报错，测试仍引用已删除的自由函数 `entry.enter_universe`；当前实现改由 `DivineTreasureKernel` + `divine_treasure_actions.json` 驱动入场。
- `test_divine_treasure_masks.py`：13 个测试中 3 个报错，同样是因为 patch `entry.enter_universe` 失败。
- 合计 22 个测试、8 个错误。这些错误是功能开发中的 stale 测试，不属于主测试套件的失败；修测试应在功能定型后与实现一起完成，不要在无关任务里顺手改。

## 打包与发行排除（临时）

神赐珍宝仍在开发，测试代码不随发行包发布，因此有两处按路径排除：

- `packaging/hooks/hook-tool.registry.py` 收集 `core` 子模块时过滤名称里带 `.tests` 的模块。
- `.github/workflows/cd.yml` 复制 `core/` 到发行目录时用 `robocopy ... /XD __pycache__ tests` 排除 `tests` 目录。

这两处都是**临时措施**。等神赐珍宝开发完成、测试移回 `test/` 并由主套件覆盖后，应删除 `hook-tool.registry.py` 的 `.tests` 过滤和 CD 的 `/XD tests`，让测试模块随正常测试流程维护，而不是继续留在发行排除名单里。

## 动作 JSON 为什么不放在 `core/divergent/actions/`

`tool/script_files.py::discover_scripts()` 会把项目 `actions/` 以及每个可运行模块的 `actions/*.json` 当作可供用户选择的动作脚本，读取并校验为“非空事件列表”。`divine_treasure_actions.json` 是入场内核内部使用的数据（按事件名分组、包含神赐珍宝专用动作），不是给用户在脚本下拉框里选择的脚本：

- 它放在 `core/divergent/divine_treasure_actions.json`，由 `divine_treasure_entry.ACTION_SCRIPT` 按模块目录定位。
- `core/divergent/actions/default.json` 才是该模块正常的可选动作脚本。
- 如果把内部 JSON 放进 `actions/`，它会出现在脚本列表里，并与 `DivineTreasureKernel` 的动作实现产生错误的入口耦合。

## 后续

- 功能定型后，把 `core/divergent/tests/` 迁回 `test/`，同步更新本文、打包 hook 与 CD 排除项。
- 入场流程从自由函数改为内核 + JSON 后，需要重写 `test_divine_treasure_entry.py` 与 `test_divine_treasure_masks.py` 中被删除接口的用例。
- 若继续在 `core/` 内联测试，必须保持本文命令和打包排除规则同步，避免发行包带入测试。
