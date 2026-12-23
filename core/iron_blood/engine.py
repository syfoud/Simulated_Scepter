import datetime
import json
import os
import shutil
import time

from core.any_fate.analysis_map import evaluate_best_single_replacement
from core.any_fate.engine import AnyFateUniverse
from core.any_fate.ocr_num import (
    extract_number,
    match_numbers_in_region,
)
from core.any_fate.text_key import FATES, text_keys
from route import PATHS
from tool.key_mouse_manager import key_mouse_manager
from tool.log import CUS_LOGGER
from tool.public_ocr import merge_text
from tool.storage import load_module_settings, resource_path
from tool.utils.Error import NoBossError, NoMatchError
from tool.utils.image_tool import find_image_by_name


class IronBloodUniverse(AnyFateUniverse):
    """铁血战士：毁灭命途专属，累计40击杀数以达成成就。"""

    # 铁血用 count.txt 的第 1 行计数
    count_line = 0

    def __init__(self):
        super().__init__()
        self.opt.update(load_module_settings(__file__))
        self.kill_count = 0
        self.early_stop = self.opt.get("early_stop", False)
        self.first_plane_count = self.opt.get("first_plane", 14)
        self.second_plane_count = self.opt.get("second_plane", 31)
        self.first_plane_min_weight = self.opt.get("first_plane_min_weight", 6)
        self.third_plane_pause_count = self.opt.get("third_plane_pause_count", 0)
        self.boss_before_pause_count = self.opt.get("boss_before_pause_count", 0)
        # 击杀数达到该阈值时保留本局录像；0 表示所有录像都保留
        self.del_record_time = int(self.opt.get("del_record_time", 14))
        self.fate = "毁灭"
        self.my_fate = FATES.index(self.fate)
        self.tk = text_keys(self.my_fate)
        self.expectation_weight = 0 # 地图路径期望
        # 保存开局期望。-6 表示本局还没开局（上一局结算后到开局节点图出现之前都是这个值）；
        # 进入模拟宇宙大世界后改为 -5，表示这一局确实开始了、但没有开局节点图可识别（例如在模拟宇宙里直接开局）
        self.first_plane_weight = self.MAP_ANALYSIS_NOT_STARTED
        # 记录进入位面的时间和纯快照击杀数（不含前置 boss 补正，靠计算时统一推导）
        self.plane_records = {}   # {1/2/3: {"start_time": 时刻, "base_kills": 快照击杀}}
        # 铁血战士使用毁灭专属事件优先级
        event_iron_blood = resource_path(__file__, "config/event_iron_blood.json")
        with open(event_iron_blood, encoding="utf-8", errors="ignore") as f:
            self.event_prior = json.load(f)["event"]

    def restart_recording(self):
        super().restart_recording()
        self.elapsed_time = 0  # 重置演算持续时间
        self.kill_count = 0
        # 上一局记录已写完，回到「本局尚未进入过模拟宇宙大世界」：此刻录像已切到下一局，而结算界面到
        # 开局节点图之间还剩十几秒，这段空录像不该被当成开局期望异常
        self.first_plane_weight = self.MAP_ANALYSIS_NOT_STARTED
        self.plane_records = {}

    def on_universe_entered(self):
        """已进入模拟宇宙大世界：本局确实开始了，把「尚未开局」收束为「未进行开局节点图识别」。"""
        if self.first_plane_weight == self.MAP_ANALYSIS_NOT_STARTED:
            self.first_plane_weight = self.MAP_ANALYSIS_NO_INIT

    def save_threshold(self):
        return self.del_record_time

    def manual_stop_reason(self):
        if self.kill_count > 0:
            return f"手动停止时已有击杀 {self.kill_count}"
        return None

    def round_keep_reasons(self):
        """铁血的录像保留条件：击杀数达阈值、演算时间过长、开局期望异常。"""
        reasons = super().round_keep_reasons()
        if self.kill_count >= self.del_record_time:
            reasons.append(f"击杀数 {self.kill_count} 达到保存阈值 {self.del_record_time}")
        if self.debug and self.opt.get("recording_keep_long_run", False):
            minutes_divide_kill = (self.elapsed_time / 60 / self.kill_count
                                   if self.kill_count else 0)
            threshold = self.opt.get("recording_keep_long_run_threshold", 1.2)
            if minutes_divide_kill >= threshold:
                reasons.append(f"演算时间过长（{minutes_divide_kill:.2f} 分钟/杀，阈值 {threshold}）")
        # 「尚未开局」（-6）只是占位值，不是异常结论：上一局结算后到开局节点图出现之间
        # 手动暂停会命中它，此时并没有需要复盘的开局
        if (self.debug and self.opt.get("record_abnormal_first_plane_weight", False)
                and self.first_plane_weight <= 0
                and self.first_plane_weight != self.MAP_ANALYSIS_NOT_STARTED):
            reasons.append(f"开局期望异常（{self.first_plane_weight}）")
        return reasons

    def delete_reason(self):
        return f"击杀数 {self.kill_count} 未达保存阈值 {self.del_record_time}"

    def recorded_first_plane_weight(self):
        """写记录用的开局期望：内部的「本局尚未开局」占位值按「未进行开局节点图识别」处理。"""
        if self.first_plane_weight == self.MAP_ANALYSIS_NOT_STARTED:
            return self.MAP_ANALYSIS_NO_INIT
        return self.first_plane_weight

    def recording_metadata(self):
        return {
            "battle_count": self.kill_count,
            "elapsed_time": self.elapsed_time,
            # 录像文件名与 kill_record 保持一致，不写内部占位值
            "first_plane_weight": self.recorded_first_plane_weight(),
        }

    def end_of_university(self):
        # 本局的开始时间与用时必须在父类之前取：父类会把 run_start_time 重置为下一局的开始时间
        now = time.time()
        self.elapsed_time = int(now - self.run_start_time)
        start_time_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.run_start_time))
        if self.plane_floor==3:
            self.kill_count+=1
        # 使用上面补过三面 boss 的 kill_count 计算位面明细
        plane_str = self.format_plane_detail(now)
        super().end_of_university()
        record_file = os.path.join(PATHS["backup"], "kill_record.txt")
        # 走到结算就说明本局确实发生过：即使整局都没检测到模拟宇宙大世界，也按
        # 「未进行开局节点图识别」写 -5，内部的「本局尚未开局」占位值不进记录
        self.first_plane_weight = self.recorded_first_plane_weight()
        try:
            os.makedirs(PATHS["backup"], exist_ok=True)
            total_min = self.elapsed_time // 60
            total_sec = self.elapsed_time % 60
            # 「开局期望」一律写入：确认识别到写真实值（0 也是真读数），识别失败或本局没做识别写负数原因码
            if self.first_plane_weight >= 0:
                line = f"轮回次数:{self.count}, 开始时间:{start_time_str}, 用时:{total_min}分{total_sec}秒, 击杀数:{self.kill_count:02d}, 开局期望:{self.first_plane_weight:.2f}{plane_str}"
            else:
                line = f"轮回次数:{self.count}, 开始时间:{start_time_str}, 用时:{total_min}分{total_sec}秒, 击杀数:{self.kill_count:02d}, 开局期望:{self.first_plane_weight}{plane_str}"
            with open(record_file, "a", encoding="utf-8") as file:
                file.write(line + "\n")
        except Exception as e:
            CUS_LOGGER.error(f"写入击杀记录文件失败{e}")
        if self.kill_count>=40:
            if self.count>10000:
                CUS_LOGGER.info("寰宇或为您的意志撼动，但「毁灭」的道路，注定无法手捧鲜花……")
            elif self.count>1000:
                CUS_LOGGER.info("…不必考量本心，不必渴求胜利，只须知道，铁血战士——让人感到愤怒！")
            elif self.count>100:
                CUS_LOGGER.info("无所谓，旅途本就会改变一个人。")
            self.stop()
            CUS_LOGGER.info("恭喜，您获得了铁血战士！")

    def select_fate(self):
        key_mouse_manager.click_point(1292, 798)

    def initing_map(self):
        if not self.detect_plane([10, 0, 220, 112]):
            return
        if not self.on_plane_detected():
            return
        self.fail_count = 0
        self.record_plane_start(self.plane_floor)
        # 「进入位面」按钮出现时，节点图可能还在逐个生成节点、甚至还在把随机节点替换成精英节点。
        # 此时识别会漏掉尚未出现的节点，得到一张不完整的图，期望值随之偏低，本应继续打的开局会被
        # 误判成期望过低而退出，于是 kill_record.txt 里留下一条用时明显偏短的记录，即「假账」。
        # 因此先等节点图渲染稳定（连续 3 次匹配结果一致）并留下这张稳定帧，随后立即点击「进入位面」
        # 让游戏开始播入场动画，最后才用稳定帧做一次完整识别，不占开局时间。
        # 若一次点击未能生效，按钮还留在屏幕上，主循环会再点一次，至多间隔三秒，不会卡死。
        analysis_status, stable_frame = self.wait_map_rendered(1)
        self.enter_plane(clicks=1)
        if analysis_status == self.MAP_ANALYSIS_OK:
            analysis_status = self.analyze_map_until_stable(1, 1, captured=stable_frame)
        if self.plane_floor==1:
            # 识别结果一律记录，不依赖「是否据此提前退出」的开关：识别成功记真实期望
            # （0 也是真读数），识别失败记负数原因码，这样 kill_record 里就不会缺字段。
            if analysis_status == self.MAP_ANALYSIS_OK:
                self.first_plane_weight = self.expectation_weight
            else:
                self.first_plane_weight = analysis_status
                CUS_LOGGER.warning(
                    f"识别开局期望失败（{self.MAP_ANALYSIS_STATUS.get(analysis_status, '未知原因')}），"
                    f"本局不依据期望值提前退出，开局期望记为{analysis_status}")
        if self.early_stop and self.gwypzmgzcndqlp:
            CUS_LOGGER.debug(f"当前一面最低期望{self.first_plane_min_weight}，识别到开局期望{self.expectation_weight}")
            if self.plane_floor == 1 and analysis_status == self.MAP_ANALYSIS_OK \
                    and self.expectation_weight < self.first_plane_min_weight:
                CUS_LOGGER.warning("如果不能将此世从「毁灭」中拯救它，那就让寰宇在愤怒中燃烧吧......")
                self.need_end=True

    def on_plane_detected(self):
        # 进入第三位面时，如果战斗数达到转手操阈值，停止程序
        if (self.plane_floor == 3 and self.third_plane_pause_count > 0
                and self.third_plane_pause_count <= (self.kill_count + 1)):
            self.set_kill_num(str(self.kill_count + 1))
            CUS_LOGGER.info(f"正在进入第三位面，当前战斗数：{self.kill_count+1}，已达到转手操的设置阈值：{self.third_plane_pause_count}，停止程序")
            self.stop()
            return False
        return True

    def initing_map2(self):
        if not self.detect_plane([385, 548, 449, 583]):
            CUS_LOGGER.warning("以神礼观众之名，我见到————「毁灭」，于斯合题！")
            return
        self.record_plane_start(self.plane_floor)
        CUS_LOGGER.debug(f"当前地图位面{self.plane_floor}")
        self.try_analysis_map(3,1)
        key_mouse_manager.press("esc")
        key_mouse_manager.wait()

    def record_plane_start(self, plane):
        """记录进入位面的时刻与当时的累计击杀快照。

        同一位面多次触发时只记第一次，避免位面内重复识别重置计时。
        这里记录的是游戏给出的原始值，不含前置位面的 boss，保证数据来源纯粹。

        Args:
            plane: 位面序号，取 1、2 或 3。
        """
        if plane in self.plane_records:
            return
        self.plane_records[plane] = {
            "start_time": time.time(),
            "base_kills": self.kill_count
        }

    def format_plane_detail(self, now):
        """拼接待写入 kill_record.txt 的位面明细后缀。

        逻辑：
        1. 只有拥有前置位面并进入下一位面时，才结算前置位面的 boss（由 get_real_start_kills 处理 +1）。
        2. 如果当前位面直接结算，说明没打当前面的 boss，不需要补 +1。
        3. 只有三面结算，因为没第四面了，由 end_of_university 统一补 +1，这里直接使用 self.kill_count 即可。

        Args:
            now: 结算时刻的秒级时间戳。

        Returns:
            形如 "[一面:用时X分X秒 击杀数K|二面:...|三面:...]" 的字符串。
        """
        planes = [(1, "一"), (2, "二"), (3, "三")]
        parts = []

        # self.kill_count 已包含三面结算补上的 boss（如果有）
        final_kills = self.kill_count

        def get_real_start_kills(p):
            """获取进入该位面时的真实击杀（包含前置位面的 boss 补正）"""
            if p not in self.plane_records:
                return 0
            has_prev = (p - 1) in self.plane_records
            return self.plane_records[p]["base_kills"] + (1 if has_prev else 0)

        for p, name in planes:
            if p not in self.plane_records:
                parts.append(f"{name}面:用时0分0秒 击杀数0")
                continue

            start_time = self.plane_records[p]["start_time"]

            # 寻找下一位面作为结束基准
            next_p = p + 1
            if next_p in self.plane_records:
                end_time = self.plane_records[next_p]["start_time"]
                end_kills = get_real_start_kills(next_p)
            else:
                end_time = now
                end_kills = final_kills

            duration = int(end_time - start_time)
            kills = end_kills - get_real_start_kills(p)

            parts.append(f"{name}面:用时{duration // 60}分{duration % 60}秒 击杀数{kills}")

        return "[" + "|".join(parts) + "]"

    def select_doing(self):
        text = self.ts.find_with_box(box=[557, 447, 747, 474], forward=True, re_screen=False)
        text = merge_text(text) if len(text) else ""
        CUS_LOGGER.debug(f"当前效果{text}")
        if self.click_text(text="选择移动目标", box=[1609, 965, 1759, 996], click=False, allow_fail=True):
            CUS_LOGGER.info("是带着无法被改变的过往，背负它走向未来的决心。")
            return
        if "肉体" in text:
            try:
                self.try_analysis_map(mode=2,path_mode=1)
            except NoMatchError:
                return
            except NoBossError:
                return
            if self.replace_idx is not None:
                x,y=int(self.nodes[self.replace_idx]["cx"]),int(self.nodes[self.replace_idx]["cy"])
                key_mouse_manager.click_point(x,y)
                key_mouse_manager.wait()
                self.click_text(text="确认目标", box=[1635, 968, 1735, 996])
            else:
                CUS_LOGGER.info("所以你才变成了这副模样：残缺的神像…悲哀的薪柴。")
                self.abandon_confirm(confirm=True)
        elif "战争" in text:
            try:
                self.try_analysis_map(mode=2,path_mode=1)
            except NoMatchError:
                return
            except NoBossError:
                return
            path_ids = {n['idx'] for n in self.path}
            start_cx = self.start_nodes['cx']
            def has_pig(n):
                """只认能走到的「战斗 / 战斗·虫群」区域上的祝福扑满（pig1/pig2）信标。"""
                marker = (n.get('orig') or {}).get('corner_marker')
                return (bool(marker) and marker['name'] in ('pig1', 'pig2')
                        and n['name'] in ('battle', 'bugbattle')
                        and (self.steps or {}).get(n['idx'], -1) >= 0)
            # 第一优先级：path上最靠前的可替换pig节点；第二优先级：不在path且在起点右侧的最靠左可替换pig节点
            target_node = (
                next((n for n in self.path if has_pig(n)), None)
                or min((n for n in self.nodes if n['idx'] not in path_ids and has_pig(n) and n['cx'] >= start_cx),
                       key=lambda n: n['cx'], default=None)
            )
            if target_node is not None:
                x, y = int(target_node["cx"]), int(target_node["cy"])
                key_mouse_manager.click_point(x, y)
                key_mouse_manager.wait()
                self.click_text(text="确认目标", box=[1635, 968, 1735, 996])
            else:
                #战争崇拜无猪可改，放弃
                CUS_LOGGER.info("「放心，我会替你照顾。」")
                self.abandon_confirm(confirm=True)
        elif "毁灭" in text:
            #其它节点一律放弃
            self.abandon_confirm(confirm=True)

    def before_move_to_next_node(self, node):
        # 进入最终首领格前，如果战斗数达到转手操阈值，停止程序
        if (node["name"] == "boss" and self.boss_before_pause_count > 0
                and self.boss_before_pause_count <= self.kill_count):
            CUS_LOGGER.debug(f"即将进入最终首领格，当前战斗数：{self.kill_count}，已达到转手操的设置阈值：{self.boss_before_pause_count}，停止程序")
            if self.kill_count >= 39:
                CUS_LOGGER.info("恭喜，您即将获得铁血战士！")
            self.stop()
            return False
        return True

    def after_move_to_next_node(self, node):
        if not (self.early_stop and self.gwypzmgzcndqlp):
            return
        if self.plane_floor == 1 and self.kill_count + self.max_limited < self.first_plane_count:
            self.need_end = True
            CUS_LOGGER.debug(f"当前极限值{self.kill_count+self.max_limited}无法达到第一位面推荐值{self.first_plane_count},终止本次演算")
        elif self.plane_floor == 2 and self.kill_count + self.max_limited < self.second_plane_count:
            self.need_end = True
            CUS_LOGGER.debug(f"当前极限值{self.kill_count + self.max_limited}无法达到第二位面推荐值{self.second_plane_count},终止本次演算")

    def select_go(self):
        now = time.time()
        # 击杀数变化的动画需要 1.5 s，在此期间先把节点图识别完，
        # 期间的时间就不白等了；击杀数校验通过后再点节点并确认移动
        ok, node = self.choose_next_node(path_mode=1)
        if not ok:
            return
        # 动画播完前读到的是旧值；节点图识别通常已花掉这段时间，这里只补等不足的部分
        remain = 1.5 - (time.time() - now)
        if remain > 0:
            time.sleep(remain)  # 读数必须等到动画播完，没有可靠的完成判据，只能阻塞等剩余时间
        # 识别或校验失败时重复读取；限制在 3 秒内并响应停止，避免偶发识别失败就放弃这次移动
        deadline = time.time() + 3
        num = None
        raw = None
        while not self._stop and time.time() < deadline:
            raw = extract_number(match_numbers_in_region(self.get_screen()))
            if raw is not None:
                value = int(raw)
                if value % 8 == 0:
                    num = value
                    break
            time.sleep(0.2)  # 两次识别之间留出间隔，避免连续截图识别占满 CPU
        if self._stop:
            return
        if num is None:
            CUS_LOGGER.warning(f"限时内未识别到合法的被动效果参数（最后一次读数：{raw}），等待下一轮重试")
            return
        self.kill_count = num // 8
        CUS_LOGGER.debug(f"当前击杀数{self.kill_count}")
        self.set_kill_num(str(self.kill_count))
        self.move_to_node(node)

    def calculated_roll(self):
        # 点过「作弊」按钮后窗口约 0.3 s 才弹出来，这期间「重投界面」还会反复触发，
        # 那时背景的「确认效果」照样认得到。不在这里挡住，就会再点一次「作弊」，
        # 而那一下会落到已经打开的列表上，可能选中别的骰面。
        if self.click_text(text="作弊", box=[923, 230, 996, 270], click=False, allow_fail=True):
            CUS_LOGGER.debug("作弊选项窗还开着，先不处理重投界面")
            return
        if self.nodes is None or self.plane_floor==-1:
            self.click_target(find_image_by_name("inmap"), 0.9, flag=False, click=True)
            key_mouse_manager.wait()
            return
        roll_count, cheat_count = self.read_action_counts()
        if not self.check("fast_roll",1674,100, threshold=0.9):
            self.click_text(text="快速投掷", box=[1700, 80, 1823, 117])
        if self.plane_floor in [2,3]:
            text = self.ts.find_with_box(box=[1339, 429, 1576, 464], forward=True, re_screen=False)
            text = merge_text(text) if len(text) else ""
            CUS_LOGGER.info(f"拿去吧…我背负的一切。(当前效果{text})")
            if "肉体" not in text:
                # 两个按钮可不可用只看读到的次数：认不到就都不动作，不再用非零点位判断
                cheating = cheat_count is not None and cheat_count != 0
                redo = roll_count is not None and roll_count != 0
                CUS_LOGGER.debug(f"决策可用动作{cheating},{redo}")
                if cheating or redo:
                    best_path, best_weight, best_end_idx, self.replace_idx, delta, discounted_delta = evaluate_best_single_replacement(
                        self.nodes, self.edges, self.start_nodes['idx'], float(self.opt.get("battle_weight", 1.2)),
                        t=0.3 if self.plane_floor == 3 else 0.2)
                    CUS_LOGGER.debug(f"期权最佳代替节点{self.replace_idx},计算替换后最佳路径{best_path}，当前节点{self.start_nodes}")
                    if len(best_path)>1:
                        if best_path[1]['idx'] == self.replace_idx or self.plane_floor == 3:
                            CUS_LOGGER.debug(f"期权最佳代替节点{self.replace_idx},替换后最佳路径{best_path}")
                            if cheating:
                                self.cheat_target = "肉体帝侯"
                                if not self.click_text(text="作弊", box=[1261, 761, 1321, 792], allow_fail=True):
                                    CUS_LOGGER.warning("没点到「作弊」按钮，等下一轮重新决策")
                                return
                            elif redo:
                                # 未解锁布局的「重投」按钮不在右边这个框里；allow_fail 挡住整屏回退，
                                # 免得点到「重投次数」那行文字上、界面不变地原地循环
                                if not self.click_text(text="重投", box=[1599, 760, 1657, 795],
                                                       allow_fail=True):
                                    # 未解锁布局整行居中
                                    CUS_LOGGER.debug("「重投」不在右侧框里，按居中布局补点 ")
                                    key_mouse_manager.click_point(1389, 774)
                                return
        self.click_text(text="确认效果", box=[1584, 961, 1687, 994])
        self.init_map()
        self.mini_state = 1

    def cheat(self):
        """
        铁血战士的作弊目标只会是「肉体帝侯」，它在毁灭系骰面列表的最后一行，
        第一屏必定认不到，所以跳过首次识别、先把列表往下滚一屏再认；其余流程和公共实现一样。
        """
        super().cheat(skip_first_ocr=True)


def create_engine(*, script=False):
    return IronBloodUniverse()
