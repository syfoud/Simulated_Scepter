# 手动调试脚本

本目录存放不参与 `unittest` 自动发现的手动脚本与手动测试。这些脚本可能打开 GUI、接管键鼠、读取本机截图或等待人工操作，**不要放进自动测试或 CI**。

## 运行方式

从仓库根目录执行：

```bash
python scripts/manual/<名称>.py
```

脚本目录本身在 `sys.path[0]`，`_bootstrap.py` 会把仓库根目录加入 `sys.path`，因此 `route`、`tool`、`core` 以及同目录的 `importing.py` 都能直接导入。部分脚本需要本机截图或素材，示例文件名以脚本内注释为准。

手动测试单独运行，不进入 `unittest discover -s test`：

```bash
python scripts/manual/tests/test_countdown_gui_layout.py
```

也可在 `scripts/manual` 目录下执行 `python -m unittest tests.test_countdown_gui_layout`。

## 脚本清单

| 脚本 | 用途 |
| --- | --- |
| `aim.py` | 瞄准线检测调试 |
| `benchmark_countdown_native.py` | 对比 Python 与 Rust 倒计时采样结果和耗时 |
| `bw_map.py` | 小地图黑白化与调试图输出 |
| `countdown_gui.py` | 倒计时最大化模拟器 GUI |
| `countdown_map_loader.py` | 倒计时地图识别适配层，供 GUI 与扫描器复用，无独立入口 |
| `countdown_maps.py` | 手工具共用的倒计时地图 fixture，无独立入口 |
| `find_extreme_dp_maps.py` | 扫描倒计时地图的 DP 理论最大/最小 CD |
| `get_blank.py` | 小地图黑白图辅助函数，无独立入口 |
| `image_calculator.py` | 图像坐标计算器 GUI |
| `infectable_path.py` | 感染节点路径识别与可视化 |
| `map_image_preprocess.py` | 地图图像预处理效果检查 |
| `manual_record_map.py` | 手动录图工具：在事件/休整/交易房间内手动走一遍并记录路线与交互点 |
| `mask_img.py` | 掩膜与终点检测调试 |
| `minimap_detection.py` | 小地图圆心模板检测 |
| `move_by_text.py` | 按识别文字移动的调试（会接管键鼠） |
| `multi_target_match.py` | 多目标模板匹配与可视化 |
| `ocr_num.py` | 数字 OCR 模板匹配调试 |
| `ocr_skill_num.py` | 技能数字 OCR 模板匹配调试 |
| `rd.py` | 小地图红点识别调试（会打开 OpenCV 窗口并等待按键） |
| `simple_match_demo.py` | 小地图坐标换算演示 |
| `t_get_direct.py` | 箭头方向/角度直接匹配调试 |
| `update_pos.py` | 小地图位置更新调试 |
| `importing.py` | 图片记忆切片加载辅助 |
| `_bootstrap.py` | 共用导入路径准备，不直接运行 |
| `tests/test_countdown_gui_layout.py` | 倒计时 GUI 布局与启动的手动回归测试，不参与自动发现 |

## 注意

- `countdown_gui.py`、`countdown_map_loader.py`、`find_extreme_dp_maps.py` 直接复用 `core/finger_snap/` 下的倒计时模型、评估与 DP 后端，不再导入 `test/` 下的 Python helper；`test1.png`～`test3.png` 地图素材仍位于 `test/`，只作为数据读取。
- `benchmark_countdown_native.py` 使用本目录 `countdown_maps.py` 中的手工具 fixture，需要先构建 `core/finger_snap/` 下的原生倒计时库。
- 涉及键鼠或游戏窗口的脚本需要管理员权限和游戏前台；不确定时先在用户授权下运行。
