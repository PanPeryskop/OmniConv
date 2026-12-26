import rapidocr

MOSTLY = 0.5
CLEARLY_BETTER = 0.05


class RapidOCR(rapidocr.RapidOCR):
    def cls_and_rotate(self, img):
        turned, found = super().cls_and_rotate(img)
        over = [number for number, flag in enumerate(self.get_rotated_180_flags(found) or ()) if flag]
        if not over or len(over) > len(img) * MOSTLY:
            return turned, found
        kept, rotated = self.recognize_txt([img[number] for number in over]), self.recognize_txt([turned[number] for number in over])
        for number, before, after in zip(over, kept.scores, rotated.scores):
            if after <= before + CLEARLY_BETTER:
                turned[number], found.cls_res[number] = img[number], ('0', 1.0)
        return turned, found
