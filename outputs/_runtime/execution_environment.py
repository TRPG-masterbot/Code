"""장치 종류로 실행을 제한하지 않고 실제 GPU·모델 적재 상태를 기록합니다."""
# 출력 — 배준호 · 마지막 수정: 2026-12-09 15:45 (한국시간)
import re


def validate_execution_target(gpu_text, *, in_colab):
    names = [row.split(',', 1)[0].strip() for row in (gpu_text or '').splitlines() if row.strip()]
    is_l4 = bool(names) and all(re.fullmatch(r'(?:NVIDIA\s+)?L4', name, re.I) for name in names)
    # 특정 GPU를 요구하지 않습니다. 장치별 검증 여부는 실제 정보로만 기록합니다.
    info = {'environment': 'colab' if in_colab else 'local', 'expected_colab_gpu': None,
            'detected_gpu_names': names, 'target_gpu_detected': None,
            'colab_l4_hardware_verified': bool(in_colab and is_l4)}
    return info


def validate_model_gpu_placement(models, *, model, digest=None, in_colab):
    rows = models.get('models', []) if isinstance(models, dict) else []
    entry = next((row for row in rows if isinstance(row, dict)
                  and (row.get('digest') == digest if digest else row.get('name', row.get('model')) == model)), None)
    size = entry.get('size') if entry else None
    vram = entry.get('size_vram') if entry else None
    loaded_on_gpu = type(vram) is int and vram > 0
    return {'model_gpu_bytes': vram if type(vram) is int else None,
            'model_loaded_bytes': size if type(size) is int else None,
            'model_gpu_placement_verified': loaded_on_gpu}
