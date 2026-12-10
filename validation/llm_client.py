
import torch

from transformers import (
    AutoTokenizer,
    AutoModelForImageTextToText,
    BitsAndBytesConfig
)


# 1. 모델 설정
MODEL_ID = "Qwen/Qwen3.5-9B"

model = None
tokenizer = None


# 2. LLM 초기화
def initialize_llm():

    global model, tokenizer

    # 중복 모델 로딩 방지
    if model is not None and tokenizer is not None:
        print("이미 LLM이 초기화되어 있습니다.")
        return

    # GPU 사용 가능 여부 확인
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA GPU를 사용할 수 없습니다.")

    # 4bit 양자화 설정
    quantization_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.float16,
        bnb_4bit_use_double_quant=True
    )

    # 토크나이저 로딩
    tokenizer = AutoTokenizer.from_pretrained(
        MODEL_ID
    )

    # 모델 로딩
    model = AutoModelForImageTextToText.from_pretrained(
        MODEL_ID,
        device_map="auto",
        quantization_config=quantization_config,
        dtype=torch.float16
    )

    # 추론 모드 설정
    model.eval()

    print("LLM 초기화 완료")
    print("모델:", MODEL_ID)
    print("GPU:", torch.cuda.get_device_name(0))


# 3. LLM 추론 함수
def ask_llm(
    prompt: str,
    max_new_tokens: int = 1024
) -> str:

    # 모델 초기화 확인
    if model is None or tokenizer is None:
        raise RuntimeError("initialize_llm()을 먼저 실행하세요.")

    # 메시지 구성
    messages = [
        {
            "role": "user",
            "content": prompt
        }
    ]

    # 프롬프트 변환
    text = tokenizer.apply_chat_template(
        messages,
        tokenize=False,
        add_generation_prompt=True,
        enable_thinking=False
    )

    # 토큰 변환
    inputs = tokenizer(
        text,
        return_tensors="pt",
        add_special_tokens=False
    ).to(model.device)

    # LLM 추론
    with torch.inference_mode():

        outputs = model.generate(
            **inputs,
            max_new_tokens=max_new_tokens,
            do_sample=False
        )

    # 입력 프롬프트 토큰 제외
    generated_ids = outputs[
        0,
        inputs["input_ids"].shape[1]:
    ]

    # 생성된 답변 반환
    response = tokenizer.decode(
        generated_ids,
        skip_special_tokens=True
    )

    return response.strip()
