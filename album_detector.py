"""SCRFD 10G adapter for caller-provided ONNX weights."""
import cv2
import numpy as np
import onnxruntime as ort

def _nms(dets, thresh=0.4):
    if len(dets) == 0:
        return []
    x1, y1, x2, y2, s = dets[:, 0], dets[:, 1], dets[:, 2], dets[:, 3], dets[:, 4]
    areas = (x2 - x1 + 1) * (y2 - y1 + 1)
    order = s.argsort()[::-1]
    keep = []
    while order.size:
        i = int(order[0])
        keep.append(i)
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])
        w = np.maximum(0.0, xx2 - xx1 + 1)
        h = np.maximum(0.0, yy2 - yy1 + 1)
        inter = w * h
        iou = inter / (areas[i] + areas[order[1:]] - inter)
        order = order[np.where(iou <= thresh)[0] + 1]
    return keep


class SCRFD:
    def __init__(self, path, input_size=(640, 640), threads=2):
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self.sess = ort.InferenceSession(str(path), so, providers=["CPUExecutionProvider"])
        self.input_size = input_size
        self.strides = [8, 16, 32]
        self.anchor_cfg = {8: 2, 16: 2, 32: 2}
        self.center_cache = {}

    def _anchors(self, h, w, stride, num):
        key = (h, w, stride)
        if key in self.center_cache:
            return self.center_cache[key]
        a = np.stack(np.mgrid[:h, :w][::-1], axis=-1).astype(np.float32)
        a = (a * stride).reshape((-1, 2))
        if num > 1:
            a = np.repeat(a, num, axis=0).reshape((-1, 2))
        self.center_cache[key] = a
        return a

    def detect(self, img_bgr, score_thr=0.5):
        h0, w0 = img_bgr.shape[:2]
        im, scale = self._resize(img_bgr)
        blob = np.transpose(im, (2, 0, 1))[None].astype(np.float32)
        blob = (blob - 127.5) / 128.0
        outs = self.sess.run(None, {self.sess.get_inputs()[0].name: blob})
        scores, boxes, kpss = [], [], []
        n = len(self.strides)
        for i, stride in enumerate(self.strides):
            hh = int(np.ceil(self.input_size[1] / stride))
            ww = int(np.ceil(self.input_size[0] / stride))
            sc = outs[i].reshape(-1)
            bbox = outs[i + n].reshape(-1, 4) * stride
            kps = outs[i + 2 * n].reshape(-1, 10) * stride
            num = self.anchor_cfg[stride]
            anchors = self._anchors(hh, ww, stride, num)
            m = min(len(anchors), len(sc))
            anchors, sc, bbox, kps = anchors[:m], sc[:m], bbox[:m], kps[:m]
            cx, cy = anchors[:, 0], anchors[:, 1]
            x1, y1 = cx - bbox[:, 0], cy - bbox[:, 1]
            x2, y2 = cx + bbox[:, 2], cy + bbox[:, 3]
            pts = np.stack([cx + kps[:, 0], cy + kps[:, 1], cx + kps[:, 2], cy + kps[:, 3],
                            cx + kps[:, 4], cy + kps[:, 5], cx + kps[:, 6], cy + kps[:, 7],
                            cx + kps[:, 8], cy + kps[:, 9]], axis=1)
            keep = sc >= score_thr
            if keep.any():
                scores.append(sc[keep])
                boxes.append(np.stack([x1, y1, x2, y2], 1)[keep])
                kpss.append(pts[keep])
        if not scores:
            return []
        sc = np.concatenate(scores)
        bx = np.concatenate(boxes)
        kp = np.concatenate(kpss)
        dets = np.concatenate([bx, sc[:, None]], 1)
        keep = _nms(dets, 0.4)
        out = []
        for idx in keep:
            x1, y1, x2, y2, s = dets[idx]
            pad = (x2 - x1) * 0.15
            x1, y1 = max(0, x1 - pad), max(0, y1 - pad)
            x2, y2 = min(w0 * scale, x2 + pad), min(h0 * scale, y2 + pad)
            kk = kp[idx].reshape(5, 2) / scale
            out.append(dict(bbox=[float(x1 / scale), float(y1 / scale), float(x2 / scale), float(y2 / scale)],
                            score=float(s), kps=kk.tolist()))
        return out

    def _resize(self, img):
        h, w = img.shape[:2]
        tw, th = self.input_size
        scale = min(tw / w, th / h)
        nw, nh = int(round(w * scale)), int(round(h * scale))
        new = np.zeros((th, tw, 3), dtype=np.uint8)
        new[:nh, :nw] = cv2.resize(img, (nw, nh))
        return new, scale
