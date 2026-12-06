"""寰宇命途系（任何命途/铁血/指尖）的 OCR 包装。

通用识别逻辑在 core.common.ocr，这里只保留只服务本系的按颜色/轮廓分割：
祝福/奇物界面先用颜色阈值把文字从背景里分出来，再逐块 OCR，
因此不依赖整屏 OCR 是否按元素给出 box，也不能用 find_texts_in_box 替代。
"""

import cv2 as cv
import numpy as np

from core.common.ocr import My_TS as CommonMyTS
from tool.log import CUS_LOGGER


class AnyFateTS(CommonMyTS):
    """寰宇命途系识别器：额外提供祝福/奇物界面的颜色分割识别。"""

    def split_and_find(self, key_list, img, mode=None, bless_skip=1, black_list=[]):
        white=[255,255,255]
        yellow=[126,162,180]
        binary_image = np.zeros_like(img[:, :, 0])
        enhance_image = np.zeros_like(img)
        if mode=='strange':
            binary_image[np.sum((img - yellow) ** 2, axis=-1) <= 512]=255
            enhance_image[np.sum((img - yellow) ** 2, axis=-1) <= 3200]=[255,255,255]
        else:
            binary_image[np.sum((img - white) ** 2, axis=-1) <= 1600]=255
            enhance_image[np.sum((img - white) ** 2, axis=-1) <= 3200]=[255,255,255]
        if mode=='bless':
            kerneld = np.zeros((7,3),np.uint8) + 1
            kernele = np.zeros((1,39),np.uint8) + 1
            kernele2 = np.zeros((7,1),np.uint8) + 1
            binary_image = cv.dilate(binary_image,kerneld,iterations=2)
            binary_image = cv.erode(binary_image,kernele,iterations=5)
            binary_image = cv.erode(binary_image,kernele2,iterations=2)
            enhance_image = img
        else:
            kernel = np.zeros((5,9),np.uint8) + 1
            for i in range(2):
                binary_image = cv.dilate(binary_image,kernel,iterations=3)
                binary_image = cv.erode(binary_image,kernel,iterations=2)
        contours, _ = cv.findContours(binary_image, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
        prior = len(key_list)
        rcx,rcy,find,black=-1,-1,0,0
        res=''
        text_res='无'
        for c,contour in enumerate(contours):
            x, y, w, h = cv.boundingRect(contour)
            if h==binary_image.shape[0] or w<55:
                continue
            roi = enhance_image[y:y+h, x:x+w]
            cx = x + w // 2
            cy = y + h // 2
            self.ocr_one_row_and_save(roi)
            if len(self.text.strip())<=1:
                continue
            if find == 0:
                rcx,rcy,find,text_res = cx,cy,1,self.text+';'
            res+='|'+self.text
            if (self.similar('回归不等式') and bless_skip) or self.similar_list(black_list) is not None:
                black = 1
                res+='x'
                continue
            if find == 1:
                rcx,rcy,text_res=cx,cy,self.text+'?'
            for i,text in enumerate(key_list):
                if i==prior:
                    break
                if self.similar(text):
                    rcx,rcy,find=cx,cy,2
                    text_res=text+'!'
                    prior=i
        CUS_LOGGER.debug(f'识别结果：{res}+ 识别到：{text_res}')
        if black and find==1:
            find=3
        return (rcx-img.shape[1]//2,rcy-img.shape[0]//2),find+black

    def split_strange(self, img):
        yellow=[126,162,180]
        binary_image = np.zeros_like(img[:, :, 0])
        enhance_image = np.zeros_like(img)
        binary_image[np.sum((img - yellow) ** 2, axis=-1) <= 512]=255
        enhance_image[np.sum((img - yellow) ** 2, axis=-1) <= 3200]=[255,255,255]
        kernel = np.zeros((5,9),np.uint8) + 1
        for i in range(2):
            binary_image = cv.dilate(binary_image,kernel,iterations=3)
            binary_image = cv.erode(binary_image,kernel,iterations=2)
        contours, _ = cv.findContours(binary_image, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
        res=[]
        point_list=[]
        for c,contour in enumerate(contours):
            x, y, w, h = cv.boundingRect(contour)
            if h==binary_image.shape[0] or w<55:
                continue
            roi = enhance_image[y:y+h, x:x+w]
            cx = x + w // 2
            cy = y + h // 2
            self.ocr_one_row_and_save(roi)
            if len(self.text.strip())<=1:
                continue
            point_list.append((cx-img.shape[1]//2,cy-img.shape[0]//2))
            res.append(self.text)
        CUS_LOGGER.debug(f'识别奇物结果：{res}')
        return point_list,res
