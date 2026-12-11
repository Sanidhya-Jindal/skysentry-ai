"""Offline object detection on the demo footage with YOLOX (COCO, ONNX).

Used only to put real boxes on real stock footage for the dashboard. The agent itself
reads frame descriptions; it never sees these boxes.
"""
import cv2
import numpy as np
import onnxruntime as ort

COCO = {0: "person", 1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}


class YOLOX:
    def __init__(self, path, size=640):
        so = ort.SessionOptions()
        so.intra_op_num_threads = 2
        self.s = ort.InferenceSession(path, so, providers=["CPUExecutionProvider"])
        self.inp = self.s.get_inputs()[0].name
        self.size = size
        grids, strides = [], []
        for st in (8, 16, 32):
            h = w = size // st
            xv, yv = np.meshgrid(np.arange(w), np.arange(h))
            grids.append(np.stack((xv, yv), 2).reshape(-1, 2))
            strides.append(np.full((h * w, 1), st))
        self.grids, self.strides = np.concatenate(grids), np.concatenate(strides)

    def _run(self, img):
        """img: BGR uint8. Returns [x1,y1,x2,y2,score,cls] in img pixels."""
        r = min(self.size / img.shape[0], self.size / img.shape[1])
        pad = np.full((self.size, self.size, 3), 114, np.uint8)
        rs = cv2.resize(img, (int(img.shape[1] * r), int(img.shape[0] * r)))
        pad[: rs.shape[0], : rs.shape[1]] = rs
        x = pad.transpose(2, 0, 1)[None].astype(np.float32)
        out = self.s.run(None, {self.inp: x})[0][0]
        out[:, :2] = (out[:, :2] + self.grids) * self.strides
        out[:, 2:4] = np.exp(out[:, 2:4]) * self.strides
        cls = out[:, 5:].argmax(1)
        score = out[:, 4] * out[:, 5:].max(1)
        keep = np.isin(cls, list(COCO)) & (score > 0.25)
        b, score, cls = out[keep, :4], score[keep], cls[keep]
        xyxy = np.stack([b[:, 0] - b[:, 2] / 2, b[:, 1] - b[:, 3] / 2, b[:, 0] + b[:, 2] / 2, b[:, 1] + b[:, 3] / 2], 1) / r
        return np.concatenate([xyxy, score[:, None], cls[:, None]], 1)

    def detect(self, img, tiles=2, conf=0.35):
        """Whole frame plus an overlapping tiles x tiles grid, so small objects seen from height are found."""
        H, W = img.shape[:2]
        dets = [self._run(img)]
        if tiles > 1:
            tw, th = int(W / tiles * 1.25), int(H / tiles * 1.25)
            for i in range(tiles):
                for j in range(tiles):
                    x0 = min(int(i * W / tiles), W - tw) if tiles > 1 else 0
                    y0 = min(int(j * H / tiles), H - th)
                    d = self._run(img[y0:y0 + th, x0:x0 + tw])
                    d[:, [0, 2]] += x0
                    d[:, [1, 3]] += y0
                    dets.append(d)
        d = np.concatenate(dets)
        d = d[d[:, 4] >= conf]
        out = []
        for c in np.unique(d[:, 5]):
            dc = d[d[:, 5] == c]
            idx = cv2.dnn.NMSBoxes(dc[:, :4].tolist(), dc[:, 4].tolist(), conf, 0.45)
            for k in np.array(idx).reshape(-1):
                x1, y1, x2, y2, s, _ = dc[k]
                x1, y1, x2, y2 = max(0, x1), max(0, y1), min(W, x2), min(H, y2)
                if (x2 - x1) * (y2 - y1) > 0.25 * W * H:     # a "truck" that fills the frame is the scene, not an object
                    continue
                out.append({"label": COCO[int(c)], "conf": round(float(s), 2),
                            "box": [round(x1 / W, 4), round(y1 / H, 4), round((x2 - x1) / W, 4), round((y2 - y1) / H, 4)]})
        # a box inside a bigger box of a vehicle class is usually a part of the same vehicle
        return sorted(out, key=lambda o: -o["conf"])
