[简体中文](README.md) | [繁体中文](README_CHT.md) | [English](README_ENG.md)

# 模拟权杖 | Simulated_Scepter
模拟权杖 ω - u13.exe
本软件使用 [AGPL 3.0 协议](https://github.com/syfoud/Simulated_Scepter/LICENSE)开源.

《崩坏:星穹铁道》的寰宇蝗灾极难成就自动助手，一键自动化助力完成。
![模拟宇宙](doc/insect.png)
![image](doc/iron_blood.png)
 软件基于图像识别，不支持任何非绿色作弊功能（如抓包，逆向）。


----------------------------------------------------------------------------------------------

# 免责声明 | Disclaimer

### 一、软件性质与开源声明
本软件是一个外部开源辅助工具，旨在通过模拟用户操作、与游戏现有用户界面（UI）进行交互，以实现游戏玩法的自动化。本软件被设计成仅通过现有用户界面与游戏交互，不会以任何方式修改任何游戏文件或游戏代码。本软件开源、免费，仅供个人学习、交流与研究自动化技术之用。开发者团队拥有本项目的最终解释权。

### 二、知识产权与权属声明
《崩坏：星穹铁道》游戏及其相关内容的著作权、商标权等一切知识产权，均归米哈游公司（miHoYo）及其关联实体合法所有。本软件仅作为技术学习工具，不主张、不享有任何游戏内容的版权。

### 三、用户使用许可范围
用户通过本软件获取的全部功能，均被严格限定为“个人临时学习研究”之唯一目的，不构成对用户任何明示或默示的商业使用授权。用户不得将本软件以任何形式直接或间接用于商业盈利、推广、培训、代练收费等场景。

### 四、用户义务与合规风险提示
4.1 用户使用本软件时需遵守国家相关法律法规及米哈游官方发布的用户协议。用户在使用本软件前，已充分知悉并理解米哈游在其 [《崩坏：星穹铁道》公平游戏宣言](https://sr.mihoyo.com/news/111246?nav=news&type=notice) 中的明确规定：

> “严禁使用外挂、加速器、脚本或其他破坏游戏公平性的第三方工具。”
> “一经发现，米哈游（下亦称‘我们’）将视违规严重程度及违规次数，采取扣除违规收益、冻结游戏账号、永久封禁游戏账号等措施。”

4.2 用户完全知晓并同意，使用本软件可能会被米哈游认定为违反上述规定的行为，并可能导致游戏账号遭受包括但不限于警告、收益扣除、暂时冻结乃至永久封禁在内的处罚。由此产生的一切后果与责任，均由用户单方承担。

### 五、第三方代练风险提示
若用户遇到商家使用本软件进行代练并收费，请注意：该等商家收取的费用，可能为设备损耗、时间成本等费用，与软件本身无关。因接受此类代练服务产生的一切问题、纠纷及后果，包括但不限于账号被封禁、虚拟财产损失、个人信息泄露或被商家欺诈等，均与本软件及开发者团队无任何关联。

### 六、风险自担与责任豁免
6.1 运营方/开发者团队对软件的功能可用性、稳定性、安全性、兼容性及无瑕疵运行，不作任何形式的明示或默示担保。

6.2 用户因获取、使用本软件而遭受的任何直接或间接损失、法律纠纷、设备损害、数据丢失、游戏账号被处罚或其他风险，无论因何由致，均由用户自行承担全部责任，运营方/开发者团队概不负责。

6.3 运营方/开发者团队不对用户的使用行为承担任何监督、担保、调解或赔偿义务。使用本软件产生的所有问题与本项目及开发者团队无关。

6.4 用户任何违反本协议使用限制及法律法规规定的行为，均构成违约。用户须独立承担由此引发的一切民事、行政乃至刑事责任，并赔偿因此给运营方/开发者团队或其他第三方造成的全部损失。

### 七、协议生效与最终解释
用户下载、安装或使用本软件之行为，即构成对本协议全部条款的完全了解与不可撤销的同意。本协议各条款之最终解释权及软件的运营管理权，均归属开发者团队。开发者团队有权在必要时单方变更本协议内容或终止服务，无需事先逐一通知用户。

----------------------------------------------------------------------------------------------

# 功能 | Function

## 智能择路

![image](doc/select.png)

## 精准索敌

![image](doc/battle.png)

## 铁血战士
![image](doc/iron_blood.png)

## 货币战争

独立的货币战争模块，用于自动收集投资策略、投资环境、开局词缀等图鉴

## 弹指一挥(测试中)
![image](doc/finger_snap.png)

## 进阶功能

### 视频录制

以爱的名义，她将逝去的一切尽数珍藏...直到时间的尽头
![image](doc/end.png)
至少，这样的结局足够温柔

### 提前轮回

若此世无法带来拯救，那就为它带来毁灭...（极低概率实现40杀则立即重开）
![image](doc/retry.png)

## 地图频率分析

对应 `user/backup/map_visits.db`。包含['map_id', 'visit_count']两列。
```cmd
python -c "import sqlite3; print('\n'.join(map(str, sqlite3.connect('user/backup/map_visits.db').execute('SELECT * FROM map_visits ORDER BY visit_count DESC;'))))"
```

## 节点日志查询

对应`user/backup/node_log.db`。包含['id', 'created_at', 'data']三列。
```cmd
python -c "import sqlite3; print('\n'.join(map(str, sqlite3.connect('user/backup/node_log.db').execute(\"SELECT id, created_at, json_extract(data, '$.area') AS area, json_extract(data, '$.event') AS event, json_extract(data, '$.plane_floor') AS plane_floor FROM node_log ORDER BY id DESC;\"))))"
```

## 事件日志查询(emergency)

对应`user/backup/emergency.db`。包含['id', 'created_at', 'data']三列。
```cmd
python -c "import sqlite3; print('\n'.join(map(str, sqlite3.connect('user/backup/emergency.db').execute(\"SELECT id, created_at, json_extract(data, '$.count') AS count, json_extract(data, '$.node_count') AS node_count, json_extract(data, '$.event') AS event, json_extract(data, '$.plane_floor') AS plane_floor FROM node_log ORDER BY id DESC;\"))))"
```

## 卸载

删除整个文件夹即可
![image](doc/delete.png)
然后...就走向明天吧


----------------------------------------------------------------------------------------------

## 兼容性

只支持游戏客户区 1920×1080（窗口化或全屏幕）；云游戏允许少量边框误差。
由于onnxruntime环境，电脑环境需注意win10版本是否大于等于2004，win11默认支持，同时建议具有2G以上显存运行本软件。
下载解压目录不允许有中文路径！！

## 游戏设置

游戏本体分辨率必须为1920x1080（窗口化和全屏都可），渲染精度至少1.0
文本语言选择简体中文，游戏界面不能有任何遮挡，需置于前台。

![游戏设置](doc/config.png)

# 下载 | Download

**方法一：直接下载打包好的版本（推荐）**

- QQ群文件 / 权杖程序 & 高级功能 / SimSce-v1.x.x.zip
  - 关于QQ群，详见[QQ群](#QQ群)。
  - 这是群内发行版（稳定版），相对较为稳定，bug较少。但不包含最新功能和bug修复内容。
- Github：[Release](https://github.com/syfoud/Simulated_Scepter/releases) ，最新版本Release - Assets - SimSce-v1.x.x.zip
  - 这是最新打包测试版，更新频繁，相对不稳定，bug较多。包含最新更新内容，可从同页面中查看更新详情。


**方法二：自行下载源码本地部署**

没接触过 Python 和 Git 的，请忽视下述教程，直接前往交流群下载相关资源。

1. 首先git clone本项目或Download Zip并解压。
2. 打开程序所在文件夹，选中上方地址栏，输入cmd并回车。
3. （安装过uv的跳过本步骤）依次执行以下三条命令以安装uv：
```cmd
powershell -ExecutionPolicy ByPass -c "iex (iwr -useb https://astral.sh/uv/install.ps1)"
set Path=%USERPROFILE%\.local\bin;%Path%
uv sync
```
4. 输入以下命令打开程序（ `uv run` 通常会自动补齐依赖，即 `uv sync` )。
```cmd
uv run new_gui.py
```
5. 未来想再次启动程序时，重复第 2、4 步。


**启动后自动运行任务**

可以通过指定参数，在启动时运行配置中的内核和脚本，并指定等待时间。
```powershell
uv run new_gui.py --start-task --engine:ironblood --file:insect.json --start-delay:10
```

内核 `--engine:` 、脚本 `--file:` 和延迟参数 `--start-delay:` 均为可选项；未使用内核与脚本选项时，默认使用设置文件中的参数；延迟参数未设置时默认等待 5 秒。选项名必须小写，内核 ID 与脚本名不区分大小写。

默认内核为 `IronBlood`、默认脚本为 `core/any_fate/actions/insect.json`（内核 ID 与脚本名均不区分大小写，也可以只写裸文件名）。启动参数填写错误时会弹窗提醒，程序仍会正常打开，但本次不会执行自动任务。

**Rust 采样加速弹指一挥节点图分析**

先安装 Rust stable 工具链，再执行：

```plaintext
uv run python scripts/build_countdown_native.py
```

首次部署或修改 Rust 源码后执行一次即可；正式打包时会自动编译并包含动态库。

----------------------------------------------------------------------------------------------

# 相关配置建议

内核按 `core/<模块>/` 组织，运行入口与齿轮配置窗口通过 `module.ini` 动态发现。模块独立保存代码、配置和 UI；新增配置项无需修改主窗口。目录与继承关系见[项目整体结构与内核](docs/development/项目整体结构与内核.md)，模块配置与旧配置迁移见[内核模块与独立配置界面](docs/development/内核配置界面.md)。

- 一号位建议：白厄、黄泉、银狼 LV.999 等能够秒杀小怪的角色（尚未适配姬子·启行），或远程角色；
- 二号位建议：托帕、银狼 LV.999 等抓猪成功率较高的角色；
- 其余位置任意。推荐使用可以增加秘技点的角色（白厄、姬子·启行）以及开局回血的生存位（例如 丹恒·腾荒 +「我们是地火」光锥）。

### 校准

有时可能出现视角转动过大/过小而导致迷路的问题，可以尝试手动校准：

进入游戏，将人物传送到黑塔的办公室，然后gui点击校准角度按钮，等待视角转换/原地转圈结束

改变鼠标dpi可能会影响校准值，此时需要重新校准。

**请注意：开始运行/开始校准之后不要移动游戏窗口，避免脚本执行动作过程中出现错误。要移动请先按end停止自动化。**

## GUI使用方法

**第一次运行**

调整自己的系统设置，在游戏中设置“自动沿用战斗设置”，在寰宇蝗灾界面的毁灭的配队中选好队伍角色

**运行权杖**

点击”擢升铁血战士“运行

**运行货币战争**

在“货币战争设置”页面选择退出位面并保存，然后点击“货币战争自动收集”运行。

----------------------------------------------------------------------------------------------

# 开发交流-玩家社区-助力毁灭 | Destruction

## QQ群

- QQ 1群群号：**1072802257**，群名：「烩面」研究所，上限500人
- QQ 2群群号：**870863632**，群名：吃土毁灭人，上限2000人
- （两个群任选其一，无区别。若同时申请加俩群，则随机拉进群黑名单）
- 群问题仅用于证明你确实是一名崩铁玩家，且具备最基础的尝试自主解决问题的态度与能力，与剧情无关。因此，不正常回答群问题、答非所问、疑似人机/广告的，视程度拒绝或拉进群黑名单。

## 非中国大陆地区QQ账号注册、加群流程

（适用于：位于非中国大陆地区、没有+86手机号、没有QQ号）
1. 下载“微信”软件，注册微信账号；
2. 参考B站视频：[臺灣人註冊QQ方法](https://www.bilibili.com/video/BV1UfYE6nE71/)；
3. 在浏览器搜索、下载最新版QQ（手机自带应用商店中的QQ可能是无法正常使用的旧版），使用刚才注册的QQ账号登录；
4. 在顶部的搜索栏中输入QQ群号（建议加2群，其中有同样来自非中国大陆地区的群友），申请加入；
5. 回答群问题时，使用**简体中文**语言，否则负责审核的群机器人可能无法正确识别。

注意：通过此途径注册的QQ号请谨慎使用，尽量避免某些因素导致出现“身份认证”/“实名认证”弹窗，进而被限制某些功能的使用。

----------------------------------------------------------------------------------------------

# 支持开发 | Star or Buy Coffee

### 点Star - 觉得本项目有帮助请右上角点一个免费的Star喵, 谢谢喵

### 微信打赏

<img alt="image" height="300" src="doc/pay.jpg" width="300"/>


# 致谢 | Acknowledgements

本项目使用了以下优秀的开源库和工具：

## 核心依赖库

- **[OpenCV](https://opencv.org/)** - 图像处理和计算机视觉库，用于图像识别、模板匹配和小地图分析
- **[NumPy](https://numpy.org/)** - 科学计算库，提供高效的数组操作和数值计算支持（OpenCV依赖）
- **[Pillow](https://python-pillow.org/)** - Python图像处理库，用于图像加载和处理
- **[PyAutoGUI](https://pyautogui.readthedocs.io/)** - 自动化控制库，实现鼠标键盘的模拟操作
- **[pywin32](https://github.com/mhammond/pywin32)** - Windows API接口，用于窗口管理和系统级操作
- **[keyboard](https://github.com/boppreh/keyboard)** - 全局键盘监听和控制库

## OCR与深度学习

- **[ONNX Runtime](https://onnxruntime.ai/)** - 跨平台机器学习推理引擎，支持DirectML加速，用于PaddleOCR模型推理

## GUI框架

- **[PyQt5](https://www.riverbankcomputing.com/software/pyqt/)** - Qt框架的Python绑定，构建图形用户界面

## 数据处理与配置

- **[Shapely](https://shapely.readthedocs.io/)** - 几何对象操作库，用于空间分析和路径规划
- **[pyclipper](https://github.com/greginvm/pyclipper)** - 多边形裁剪库，配合OCR使用
- **[SciPy](https://scipy.org/)** - 科学计算库，用于信号处理和小地图分析
- **[Matplotlib](https://matplotlib.org/)** - 数据可视化库，用于调试和数据分析（开发/测试依赖）
- **[ipykernel](https://ipython.org/)** - Jupyter内核支持（开发/测试依赖）

## 相关开源项目
- **[Auto_Simulated_Universe](https://github.com/CHNZYX/Auto_Simulated_Universe/)** - 本项目核心轮子，基于此项目大幅重构
- **[StarRailCopilot](https://github.com/LmeSzinc/StarRailCopilot/)** - 先进的状态机架构启发，地图高精度定位

## 特别鸣谢
### 贡献者

感谢以下贡献者对本项目做出的贡献

<a>

  <img src="https://contrib.rocks/image?repo=syfoud/Simulated_Scepter" />

</a>

### 所有赞助者

您的支持就是作者开发和维护项目的动力！

### And 每一位点star支持的你：
[![Star History](https://star-history.dera.page/svg?repos=syfoud/Simulated_Scepter&type=Date)](https://star-history.dera.page/#syfoud/Simulated_Scepter&Date)
