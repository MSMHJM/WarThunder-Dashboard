"""Match a public game map image with locally exported terrain elevation signatures."""
import io
import json
from functools import lru_cache

from .paths import TERRAIN_DIR

SIGNATURES = TERRAIN_DIR / 'height_signatures.json'
DISPLAY_NAMES = {
    'arcade_africa_canyon': '非洲峡谷', 'air_vietnam': '越南（波来古）',
    'sicily': '西西里岛', 'avg_eastern_europe': '东欧',
}


@lru_cache(maxsize=2)
def load_signatures(path, stamp):
    return json.loads(path.read_text(encoding='utf-8'))


def recognize_map(image, map_info, signatures=SIGNATURES):
    """Return only a high-confidence match among identical world extents."""
    try:
        import numpy as np
        from PIL import Image
    except ImportError:
        return None
    if not signatures.is_file() or not isinstance(map_info, dict):
        return None
    bounds = map_info.get('map_min', []) + map_info.get('map_max', [])
    if len(bounds) != 4:
        return None
    entries = load_signatures(signatures, signatures.stat().st_mtime_ns)
    rgb = np.asarray(Image.open(io.BytesIO(image)).convert('RGB').resize((64, 64))).astype(float)

    def normalized(values):
        return (values - values.mean()) / (values.std() + 1e-9)

    features = [normalized(x) for x in (rgb[:, :, 0] - rgb[:, :, 1], rgb[:, :, 0] - rgb[:, :, 2],
                                        rgb.mean(2), rgb[:, :, 1] - rgb[:, :, 2])]
    scores = []
    for key, item in entries.items():
        if item['bounds'] != bounds:
            continue
        height = normalized(np.asarray(item['heights']).reshape(64, 64))
        score = max(float((feature * height).mean()) for feature in features)
        scores.append((score, key))
    scores.sort(reverse=True)
    if len(scores) < 2:
        return None
    score, key = scores[0]
    if score < 0.85 or score - scores[1][0] < 0.15:
        return None
    return {'name': DISPLAY_NAMES.get(key, key), 'model_id': key, 'confidence': round(score, 3), 'method': 'terrain'}
