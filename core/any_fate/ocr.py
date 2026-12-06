"""寰宇命途系（任何命途/铁血/指尖）的 OCR 包装。

祝福/奇物界面都是单行横排元素：整屏 OCR 已按元素给出独立 box，
这里直接用 find_texts_in_box 按 x 取元素，不再做颜色/轮廓分割。
"""

from core.common.ocr import My_TS as CommonMyTS
from tool.log import CUS_LOGGER


class AnyFateTS(CommonMyTS):
    """寰宇命途系识别器：在单行 mask 内按 x 取文字并匹配祝福/奇物关键字。"""

    def split_and_find(self, key_list, mask, bless_skip=1, black_list=[]):
        """在单行 mask 内按 x 顺序识别文字并匹配关键字。

        Args:
            key_list: 按优先级排列的关键字，下标越小优先级越高。
            mask: 单行区域的 [左, 上, 右, 下]，可直接传 tool.mask.MASK 的区域。
            bless_skip: 非 0 时把「回归不等式」当作需要跳过的项。
            black_list: 需要跳过的文本关键字。

        Returns:
            ((x, y), 状态码)：坐标相对 mask 中心；状态码 0 无文本、1 有文本但未匹配、
            2 匹配到关键字；命中跳过/黑名单时沿用旧逻辑把 black 累加到状态码上。
        """
        rows = self.find_texts_in_box(box=mask, forward=1, re_screen=True)
        prior = len(key_list)
        rcx, rcy, find, black = -1, -1, 0, 0
        res = ''
        text_res = '无'
        for row in rows:
            box = row['box']
            # 旧颜色版按轮廓宽 <55 过滤图标/装饰点，这里用 box 宽度保持同样的过滤。
            if box[2] - box[0] < 55:
                continue
            self.text = row['raw_text'].lower()
            if len(self.text.strip()) <= 1:
                continue
            cx = (box[0] + box[2]) // 2
            cy = (box[1] + box[3]) // 2
            if find == 0:
                rcx, rcy, find, text_res = cx, cy, 1, self.text + ';'
            res += '|' + self.text
            if (self.similar('回归不等式') and bless_skip) or self.similar_list(black_list) is not None:
                black = 1
                res += 'x'
                continue
            if find == 1:
                rcx, rcy, text_res = cx, cy, self.text + '?'
            for i, text in enumerate(key_list):
                if i == prior:
                    break
                if self.similar(text):
                    rcx, rcy, find = cx, cy, 2
                    text_res = text + '!'
                    prior = i
        CUS_LOGGER.debug(f'识别结果：{res}+ 识别到：{text_res}')
        if black and find == 1:
            find = 3
        return (
            rcx - (mask[0] + mask[2]) // 2,
            rcy - (mask[1] + mask[3]) // 2,
        ), find + black

    def split_strange(self, mask):
        """识别单行奇物名称，返回相对 mask 中心的坐标和文本列表。"""
        rows = self.find_texts_in_box(box=mask, forward=1, re_screen=True)
        point_list = []
        res = []
        for row in rows:
            box = row['box']
            # 旧颜色版按轮廓宽 <55 过滤图标/装饰点，这里用 box 宽度保持同样的过滤。
            if box[2] - box[0] < 55:
                continue
            self.text = row['raw_text'].lower()
            if len(self.text.strip()) <= 1:
                continue
            box = row['box']
            point_list.append((
                (box[0] + box[2]) // 2 - (mask[0] + mask[2]) // 2,
                (box[1] + box[3]) // 2 - (mask[1] + mask[3]) // 2,
            ))
            res.append(self.text)
        CUS_LOGGER.debug(f'识别奇物结果：{res}')
        return point_list, res
