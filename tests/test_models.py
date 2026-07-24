from pathlib import Path

import pytest

from thaumcraft_automator.models import (
    FIELD_CLASSES, FIELD_MODEL, INVENTORY_CLASSES, INVENTORY_MODEL,
    MAX_MODEL_BYTES, install_models, validate_model,
)


def test_class_dimensions_match_pinned_yolo_outputs() -> None:
    assert len(FIELD_CLASSES) == 81
    assert len(INVENTORY_CLASSES) == 89
    assert FIELD_MODEL.sha256 == "3725628c8cbad0c2b75c20113193b0f9eb1edab41e25856cc12b95dabe38c3da"
    assert INVENTORY_MODEL.sha256 == "02916f21401c98270f1d3b6f4a05e279c852dfc3db3ab9e9545192d72b246660"


def test_model_validation_rejects_untrusted_bytes(tmp_path: Path) -> None:
    fake = tmp_path / FIELD_MODEL.filename
    fake.write_bytes(b"not an onnx model")
    with pytest.raises(ValueError, match="unexpected SHA-256"):
        validate_model(fake, FIELD_MODEL)


def test_model_install_stops_oversized_download_while_streaming(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class OversizedResponse:
        remaining = MAX_MODEL_BYTES + 1

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self, size: int) -> bytes:
            amount = min(size, self.remaining)
            self.remaining -= amount
            return b"x" * amount

    monkeypatch.setattr(
        "thaumcraft_automator.models.urllib.request.urlopen",
        lambda *args, **kwargs: OversizedResponse(),
    )

    with pytest.raises(ValueError, match="oversized model download"):
        install_models(tmp_path)

    assert list(tmp_path.iterdir()) == []
