import cv2
import numpy as np

picture = np.zeros((100, 100), np.uint8)
for line in open("/data/input"):
    x, y, width, height = map(int, line.split())
    cv2.rectangle(picture, (x, y), (x + width - 1, y + height - 1), 255, thickness=-1)
found, _ = cv2.findContours(picture, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
found = sorted(found, key=lambda each: cv2.boundingRect(each)[1])
print(len(found), *(int(cv2.contourArea(each)) for each in found))
