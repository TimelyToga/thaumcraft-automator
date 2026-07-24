from __future__ import annotations

import hashlib
import os
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import onnx
import onnxruntime as ort
from PIL import Image

from .types import Prediction


PINNED_COMMIT = "edabe0a292266d66a03f60175f68b5cc9fcb64d1"
MAX_MODEL_BYTES = 20 * 1024 * 1024
RAW_BASE = (
    "https://raw.githubusercontent.com/SergTyapkin/"
    f"thaumcraft-auto-researcher/{PINNED_COMMIT}/models"
)


FIELD_CLASSES = """aequalitas aer alienis aqua arbor astrum auram bestia caelum cognitio coralos corpus desidia dreadia electrum exanimis exubitor fabrico fames free_hex gelum gloria granum gula herba humanus ignis infernus instrumentum invidia ira iter limus lucrum lux luxuria machina magneto matrix messis metallum meto mortuus motus mru nebrisum ordo pannus perditio perfodio permutatio potentia praecantatio primordium radiation radio sanctus sano saxum script sensus spiritus strontio superbia tabernus telum tempestas tempus tenebrae terminus terra tincturem tutamen vacuos venenum vesania victus vinculum vitium vitreus volatus""".split()
INVENTORY_CLASSES = list("0123456789") + [
    name for name in FIELD_CLASSES if name not in {"free_hex", "script"}
]


@dataclass(frozen=True)
class ModelSpec:
    filename: str
    sha256: str
    classes: tuple[str, ...]

    @property
    def url(self) -> str:
        return f"{RAW_BASE}/{self.filename}"


FIELD_MODEL = ModelSpec(
    "field_object_detection.onnx",
    "3725628c8cbad0c2b75c20113193b0f9eb1edab41e25856cc12b95dabe38c3da",
    tuple(FIELD_CLASSES),
)
INVENTORY_MODEL = ModelSpec(
    "inventory_object_detection.onnx",
    "02916f21401c98270f1d3b6f4a05e279c852dfc3db3ab9e9545192d72b246660",
    tuple(INVENTORY_CLASSES),
)

ALLOWED_OPS = {
    "Add", "Concat", "Constant", "Conv", "Div", "Gather", "MatMul",
    "MaxPool", "Mul", "Reshape", "Resize", "Shape", "Sigmoid", "Slice",
    "Softmax", "Split", "Sub", "Transpose",
}


def default_model_dir() -> Path:
    override = os.environ.get("THAUM_AUTO_MODEL_DIR")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".cache" / "thaumcraft-automator" / "models" / "v1.2.1"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def validate_model(path: Path, spec: ModelSpec) -> None:
    if not path.is_file():
        raise FileNotFoundError(f"missing model: {path}; run `thaum-auto setup`")
    actual = sha256(path)
    if actual != spec.sha256:
        raise ValueError(f"refusing model with unexpected SHA-256: {path} ({actual})")
    if path.stat().st_size > MAX_MODEL_BYTES:
        raise ValueError(f"refusing oversized model: {path}")

    graph = onnx.load(path, load_external_data=False)
    onnx.checker.check_model(graph)
    bad_domains = {node.domain for node in graph.graph.node if node.domain not in {"", "ai.onnx"}}
    bad_ops = {node.op_type for node in graph.graph.node if node.op_type not in ALLOWED_OPS}
    external = [init.name for init in graph.graph.initializer if init.external_data]
    if bad_domains or bad_ops or external:
        raise ValueError(
            f"refusing unsafe/unexpected ONNX graph: domains={bad_domains}, "
            f"ops={bad_ops}, external_tensors={external}"
        )


def install_models(model_dir: Path | None = None) -> list[Path]:
    destination = model_dir or default_model_dir()
    destination.mkdir(parents=True, exist_ok=True)
    installed: list[Path] = []
    for spec in (FIELD_MODEL, INVENTORY_MODEL):
        target = destination / spec.filename
        if target.exists() and sha256(target) == spec.sha256:
            validate_model(target, spec)
            installed.append(target)
            continue
        with tempfile.NamedTemporaryFile(dir=destination, delete=False) as temp:
            temporary = Path(temp.name)
        try:
            request = urllib.request.Request(
                spec.url, headers={"User-Agent": "thaumcraft-automator/0.1"}
            )
            with urllib.request.urlopen(request, timeout=60) as response, temporary.open("wb") as output:
                downloaded = 0
                while block := response.read(1024 * 1024):
                    downloaded += len(block)
                    if downloaded > MAX_MODEL_BYTES:
                        raise ValueError(
                            f"refusing oversized model download: {spec.filename}"
                        )
                    output.write(block)
            if sha256(temporary) != spec.sha256:
                raise ValueError(f"downloaded {spec.filename} failed SHA-256 verification")
            temporary.replace(target)
            validate_model(target, spec)
            installed.append(target)
        finally:
            temporary.unlink(missing_ok=True)
    return installed


def _nms(boxes: np.ndarray, scores: np.ndarray, threshold: float) -> list[int]:
    if len(boxes) == 0:
        return []
    order = np.argsort(scores)[::-1]
    keep: list[int] = []
    while order.size:
        current = int(order[0])
        keep.append(current)
        if order.size == 1:
            break
        rest = order[1:]
        xx1 = np.maximum(boxes[current, 0], boxes[rest, 0])
        yy1 = np.maximum(boxes[current, 1], boxes[rest, 1])
        xx2 = np.minimum(boxes[current, 2], boxes[rest, 2])
        yy2 = np.minimum(boxes[current, 3], boxes[rest, 3])
        intersection = np.maximum(0, xx2 - xx1) * np.maximum(0, yy2 - yy1)
        area_a = np.maximum(0, boxes[current, 2] - boxes[current, 0]) * np.maximum(
            0, boxes[current, 3] - boxes[current, 1]
        )
        area_b = np.maximum(0, boxes[rest, 2] - boxes[rest, 0]) * np.maximum(
            0, boxes[rest, 3] - boxes[rest, 1]
        )
        union = area_a + area_b - intersection
        iou = np.divide(intersection, union, out=np.zeros_like(intersection), where=union > 0)
        order = rest[iou <= threshold]
    return keep


class Detector:
    def __init__(self, spec: ModelSpec, model_dir: Path | None = None):
        path = (model_dir or default_model_dir()) / spec.filename
        validate_model(path, spec)
        options = ort.SessionOptions()
        options.enable_mem_pattern = False
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        self.session = ort.InferenceSession(
            str(path), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self.spec = spec
        self.input_name = self.session.get_inputs()[0].name
        self.output_name = self.session.get_outputs()[0].name

    def predict(
        self,
        image: Image.Image,
        confidence: float = 0.40,
        iou_threshold: float = 0.50,
    ) -> list[Prediction]:
        rgb = np.asarray(image.convert("RGB"))
        height, width = rgb.shape[:2]
        side = max(height, width)
        square = np.zeros((side, side, 3), dtype=np.uint8)
        square[:height, :width] = rgb
        resized = cv2.resize(square, (640, 640), interpolation=cv2.INTER_LINEAR)
        tensor = resized.transpose(2, 0, 1)[None].astype(np.float32) / 255.0
        raw = self.session.run([self.output_name], {self.input_name: tensor})[0][0].T
        class_scores = raw[:, 4:]
        class_ids = class_scores.argmax(axis=1)
        scores = class_scores.max(axis=1)
        selected = scores >= confidence
        raw, class_ids, scores = raw[selected], class_ids[selected], scores[selected]
        if not len(raw):
            return []

        xywh = raw[:, :4]
        boxes = np.column_stack((
            xywh[:, 0] - xywh[:, 2] / 2,
            xywh[:, 1] - xywh[:, 3] / 2,
            xywh[:, 0] + xywh[:, 2] / 2,
            xywh[:, 1] + xywh[:, 3] / 2,
        ))
        keep: list[int] = []
        for class_id in np.unique(class_ids):
            indexes = np.flatnonzero(class_ids == class_id)
            keep.extend(indexes[i] for i in _nms(boxes[indexes], scores[indexes], iou_threshold))
        keep = sorted(keep, key=lambda index: float(scores[index]), reverse=True)[:300]
        scale = side / 640.0
        results: list[Prediction] = []
        for index in keep:
            x1, y1, x2, y2 = boxes[index] * scale
            x1, x2 = np.clip((x1, x2), 0, width)
            y1, y2 = np.clip((y1, y2), 0, height)
            results.append(Prediction(
                self.spec.classes[int(class_ids[index])],
                float(scores[index]),
                float((x1 + x2) / 2),
                float((y1 + y2) / 2),
                float(x2 - x1),
                float(y2 - y1),
            ))
        return results
