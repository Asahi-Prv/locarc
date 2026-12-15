"""Image-part extraction for VLMPipeline (tiny in-memory PNG, no model)."""
import base64
import io

import numpy as np
from PIL import Image

from app.genai_engine import _image_tensors, _tensor_to_png_bytes


def _data_url(color=(255, 0, 0), size=(3, 2)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def test_extracts_image_part_and_tags_text():
    messages = [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": _data_url()}},
        {"type": "text", "text": "What color is this?"},
    ]}]
    clean, tensors = _image_tensors(messages)
    assert len(tensors) == 1
    assert tuple(tensors[0].get_shape()) == (2, 3, 3)  # HWC uint8
    content = clean[0]["content"]
    assert content.startswith("<ov_genai_image_0>")
    assert "What color is this?" in content


def test_text_only_messages_pass_through():
    messages = [{"role": "user", "content": "hello"}]
    clean, tensors = _image_tensors(messages)
    assert clean == messages and tensors == []


def test_text_parts_flatten_without_images():
    messages = [{"role": "user", "content": [
        {"type": "text", "text": "a"}, {"type": "text", "text": "b"}]}]
    clean, tensors = _image_tensors(messages)
    assert clean[0]["content"] == "a b" and tensors == []


def test_tensor_to_png_bytes_roundtrip():
    import openvino as ov

    arr = np.zeros((1, 4, 6, 3), dtype=np.uint8)
    arr[..., 0] = 255  # red
    png = _tensor_to_png_bytes(ov.Tensor(arr))
    img = Image.open(io.BytesIO(png))
    assert img.size == (6, 4) and img.mode == "RGB"
    assert img.getpixel((0, 0)) == (255, 0, 0)
