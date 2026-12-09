"""요청한 Colab L4와 실제 장치·모델 적재 상태를 구별합니다."""
import re


def validate_execution_target(gpu_text, *, in_colab):
    names = [row.split(',', 1)[0].strip() for row in (gpu_text or '').splitlines() if row.strip()]
    is_l4 = bool(names) and all(re.fullmatch(r'(?:NVIDIA\s+)?L4', name, re.I) for name in names)
    info = {'environment': 'colab' if in_colab else 'local', 'expected_colab_gpu': 'NVIDIA L4',
            'detected_gpu_names': names, 'target_gpu_detected': is_l4,
            'colab_l4_hardware_verified': bool(in_colab and is_l4)}
    if in_colab and not is_l4:
        raise RuntimeError('이 버전의 Colab 실행 기준은 NVIDIA L4입니다. 실제 할당 GPU: '
                           + (' / '.join(names) if names else '확인할 수 없음')
                           + '. 런타임 유형에서 L4를 선택하고 다시 연결하세요.')
    return info


def validate_model_gpu_placement(models, *, model, digest=None, in_colab):
    rows = models.get('models', []) if isinstance(models, dict) else []
    entry = next((row for row in rows if isinstance(row, dict)
                  and (row.get('digest') == digest if digest else row.get('name', row.get('model')) == model)), None)
    size = entry.get('size') if entry else None
    vram = entry.get('size_vram') if entry else None
    loaded_on_gpu = type(vram) is int and vram > 0
    if in_colab and not loaded_on_gpu:
        raise RuntimeError('L4 장치는 확인했지만 실행 모델의 GPU 적재를 확인하지 못했습니다. '
                           'Ollama GPU 사용 상태와 모델 로딩 결과를 확인하세요.')
    return {'model_gpu_bytes': vram if type(vram) is int else None,
            'model_loaded_bytes': size if type(size) is int else None,
            'model_gpu_placement_verified': loaded_on_gpu}
